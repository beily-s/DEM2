#!/usr/bin/env python3
"""Recursively unpack and safely merge the ZIP archives nested in DEM2."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import tarfile
import time
import zipfile
from collections import defaultdict
from pathlib import Path, PurePosixPath

INPUT = Path("nested_input")
WORK = Path("nested_work")
OUT = Path("recovery_output/nested")
SOURCE_TAG = "dem2-extracted-2026-12-10"
SOURCE_SUMS = INPUT / "SHA256SUMS.txt"
SOURCE_INVENTORY = INPUT / "DEM2_inventory.csv"
SOURCE_SUMMARY = INPUT / "DEM2_summary.json"
SOURCE_HASH = "1B8320739C4316730F6A7BC3A541D2E9A270A1D6E8C783E1A7F81511897C8B65"
MAX_PART = 1_500_000_000
EXPECTED_NESTED_ZIPS = 256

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
    return cleaned[:100] or "archive"

class ConcatReader:
    """Seekable virtual concatenation of split release TAR.GZ assets."""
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
    """Non-seekable TAR output stream split into individual files below 1.5 GB."""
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

def read_source_checksums():
    checks = {}
    with SOURCE_SUMS.open("r", encoding="utf-8") as f:
        for line in f:
            match = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", line.strip())
            if match:
                checks[Path(match.group(2).strip()).name] = match.group(1).lower()
    return checks

def verify_source_assets(parts):
    checks = read_source_checksums()
    for path in parts + [SOURCE_INVENTORY, SOURCE_SUMMARY]:
        expected = checks.get(path.name)
        if not expected:
            raise RuntimeError(f"Missing checksum for source asset: {path.name}")
        actual = sha_file(path)
        if actual != expected:
            raise RuntimeError(f"Source asset checksum mismatch: {path.name}")
        print(f"Verified source asset: {path.name} ({path.stat().st_size:,} bytes)", flush=True)

def load_outer_inventory():
    expected = {}
    with SOURCE_INVENTORY.open("r", newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            path = row.get("path", "")
            if path.lower().endswith(".zip") and row.get("kind") == "file":
                expected[path] = {
                    "size": int(row["size_bytes"]),
                    "sha256": row["sha256"].lower(),
                }
    if len(expected) != EXPECTED_NESTED_ZIPS:
        raise RuntimeError(f"Expected {EXPECTED_NESTED_ZIPS} inner ZIPs in inventory, found {len(expected)}")
    return expected

def category_and_label(outer_path: str):
    parts = PurePosixPath(outer_path).parts
    if len(parts) < 3:
        return "Other", Path(outer_path).name
    return parts[1], parts[-1]

def normalized_target(category: str, clean: str, strip_archive_root: bool):
    parts = list(PurePosixPath(clean).parts)
    if strip_archive_root:
        parts = parts[1:]
    if not parts:
        return category
    relative = "/".join(parts)
    if parts[0].casefold() == category.casefold():
        return relative
    return f"{category}/{relative}"

def hash_zip_entry(zf: zipfile.ZipFile, info: zipfile.ZipInfo):
    h = hashlib.sha256()
    count = 0
    with zf.open(info, "r") as src:
        for block in iter(lambda: src.read(4 * 1024 * 1024), b""):
            h.update(block)
            count += len(block)
    if count != info.file_size:
        raise RuntimeError(f"Uncompressed length mismatch for {info.filename}: {count} != {info.file_size}")
    return h.hexdigest()

def extract_and_inventory_nested(parts, expected_inner):
    WORK.mkdir(parents=True, exist_ok=True)
    archives = []
    records = []
    directory_targets = set()
    outer_seen = set()
    category_totals = defaultdict(lambda: {
        "archives": 0, "files": 0, "directories": 0, "uncompressed_bytes": 0
    })
    unsafe_count = 0
    archive_index = 0

    with ConcatReader(parts) as combined:
        with tarfile.open(fileobj=combined, mode="r|gz") as outer_tar:
            for member in outer_tar:
                if not member.isfile() or not member.name.lower().endswith(".zip"):
                    continue
                outer_path = member.name
                if outer_path in outer_seen:
                    raise RuntimeError(f"Duplicate outer archive path: {outer_path}")
                outer_seen.add(outer_path)
                expected = expected_inner.get(outer_path)
                if not expected:
                    raise RuntimeError(f"Nested ZIP missing from original inventory: {outer_path}")

                category, archive_filename = category_and_label(outer_path)
                archive_stem = Path(archive_filename).stem
                category_totals[category]["archives"] += 1
                archive_index += 1
                temp_zip = WORK / f"{archive_index:04d}_{slug(archive_stem)}.zip"
                outer_hash = hashlib.sha256()
                outer_bytes = 0
                src = outer_tar.extractfile(member)
                if src is None:
                    raise RuntimeError(f"Unable to read nested ZIP from outer TAR: {outer_path}")
                with src, temp_zip.open("xb") as dst:
                    for block in iter(lambda: src.read(8 * 1024 * 1024), b""):
                        dst.write(block)
                        outer_hash.update(block)
                        outer_bytes += len(block)
                if outer_bytes != expected["size"] or outer_hash.hexdigest() != expected["sha256"]:
                    raise RuntimeError(f"Nested ZIP does not match verified outer inventory: {outer_path}")

                archive = {
                    "outer_path": outer_path,
                    "category": category,
                    "filename": archive_filename,
                    "stem": archive_stem,
                    "temp_zip": temp_zip,
                    "size_bytes": outer_bytes,
                    "sha256": outer_hash.hexdigest(),
                    "entry_count": 0,
                    "file_count": 0,
                    "directory_count": 0,
                    "uncompressed_file_bytes": 0,
                    "strip_wrapper": False,
                    "status": "OK",
                    "error": "",
                }

                try:
                    with zipfile.ZipFile(temp_zip, "r", allowZip64=True) as zf:
                        infos = zf.infolist()
                        archive["entry_count"] = len(infos)
                        if any(info.flag_bits & 0x1 for info in infos if not info.is_dir()):
                            archive["status"] = "ENCRYPTED_ARCHIVE_PRESERVED"
                            archive["error"] = "Contains at least one encrypted entry."
                            archives.append(archive)
                            print(f"Preserving encrypted archive: {outer_path}", flush=True)
                            continue

                        safe_names = [safe_path(i.filename) for i in infos]
                        file_names = [
                            safe_names[i] for i, info in enumerate(infos)
                            if not info.is_dir() and safe_names[i]
                        ]
                        file_parts = [PurePosixPath(p).parts for p in file_names]
                        strip_wrapper = bool(file_parts) and all(
                            len(parts) > 1 and parts[0].casefold() == archive_stem.casefold()
                            for parts in file_parts
                        )
                        if strip_wrapper:
                            for info, clean in zip(infos, safe_names):
                                if not clean:
                                    continue
                                path_parts = PurePosixPath(clean).parts
                                if info.is_dir() and len(path_parts) == 1 and path_parts[0].casefold() == archive_stem.casefold():
                                    continue
                                if not path_parts or path_parts[0].casefold() != archive_stem.casefold():
                                    strip_wrapper = False
                                    break
                        archive["strip_wrapper"] = strip_wrapper

                        duplicate_groups = defaultdict(list)
                        archive_records = []
                        for index, (info, clean) in enumerate(zip(infos, safe_names)):
                            if clean is None:
                                unsafe_count += 1
                                target = f"_UNSAFE_PATHS/{slug(category)}/{slug(archive_stem)}/entry_{index:08d}.bin"
                                source_path = info.filename
                                status = "UNSAFE_PATH_REWRITTEN"
                            else:
                                target = normalized_target(category, clean, archive["strip_wrapper"])
                                source_path = clean
                                status = "OK"

                            if info.is_dir():
                                archive["directory_count"] += 1
                                category_totals[category]["directories"] += 1
                                if clean:
                                    directory_targets.add(target.rstrip("/"))
                                records.append({
                                    "outer_path": outer_path, "category": category, "archive": archive_filename,
                                    "stem": archive_stem, "temp_zip": temp_zip, "entry_index": index,
                                    "source_path": source_path, "target": target.rstrip("/"), "output_target": "",
                                    "kind": "directory", "size": 0, "sha256": "", "status": status,
                                    "duplicate": False,
                                })
                                continue

                            try:
                                digest = hash_zip_entry(zf, info)
                            except Exception as exc:
                                archive["status"] = "PARTIAL_READ_ERROR_PRESERVED"
                                archive["error"] = f"{type(exc).__name__}: {exc}"
                                records.append({
                                    "outer_path": outer_path, "category": category, "archive": archive_filename,
                                    "stem": archive_stem, "temp_zip": temp_zip, "entry_index": index,
                                    "source_path": source_path, "target": target, "output_target": "",
                                    "kind": "file", "size": info.file_size, "sha256": "",
                                    "status": "READ_ERROR_PRESERVED_IN_SOURCE_ZIP", "duplicate": False,
                                })
                                continue

                            archive["file_count"] += 1
                            archive["uncompressed_file_bytes"] += info.file_size
                            category_totals[category]["files"] += 1
                            category_totals[category]["uncompressed_bytes"] += info.file_size
                            rec = {
                                "outer_path": outer_path, "category": category, "archive": archive_filename,
                                "stem": archive_stem, "temp_zip": temp_zip, "entry_index": index,
                                "source_path": source_path, "target": target, "output_target": "",
                                "kind": "file", "size": info.file_size, "sha256": digest,
                                "status": status, "duplicate": False,
                            }
                            archive_records.append(rec)
                            if clean is not None:
                                duplicate_groups[target.casefold()].append(rec)

                        for group in duplicate_groups.values():
                            if len(group) > 1:
                                for rec in group:
                                    rec["duplicate"] = True
                        records.extend(archive_records)
                        archives.append(archive)
                        print(
                            f"Indexed {outer_path}: {archive['file_count']} files, "
                            f"{archive['directory_count']} directories",
                            flush=True
                        )
                except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
                    archive["status"] = "INVALID_OR_UNREADABLE_ZIP_PRESERVED"
                    archive["error"] = f"{type(exc).__name__}: {exc}"
                    archives.append(archive)
                    print(f"Preserving unreadable archive: {outer_path}: {archive['error']}", flush=True)

    if archive_index != EXPECTED_NESTED_ZIPS or len(outer_seen) != EXPECTED_NESTED_ZIPS:
        raise RuntimeError(
            f"Processed {archive_index} nested ZIPs, expected exactly {EXPECTED_NESTED_ZIPS}"
        )
    return archives, records, directory_targets, category_totals, unsafe_count

def plan_merged_files(records, directory_targets):
    groups = defaultdict(list)
    selected = []
    identical_deduplicated = 0
    conflict_groups = 0
    conflict_files = 0
    duplicate_files = 0

    for rec in records:
        if rec["kind"] != "file" or rec["status"] == "READ_ERROR_PRESERVED_IN_SOURCE_ZIP":
            continue
        if rec["status"] == "UNSAFE_PATH_REWRITTEN":
            rec["output_target"] = rec["target"]
            selected.append(rec)
        elif rec["duplicate"]:
            relative = rec["target"]
            prefix = rec["category"] + "/"
            if relative.casefold().startswith(prefix.casefold()):
                relative = relative[len(prefix):]
            rec["output_target"] = (
                f"_DUPLICATE_ENTRIES/{slug(rec['category'])}/{slug(rec['stem'])}/"
                f"entry_{rec['entry_index']:08d}/{relative}"
            )
            rec["status"] = "DUPLICATE_PATH_PRESERVED"
            selected.append(rec)
            duplicate_files += 1
        else:
            groups[rec["target"].casefold()].append(rec)

    for key, entries in groups.items():
        by_hash = defaultdict(list)
        for rec in entries:
            by_hash[rec["sha256"]].append(rec)
        ordered_hashes = sorted(by_hash)
        if len(ordered_hashes) == 1:
            candidates = sorted(entries, key=lambda r: (r["outer_path"].casefold(), r["entry_index"]))
            chosen = candidates[0]
            chosen["output_target"] = chosen["target"]
            chosen["status"] = "EXTRACTED"
            selected.append(chosen)
            identical_deduplicated += max(0, len(entries) - 1)
            for rec in candidates[1:]:
                rec["status"] = "IDENTICAL_CONTENT_DEDUPLICATED"
                rec["output_target"] = ""
        else:
            conflict_groups += 1
            for digest in ordered_hashes:
                candidates = sorted(by_hash[digest], key=lambda r: (r["outer_path"].casefold(), r["entry_index"]))
                chosen = candidates[0]
                relative = chosen["target"]
                prefix = chosen["category"] + "/"
                if relative.casefold().startswith(prefix.casefold()):
                    relative = relative[len(prefix):]
                chosen["output_target"] = (
                    f"_VERSION_CONFLICTS/{slug(chosen['category'])}/{slug(chosen['stem'])}/{relative}"
                )
                chosen["status"] = "CONTENT_CONFLICT_PRESERVED"
                selected.append(chosen)
                conflict_files += 1
                for rec in candidates[1:]:
                    rec["status"] = "IDENTICAL_CONFLICT_VARIANT_DEDUPLICATED"
                    rec["output_target"] = ""

    for directory in list(directory_targets):
        parts = PurePosixPath(directory).parts
        for i in range(1, len(parts)):
            directory_targets.add("/".join(parts[:i]))
    dir_keys = {d.casefold() for d in directory_targets}
    path_type_conflicts = 0
    for rec in selected:
        if rec["output_target"].casefold() in dir_keys:
            rec["output_target"] = (
                f"_PATH_TYPE_CONFLICTS/{slug(rec['category'])}/{slug(rec['stem'])}/"
                f"entry_{rec['entry_index']:08d}_{slug(Path(rec['output_target']).name)}.file"
            )
            rec["status"] = "FILE_DIRECTORY_PATH_CONFLICT_PRESERVED"
            path_type_conflicts += 1

    for rec in selected:
        parts = PurePosixPath(rec["output_target"]).parts
        for i in range(1, len(parts)):
            directory_targets.add("/".join(parts[:i]))

    return selected, {
        "identical_files_deduplicated": identical_deduplicated,
        "conflicting_path_groups": conflict_groups,
        "conflict_variants_preserved": conflict_files,
        "duplicate_entries_preserved": duplicate_files,
        "file_directory_conflicts_preserved": path_type_conflicts,
    }

def make_tar_info(info: zipfile.ZipInfo, target: str):
    ti = tarfile.TarInfo(target)
    ti.size = info.file_size
    mode = (info.external_attr >> 16) & 0o777
    ti.mode = mode or 0o644
    try:
        ti.mtime = int(time.mktime((*info.date_time, 0, 0, -1)))
    except Exception:
        ti.mtime = 0
    return ti

def write_output_tar(archives, selected, directory_targets, report_text):
    OUT.mkdir(parents=True, exist_ok=True)
    writer = SplitWriter(OUT / "DEM2_nested_organized.tar.gz", MAX_PART)
    selected_by_archive = defaultdict(list)
    for rec in selected:
        selected_by_archive[rec["outer_path"]].append(rec)
    try:
        with tarfile.open(fileobj=writer, mode="w|gz", compresslevel=6) as tf:
            all_dirs = set(directory_targets)
            for archive in archives:
                if archive["status"] != "OK" or archive["file_count"] == 0:
                    dest = f"_UNPROCESSED_ARCHIVES/{slug(archive['category'])}/{slug(archive['filename'])}"
                    for p in PurePosixPath(dest).parents:
                        if str(p) != ".":
                            all_dirs.add(p.as_posix())
            for directory in sorted(all_dirs, key=lambda p: (len(PurePosixPath(p).parts), p.casefold())):
                ti = tarfile.TarInfo(directory.rstrip("/") + "/")
                ti.type = tarfile.DIRTYPE
                ti.mode = 0o755
                ti.mtime = 0
                tf.addfile(ti)

            for archive in sorted(archives, key=lambda a: a["outer_path"].casefold()):
                chosen = sorted(
                    selected_by_archive.get(archive["outer_path"], []),
                    key=lambda r: r["output_target"].casefold()
                )
                temp_zip = archive["temp_zip"]
                if chosen:
                    with zipfile.ZipFile(temp_zip, "r", allowZip64=True) as zf:
                        infos = zf.infolist()
                        for rec in chosen:
                            info = infos[rec["entry_index"]]
                            ti = make_tar_info(info, rec["output_target"])
                            with zf.open(info, "r") as src:
                                reader = HashingReader(src)
                                tf.addfile(ti, reader)
                            if reader.count != rec["size"] or reader.hash.hexdigest() != rec["sha256"]:
                                raise RuntimeError(
                                    f"Nested entry changed between inventory and packaging: "
                                    f"{rec['outer_path']}::{rec['source_path']}"
                                )

                if archive["status"] != "OK" or archive["file_count"] == 0:
                    name = (
                        f"_UNPROCESSED_ARCHIVES/{slug(archive['category'])}/"
                        f"{slug(archive['filename'])}"
                    )
                    ti = tarfile.TarInfo(name)
                    ti.size = temp_zip.stat().st_size
                    ti.mode = 0o644
                    ti.mtime = 0
                    with temp_zip.open("rb") as src:
                        tf.addfile(ti, src)
                temp_zip.unlink(missing_ok=True)

            data = report_text.encode("utf-8")
            ti = tarfile.TarInfo("_DEM2_NESTED_EXTRACTION_REPORT.md")
            ti.size = len(data)
            ti.mode = 0o644
            ti.mtime = 0
            tf.addfile(ti, io.BytesIO(data))
    finally:
        writer.close()
    return writer.parts, writer.total

def main():
    INPUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    parts = sorted(INPUT.glob("DEM2_extracted.tar.gz.part*"))
    if len(parts) != 4:
        raise RuntimeError(f"Expected four outer TAR.GZ parts, found {len(parts)}")
    for path in (SOURCE_INVENTORY, SOURCE_SUMMARY, SOURCE_SUMS):
        if not path.is_file():
            raise FileNotFoundError(f"Missing source release asset: {path.name}")
    verify_source_assets(parts)
    source_summary = json.loads(SOURCE_SUMMARY.read_text(encoding="utf-8"))
    if source_summary.get("source_sha256", "").upper() != SOURCE_HASH:
        raise RuntimeError("Outer DEM2 source summary hash does not match expected original ZIP hash")
    expected_inner = load_outer_inventory()

    print(f"Extracting and indexing {len(expected_inner)} nested ZIP archives", flush=True)
    archives, records, directory_targets, category_totals, unsafe_count = extract_and_inventory_nested(parts, expected_inner)
    selected, merge_stats = plan_merged_files(records, directory_targets)

    for archive in archives:
        if archive["status"] != "OK":
            category_totals[archive["category"]]["unprocessed_archives"] = (
                category_totals[archive["category"]].get("unprocessed_archives", 0) + 1
            )

    archive_rows = []
    for archive in archives:
        archive_rows.append({
            "archive_path": archive["outer_path"],
            "category": archive["category"],
            "archive_bytes": archive["size_bytes"],
            "archive_sha256": archive["sha256"],
            "entry_count": archive["entry_count"],
            "file_count": archive["file_count"],
            "directory_count": archive["directory_count"],
            "uncompressed_file_bytes": archive["uncompressed_file_bytes"],
            "wrapper_folder_removed": archive["strip_wrapper"],
            "status": archive["status"],
            "error": archive["error"],
        })

    category_summary = {category: data for category, data in sorted(category_totals.items())}
    file_records = [r for r in records if r["kind"] == "file"]
    total_uncompressed = sum(r["size"] for r in file_records if r["sha256"])
    unprocessed_count = sum(1 for a in archives if a["status"] != "OK")
    summary = {
        "repository": "beily-s/DEM2",
        "source_release": SOURCE_TAG,
        "outer_source_sha256": SOURCE_HASH,
        "nested_zip_count": len(archives),
        "nested_zip_bytes_verified": sum(a["size_bytes"] for a in archives),
        "nested_files_indexed": len(file_records),
        "nested_files_extracted": len(selected),
        "uncompressed_file_bytes_indexed": total_uncompressed,
        "directory_entries": sum(1 for r in records if r["kind"] == "directory"),
        "unsafe_paths_rewritten": unsafe_count,
        "unprocessed_archives_preserved": unprocessed_count,
        "merge": merge_stats,
        "categories": category_summary,
    }

    archive_csv = OUT / "DEM2_NESTED_ARCHIVES.csv"
    with archive_csv.open("w", newline="", encoding="utf-8-sig") as f:
        fields = [
            "archive_path", "category", "archive_bytes", "archive_sha256", "entry_count",
            "file_count", "directory_count", "uncompressed_file_bytes", "wrapper_folder_removed", "status", "error"
        ]
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(archive_rows)

    inventory_csv = OUT / "DEM2_NESTED_INVENTORY.csv"
    with inventory_csv.open("w", newline="", encoding="utf-8-sig") as f:
        fields = [
            "archive_path", "category", "archive", "entry_index", "kind", "source_path",
            "normalized_path", "output_path", "size_bytes", "sha256", "status"
        ]
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for rec in records:
            w.writerow({
                "archive_path": rec["outer_path"], "category": rec["category"], "archive": rec["archive"],
                "entry_index": rec["entry_index"], "kind": rec["kind"], "source_path": rec["source_path"],
                "normalized_path": rec["target"], "output_path": rec["output_target"],
                "size_bytes": rec["size"], "sha256": rec["sha256"], "status": rec["status"],
            })

    conflict_csv = OUT / "DEM2_NESTED_CONFLICTS.csv"
    with conflict_csv.open("w", newline="", encoding="utf-8-sig") as f:
        fields = [
            "archive_path", "category", "archive", "source_path", "normalized_path",
            "output_path", "size_bytes", "sha256", "status"
        ]
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for rec in records:
            if rec["status"] in (
                "CONTENT_CONFLICT_PRESERVED", "DUPLICATE_PATH_PRESERVED",
                "FILE_DIRECTORY_PATH_CONFLICT_PRESERVED", "UNSAFE_PATH_REWRITTEN",
                "READ_ERROR_PRESERVED_IN_SOURCE_ZIP",
            ):
                w.writerow({
                    "archive_path": rec["outer_path"], "category": rec["category"], "archive": rec["archive"],
                    "source_path": rec["source_path"], "normalized_path": rec["target"],
                    "output_path": rec["output_target"], "size_bytes": rec["size"], "sha256": rec["sha256"],
                    "status": rec["status"],
                })

    report_lines = [
        "# DEM2 — extracción recursiva y combinación de carpetas",
        "",
        f"Fuente: Release {SOURCE_TAG}; ZIP externo SHA-256 {SOURCE_HASH}.",
        "",
        "Se procesaron los ZIP internos después de verificar sus hashes contra el inventario de la primera extracción.",
        "Los archivos se organizaron por carpeta de origen (Audio, Main, Movies y packfiles). Las carpetas envolventes que coincidían exactamente con el nombre de cada ZIP se retiraron para unir las rutas internas.",
        "",
        "## Resultado",
        f"- ZIP internos verificados: {summary['nested_zip_count']}",
        f"- Archivos internos indexados: {summary['nested_files_indexed']}",
        f"- Archivos incluidos en el paquete combinado: {summary['nested_files_extracted']}",
        f"- Bytes sin comprimir indexados: {summary['uncompressed_file_bytes_indexed']:,}",
        f"- Directorios internos: {summary['directory_entries']}",
        f"- Contenidos idénticos deduplicados: {merge_stats['identical_files_deduplicated']}",
        f"- Grupos con rutas conflictivas: {merge_stats['conflicting_path_groups']}",
        f"- Variantes conflictivas preservadas: {merge_stats['conflict_variants_preserved']}",
        f"- Entradas duplicadas preservadas: {merge_stats['duplicate_entries_preserved']}",
        f"- Rutas inseguras reubicadas bajo _UNSAFE_PATHS/: {unsafe_count}",
        f"- ZIP no procesables preservados íntegramente: {unprocessed_count}",
        "",
        "## Agrupación",
        "| Carpeta | ZIP | Archivos | Bytes sin comprimir |",
        "|---|---:|---:|---:|",
    ]
    for category, data in sorted(category_summary.items()):
        report_lines.append(
            f"| {category} | {data.get('archives', 0)} | {data.get('files', 0)} | "
            f"{data.get('uncompressed_bytes', 0):,} |"
        )
    report_lines.extend([
        "",
        "## Reglas de combinación",
        "- Las rutas se compararon sin distinguir mayúsculas/minúsculas.",
        "- Contenido idéntico en la misma ruta: se conserva una copia.",
        "- Contenido diferente en la misma ruta: cada variante se conserva bajo _VERSION_CONFLICTS/.",
        "- Entradas duplicadas dentro de un ZIP: se conservan bajo _DUPLICATE_ENTRIES/.",
        "- Las rutas inseguras se guardan con un nombre generado bajo _UNSAFE_PATHS/; el nombre original queda en el inventario.",
        "- ZIP cifrados, dañados o parcialmente ilegibles se preservan completos bajo _UNPROCESSED_ARCHIVES/.",
        "",
        "## Cómo reconstruir el paquete en Windows",
        "Descarga todas las partes DEM2_nested_organized.tar.gz.partNNN y DEM2_nested_join_parts.cmd en una misma carpeta. Ejecuta el CMD para unirlas y abre DEM2_nested_organized.tar.gz con 7-Zip.",
        "",
        "## Reportes",
        "- DEM2_NESTED_INVENTORY.csv: cada entrada, ruta original, ruta organizada y SHA-256.",
        "- DEM2_NESTED_ARCHIVES.csv: inventario de los ZIP internos.",
        "- DEM2_NESTED_CONFLICTS.csv: conflictos, duplicados y rutas especiales.",
        "- DEM2_NESTED_SUMMARY.json: resumen estructurado.",
        "",
        "Los fragmentos del ZIP original y los ZIP internos de la primera Release no se modifican.",
        ""
    ])
    report_text = "\n".join(report_lines)
    report_path = OUT / "DEM2_NESTED_EXTRACTION_REPORT.md"
    report_path.write_text(report_text, encoding="utf-8")

    parts_out, tar_bytes = write_output_tar(archives, selected, directory_targets, report_text)
    summary["output_package"] = {
        "name": "DEM2_nested_organized.tar.gz",
        "size_bytes": tar_bytes,
        "parts": [{"name": p.name, "size_bytes": p.stat().st_size, "sha256": sha_file(p)} for p in parts_out],
    }
    summary_path = OUT / "DEM2_NESTED_SUMMARY.json"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    join = "copy /b " + "+".join(f'"{p.name}"' for p in parts_out) + ' "DEM2_nested_organized.tar.gz"\r\n'
    join_path = OUT / "DEM2_nested_join_parts.cmd"
    join_path.write_text(
        "@echo off\r\nsetlocal\r\n" + join +
        "if errorlevel 1 exit /b 1\r\n"
        "echo Package assembled. Open DEM2_nested_organized.tar.gz with 7-Zip.\r\n",
        encoding="ascii"
    )

    sum_lines = []
    for p in parts_out:
        sum_lines.append(f"{sha_file(p)}  {p.name}")
    for p in (archive_csv, inventory_csv, conflict_csv, summary_path, report_path, join_path):
        sum_lines.append(f"{sha_file(p)}  {p.name}")
    (OUT / "SHA256SUMS.txt").write_text("\n".join(sum_lines) + "\n", encoding="utf-8")

    print(json.dumps(summary, indent=2, ensure_ascii=False), flush=True)

if __name__ == "__main__":
    main()
