#!/usr/bin/env python3
"""Convert supported Epic Mickey 2 structured assets to readable JSON/XML/text sidecars."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import tarfile
from collections import defaultdict
from pathlib import Path, PurePosixPath
import sys

INPUT = Path("structured_input")
WORK = Path("structured_work")
STAGE = WORK / "staging"
OUT = Path("recovery_output/structured")
TOOL_ROOT = Path("vendor/BlueThinnerLite")
TOOL_TAG = "v1.1.0"
SOURCE_TAG = "dem2-pak-extracted-2026-12-10"
SOURCE_PACKAGE = "DEM2_pakfiles_extracted.tar.gz.part001"
MAX_PART = 1_500_000_000

sys.path.insert(0, str(TOOL_ROOT))
from epicmickeylib.formats.scene import SceneFile  # noqa: E402
from epicmickeylib.formats.dct import DCT  # noqa: E402
from epicmickeylib.formats.collectible_database import CollectibleDatabase  # noqa: E402
from epicmickeylib.formats.subtitle_file import SubtitleFile  # noqa: E402
from epicmickeylib.internal.file_manipulator import EndianType, FileManipulator  # noqa: E402


def safe_r_str_null(self, encoding="utf-8"):
    """Read a null-terminated string without allowing an EOF infinite loop."""
    remaining = len(self.getbuffer()) - self.tell()
    if remaining < 0:
        raise EOFError("String read position is outside the input buffer")
    maximum = min(remaining + 1, 16 * 1024 * 1024)
    data = bytearray()
    for _ in range(maximum):
        char = self.read(1)
        if char == b"\x00":
            return data.decode(encoding, errors="backslashreplace")
        if not char:
            raise EOFError("Unterminated string reached end of file")
        data.extend(char)
    raise ValueError("Null-terminated string exceeds the 16 MiB safety limit")


# Upstream v1.1.0 reader loops forever when read(1) returns b"" at EOF.
# Patch the shared reader method before parsing any game assets.
FileManipulator.r_str_null = safe_r_str_null

ENDIAN = EndianType.LITTLE
CATEGORIES = {
    ".bin": ("scenes_json", ".json"),
    ".dct": ("dialogs_xml", ".xml"),
    ".clb": ("collectibles_xml", ".xml"),
    ".sub": ("subtitles_xml", ".xml"),
    ".hkw": ("text_files", ".txt"),
}


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def slug(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._")
    return cleaned[:100] or "asset"


class SplitWriter:
    """Non-seekable TAR.GZ stream split into release-safe parts."""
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


class HashingReader:
    def __init__(self, raw):
        self.raw = raw
        self.hash = hashlib.sha256()
        self.count = 0

    def read(self, size=-1):
        block = self.raw.read(size)
        self.hash.update(block)
        self.count += len(block)
        return block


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
            if ext in CATEGORIES:
                expected[path] = {
                    "sha256": (row.get("sha256") or "").lower(),
                    "size": int(row.get("size") or 0),
                    "source_pak": row.get("pak_path", ""),
                    "source_entry": row.get("source_path", ""),
                    "type": row.get("type", ""),
                }
    return expected


def convert_asset(path: str, data: bytes):
    ext = Path(path).suffix.lower()
    if ext == ".bin":
        scene = SceneFile.from_binary(data, endian=ENDIAN)
        return "scenes_json", scene.to_json()
    if ext == ".dct":
        dialog = DCT.from_binary(data)
        return "dialogs_xml", dialog.to_xml()
    if ext == ".clb":
        db = CollectibleDatabase.from_binary(data, endian=ENDIAN)
        return "collectibles_xml", db.to_xml()
    if ext == ".sub":
        subtitles = SubtitleFile.from_binary(data, endian=ENDIAN)
        return "subtitles_xml", subtitles.to_xml()
    if ext == ".hkw":
        return "text_files", data.decode("utf-8")
    raise ValueError(f"Unsupported structured extension: {ext}")


def main():
    INPUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    STAGE.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    package = INPUT / SOURCE_PACKAGE
    inventory = INPUT / "DEM2_PAK_ENTRIES.csv"
    sums = INPUT / "SHA256SUMS.txt"
    for path in (package, inventory, sums):
        if not path.is_file():
            raise FileNotFoundError(f"Missing verified input asset: {path.name}")
    verify_source_assets(package, inventory, sums)
    expected = load_expected_entries(inventory)

    expected_ext_counts = defaultdict(int)
    for path in expected:
        expected_ext_counts[Path(path).suffix.lower()] += 1

    results = []
    failures = []
    success_counts = defaultdict(int)
    failure_counts = defaultdict(int)
    total_source_bytes = 0
    total_text_bytes = 0
    output_index = 0

    with tarfile.open(package, "r:gz") as source_tar:
        for member in source_tar:
            if not member.isfile():
                continue
            path = member.name.replace("\\", "/")
            meta = expected.get(path)
            if meta is None:
                continue
            src = source_tar.extractfile(member)
            if src is None:
                raise RuntimeError(f"Could not read package member: {path}")
            data = src.read()
            if len(data) != meta["size"] or sha_bytes(data) != meta["sha256"]:
                raise RuntimeError(f"Source entry checksum mismatch: {path}")
            total_source_bytes += len(data)

            category = CATEGORIES[Path(path).suffix.lower()][0]
            try:
                category, readable_text = convert_asset(path, data)
                encoded = readable_text.encode("utf-8")
                output_index += 1
                relative = PurePosixPath(path)
                output_path = f"decompiled/{category}/{relative.as_posix()}{CATEGORIES[Path(path).suffix.lower()][1]}"
                stage_path = STAGE / f"{output_index:08d}.txt"
                stage_path.write_bytes(encoded)
                record = {
                    "source_path": path,
                    "source_pak": meta["source_pak"],
                    "source_entry": meta["source_entry"],
                    "source_sha256": meta["sha256"],
                    "source_size": len(data),
                    "source_type": meta["type"],
                    "output_path": output_path,
                    "output_size": len(encoded),
                    "output_sha256": sha_bytes(encoded),
                    "status": "DECOMPILED" if Path(path).suffix.lower() != ".hkw" else "TEXT_EXPORTED",
                    "error": "",
                    "staged": stage_path,
                }
                results.append(record)
                success_counts[Path(path).suffix.lower()] += 1
                total_text_bytes += len(encoded)
            except Exception as exc:
                failures.append({
                    "source_path": path,
                    "source_pak": meta["source_pak"],
                    "source_entry": meta["source_entry"],
                    "source_sha256": meta["sha256"],
                    "source_size": len(data),
                    "source_type": meta["type"],
                    "output_path": "",
                    "output_size": 0,
                    "output_sha256": "",
                    "status": "DECOMPILATION_FAILED_BINARY_RETAINED",
                    "error": f"{type(exc).__name__}: {exc}",
                })
                failure_counts[Path(path).suffix.lower()] += 1

            processed_so_far = len(results) + len(failures)
            if processed_so_far % 50 == 0:
                print(
                    f"Processed {processed_so_far}/{len(expected)} structured assets; "
                    f"success={len(results)}, failed={len(failures)}",
                    flush=True
                )

    processed = sum(success_counts.values()) + sum(failure_counts.values())
    if processed != len(expected):
        raise RuntimeError(f"Processed {processed} structured assets, expected {len(expected)}")

    all_records = results + failures
    inventory_csv = OUT / "DEM2_STRUCTURED_DECOMPILATION.csv"
    fields = [
        "source_path", "source_pak", "source_entry", "source_sha256", "source_size",
        "source_type", "output_path", "output_size", "output_sha256", "status", "error"
    ]
    with inventory_csv.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for rec in all_records:
            writer.writerow({k: rec.get(k, "") for k in fields})

    summary = {
        "repository": "beily-s/DEM2",
        "source_release": SOURCE_TAG,
        "source_package": SOURCE_PACKAGE,
        "tool": "BlueThinner Lite",
        "tool_version": TOOL_TAG,
        "endianness_for_PC_PAK": "little",
        "expected_assets_by_extension": dict(sorted(expected_ext_counts.items())),
        "decompiled_assets_by_extension": dict(sorted(success_counts.items())),
        "failed_assets_by_extension": dict(sorted(failure_counts.items())),
        "assets_expected": len(expected),
        "assets_converted_or_exported": len(results),
        "assets_failed": len(failures),
        "source_bytes_processed": total_source_bytes,
        "readable_output_bytes": total_text_bytes,
        "notes": [
            "Original binary assets remain unchanged in the PAK extraction Release.",
            "Scene .bin files were converted to JSON; .dct, .clb and .sub files were converted to XML; .hkw files were exported as UTF-8 text.",
            "EM2 Lua bytecode, HKX/HKB, NIF and FXO are not included in this structured-text conversion and remain preserved as binaries for specialized processing.",
            "Each generated sidecar has a source path and source SHA-256 in the inventory."
        ],
    }

    report_lines = [
        "# DEM2 — conversión de formatos estructurados",
        "",
        f"Fuente: Release {SOURCE_TAG}. Herramienta: BlueThinner Lite {TOOL_TAG}.",
        "",
        "Se generaron representaciones legibles sin modificar los archivos binarios originales.",
        "",
        "## Resultado",
        f"- Archivos procesados: {processed}",
        f"- Conversión/exportación correcta: {len(results)}",
        f"- Conversiones fallidas: {len(failures)}",
        f"- Bytes de entrada validados: {total_source_bytes:,}",
        f"- Bytes de salida legible: {total_text_bytes:,}",
        "",
        "## Tipos",
        "| Extensión | Candidatos | Convertidos/exportados | Fallidos |",
        "|---|---:|---:|---:|",
    ]
    for ext in sorted(expected_ext_counts):
        report_lines.append(
            f"| {ext} | {expected_ext_counts[ext]} | {success_counts.get(ext, 0)} | {failure_counts.get(ext, 0)} |"
        )
    report_lines.extend([
        "",
        "## Limitaciones pendientes",
        "- Los scripts Lua de EM2 utilizan bytecode personalizado no documentado; no se ha generado código fuente falso.",
        "- Los archivos HKX/HKB, NIF y FXO requieren conversores especializados y se conservan en la Release PAK.",
        "- Los archivos que fallaron al convertirse permanecen disponibles en su forma binaria original.",
        "",
        "## Reporte",
        "- DEM2_STRUCTURED_DECOMPILATION.csv: ruta y hash del original, ruta del sidecar, hash de salida y estado.",
        "- DEM2_STRUCTURED_SUMMARY.json: resumen estructurado.",
        ""
    ])
    report_text = "\n".join(report_lines)
    report_path = OUT / "DEM2_STRUCTURED_DECOMPILATION_REPORT.md"
    report_path.write_text(report_text, encoding="utf-8")

    writer = SplitWriter(OUT / "DEM2_structured_readable.tar.gz", MAX_PART)
    try:
        with tarfile.open(fileobj=writer, mode="w|gz", compresslevel=6) as tf:
            dirs = set()
            for rec in results:
                parts = PurePosixPath(rec["output_path"]).parts
                for i in range(1, len(parts)):
                    dirs.add("/".join(parts[:i]))
            for directory in sorted(dirs, key=lambda p: (len(PurePosixPath(p).parts), p.casefold())):
                ti = tarfile.TarInfo(directory.rstrip("/") + "/")
                ti.type = tarfile.DIRTYPE
                ti.mode = 0o755
                ti.mtime = 0
                tf.addfile(ti)
            for rec in sorted(results, key=lambda r: r["output_path"].casefold()):
                ti = tarfile.TarInfo(rec["output_path"])
                ti.size = rec["output_size"]
                ti.mode = 0o644
                ti.mtime = 0
                with rec["staged"].open("rb") as src:
                    reader = HashingReader(src)
                    tf.addfile(ti, reader)
                if reader.count != rec["output_size"] or reader.hash.hexdigest() != rec["output_sha256"]:
                    raise RuntimeError(f"Generated sidecar changed before packaging: {rec['output_path']}")
            for name, path in (
                ("_DEM2_STRUCTURED_DECOMPILATION_REPORT.md", report_path),
                ("_DEM2_STRUCTURED_DECOMPILATION.csv", inventory_csv),
            ):
                ti = tarfile.TarInfo(name)
                ti.size = path.stat().st_size
                ti.mode = 0o644
                ti.mtime = 0
                with path.open("rb") as src:
                    tf.addfile(ti, src)
    finally:
        writer.close()

    summary["output_package"] = {
        "name": "DEM2_structured_readable.tar.gz",
        "size_bytes": writer.total,
        "parts": [
            {"name": p.name, "size_bytes": p.stat().st_size, "sha256": sha_file(p)}
            for p in writer.parts
        ],
    }
    summary_path = OUT / "DEM2_STRUCTURED_SUMMARY.json"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    join = "copy /b " + "+".join(f'"{p.name}"' for p in writer.parts) + ' "DEM2_structured_readable.tar.gz"\r\n'
    join_path = OUT / "DEM2_structured_join_parts.cmd"
    join_path.write_text(
        "@echo off\r\nsetlocal\r\n" + join +
        "if errorlevel 1 exit /b 1\r\n"
        "echo Package assembled. Open DEM2_structured_readable.tar.gz with 7-Zip.\r\n",
        encoding="ascii"
    )

    sum_lines = []
    for p in writer.parts:
        sum_lines.append(f"{sha_file(p)}  {p.name}")
    for p in (inventory_csv, summary_path, report_path, join_path):
        sum_lines.append(f"{sha_file(p)}  {p.name}")
    (OUT / "SHA256SUMS.txt").write_text("\n".join(sum_lines) + "\n", encoding="utf-8")

    print(json.dumps(summary, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
