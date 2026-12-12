#!/usr/bin/env python3
"""Hash-verified header survey of Epic Mickey 2 NIF resources; no conversion."""
from __future__ import annotations
import csv, hashlib, json, re, tarfile
from collections import Counter
from pathlib import Path, PurePosixPath

ROOT = Path(".")
SRC = ROOT / "nif_source"
PAK_TAR = SRC / "DEM2_pakfiles_extracted.tar.gz.part001"
PAK_CSV = SRC / "DEM2_PAK_ENTRIES.csv"
PAK_SUMS = SRC / "SHA256SUMS.txt"
OUT = ROOT / "recovery_output" / "nif"
EXPECTED_TYPE_NIF = 22814
READ_SIZE = 8 * 1024 * 1024
MAX_HEADER = 256

def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(READ_SIZE), b""):
            digest.update(block)
    return digest.hexdigest()

def read_sums(path):
    sums = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", line.strip())
        if match:
            sums[Path(match.group(2).strip()).name] = match.group(1).lower()
    return sums

def norm(value):
    return value.replace("\\", "/").lstrip("./")

def safe_path(value):
    item = PurePosixPath(norm(value))
    if item.is_absolute() or any(part in ("", ".", "..") for part in item.parts):
        raise RuntimeError("Unsafe inventory path: " + repr(value))
    return Path(*item.parts)

def load_inventory():
    entries = {}
    type_count = 0
    ext_count = 0
    statuses = Counter()
    with PAK_CSV.open("r", newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            source = row.get("source_path") or ""
            output = row.get("output_path") or ""
            file_type = (row.get("type") or "").upper()
            is_type = file_type == "NIF"
            is_ext = PurePosixPath(norm(source)).suffix.lower() == ".nif"
            type_count += int(is_type)
            ext_count += int(is_ext)
            if not (is_type or is_ext):
                continue
            status = row.get("status") or "UNKNOWN"
            statuses[status] += 1
            if status not in ("EXTRACTED", "CONTENT_CONFLICT_PRESERVED"):
                continue
            if not output or PurePosixPath(norm(output)).suffix.lower() != ".nif":
                raise RuntimeError("NIF candidate without .nif output path: " + source)
            output = norm(output)
            if output in entries:
                raise RuntimeError("Duplicate extracted NIF output path: " + output)
            digest = (row.get("sha256") or "").lower()
            size = int(row.get("size") or 0)
            if len(digest) != 64 or size < 0:
                raise RuntimeError("Invalid size/hash for " + source)
            entries[output] = {
                "source_path": source,
                "pak_path": row.get("pak_path", ""),
                "pak_filename": row.get("pak_filename", ""),
                "pak_index": row.get("pak_index", ""),
                "entry_index": row.get("entry_index", ""),
                "size": size,
                "sha256": digest,
                "status": status,
            }
    if type_count != EXPECTED_TYPE_NIF:
        raise RuntimeError(f"PAK inventory NIF count mismatch: {type_count} != {EXPECTED_TYPE_NIF}")
    if not entries:
        raise RuntimeError("No extracted NIF resources were found.")
    return entries, type_count, ext_count, statuses

def classify_header(data):
    header = data[:MAX_HEADER]
    newline = header.find(b"\n")
    if newline >= 0:
        raw_line = header[:newline].rstrip(b"\r")
        line = raw_line.decode("ascii", errors="replace")
        if line.startswith("Gamebryo File Format, Version "):
            family = "GAMEBRYO"
        elif line.startswith("NetImmerse File Format, Version "):
            family = "NETIMMERSE"
        else:
            family = "OTHER_TEXT_HEADER"
        match = re.search(r"Version\s+([0-9.]+)", line)
        ver = match.group(1) if match else ""
        raw_version = header[newline + 1:newline + 5]
        return {
            "header_family": family, "header_line": line[:160],
            "text_version": ver, "binary_version_bytes_hex": raw_version.hex(),
            "binary_version_u32_le": int.from_bytes(raw_version, "little") if len(raw_version) == 4 else "",
            "binary_version_u32_be": int.from_bytes(raw_version, "big") if len(raw_version) == 4 else "",
            "newline_offset": newline, "first_64_bytes_hex": data[:64].hex(" "),
        }
    prefix = header[:32].decode("ascii", errors="replace")
    family = "NO_RECOGNIZED_TEXT_HEADER"
    if prefix.startswith("Gamebryo File Format"):
        family = "GAMEBRYO_NO_NEWLINE_IN_WINDOW"
    elif prefix.startswith("NetImmerse File Format"):
        family = "NETIMMERSE_NO_NEWLINE_IN_WINDOW"
    return {
        "header_family": family, "header_line": prefix, "text_version": "",
        "binary_version_bytes_hex": "", "binary_version_u32_le": "",
        "binary_version_u32_be": "", "newline_offset": -1,
        "first_64_bytes_hex": data[:64].hex(" "),
    }

def inspect_member(archive, member, expected):
    source = archive.extractfile(member)
    if source is None:
        raise RuntimeError("Cannot read tar member " + member.name)
    digest = hashlib.sha256()
    total = 0
    prefix = bytearray()
    for block in iter(lambda: source.read(READ_SIZE), b""):
        digest.update(block)
        total += len(block)
        if len(prefix) < MAX_HEADER:
            prefix.extend(block[:MAX_HEADER - len(prefix)])
    actual = digest.hexdigest()
    if total != expected["size"] or actual != expected["sha256"]:
        raise RuntimeError(
            f"Hash/size mismatch for {member.name}: {total}/{expected['size']} bytes, {actual}/{expected['sha256']}"
        )
    return {
        **expected, "tar_member": norm(member.name), "actual_size": total,
        "actual_sha256": actual, "hash_status": "HASH_OK",
        **classify_header(bytes(prefix)),
    }

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    sums = read_sums(PAK_SUMS)
    for path in (PAK_TAR, PAK_CSV):
        expected = sums.get(path.name)
        if not expected:
            raise RuntimeError("Missing source SHA-256 for " + path.name)
        actual = sha256_file(path)
        if actual != expected:
            raise RuntimeError("Source checksum mismatch for " + path.name)
    entries, type_count, ext_count, source_statuses = load_inventory()
    found = set()
    rows = []
    families, text_versions, binary_versions, size_buckets = Counter(), Counter(), Counter(), Counter()
    # Stream the 1.13 GB PAK output package; do not expand the full project tree.
    with tarfile.open(PAK_TAR, mode="r|gz") as archive:
        for member in archive:
            path = norm(member.name)
            if path not in entries:
                continue
            if not member.isfile():
                raise RuntimeError("Indexed NIF is not a regular tar file: " + path)
            if path in found:
                raise RuntimeError("Duplicate NIF tar member: " + path)
            row = inspect_member(archive, member, entries[path])
            rows.append(row)
            found.add(path)
            families[row["header_family"]] += 1
            if row["text_version"]:
                text_versions[row["text_version"]] += 1
            if row["binary_version_bytes_hex"]:
                binary_versions[row["binary_version_bytes_hex"]] += 1
            size = row["actual_size"]
            bucket = "<1 KiB" if size < 1024 else "1-16 KiB" if size < 16384 else "16-256 KiB" if size < 262144 else "256 KiB-1 MiB" if size < 1048576 else ">=1 MiB"
            size_buckets[bucket] += 1
    missing = sorted(set(entries) - found)
    if missing:
        raise RuntimeError(f"Source package missing {len(missing)} NIF members: {missing[:10]}")
    rows.sort(key=lambda row: row["tar_member"])
    inventory = OUT / "DEM2_NIF_HEADERS.csv"
    fields = [
        "tar_member", "source_path", "pak_path", "pak_filename", "pak_index",
        "entry_index", "size", "sha256", "status", "actual_size", "actual_sha256",
        "hash_status", "header_family", "header_line", "text_version",
        "binary_version_bytes_hex", "binary_version_u32_le", "binary_version_u32_be",
        "newline_offset", "first_64_bytes_hex",
    ]
    with inventory.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "repository": "beily-s/DEM2",
        "source_release": "dem2-pak-extracted-2026-12-10",
        "survey": "header-only NIF format census; no conversion",
        "nif_type_tag_count": type_count,
        "nif_extension_count": ext_count,
        "unique_extracted_nif_count": len(entries),
        "verified_nif_count": len(rows),
        "missing_nif_count": len(missing),
        "source_status_counts": dict(source_statuses),
        "header_family_counts": dict(families),
        "text_version_counts": dict(text_versions),
        "binary_version_bytes_counts": dict(binary_versions.most_common()),
        "size_bucket_counts": dict(size_buckets),
        "source_integrity": "Every surveyed tar member matched the PAK inventory size and SHA-256.",
        "conversion_policy": "No NIF conversion attempted pending format-compatibility evidence.",
    }
    (OUT / "DEM2_NIF_SUMMARY.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    report = [
        "# DEM2 - NIF header survey", "",
        f"- PAK entries tagged NIF: {type_count:,}",
        f"- Source paths ending in .nif: {ext_count:,}",
        f"- Unique extracted NIF files: {len(entries):,}",
        f"- NIF files hash/size verified and surveyed: {len(rows):,}",
        "- Conversion attempted: No", "",
        "Every file was streamed from the published PAK extraction tar and checked against the recorded size and SHA-256 before its first 256 bytes were classified. Original NIF data was not modified.",
        "", "## Header family counts", "", "| Family | Files |", "|---|---:|",
    ]
    for key, value in families.most_common():
        report.append(f"| {key} | {value:,} |")
    report.extend(["", "## Text version counts", "", "| Version | Files |", "|---|---:|"])
    for key, value in text_versions.most_common():
        report.append(f"| {key} | {value:,} |")
    report.extend(["", "## Raw binary version bytes", "", "| Bytes after text header | Files |", "|---|---:|"])
    for key, value in binary_versions.most_common():
        report.append(f"| {key} | {value:,} |")
    report.extend([
        "", "This is a format census, not proof that PyFFI, Blender NIFTools, or another generic NIF reader supports Epic Mickey 2. Conversion should only begin after a parser is validated on representative samples, including textures, meshes, and game-specific structures.",
    ])
    (OUT / "DEM2_NIF_REPORT.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    checks = []
    for path in sorted(OUT.iterdir()):
        if path.is_file() and path.name != "SHA256SUMS.txt":
            checks.append(f"{sha256_file(path)}  {path.name}")
    (OUT / "SHA256SUMS.txt").write_text("\n".join(checks) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))

if __name__ == "__main__":
    main()
