#!/usr/bin/env python3
"""Export Epic Mickey 2 BSQ sequences using a pinned community parser.

The source PAK binaries are hash-verified, read-only inputs. Successful parses
produce readable structured debug trees; this does not invent Lua source.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

ROOT = Path(".")
INPUT = ROOT / "bsq_input"
OUTPUT = ROOT / "bsq_output"
REPORT_RAW = OUTPUT / "_parser_results.csv"
RECOVERY = ROOT / "recovery_output" / "bsq"
PAK_PACKAGE = ROOT / "bsq_source" / "DEM2_pakfiles_extracted.tar.gz.part001"
PAK_INVENTORY = ROOT / "bsq_source" / "DEM2_PAK_ENTRIES.csv"
PAK_SUMS = ROOT / "bsq_source" / "SHA256SUMS.txt"
CARGO_MANIFEST = ROOT / "tools" / "bsq-export" / "Cargo.toml"
PARSER_REV = "7171e1cf646393a7a92635f0aaf17b479b15e9ac"
PARSER_PATCH = "DEM2 local r_str_jps explicit-length reader patch"
EXPECTED_BSQ_SOURCE_ENTRY_COUNT = 2027
EXPECTED_BSQ_UNIQUE_OUTPUT_COUNT = 1841


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_sums(path: Path) -> dict[str, str]:
    result = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", line.strip())
        if match:
            result[Path(match.group(2).strip()).name] = match.group(1).lower()
    return result


def safe_relative(path: str) -> Path:
    posix = PurePosixPath(path.replace("\\", "/"))
    if posix.is_absolute() or any(part in ("", ".", "..") for part in posix.parts):
        raise RuntimeError(f"Unsafe inventory path: {path!r}")
    return Path(*posix.parts)


def load_bsq_entries() -> tuple[dict[str, dict], int, int, int, dict[str, int], list[dict]]:
    entries = {}
    source_entry_count = 0
    source_type_bsq_count = 0
    source_extension_bsq_count = 0
    source_status_counts: dict[str, int] = {}
    type_extension_mismatches: list[dict] = []

    with PAK_INVENTORY.open("r", newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            source_path = row.get("source_path") or ""
            source_type = (row.get("type") or "").upper()
            source_status = row.get("status") or "UNKNOWN"
            has_bsq_type = source_type == "BSQ"
            has_bsq_extension = PurePosixPath(source_path.replace("\\", "/")).suffix.lower() == ".bsq"

            if has_bsq_type:
                source_type_bsq_count += 1
            if has_bsq_extension:
                source_extension_bsq_count += 1
            if has_bsq_type != has_bsq_extension:
                type_extension_mismatches.append({
                    "source_path": source_path,
                    "type": source_type,
                    "status": source_status,
                })

            if not (has_bsq_type or has_bsq_extension):
                continue

            source_entry_count += 1
            source_status_counts[source_status] = source_status_counts.get(source_status, 0) + 1

            output_path = row.get("output_path") or ""
            if not output_path or source_status not in ("EXTRACTED", "CONTENT_CONFLICT_PRESERVED"):
                continue
            if PurePosixPath(output_path.replace("\\", "/")).suffix.lower() != ".bsq":
                continue
            if output_path in entries:
                raise RuntimeError(f"Duplicate BSQ output path in PAK inventory: {output_path}")

            entries[output_path] = {
                "sha256": (row.get("sha256") or "").lower(),
                "size": int(row.get("size") or 0),
                "source_pak": row.get("pak_path", ""),
                "source_entry": source_path,
            }

    if source_entry_count != EXPECTED_BSQ_SOURCE_ENTRY_COUNT:
        raise RuntimeError(
            f"Unexpected BSQ source candidate count: {source_entry_count} != {EXPECTED_BSQ_SOURCE_ENTRY_COUNT}"
        )
    if source_type_bsq_count != 2026:
        raise RuntimeError(f"Unexpected BSQ type-tag count: {source_type_bsq_count} != 2026")
    if len(entries) != EXPECTED_BSQ_UNIQUE_OUTPUT_COUNT:
        raise RuntimeError(
            f"Unexpected unique extracted BSQ path count: {len(entries)} != {EXPECTED_BSQ_UNIQUE_OUTPUT_COUNT}; "
            f"source statuses: {source_status_counts}"
        )
    if any(len(item["sha256"]) != 64 for item in entries.values()):
        raise RuntimeError("A BSQ inventory entry has no valid SHA-256.")
    return (
        entries,
        source_entry_count,
        source_type_bsq_count,
        source_extension_bsq_count,
        source_status_counts,
        type_extension_mismatches,
    )


def extract_verified_bsq(entries: dict[str, dict]) -> None:
    if INPUT.exists():
        shutil.rmtree(INPUT)
    INPUT.mkdir(parents=True)
    found: set[str] = set()
    sums = read_sums(PAK_SUMS)
    for path in (PAK_PACKAGE, PAK_INVENTORY):
        expected = sums.get(path.name)
        if not expected:
            raise RuntimeError(f"Missing source SHA-256 for {path.name}")
        actual = sha256_file(path)
        if actual != expected:
            raise RuntimeError(f"Source checksum mismatch for {path.name}: {actual} != {expected}")

    with tarfile.open(PAK_PACKAGE, mode="r:gz") as archive:
        for member in archive:
            normalized = member.name.replace("\\", "/").lstrip("./")
            if normalized not in entries:
                continue
            if not member.isfile():
                raise RuntimeError(f"BSQ inventory path is not a regular archive file: {normalized}")
            if normalized in found:
                raise RuntimeError(f"Duplicate BSQ member in source package: {normalized}")
            expected = entries[normalized]
            if member.size != expected["size"]:
                raise RuntimeError(f"BSQ size mismatch for {normalized}: {member.size} != {expected['size']}")
            source = archive.extractfile(member)
            if source is None:
                raise RuntimeError(f"Could not read BSQ member: {normalized}")

            destination = INPUT / safe_relative(normalized)
            destination.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            total = 0
            with destination.open("wb") as output:
                for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
                    output.write(block)
                    digest.update(block)
                    total += len(block)
            if total != expected["size"] or digest.hexdigest() != expected["sha256"]:
                destination.unlink(missing_ok=True)
                raise RuntimeError(f"BSQ content checksum mismatch for {normalized}")
            found.add(normalized)

    missing = sorted(set(entries) - found)
    if missing:
        preview = ", ".join(missing[:10])
        raise RuntimeError(f"Source PAK package is missing {len(missing)} indexed BSQ files: {preview}")
    print(f"Verified and staged {len(found)} BSQ inputs.")


def run_parser() -> list[dict]:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["cargo", "build", "--release", "--manifest-path", str(CARGO_MANIFEST)],
        check=True,
    )
    executable = ROOT / "tools" / "bsq-export" / "target" / "release" / (
        "dem2-bsq-export.exe" if os.name == "nt" else "dem2-bsq-export"
    )
    if not executable.is_file():
        raise RuntimeError(f"Rust parser executable was not produced: {executable}")
    subprocess.run(
        [str(executable.resolve()), str(INPUT.resolve()), str(OUTPUT.resolve()), str(REPORT_RAW.resolve())],
        check=True,
    )
    with REPORT_RAW.open("r", newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def write_results(entries: dict[str, dict], parser_rows: list[dict], source_entry_count: int, source_type_bsq_count: int, source_extension_bsq_count: int, source_status_counts: dict[str, int], type_extension_mismatches: list[dict]) -> dict:
    output_inventory = RECOVERY / "DEM2_BSQ_INVENTORY.csv"
    RECOVERY.mkdir(parents=True, exist_ok=True)
    by_path = {row["source_path"]: row for row in parser_rows}
    if len(by_path) != len(entries):
        raise RuntimeError(f"Parser inventory mismatch: {len(by_path)} rows for {len(entries)} inputs.")
    if set(by_path) != set(entries):
        raise RuntimeError("Parser inventory paths do not match the hash-verified BSQ source paths.")

    fields = [
        "source_path", "source_pak", "source_entry", "source_sha256", "source_size",
        "sequence_version", "sequence_name", "character", "area", "event_count",
        "output_path", "output_size", "output_sha256", "roundtrip_status", "status", "error",
    ]
    counts: dict[str, int] = {}
    parsed_bytes = 0
    output_bytes = 0
    with output_inventory.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for path in sorted(entries):
            source = entries[path]
            row = by_path[path]
            output_rel = row.get("output_path") or ""
            output_file = OUTPUT / safe_relative(output_rel) if output_rel else None
            output_size = output_file.stat().st_size if output_file and output_file.is_file() else 0
            output_hash = sha256_file(output_file) if output_file and output_file.is_file() else ""
            if row.get("status", "").startswith("PARSED_"):
                parsed_bytes += source["size"]
                output_bytes += output_size
            status = row.get("status") or "UNKNOWN"
            counts[status] = counts.get(status, 0) + 1
            writer.writerow({
                "source_path": path,
                "source_pak": source["source_pak"],
                "source_entry": source["source_entry"],
                "source_sha256": source["sha256"],
                "source_size": source["size"],
                "sequence_version": row.get("sequence_version", ""),
                "sequence_name": row.get("sequence_name", ""),
                "character": row.get("character", ""),
                "area": row.get("area", ""),
                "event_count": row.get("event_count", ""),
                "output_path": output_rel,
                "output_size": output_size,
                "output_sha256": output_hash,
                "roundtrip_status": row.get("roundtrip_status", ""),
                "status": status,
                "error": row.get("error", ""),
            })

    failed_rows = [row for row in parser_rows if not (row.get("status") or "").startswith("PARSED_")]
    failure_reason_counts: dict[str, int] = {}
    failure_prefix_counts: dict[str, int] = {}
    for row in failed_rows:
        error = row.get("error") or "(no parser error recorded)"
        failure_reason_counts[error] = failure_reason_counts.get(error, 0) + 1
        byte_match = re.search(r"bytes: \[([^\]]+)\]", error)
        if "Invalid JPS string size" in error:
            label = "Invalid JPS string length header"
        elif "JPS string missing NUL terminator" in error:
            label = "JPS string missing NUL terminator"
        elif "FromUtf8Error" in error and byte_match:
            prefix = byte_match.group(1).split(",")[:3]
            label = "FromUtf8Error bytes: [" + ", ".join(x.strip() for x in prefix) + (", …" if len(byte_match.group(1).split(",")) > 3 else "") + "]"
        elif "FromUtf8Error" in error:
            label = "FromUtf8Error (other byte sequence)"
        else:
            label = error.split(":", 1)[0]
        failure_prefix_counts[label] = failure_prefix_counts.get(label, 0) + 1

    failure_report_path = RECOVERY / "DEM2_BSQ_FAILURES.csv"
    with failure_report_path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=[
                "source_path", "source_pak", "source_sha256", "source_size",
                "status", "error", "diagnostic_offset", "diagnostic_window_start",
                "diagnostic_window_hex",
            ],
        )
        writer.writeheader()
        for row in failed_rows:
            path = row.get("source_path", "")
            source = entries[path]
            error = row.get("error") or ""
            offset_match = re.search(r"offset (\d+)", error)
            diagnostic_offset = int(offset_match.group(1)) if offset_match else ""
            diagnostic_window_start = ""
            diagnostic_window_hex = ""
            source_file = INPUT / safe_relative(path)
            if diagnostic_offset != "" and source_file.is_file():
                source_data = source_file.read_bytes()
                window_start = max(0, diagnostic_offset - 16)
                window_end = min(len(source_data), diagnostic_offset + 32)
                diagnostic_window_start = window_start
                diagnostic_window_hex = source_data[window_start:window_end].hex(" ")
            writer.writerow({
                "source_path": path,
                "source_pak": source["source_pak"],
                "source_sha256": source["sha256"],
                "source_size": source["size"],
                "status": row.get("status", ""),
                "error": error,
                "diagnostic_offset": diagnostic_offset,
                "diagnostic_window_start": diagnostic_window_start,
                "diagnostic_window_hex": diagnostic_window_hex,
            })

    parsed_count = sum(count for status, count in counts.items() if status.startswith("PARSED_"))
    roundtrip_ok = counts.get("PARSED_ROUNDTRIP_OK", 0)
    failed_count = len(entries) - parsed_count
    summary = {
        "repository": "beily-s/DEM2",
        "source_release": "dem2-pak-extracted-2026-12-10",
        "source_pak_inventory": "recovery_output/pakfiles/DEM2_PAK_ENTRIES.csv",
        "parser": "bloticle/epic-mickey-lib-rs",
        "parser_revision": PARSER_REV,
        "parser_patch": PARSER_PATCH,
        "format": ".bsq",
        "source_bsq_candidate_count": source_entry_count,
        "source_bsq_type_count": source_type_bsq_count,
        "source_bsq_extension_count": source_extension_bsq_count,
        "source_type_extension_mismatches": type_extension_mismatches,
        "unique_bsq_output_path_count": len(entries),
        "source_bsq_status_counts": source_status_counts,
        "source_entries_without_separate_output_path_count": source_entry_count - len(entries),
        "parsed_count": parsed_count,
        "roundtrip_reparse_verified": roundtrip_ok,
        "parse_or_read_failures": failed_count,
        "source_bytes_parsed": parsed_bytes,
        "readable_output_bytes": output_bytes,
        "status_counts": counts,
        "failure_reason_counts": [{"reason": reason, "count": count} for reason, count in sorted(failure_reason_counts.items(), key=lambda item: (-item[1], item[0]))],
        "failure_class_counts": failure_prefix_counts,
        "failure_prefix_counts": failure_prefix_counts,
        "binary_source_policy": "Original .bsq files are hash-verified, read-only inputs and are never overwritten.",
        "output_policy": "Readable Rust Debug trees; no Lua source code is fabricated or inferred.",
    }
    summary_path = RECOVERY / "DEM2_BSQ_SUMMARY.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    report = [
        "# DEM2 - BSQ sequence inspection export",
        "",
        f"- BSQ candidates by type or extension: {source_entry_count:,}",
        f"- PAK type-tagged BSQ entries: {source_type_bsq_count:,}",
        f"- Paths with .bsq extension: {source_extension_bsq_count:,}",
        f"- Type/extension discrepancies: {len(type_extension_mismatches):,}",
        f"- Unique extracted BSQ paths selected for parsing: {len(entries):,}",
        f"- Identical-content duplicates retained in source inventory: {source_status_counts.get('IDENTICAL_CONTENT_DEDUPLICATED', 0):,}",
        f"- Parsed into structured sequence objects: {parsed_count:,}",
        f"- Serializer/reparse checks passed: {roundtrip_ok:,}",
        f"- Parse/read failures: {failed_count:,}",
        f"- Source bytes parsed: {parsed_bytes:,}",
        f"- Readable output bytes: {output_bytes:,}",
        "",
        f"Parser: epic-mickey-lib-rs at revision {PARSER_REV}, with the DEM2 local patch: {PARSER_PATCH}.",
        "",
        "Each successful output is a readable Rust Debug tree containing the parsed sequence structure, events, expressions, dialog keys, and metadata supported by the parser. A successful reparse check means the library's own serializer output can be parsed again into the same structure; it is not a guarantee of byte-identical reconstruction or game runtime compatibility.",
        "",
        "Original PAK-extracted binary inputs remain unchanged. Failed files remain preserved in the original PAK extraction package. Custom Lua bytecode is not converted to fabricated Lua source.",
        "",
        "## Inventory reconciliation",
        "",
        "| Check | Count |",
        "|---|---:|",
        f"| Source candidates (type or extension) | {source_entry_count:,} |",
        f"| PAK type-tagged BSQ entries | {source_type_bsq_count:,} |",
        f"| Paths ending in .bsq | {source_extension_bsq_count:,} |",
        f"| Unique extracted paths | {len(entries):,} |",
        f"| Identical-content deduplicated source entries | {source_status_counts.get('IDENTICAL_CONTENT_DEDUPLICATED', 0):,} |",
        "",
        "Type/extension discrepancy:",
        "",
    ]
    for mismatch in type_extension_mismatches:
        report.append(f"- `{mismatch['source_path']}`: type=`{mismatch['type'] or '[empty]'}`, status=`{mismatch['status']}`.")
    report.extend([
        "",
        "## Parser results",
        "",
        "| Status | Files |",
        "|---|---:|",
    ])
    for status, count in sorted(counts.items()):
        report.append(f"| {status} | {count:,} |")
    report.extend([
        "",
        "## Failure signatures",
        "",
        "| Signature | Files |",
        "|---|---:|",
    ])
    for signature, count in sorted(failure_prefix_counts.items(), key=lambda item: (-item[1], item[0])):
        report.append(f"| `{signature}` | {count:,} |")
    report.extend([
        "",
        "The failure CSV records every file and exact parser error. UTF-8 decoding errors are parser failures, not proof that the source binaries are corrupt; investigate parser alignment, padding, and format coverage before changing or replacing any source asset.",
        "",
        "See `DEM2_BSQ_FAILURES.csv` for affected paths and exact errors.",
    ])
    (RECOVERY / "DEM2_BSQ_REPORT.md").write_text("\n".join(report) + "\n", encoding="utf-8")

    package = RECOVERY / "DEM2_BSQ_readable.tar.gz"
    with tarfile.open(package, "w:gz") as archive:
        for path in sorted(OUTPUT.rglob("*.txt")):
            archive.add(path, arcname=path.relative_to(OUTPUT).as_posix())
    sums = []
    for path in sorted(RECOVERY.iterdir()):
        if path.is_file() and path.name != "SHA256SUMS.txt":
            sums.append(f"{sha256_file(path)}  {path.name}")
    (RECOVERY / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8")

    return {
        "summary": summary,
        "inventory": str(output_inventory),
        "package": str(package),
        "report": str(RECOVERY / "DEM2_BSQ_REPORT.md"),
        "sha256s": str(RECOVERY / "SHA256SUMS.txt"),
    }


def main() -> None:
    for path in (PAK_PACKAGE, PAK_INVENTORY, PAK_SUMS):
        if not path.is_file():
            raise FileNotFoundError(f"Missing verified source input: {path}")
    entries, source_entry_count, source_type_bsq_count, source_extension_bsq_count, source_status_counts, type_extension_mismatches = load_bsq_entries()
    extract_verified_bsq(entries)
    parser_rows = run_parser()
    results = write_results(entries, parser_rows, source_entry_count, source_type_bsq_count, source_extension_bsq_count, source_status_counts, type_extension_mismatches)
    print(json.dumps(results, indent=2))
    if results["summary"]["parsed_count"] == 0:
        raise RuntimeError("No BSQ files parsed; the export is not a valid recovery advance.")


if __name__ == "__main__":
    main()
