#!/usr/bin/env python3
"""Reconstruct DEM2's split LFS ZIP and stream its contents into release-sized tar.gz parts."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import stat
import tarfile
import time
import zipfile
from collections import defaultdict
from pathlib import Path

BASE = "DEMversion2_Paquetes_20261124_214748"
FOLDER = Path(BASE)
OUTPUT_ZIP = FOLDER / f"{BASE}.zip"
EXPECTED_SIZE = 5_128_441_156
EXPECTED_SHA256 = "1B8320739C4316730F6A7BC3A541D2E9A270A1D6E8C783E1A7F81511897C8B65"
MAX_PART = 1_500_000_000
PARTS = [f"{BASE}.zip.{n:03d}" for n in range(1, 5)]
OUT = Path("recovery_output")
OUT.mkdir(exist_ok=True)

def parse_pointer(path: Path):
    text = path.read_text(encoding="ascii", errors="strict")
    oid = re.search(r"^oid sha256:([0-9a-f]{64})$", text, re.M)
    size = re.search(r"^size ([0-9]+)$", text, re.M)
    if "git-lfs.github.com/spec/v1" not in text or not oid or not size:
        raise RuntimeError(f"Not a valid Git LFS pointer: {path}")
    return oid.group(1), int(size.group(1))

def lfs_object(oid: str) -> Path:
    return Path(".git/lfs/objects") / oid[:2] / oid[2:4] / oid

def reconstruct():
    whole = hashlib.sha256()
    written_total = 0
    with OUTPUT_ZIP.open("xb") as out:
        for i, name in enumerate(PARTS, 1):
            pointer_path = FOLDER / name
            oid, expected_size = parse_pointer(pointer_path)
            obj = lfs_object(oid)
            if not obj.is_file():
                raise FileNotFoundError(f"Git LFS object missing: {oid}")
            if obj.stat().st_size != expected_size:
                raise RuntimeError(f"Wrong LFS object size for part {i}: {obj.stat().st_size} != {expected_size}")
            part_hash = hashlib.sha256()
            part_written = 0
            print(f"Reconstructing part {i}/4: {name}", flush=True)
            with obj.open("rb") as src:
                for block in iter(lambda: src.read(8 * 1024 * 1024), b""):
                    out.write(block)
                    part_hash.update(block)
                    whole.update(block)
                    part_written += len(block)
                    written_total += len(block)
            if part_written != expected_size or part_hash.hexdigest() != oid:
                raise RuntimeError(f"LFS integrity check failed for fragment {i}")
            # The verified LFS object is no longer needed after its bytes are appended.
            obj.unlink()
    actual_sha = whole.hexdigest().upper()
    if written_total != EXPECTED_SIZE:
        raise RuntimeError(f"Reconstructed size mismatch: {written_total} != {EXPECTED_SIZE}")
    if actual_sha != EXPECTED_SHA256:
        raise RuntimeError(f"Reconstructed SHA-256 mismatch: {actual_sha}")
    print(f"Original archive verified: {written_total:,} bytes, SHA-256 {actual_sha}", flush=True)
    return actual_sha

def safe_path(raw: str):
    name = raw.replace("\\", "/")
    if "\x00" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return None
    parts = [x for x in name.split("/") if x not in ("", ".")]
    if not parts or any(x == ".." for x in parts):
        return None
    return "/".join(parts)

class SplitWriter:
    """Non-seekable output stream that rotates files before they reach 1.5 GB."""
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

def make_tar_package():
    inventory_path = OUT / "DEM2_inventory.csv"
    summary_roots = defaultdict(int)
    duplicate_counts = defaultdict(int)
    file_count = 0
    dir_count = 0
    total_uncompressed = 0
    unsafe_paths = []
    writer = SplitWriter(OUT / "DEM2_extracted.tar.gz", MAX_PART)
    with zipfile.ZipFile(OUTPUT_ZIP, "r", allowZip64=True) as archive, inventory_path.open("w", newline="", encoding="utf-8-sig") as csvfile:
        csvw = csv.writer(csvfile)
        csvw.writerow(["entry_index", "path", "kind", "size_bytes", "compressed_bytes", "crc32", "sha256", "status"])
        try:
            with tarfile.open(fileobj=writer, mode="w|gz", compresslevel=6) as tf:
                for index, info in enumerate(archive.infolist()):
                    clean = safe_path(info.filename)
                    kind = "directory" if info.is_dir() else "file"
                    if clean is None:
                        unsafe_paths.append(info.filename)
                        csvw.writerow([index, info.filename, kind, info.file_size, info.compress_size, f"{info.CRC:08x}", "", "REJECTED_UNSAFE_PATH"])
                        continue
                    if info.flag_bits & 0x1:
                        raise RuntimeError(f"Encrypted ZIP entry is unsupported: {clean}")
                    key = clean.casefold()
                    duplicate_counts[key] += 1
                    target = clean
                    status = "OK"
                    if duplicate_counts[key] > 1:
                        target = f"_DUPLICATE_ENTRIES/entry_{index:08d}/{clean}"
                        status = "DUPLICATE_PATH_RENAMED"
                    summary_roots[clean.split("/", 1)[0]] += 1
                    if info.is_dir():
                        dir_count += 1
                        dirname = clean.rstrip("/") + "/"
                        dirinfo = tarfile.TarInfo(dirname)
                        dirinfo.type = tarfile.DIRTYPE
                        dirinfo.mode = ((info.external_attr >> 16) & 0o777) or 0o755
                        try:
                            dirinfo.mtime = int(time.mktime((*info.date_time, 0, 0, -1)))
                        except Exception:
                            dirinfo.mtime = 0
                        tf.addfile(dirinfo)
                        csvw.writerow([index, clean, kind, 0, 0, f"{info.CRC:08x}", "", status])
                        continue
                    ti = tarfile.TarInfo(target)
                    ti.size = info.file_size
                    ti.mode = ((info.external_attr >> 16) & 0o777) or 0o644
                    try:
                        ti.mtime = int(time.mktime((*info.date_time, 0, 0, -1)))
                    except Exception:
                        ti.mtime = 0
                    with archive.open(info, "r") as src:
                        reader = HashingReader(src)
                        tf.addfile(ti, reader)
                    if reader.count != info.file_size:
                        raise RuntimeError(f"Uncompressed byte count mismatch: {clean}")
                    csvw.writerow([index, clean, kind, info.file_size, info.compress_size, f"{info.CRC:08x}", reader.hash.hexdigest(), status])
                    file_count += 1
                    total_uncompressed += reader.count
        finally:
            writer.close()
    return {
        "file_count": file_count,
        "directory_count": dir_count,
        "uncompressed_file_bytes": total_uncompressed,
        "tar_gz_bytes": writer.total,
        "package_parts": [p.name for p in writer.parts],
        "root_entries": dict(sorted(summary_roots.items())),
        "unsafe_paths": unsafe_paths,
        "duplicate_path_groups": sum(1 for n in duplicate_counts.values() if n > 1),
        "inventory_csv": inventory_path.name,
    }

def sha_file(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def main():
    if not FOLDER.is_dir():
        raise FileNotFoundError(f"Missing fragment folder: {FOLDER}")
    for name in PARTS:
        if not (FOLDER / name).is_file():
            raise FileNotFoundError(f"Missing pointer: {FOLDER / name}")
    reconstruct()
    if not zipfile.is_zipfile(OUTPUT_ZIP):
        raise RuntimeError("Reconstructed file does not have a valid ZIP central directory")
    result = make_tar_package()
    OUTPUT_ZIP.unlink()
    report = {
        "repository": "beily-s/DEM2",
        "source_archive": f"{BASE}.zip",
        "source_size_bytes": EXPECTED_SIZE,
        "source_sha256": EXPECTED_SHA256,
        "contents": result,
        "notes": [
            "The four original Git LFS fragments and their remote pointers were not modified.",
            "The original ZIP was reconstructed from the verified LFS object bytes.",
            "The archive was streamed into split tar.gz output parts; no full uncompressed tree was written to runner disk.",
            "Unsafe paths were excluded; repeated paths were renamed under _DUPLICATE_ENTRIES/ to avoid overwrites.",
            "ZIP member bytes were read and CRC-checked while their SHA-256 values were recorded."
        ]
    }
    (OUT / "DEM2_summary.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = [
        "# DEM2 — contenido extraído y organizado",
        "",
        f"Archivo fuente reconstruido y verificado: {BASE}.zip",
        f"- Tamaño: {EXPECTED_SIZE:,} bytes",
        f"- SHA-256: {EXPECTED_SHA256}",
        "",
        "## Resultado",
        f"- Archivos: {result['file_count']:,}",
        f"- Directorios en inventario: {result['directory_count']:,}",
        f"- Bytes descomprimidos: {result['uncompressed_file_bytes']:,}",
        f"- Tamaño del paquete TAR.GZ: {result['tar_gz_bytes']:,}",
        f"- Partes publicables: {len(result['package_parts'])}",
        f"- Grupos con rutas duplicadas: {result['duplicate_path_groups']}",
        f"- Rutas inseguras excluidas: {len(result['unsafe_paths'])}",
        "",
        "## Cómo reconstruir el paquete en Windows",
        "Descarga todas las partes DEM2_extracted.tar.gz.partNNN y colócalas juntas. Ejecuta DEM2_join_parts.cmd para unirlas. Después abre el archivo DEM2_extracted.tar.gz con 7-Zip y extrae su contenido.",
        "",
        "## Reportes",
        "- DEM2_inventory.csv: rutas, tamaños, CRC y SHA-256 por archivo.",
        "- DEM2_summary.json: resumen de la extracción y la validación.",
        "- SHA256SUMS.txt: hashes de cada parte y reporte publicado.",
        "",
        "Los fragmentos originales .zip.001–.zip.004 se mantienen intactos en el repositorio.",
        ""
    ]
    (OUT / "DEM2_EXTRACTION_REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    # Create a Windows binary-join helper for the package parts.
    command = "copy /b " + "+".join(f'"{name}"' for name in result["package_parts"]) + ' "DEM2_extracted.tar.gz"\r\n'
    (OUT / "DEM2_join_parts.cmd").write_text("@echo off\r\nsetlocal\r\n" + command + "if errorlevel 1 exit /b 1\r\necho Package assembled. Open DEM2_extracted.tar.gz with 7-Zip.\r\n", encoding="ascii")
    sum_lines = []
    for name in result["package_parts"]:
        p = OUT / name
        sum_lines.append(f"{sha_file(p)}  {name}")
    for name in ["DEM2_inventory.csv", "DEM2_summary.json", "DEM2_EXTRACTION_REPORT.md", "DEM2_join_parts.cmd"]:
        p = OUT / name
        sum_lines.append(f"{sha_file(p)}  {name}")
    (OUT / "SHA256SUMS.txt").write_text("\n".join(sum_lines) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)

if __name__ == "__main__":
    main()
