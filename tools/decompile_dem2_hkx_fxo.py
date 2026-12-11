#!/usr/bin/env python3
"""Safely decompile Epic Mickey 2 HKX/HKB and FXO resources with BlueThinner Lite v1.1.0 tools."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path, PurePosixPath

INPUT = Path("hkx_fxo_input")
WORK = Path("hkx_fxo_work")
TEMP = WORK / "temp"
STAGE = WORK / "staging"
OUT = Path("recovery_output/hkx_fxo")
TOOL_ROOT = Path(os.environ.get("BLUETHINNER_HOME", "vendor/BlueThinnerLite"))
THIRD_PARTY = TOOL_ROOT / "thirdparty"
TOOL_TAG = "v1.1.0"
SOURCE_TAG = "dem2-pak-extracted-2026-12-10"
SOURCE_PACKAGE = "DEM2_pakfiles_extracted.tar.gz.part001"
MAX_PART = 1_500_000_000
TARGET_EXTENSIONS = {".hkx", ".fxo"}
EXPECTED_COUNTS = {".hkx": 5060, ".fxo": 469}
TIMEOUT_SECONDS = 180

ASSETCC: Path | None = None
DXDECOMPILER: Path | None = None


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_checksums(path: Path):
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", line.strip())
        if match:
            result[Path(match.group(2).strip()).name] = match.group(1).lower()
    return result


def verify_source_assets(package: Path, inventory: Path, sums: Path):
    checks = read_checksums(sums)
    for path in (package, inventory):
        expected = checks.get(path.name)
        if not expected:
            raise RuntimeError(f"Missing source checksum for {path.name}")
        actual = sha_file(path)
        if actual != expected:
            raise RuntimeError(f"Source checksum mismatch for {path.name}")
        print(f"Verified {path.name}: {path.stat().st_size:,} bytes", flush=True)


def load_expected_entries(inventory_path: Path):
    expected = {}
    with inventory_path.open("r", newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            path = row.get("output_path") or ""
            if not path:
                continue
            if row.get("status") not in ("EXTRACTED", "CONTENT_CONFLICT_PRESERVED"):
                continue
            ext = Path(path).suffix.lower()
            if ext in TARGET_EXTENSIONS:
                expected[path] = {
                    "sha256": (row.get("sha256") or "").lower(),
                    "size": int(row.get("size") or 0),
                    "source_pak": row.get("pak_path", ""),
                    "source_entry": row.get("source_path", ""),
                    "type": row.get("type", ""),
                }
    counts = defaultdict(int)
    for path in expected:
        counts[Path(path).suffix.lower()] += 1
    for ext, count in EXPECTED_COUNTS.items():
        if counts[ext] != count:
            raise RuntimeError(f"Unexpected {ext} count in verified PAK inventory: {counts[ext]} != {count}")
    return expected


def run_tool(command, cwd: Path):
    try:
        normalized_command = [
            str(x.resolve()) if isinstance(x, Path) else str(x)
            for x in command
        ]
        result = subprocess.run(
            normalized_command,
            cwd=str(cwd.resolve()),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
        stdout = (result.stdout or "")[-1600:]
        stderr = (result.stderr or "")[-1600:]
        return result.returncode, stdout, stderr
    except subprocess.TimeoutExpired as exc:
        stdout = (exc.stdout or b"").decode("utf-8", errors="replace")[-1000:] if isinstance(exc.stdout, bytes) else str(exc.stdout or "")[-1000:]
        stderr = (exc.stderr or b"").decode("utf-8", errors="replace")[-1000:] if isinstance(exc.stderr, bytes) else str(exc.stderr or "")[-1000:]
        return 124, stdout, stderr + "\nTimeout after 180 seconds"
    except Exception as exc:
        return 125, "", f"{type(exc).__name__}: {exc}"


def convert_hkx(source: Path, output: Path):
    code, stdout, stderr = run_tool([ASSETCC, source, output, "-x"], THIRD_PARTY)
    if code != 0:
        raise RuntimeError(f"AssetCc2 exit={code}; stdout={stdout}; stderr={stderr}")
    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError(f"AssetCc2 did not produce a non-empty XML output; stdout={stdout}; stderr={stderr}")
    try:
        ET.parse(output)
    except Exception as exc:
        raise RuntimeError(f"AssetCc2 output is not valid XML: {exc}; stdout={stdout}; stderr={stderr}")


def convert_fxo(source: Path, output: Path):
    code, stdout, stderr = run_tool([DXDECOMPILER, source, "-O", output], THIRD_PARTY)
    if code != 0:
        raise RuntimeError(f"DXDecompilerCmd exit={code}; stdout={stdout}; stderr={stderr}")
    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError(f"DXDecompilerCmd did not produce a non-empty FX output; stdout={stdout}; stderr={stderr}")
    # The decompiler output is text. Decode strictly to reject opaque/binary output.
    output.read_text(encoding="utf-8")


def convert_one(source: Path, relative_path: str, index: int, validate_only=False):
    ext = Path(relative_path).suffix.lower()
    input_path = TEMP / f"{index:06d}{ext}"
    output_suffix = ".xml" if ext == ".hkx" else ".fx"
    output_path = TEMP / f"{index:06d}{output_suffix}"
    shutil.copyfile(source, input_path)
    try:
        if ext == ".hkx":
            convert_hkx(input_path, output_path)
        elif ext == ".fxo":
            convert_fxo(input_path, output_path)
        else:
            raise ValueError(f"Unsupported target extension: {ext}")
        if validate_only:
            return output_path
        target_base = "decompiled/hkx_xml" if ext == ".hkx" else "decompiled/fxo_hlsl"
        final_relative = f"{target_base}/{relative_path}{output_suffix}"
        staged = STAGE / f"{index:06d}{output_suffix}"
        shutil.copyfile(output_path, staged)
        return staged, final_relative
    finally:
        input_path.unlink(missing_ok=True)
        output_path.unlink(missing_ok=True)


class SplitWriter:
    """Non-seekable TAR.GZ stream split into individual files below 1.5 GB."""
    def __init__(self, base: Path, limit: int):
        self.base = base
        self.limit = limit
        self.index = 0
        self.current = None
        self.current_size = 0
        self.total = 0
        self.parts = []

    def _next(self):
        if self.current:
            self.current.flush()
            self.current.close()
        self.index += 1
        path = self.base.with_name(f"{self.base.name}.part{self.index:03d}")
        self.current = path.open("xb")
        self.current_size = 0
        self.parts.append(path)

    def write(self, data):
        view = memoryview(data)
        consumed = 0
        while consumed < len(view):
            if self.current is None or self.current_size >= self.limit:
                self._next()
            count = min(len(view) - consumed, self.limit - self.current_size)
            self.current.write(view[consumed:consumed + count])
            consumed += count
            self.current_size += count
            self.total += count
        return len(data)

    def tell(self):
        return self.total

    def flush(self):
        if self.current:
            self.current.flush()

    def seekable(self):
        return False

    def close(self):
        if self.current:
            self.current.flush()
            self.current.close()
            self.current = None


def write_csv(path: Path, fields, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main():
    if os.name != "nt":
        raise RuntimeError("This conversion workflow requires a Windows runner for AssetCc2.exe and DXDecompilerCmd.exe.")
    INPUT.mkdir(parents=True, exist_ok=True)
    TEMP.mkdir(parents=True, exist_ok=True)
    STAGE.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    # The GitHub source tag predates the external converters. Use the official
    # v1.1.0 release bundle and locate the executables inside that package.
    global ASSETCC, DXDECOMPILER, THIRD_PARTY
    matches_assetcc = list(TOOL_ROOT.rglob("AssetCc2.exe"))
    matches_dx = list(TOOL_ROOT.rglob("DXDecompilerCmd.exe"))
    if len(matches_assetcc) != 1 or len(matches_dx) != 1:
        raise FileNotFoundError(
            f"Expected one AssetCc2.exe and one DXDecompilerCmd.exe under {TOOL_ROOT}; "
            f"found {len(matches_assetcc)} and {len(matches_dx)}"
        )
    ASSETCC = matches_assetcc[0]
    DXDECOMPILER = matches_dx[0]
    THIRD_PARTY = ASSETCC.parent
    if not (THIRD_PARTY / "DXDecompiler.dll").is_file():
        raise FileNotFoundError("DXDecompiler.dll missing beside DXDecompilerCmd.exe")
    print(f"AssetCc2: {ASSETCC}", flush=True)
    print(f"DXDecompilerCmd: {DXDECOMPILER}", flush=True)

    package = INPUT / SOURCE_PACKAGE
    inventory = INPUT / "DEM2_PAK_ENTRIES.csv"
    sums = INPUT / "SHA256SUMS.txt"
    for path in (package, inventory, sums):
        if not path.is_file():
            raise FileNotFoundError(f"Missing verified input asset: {path.name}")
    for tool in (ASSETCC, DXDECOMPILER):
        if not tool.is_file():
            raise FileNotFoundError(f"Required BlueThinner tool missing: {tool}")

    verify_source_assets(package, inventory, sums)
    expected = load_expected_entries(inventory)

    # Fast preflight on three representative assets of each format.
    samples = {".hkx": [], ".fxo": []}
    for path in expected:
        ext = Path(path).suffix.lower()
        if len(samples[ext]) < 3:
            samples[ext].append(path)
        if all(len(samples[k]) == 3 for k in samples):
            break
    if any(len(v) != 3 for v in samples.values()):
        raise RuntimeError(f"Could not select 3 samples for each format: {samples}")

    print("Preflight samples selected:", json.dumps(samples), flush=True)
    source_samples = {}
    source_sample_hashes = {}
    with tarfile.open(package, "r:gz") as source_tar:
        wanted = set(samples[".hkx"] + samples[".fxo"])
        for member in source_tar:
            if member.isfile() and member.name in wanted:
                src = source_tar.extractfile(member)
                if src is None:
                    raise RuntimeError(f"Missing sample package member: {member.name}")
                data = src.read()
                meta = expected[member.name]
                if len(data) != meta["size"] or sha_bytes(data) != meta["sha256"]:
                    raise RuntimeError(f"Sample source hash mismatch: {member.name}")
                sample_file = TEMP / f"preflight_{len(source_samples):02d}{Path(member.name).suffix.lower()}"
                sample_file.write_bytes(data)
                source_samples[member.name] = sample_file
                source_sample_hashes[member.name] = meta["sha256"]
    if len(source_samples) != 6:
        raise RuntimeError(f"Preflight found only {len(source_samples)} of 6 sample assets")

    preflight_results = []
    for index, (ext, paths) in enumerate(samples.items(), 1):
        for sample_path in paths:
            source = source_samples[sample_path]
            output = TEMP / f"preflight_{index}_{len(preflight_results)}{'.xml' if ext == '.hkx' else '.fx'}"
            try:
                if ext == ".hkx":
                    convert_hkx(source, output)
                else:
                    convert_fxo(source, output)
                preflight_results.append({"path": sample_path, "format": ext, "status": "PASS", "output_bytes": output.stat().st_size})
            except Exception as exc:
                preflight_results.append({"path": sample_path, "format": ext, "status": "FAIL", "error": str(exc)})
    write_csv(
        OUT / "DEM2_HKX_FXO_PREFLIGHT.csv",
        ["path", "format", "status", "output_bytes", "error"],
        preflight_results,
    )
    pass_counts = defaultdict(int)
    for row in preflight_results:
        if row["status"] == "PASS":
            pass_counts[row["format"]] += 1
    if pass_counts[".hkx"] < 2 or pass_counts[".fxo"] < 2:
        raise RuntimeError(f"Specialized converter preflight failed: {preflight_results}")
    print("Preflight passed:", json.dumps(pass_counts), flush=True)

    results = []
    success_counts = defaultdict(int)
    failure_counts = defaultdict(int)
    total_source_bytes = 0
    total_output_bytes = 0
    output_index = 0

    with tarfile.open(package, "r:gz") as source_tar:
        for member in source_tar:
            if not member.isfile() or member.name not in expected:
                continue
            path = member.name.replace("\\", "/")
            ext = Path(path).suffix.lower()
            src = source_tar.extractfile(member)
            if src is None:
                raise RuntimeError(f"Could not read package member: {path}")
            raw_path = TEMP / f"source_{output_index + 1:06d}{ext}"
            h = hashlib.sha256()
            size = 0
            with raw_path.open("wb") as dst:
                for block in iter(lambda: src.read(8 * 1024 * 1024), b""):
                    dst.write(block)
                    h.update(block)
                    size += len(block)
            meta = expected[path]
            if size != meta["size"] or h.hexdigest() != meta["sha256"]:
                raise RuntimeError(f"Source entry checksum mismatch: {path}")
            total_source_bytes += size
            output_index += 1
            expected_out = ".xml" if ext == ".hkx" else ".fx"
            try:
                staged, output_path = convert_one(raw_path, path, output_index)
                out_hash = sha_file(staged)
                out_size = staged.stat().st_size
                success_counts[ext] += 1
                total_output_bytes += out_size
                results.append({
                    "source_path": path, "source_sha256": meta["sha256"], "source_size": size,
                    "source_pak": meta["source_pak"], "source_entry": meta["source_entry"],
                    "source_type": meta["type"], "output_path": output_path, "output_size": out_size,
                    "output_sha256": out_hash, "status": "DECOMPILED", "error": "",
                    "_staged": str(staged),
                })
            except Exception as exc:
                failure_counts[ext] += 1
                results.append({
                    "source_path": path, "source_sha256": meta["sha256"], "source_size": size,
                    "source_pak": meta["source_pak"], "source_entry": meta["source_entry"],
                    "source_type": meta["type"], "output_path": "", "output_size": 0,
                    "output_sha256": "", "status": "DECOMPILATION_FAILED_BINARY_RETAINED",
                    "error": f"{type(exc).__name__}: {exc}",
                })
            raw_path.unlink(missing_ok=True)
            if output_index % 100 == 0:
                print(
                    f"Progress {output_index}/{len(expected)} | "
                    f"HKX ok={success_counts['.hkx']} fail={failure_counts['.hkx']} | "
                    f"FXO ok={success_counts['.fxo']} fail={failure_counts['.fxo']}",
                    flush=True,
                )

    if output_index != len(expected):
        raise RuntimeError(f"Processed {output_index} source entries, expected {len(expected)}")

    inventory_path = OUT / "DEM2_HKX_FXO_INVENTORY.csv"
    fields = [
        "source_path", "source_sha256", "source_size", "source_pak", "source_entry",
        "source_type", "output_path", "output_size", "output_sha256", "status", "error"
    ]
    write_csv(inventory_path, fields, results)

    failed = [r for r in results if r["status"] != "DECOMPILED"]
    failure_csv = OUT / "DEM2_HKX_FXO_FAILURES.csv"
    write_csv(failure_csv, fields, failed)

    summary = {
        "repository": "beily-s/DEM2",
        "source_release": SOURCE_TAG,
        "tool": "BlueThinner Lite",
        "tool_version": TOOL_TAG,
        "tools": {
            "hkx": "AssetCc2.exe input.hkx output.xml -x",
            "fxo": "DXDecompilerCmd.exe input.fxo -O output.fx",
        },
        "expected": dict(EXPECTED_COUNTS),
        "converted": dict(success_counts),
        "failed": dict(failure_counts),
        "assets_expected": len(expected),
        "assets_converted": sum(success_counts.values()),
        "assets_failed": len(failed),
        "source_bytes_processed": total_source_bytes,
        "output_bytes": total_output_bytes,
        "preflight": preflight_results,
    }

    report_lines = [
        "# DEM2 — decompilación de HKX/HKB y FXO",
        "",
        f"Fuente: Release {SOURCE_TAG}. Herramienta: BlueThinner Lite {TOOL_TAG}.",
        "",
        "Se ejecutaron AssetCc2 para HKX/HKB y DXDecompilerCmd para FXO en un runner Windows.",
        "Las entradas originales permanecen sin modificar en la Release de extracción PAK.",
        "",
        "## Resultado",
        f"- Archivos candidatos: {len(expected)}",
        f"- Convertidos correctamente: {summary['assets_converted']}",
        f"- Conversiones fallidas: {summary['assets_failed']}",
        f"- Bytes originales procesados y verificados: {total_source_bytes:,}",
        f"- Bytes de salida: {total_output_bytes:,}",
        "",
        "| Tipo | Candidatos | Convertidos | Fallidos |",
        "|---|---:|---:|---:|",
        f"| HKX/HKB | {EXPECTED_COUNTS['.hkx']} | {success_counts['.hkx']} | {failure_counts['.hkx']} |",
        f"| FXO | {EXPECTED_COUNTS['.fxo']} | {success_counts['.fxo']} | {failure_counts['.fxo']} |",
        "",
        "## Herramientas y límites",
        "- HKX/HKB se exportan a XML mediante AssetCc2.",
        "- FXO se descompila a fuente FX/HLSL mediante DXDecompilerCmd.",
        "- Una salida solo se marca como correcta si existe y no está vacía; los XML se validan como XML y los FX como texto UTF-8.",
        "- Los archivos con error permanecen disponibles en la Release binaria original.",
        "- Este proceso no recompila los FXO ni modifica los PAK.",
        "",
        "## Reportes",
        "- DEM2_HKX_FXO_INVENTORY.csv: hash del original, herramienta, salida y estado.",
        "- DEM2_HKX_FXO_FAILURES.csv: conversiones fallidas.",
        "- DEM2_HKX_FXO_PREFLIGHT.csv: prueba preliminar de ambos conversores.",
        ""
    ]
    report_text = "\n".join(report_lines)
    report_path = OUT / "DEM2_HKX_FXO_REPORT.md"
    report_path.write_text(report_text, encoding="utf-8")

    # Stream all successful readable outputs into a split TAR.GZ.
    archive_parts = []
    writer = SplitWriter(OUT / "DEM2_hkx_fxo_decompiled.tar.gz", MAX_PART)
    successful = [r for r in results if r["status"] == "DECOMPILED"]
    directories = set()
    for row in successful:
        parts = PurePosixPath(row["output_path"]).parts
        for i in range(1, len(parts)):
            directories.add("/".join(parts[:i]))
    try:
        with tarfile.open(fileobj=writer, mode="w|gz", compresslevel=6) as tf:
            for directory in sorted(directories, key=lambda p: (len(PurePosixPath(p).parts), p.casefold())):
                ti = tarfile.TarInfo(directory.rstrip("/") + "/")
                ti.type = tarfile.DIRTYPE
                ti.mode = 0o755
                ti.mtime = 0
                tf.addfile(ti)
            for row in successful:
                staged = Path(row["_staged"])
                if not staged.is_file():
                    raise RuntimeError(f"Staged output missing: {row['output_path']}")
                ti = tarfile.TarInfo(row["output_path"])
                ti.size = staged.stat().st_size
                ti.mode = 0o644
                ti.mtime = 0
                with staged.open("rb") as src:
                    tf.addfile(ti, src)
        writer.close()
    finally:
        writer.close()
    archive_parts = writer.parts

    summary["output_package"] = {
        "name": "DEM2_hkx_fxo_decompiled.tar.gz",
        "size_bytes": writer.total,
        "parts": [{"name": p.name, "size_bytes": p.stat().st_size, "sha256": sha_file(p)} for p in archive_parts],
    }
    summary_path = OUT / "DEM2_HKX_FXO_SUMMARY.json"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    join = "copy /b " + "+".join(f'"{p.name}"' for p in archive_parts) + ' "DEM2_hkx_fxo_decompiled.tar.gz"\r\n'
    join_path = OUT / "DEM2_hkx_fxo_join_parts.cmd"
    join_path.write_text(
        "@echo off\r\nsetlocal\r\n" + join +
        "if errorlevel 1 exit /b 1\r\n"
        "echo Package assembled. Open DEM2_hkx_fxo_decompiled.tar.gz with 7-Zip.\r\n",
        encoding="ascii",
    )
    sum_lines = []
    for p in archive_parts:
        sum_lines.append(f"{sha_file(p)}  {p.name}")
    for p in (inventory_path, failure_csv, OUT / "DEM2_HKX_FXO_PREFLIGHT.csv", summary_path, report_path, join_path):
        sum_lines.append(f"{sha_file(p)}  {p.name}")
    (OUT / "SHA256SUMS.txt").write_text("\n".join(sum_lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
