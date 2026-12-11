#!/usr/bin/env python3
"""Extract Epic Mickey 2 PC PAK containers using BlueThinner Lite's format reader.

Original ZIPs, nested ZIPs, and PAKs remain untouched. Extracted files are merged
by their internal relative path. Identical entries are deduplicated; differing
variants are preserved in _PAK_CONFLICTS.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import tarfile
import time
import zipfile
from collections import defaultdict
from pathlib import Path, PurePosixPath
import sys

INPUT = Path("pak_input")
WORK = Path("pak_work")
STAGE = WORK / "staging"
OUT = Path("recovery_output/pakfiles")
TOOL_ROOT = Path("vendor/BlueThinnerLite")
TOOL_TAG = "v1.1.0"
SOURCE_TAG = "dem2-nested-extracted-2026-12-10"
MAX_PART = 1_500_000_000
EXPECTED_PAKS = 910

sys.path.insert(0, str(TOOL_ROOT))
from epicmickeylib.formats.packfile import Packfile  # noqa: E402


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def safe_path(raw: str) -> str | None:
    name = raw.replace("\\", "/")
    if "\x00" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return None
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    return "/".join(parts)


def slug(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._")
    return cleaned[:100] or "pak"


class ConcatReader:
    """Seekable, ordered view of the split outer TAR.GZ files."""
    def __init__(self, paths):
        self.files = []
        self.sizes = []
        self.offsets = []
        self.position = 0
        self.total = 0
        try:
            for path in paths:
                self.offsets.append(self.total)
                size = path.stat().st_size
                self.sizes.append(size)
                self.total += size
                self.files.append(path.open("rb"))
        except Exception:
            self.close()
            raise

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        if whence == 0:
            target = offset
        elif whence == 1:
            target = self.position + offset
        elif whence == 2:
            target = self.total + offset
        else:
            raise ValueError(f"Invalid whence: {whence}")
        if target < 0:
            raise ValueError("Negative seek position")
        self.position = target
        return self.position

    def read(self, size=-1):
        if size is None or size < 0:
            size = max(0, self.total - self.position)
        else:
            size = min(size, max(0, self.total - self.position))
        if size == 0:
            return b""
        from bisect import bisect_right
        chunks = []
        remaining = size
        while remaining > 0:
            index = bisect_right(self.offsets, self.position) - 1
            if index < 0 or index >= len(self.files):
                break
            local = self.position - self.offsets[index]
            available = self.sizes[index] - local
            if available <= 0:
                break
            self.files[index].seek(local)
            block = self.files[index].read(min(remaining, available))
            if not block:
                break
            chunks.append(block)
            self.position += len(block)
            remaining -= len(block)
        return b"".join(chunks)

    def close(self):
        for stream in getattr(self, "files", []):
            try:
                stream.close()
            except Exception:
                pass
        self.files = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()


class SplitWriter:
    """Non-seekable TAR output split into files smaller than 1.5 GB."""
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


def verify_source_assets(parts, inventory, summary, sums_file):
    checks = read_checksums(sums_file)
    for path in parts + [inventory, summary]:
        expected = checks.get(path.name)
        if not expected:
            raise RuntimeError(f"Missing source checksum: {path.name}")
        actual = sha_file(path)
        if actual != expected:
            raise RuntimeError(f"Source checksum mismatch: {path.name}")
        print(f"Verified source asset: {path.name} ({path.stat().st_size:,} bytes)", flush=True)


def load_expected_paks(inventory_path: Path):
    expected = {}
    with inventory_path.open("r", newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            path = row.get("output_path") or row.get("normalized_path") or ""
            if row.get("kind") == "file" and path.lower().endswith(".pak") and path.lower().startswith("packfiles/"):
                if row.get("status") not in ("READ_ERROR_PRESERVED_IN_SOURCE_ZIP",):
                    expected[path] = {
                        "size": int(row.get("size_bytes") or 0),
                        "sha256": (row.get("sha256") or "").lower(),
                    }
    if len(expected) != EXPECTED_PAKS:
        raise RuntimeError(f"Expected {EXPECTED_PAKS} PAK entries in verified inventory; found {len(expected)}")
    return expected


def stage_unprocessed(raw: bytes, pak_index: int, filename: str):
    folder = STAGE / "unprocessed"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{pak_index:04d}_{slug(filename)}"
    path.write_bytes(raw)
    return path


def parse_and_stage_pak(raw: bytes, pak_index: int, pak_path: str):
    if len(raw) < 16:
        raise RuntimeError(f"PAK is too small to contain a header ({len(raw)} bytes)")
    if raw[:4] not in (b"PAK ", b" KAP"):
        raise RuntimeError(f"Unrecognized PAK magic: {raw[:4].hex()} / {raw[:4]!r}")

    pack = Packfile.from_binary(raw)
    stage_folder = STAGE / f"pak_{pak_index:04d}"
    stage_folder.mkdir(parents=True, exist_ok=True)
    pak_filename = PurePosixPath(pak_path).name
    pak_stem = Path(pak_filename).stem
    records = []

    for entry_index, virtual_file in enumerate(pack.files):
        raw_inner_path = str(virtual_file.path or "")
        clean = safe_path(raw_inner_path)
        data = virtual_file.data
        if isinstance(data, memoryview):
            data = data.tobytes()
        elif not isinstance(data, bytes):
            data = bytes(data)

        staged = stage_folder / f"entry_{entry_index:08d}.bin"
        with staged.open("xb") as f:
            f.write(data)
        records.append({
            "pak_path": pak_path,
            "pak_filename": pak_filename,
            "pak_stem": pak_stem,
            "pak_index": pak_index,
            "entry_index": entry_index,
            "source_path": raw_inner_path,
            "normalized_path": clean or "",
            "type": str(virtual_file.type),
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "staged": staged,
            "output_path": "",
            "status": "OK" if clean else "UNSAFE_PATH_REWRITTEN",
        })

    return pack, records


def inventory_and_extract(parts, expected_paks):
    WORK.mkdir(parents=True, exist_ok=True)
    STAGE.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    pak_rows = []
    all_records = []
    seen_paks = set()
    pak_index = 0
    source_bytes = 0
    pak_file_bytes = 0
    extracted_bytes = 0
    type_counts = defaultdict(int)

    with ConcatReader(parts) as combined:
        with tarfile.open(fileobj=combined, mode="r|gz") as source_tar:
            for member in source_tar:
                if not member.isfile() or not member.name.lower().endswith(".pak"):
                    continue
                pak_path = member.name.replace("\\", "/")
                if not pak_path.lower().startswith("packfiles/"):
                    continue
                if pak_path in seen_paks:
                    raise RuntimeError(f"Duplicate source PAK path in outer package: {pak_path}")
                seen_paks.add(pak_path)
                expected = expected_paks.get(pak_path)
                if expected is None:
                    raise RuntimeError(f"PAK absent from verified nested inventory: {pak_path}")

                src = source_tar.extractfile(member)
                if src is None:
                    raise RuntimeError(f"Could not read TAR member: {pak_path}")
                h = hashlib.sha256()
                raw_parts = []
                size = 0
                with src:
                    for block in iter(lambda: src.read(8 * 1024 * 1024), b""):
                        raw_parts.append(block)
                        h.update(block)
                        size += len(block)
                raw = b"".join(raw_parts)
                pak_hash = h.hexdigest()
                if size != expected["size"] or pak_hash != expected["sha256"]:
                    raise RuntimeError(f"PAK source changed or failed SHA-256 validation: {pak_path}")

                pak_index += 1
                source_bytes += size
                pak_file_bytes += size
                filename = PurePosixPath(pak_path).name
                row = {
                    "pak_path": pak_path,
                    "size_bytes": size,
                    "sha256": pak_hash,
                    "magic": raw[:4].decode("latin-1", errors="replace"),
                    "version": "",
                    "entry_count": 0,
                    "extracted_entries": 0,
                    "extracted_bytes": 0,
                    "status": "OK",
                    "error": "",
                    "source_pak_index": pak_index,
                }

                try:
                    pack, records = parse_and_stage_pak(raw, pak_index, pak_path)
                    row["version"] = pack.version
                    row["entry_count"] = len(pack.files)
                    row["extracted_entries"] = len(records)
                    row["extracted_bytes"] = sum(r["size"] for r in records)
                    if len(pack.files) == 0:
                        row["status"] = "OK_EMPTY"
                    for rec in records:
                        type_counts[rec["type"] or "[empty]"] += 1
                    all_records.extend(records)
                    extracted_bytes += row["extracted_bytes"]
                except Exception as exc:
                    preserved = stage_unprocessed(raw, pak_index, filename)
                    row["status"] = "PARSER_ERROR_PRESERVED"
                    row["error"] = f"{type(exc).__name__}: {exc}"
                    row["unprocessed_staged"] = preserved
                    print(f"Preserving unparsed PAK: {pak_path}: {row['error']}", flush=True)

                pak_rows.append(row)
                print(
                    f"Processed {pak_path}: {row['entry_count']} entries, "
                    f"status={row['status']}",
                    flush=True
                )

    if pak_index != EXPECTED_PAKS or len(seen_paks) != EXPECTED_PAKS:
        raise RuntimeError(f"Processed {pak_index} PAKs, expected {EXPECTED_PAKS}")

    return pak_rows, all_records, extracted_bytes, source_bytes, type_counts


def plan_output(records, pak_rows):
    groups = defaultdict(list)
    selected = []
    unsafe_count = 0
    deduplicated = 0
    conflict_groups = 0
    conflict_variants = 0

    for rec in records:
        if not rec["normalized_path"]:
            rec["output_path"] = (
                f"_UNSAFE_PATHS/{slug(rec['pak_filename'])}/entry_{rec['entry_index']:08d}.bin"
            )
            rec["status"] = "UNSAFE_PATH_REWRITTEN"
            selected.append(rec)
            unsafe_count += 1
        else:
            key = rec["normalized_path"].casefold()
            groups[key].append(rec)

    for entries in groups.values():
        by_hash = defaultdict(list)
        for rec in entries:
            by_hash[rec["sha256"]].append(rec)

        if len(by_hash) == 1:
            candidates = sorted(entries, key=lambda r: (r["pak_path"].casefold(), r["entry_index"]))
            chosen = candidates[0]
            chosen["output_path"] = chosen["normalized_path"]
            chosen["status"] = "EXTRACTED"
            selected.append(chosen)
            deduplicated += len(candidates) - 1
            for rec in candidates[1:]:
                rec["status"] = "IDENTICAL_CONTENT_DEDUPLICATED"
        else:
            conflict_groups += 1
            for digest, variants in sorted(by_hash.items()):
                candidates = sorted(variants, key=lambda r: (r["pak_path"].casefold(), r["entry_index"]))
                chosen = candidates[0]
                chosen["output_path"] = (
                    f"_PAK_CONFLICTS/{slug(chosen['pak_filename'])}/"
                    f"variant_{digest[:12]}/{chosen['normalized_path']}"
                )
                chosen["status"] = "CONTENT_CONFLICT_PRESERVED"
                selected.append(chosen)
                conflict_variants += 1
                deduplicated += len(candidates) - 1
                for rec in candidates[1:]:
                    rec["status"] = "IDENTICAL_CONFLICT_VARIANT_DEDUPLICATED"

    directory_keys = set()
    for rec in selected:
        parts = PurePosixPath(rec["output_path"]).parts
        for i in range(1, len(parts)):
            directory_keys.add("/".join(parts[:i]).casefold())

    path_type_conflicts = 0
    for rec in selected:
        if rec["output_path"].casefold() in directory_keys:
            rec["output_path"] = (
                f"_PATH_TYPE_CONFLICTS/{slug(rec['pak_filename'])}/"
                f"entry_{rec['entry_index']:08d}_{slug(Path(rec['output_path']).name)}.file"
            )
            rec["status"] = "FILE_DIRECTORY_PATH_CONFLICT_PRESERVED"
            path_type_conflicts += 1

    directory_set = set()
    for rec in selected:
        parts = PurePosixPath(rec["output_path"]).parts
        for i in range(1, len(parts)):
            directory_set.add("/".join(parts[:i]))

    unprocessed = []
    for row in pak_rows:
        if row["status"] == "PARSER_ERROR_PRESERVED":
            target = f"_UNPROCESSED_PAKS/{slug(Path(row['pak_path']).name)}"
            row["unprocessed_output_path"] = target
            unprocessed.append({
                "pak_path": row["pak_path"],
                "pak_filename": Path(row["pak_path"]).name,
                "pak_index": row["source_pak_index"],
                "entry_index": -1,
                "source_path": row["pak_path"],
                "normalized_path": "",
                "type": "PAK",
                "size": row["size_bytes"],
                "sha256": row["sha256"],
                "staged": row["unprocessed_staged"],
                "output_path": target,
                "status": "UNPROCESSED_PAK_PRESERVED",
            })
            for p in PurePosixPath(target).parents:
                if str(p) != ".":
                    directory_set.add(p.as_posix())

    selected.extend(unprocessed)
    return selected, directory_set, {
        "identical_entries_deduplicated": deduplicated,
        "conflicting_path_groups": conflict_groups,
        "conflict_variants_preserved": conflict_variants,
        "unsafe_paths_rewritten": unsafe_count,
        "file_directory_conflicts_preserved": path_type_conflicts,
        "unprocessed_paks_preserved": len(unprocessed),
    }


def write_csv(path: Path, fields, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_output_tar(selected, directories, report_text):
    OUT.mkdir(parents=True, exist_ok=True)
    writer = SplitWriter(OUT / "DEM2_pakfiles_extracted.tar.gz", MAX_PART)
    try:
        with tarfile.open(fileobj=writer, mode="w|gz", compresslevel=6) as tf:
            for directory in sorted(directories, key=lambda p: (len(PurePosixPath(p).parts), p.casefold())):
                ti = tarfile.TarInfo(directory.rstrip("/") + "/")
                ti.type = tarfile.DIRTYPE
                ti.mode = 0o755
                ti.mtime = 0
                tf.addfile(ti)

            for rec in sorted(selected, key=lambda r: r["output_path"].casefold()):
                staged = rec["staged"]
                ti = tarfile.TarInfo(rec["output_path"])
                ti.size = rec["size"]
                ti.mode = 0o644
                ti.mtime = 0
                with staged.open("rb") as src:
                    reader = HashingReader(src)
                    tf.addfile(ti, reader)
                if reader.count != rec["size"] or reader.hash.hexdigest() != rec["sha256"]:
                    raise RuntimeError(f"Staged file changed before packaging: {rec['output_path']}")

            data = report_text.encode("utf-8")
            ti = tarfile.TarInfo("_DEM2_PAK_EXTRACTION_REPORT.md")
            ti.size = len(data)
            ti.mode = 0o644
            ti.mtime = 0
            import io
            tf.addfile(ti, io.BytesIO(data))
    finally:
        writer.close()
    return writer.parts, writer.total


def main():
    INPUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    STAGE.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    parts = sorted(INPUT.glob("DEM2_nested_organized.tar.gz.part*"))
    if len(parts) != 4:
        raise RuntimeError(f"Expected four nested package parts, found {len(parts)}")
    inventory_path = INPUT / "DEM2_NESTED_INVENTORY.csv"
    summary_path_in = INPUT / "DEM2_NESTED_SUMMARY.json"
    sums_file = INPUT / "SHA256SUMS.txt"
    for p in (inventory_path, summary_path_in, sums_file):
        if not p.is_file():
            raise FileNotFoundError(f"Missing verified nested source asset: {p.name}")

    verify_source_assets(parts, inventory_path, summary_path_in, sums_file)
    nested_summary = json.loads(summary_path_in.read_text(encoding="utf-8"))
    if nested_summary.get("outer_source_sha256", "").upper() != "1B8320739C4316730F6A7BC3A541D2E9A270A1D6E8C783E1A7F81511897C8B65":
        raise RuntimeError("Nested summary does not match the verified outer DEM2 source hash")
    expected_paks = load_expected_paks(inventory_path)

    print(f"Opening {len(expected_paks)} verified PAK containers with BlueThinner Lite {TOOL_TAG}", flush=True)
    pak_rows, records, extracted_bytes, source_bytes, type_counts = inventory_and_extract(parts, expected_paks)
    selected, directories, merge_stats = plan_output(records, pak_rows)

    total_entries = len(records)
    extracted_count = sum(1 for r in selected if r["status"] not in ("UNPROCESSED_PAK_PRESERVED",))
    unprocessed_count = sum(1 for r in pak_rows if r["status"] == "PARSER_ERROR_PRESERVED")
    summary = {
        "repository": "beily-s/DEM2",
        "source_release": SOURCE_TAG,
        "source_nested_package_sha256": nested_summary["output_package"]["parts"],
        "pak_tool": "BlueThinner Lite",
        "pak_tool_version": TOOL_TAG,
        "pak_parser": "epicmickeylib.formats.packfile.Packfile.from_binary",
        "pak_count": len(pak_rows),
        "pak_source_bytes": source_bytes,
        "pak_entry_count": total_entries,
        "pak_extracted_entries": extracted_count,
        "pak_uncompressed_entry_bytes": extracted_bytes,
        "file_type_counts": dict(sorted(type_counts.items())),
        "merge": merge_stats,
        "paks_preserved_unprocessed": unprocessed_count,
    }

    archive_csv = OUT / "DEM2_PAK_ARCHIVES.csv"
    write_csv(
        archive_csv,
        ["pak_path", "size_bytes", "sha256", "magic", "version", "entry_count",
         "extracted_entries", "extracted_bytes", "status", "error"],
        pak_rows,
    )

    inventory_csv = OUT / "DEM2_PAK_ENTRIES.csv"
    write_csv(
        inventory_csv,
        ["pak_path", "pak_filename", "pak_index", "entry_index", "source_path",
         "normalized_path", "output_path", "type", "size", "sha256", "status"],
        records,
    )

    conflicts_csv = OUT / "DEM2_PAK_CONFLICTS.csv"
    write_csv(
        conflicts_csv,
        ["pak_path", "pak_filename", "entry_index", "source_path",
         "normalized_path", "output_path", "size", "sha256", "status"],
        [r for r in records if r["status"] in (
            "CONTENT_CONFLICT_PRESERVED", "DUPLICATE_PATH_PRESERVED",
            "FILE_DIRECTORY_PATH_CONFLICT_PRESERVED", "UNSAFE_PATH_REWRITTEN",
            "IDENTICAL_CONTENT_DEDUPLICATED", "IDENTICAL_CONFLICT_VARIANT_DEDUPLICATED",
        )],
    )

    report_lines = [
        "# DEM2 — extracción de packfiles PAK",
        "",
        f"Fuente: Release {SOURCE_TAG}. Herramienta: BlueThinner Lite {TOOL_TAG}.",
        "",
        "Los 910 contenedores .pak se procesaron con el lector de packfiles de BlueThinner Lite, que implementa el formato utilizado por Epic Mickey 1 y 2.",
        "Los archivos se extrajeron a partir de sus rutas internas. Los .pak originales no se modificaron.",
        "",
        "## Resultado",
        f"- PAK comprobados: {len(pak_rows)}",
        f"- Entradas internas reconocidas: {total_entries}",
        f"- Entradas incluidas en el paquete: {extracted_count}",
        f"- Bytes extraídos sin comprimir: {extracted_bytes:,}",
        f"- Entradas idénticas deduplicadas: {merge_stats['identical_entries_deduplicated']}",
        f"- Grupos con conflictos de contenido: {merge_stats['conflicting_path_groups']}",
        f"- Variantes conflictivas preservadas: {merge_stats['conflict_variants_preserved']}",
        f"- Rutas inseguras reubicadas: {merge_stats['unsafe_paths_rewritten']}",
        f"- PAK que no pudo leer el parser y fueron preservados: {unprocessed_count}",
        "",
        "## Tipos internos",
        "| Tipo | Entradas |",
        "|---|---:|",
    ]
    for kind, count in sorted(type_counts.items(), key=lambda x: (-x[1], x[0])):
        report_lines.append(f"| {kind} | {count} |")
    report_lines.extend([
        "",
        "## Reglas de combinación",
        "- Se compararon las rutas sin distinguir mayúsculas/minúsculas.",
        "- Contenido idéntico en una misma ruta: se conserva una sola copia.",
        "- Contenido diferente en una misma ruta: se preservan las variantes bajo _PAK_CONFLICTS/.",
        "- Rutas inseguras se reubicaron bajo _UNSAFE_PATHS/.",
        "- PAK que no pudo leer el parser se conservó completo bajo _UNPROCESSED_PAKS/.",
        "",
        "## Reportes",
        "- DEM2_PAK_ARCHIVES.csv: integridad, versión, cantidad de entradas y estado de cada PAK.",
        "- DEM2_PAK_ENTRIES.csv: ruta interna, tipo, tamaño, hash y ruta de extracción por entrada.",
        "- DEM2_PAK_CONFLICTS.csv: conflictos, duplicados y rutas especiales.",
        "- DEM2_PAK_SUMMARY.json: resumen estructurado.",
        "",
        "La documentación comunitaria de Epic Mickey advierte que parte del bytecode Lua y los niveles binarios de Epic Mickey 2 todavía no tienen un descompilador conocido. La extracción de PAK no implica que esos formatos internos hayan sido decompilados.",
        ""
    ])
    report_text = "\n".join(report_lines)
    report_path = OUT / "DEM2_PAK_EXTRACTION_REPORT.md"
    report_path.write_text(report_text, encoding="utf-8")

    output_parts, output_bytes = write_output_tar(selected, directories, report_text)
    summary["output_package"] = {
        "name": "DEM2_pakfiles_extracted.tar.gz",
        "size_bytes": output_bytes,
        "parts": [
            {"name": p.name, "size_bytes": p.stat().st_size, "sha256": sha_file(p)}
            for p in output_parts
        ],
    }
    summary_path = OUT / "DEM2_PAK_SUMMARY.json"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    join = "copy /b " + "+".join(f'"{p.name}"' for p in output_parts) + ' "DEM2_pakfiles_extracted.tar.gz"\r\n'
    join_path = OUT / "DEM2_pak_join_parts.cmd"
    join_path.write_text(
        "@echo off\r\nsetlocal\r\n" + join +
        "if errorlevel 1 exit /b 1\r\n"
        "echo Package assembled. Open DEM2_pakfiles_extracted.tar.gz with 7-Zip.\r\n",
        encoding="ascii"
    )

    sum_lines = []
    for p in output_parts:
        sum_lines.append(f"{sha_file(p)}  {p.name}")
    for p in (archive_csv, inventory_csv, conflicts_csv, summary_path, report_path, join_path):
        sum_lines.append(f"{sha_file(p)}  {p.name}")
    (OUT / "SHA256SUMS.txt").write_text("\n".join(sum_lines) + "\n", encoding="utf-8")

    print(json.dumps(summary, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
