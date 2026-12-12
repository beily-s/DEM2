#!/usr/bin/env python3
"""Read-only PyFFI compatibility probe for three hash-verified Epic Mickey 2 NIFs."""
from __future__ import annotations
import csv, hashlib, json, re, tarfile, time

# PyFFI 2.2.3 calls time.clock(), removed in Python 3.8.
# Alias it to a monotonic performance counter for parser initialization only.
if not hasattr(time, "clock"):
    time.clock = time.perf_counter
from collections import Counter
from pathlib import Path
ROOT = Path(".")
SOURCE = ROOT / "nif_source"
PAK_TAR = SOURCE / "DEM2_pakfiles_extracted.tar.gz.part001"
PAK_CSV = SOURCE / "DEM2_PAK_ENTRIES.csv"
PAK_SUMS = SOURCE / "SHA256SUMS.txt"
OUT = ROOT / "recovery_output" / "nif_pyffi_probe"
SAMPLES = [
    "characters/_common/textures/envmaps/G3_Metal_Character_Chrome_ENV_tex.nif",
    "characters/basherbeetleworx/basherBeetleworx.nif",
    "characters/basherbeetleworx/textures/basherBeetleworxLonesomeManorNG_D_tex.nif",
]
EXPECTED_NIF_TYPE_COUNT = 22814
READ_SIZE = 8 * 1024 * 1024
PYFFI_VERSION = "2.2.3"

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

def load_selected_entries():
    selected = {}
    nif_types = 0
    with PAK_CSV.open("r", newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            if (row.get("type") or "").upper() == "NIF":
                nif_types += 1
            path = norm(row.get("output_path") or "")
            if path not in SAMPLES:
                continue
            if row.get("status") not in ("EXTRACTED", "CONTENT_CONFLICT_PRESERVED"):
                raise RuntimeError(f"Selected NIF not extracted: {path}, status={row.get('status')}")
            if path in selected:
                raise RuntimeError(f"Duplicate selected output path in inventory: {path}")
            selected[path] = {
                "source_path": row.get("source_path", ""),
                "pak_path": row.get("pak_path", ""),
                "size": int(row.get("size") or 0),
                "sha256": (row.get("sha256") or "").lower(),
            }
    if nif_types != EXPECTED_NIF_TYPE_COUNT:
        raise RuntimeError(f"NIF inventory type count mismatch: {nif_types} != {EXPECTED_NIF_TYPE_COUNT}")
    missing = sorted(set(SAMPLES) - set(selected))
    if missing:
        raise RuntimeError("Selected samples missing from PAK inventory: " + ", ".join(missing))
    return selected, nif_types

def probe_file(path, inventory, relative):
    from pyffi.formats.nif import NifFormat
    actual_size = path.stat().st_size
    actual_hash = sha256_file(path)
    if actual_size != inventory["size"] or actual_hash != inventory["sha256"]:
        raise RuntimeError(f"Selected sample hash/size mismatch: {relative}")
    result = {
        "sample_path": relative, "source_path": inventory["source_path"],
        "pak_path": inventory["pak_path"], "size": actual_size, "sha256": actual_hash,
        "hash_status": "HASH_OK", "pyffi_version": PYFFI_VERSION,
        "parser_status": "NOT_RUN", "nif_version_hex": "", "user_version": "",
        "user_version_2": "", "root_count": "", "root_types": "",
        "error_type": "", "error": "",
    }
    data = NifFormat.Data()
    try:
        with path.open("rb") as stream:
            data.inspect(stream)
            stream.seek(0)
            data.read(stream)
        roots = list(data.roots)
        result["parser_status"] = "PARSED"
        result["nif_version_hex"] = f"0x{int(data.version):08X}"
        result["user_version"] = str(getattr(data, "user_version", ""))
        result["user_version_2"] = str(getattr(data, "user_version_2", ""))
        result["root_count"] = len(roots)
        result["root_types"] = ";".join(type(root).__name__ for root in roots)
    except Exception as error:
        result["parser_status"] = "PARSE_FAILED"
        result["error_type"] = type(error).__name__
        result["error"] = str(error)[:2000]
    return result

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    sums = read_sums(PAK_SUMS)
    for source in (PAK_TAR, PAK_CSV):
        expected = sums.get(source.name)
        if not expected:
            raise RuntimeError(f"Missing SHA-256 entry for source input {source.name}")
        if sha256_file(source) != expected:
            raise RuntimeError(f"Source package SHA-256 mismatch for {source.name}")
    selected, nif_type_count = load_selected_entries()
    sample_dir = ROOT / "nif_samples"
    sample_dir.mkdir(parents=True, exist_ok=True)
    found = set()
    rows = []
    with tarfile.open(PAK_TAR, mode="r|gz") as archive:
        for member in archive:
            relative = norm(member.name)
            if relative not in selected:
                continue
            if not member.isfile():
                raise RuntimeError(f"Selected NIF member is not a regular file: {relative}")
            if relative in found:
                raise RuntimeError(f"Duplicate selected NIF member: {relative}")
            destination = sample_dir / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                raise RuntimeError(f"Cannot read selected tar member: {relative}")
            digest = hashlib.sha256()
            total = 0
            with destination.open("wb") as output:
                for block in iter(lambda: source.read(READ_SIZE), b""):
                    output.write(block)
                    digest.update(block)
                    total += len(block)
            expected = selected[relative]
            if total != expected["size"] or digest.hexdigest() != expected["sha256"]:
                raise RuntimeError(f"Extracted NIF hash/size mismatch for {relative}")
            found.add(relative)
            rows.append(probe_file(destination, expected, relative))
    if set(SAMPLES) != found:
        raise RuntimeError(f"Selected samples not all found: {sorted(set(SAMPLES)-found)}")
    counts = Counter(row["parser_status"] for row in rows)
    summary = {
        "repository": "beily-s/DEM2", "source_release": "dem2-pak-extracted-2026-12-10",
        "nif_type_tagged_count": nif_type_count, "unique_sample_count": len(rows),
        "samples": SAMPLES, "pyffi_version": PYFFI_VERSION,
        "pyffi_documented_game_version": "Epic Mickey 0x14060500",
        "pyffi_documentation_match": True, "parse_status_counts": dict(counts),
        "sample_results": rows,
        "source_integrity": "All selected NIF files matched source PAK inventory size and SHA-256.",
        "policy": "Read-only parse probe only. No NIF file is rewritten, converted, or optimized. Success on three samples does not prove full 14,515-file compatibility.",
    }
    (OUT / "DEM2_NIF_PYFFI_PROBE.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    fields = ["sample_path", "source_path", "pak_path", "size", "sha256", "hash_status",
        "pyffi_version", "parser_status", "nif_version_hex", "user_version",
        "user_version_2", "root_count", "root_types", "error_type", "error"]
    with (OUT / "DEM2_NIF_PYFFI_PROBE.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    report = [
        "# DEM2 - PyFFI NIF read-only compatibility probe", "",
        f"- NIF type-tagged entries in source inventory: {nif_type_count:,}",
        f"- Selected unique samples: {len(rows)}",
        f"- PyFFI pinned version: {PYFFI_VERSION}",
        "- Documented PyFFI game version: Epic Mickey 0x14060500",
        f"- Full parses: {counts.get('PARSED', 0)}",
        f"- Parse failures: {counts.get('PARSE_FAILED', 0)}", "",
        "The three samples represent an environment texture, a character mesh, and a larger character texture. All were checked against the original extraction inventory before parsing.",
        "", "| Sample | Size | SHA-256 verified | Result | Roots | Error |", "|---|---:|---|---|---:|---|",
    ]
    for row in rows:
        report.append(f"| {row['sample_path']} | {row['size']:,} | {row['hash_status']} | {row['parser_status']} | {row['root_count']} | {row['error_type']}: {row['error'][:160].replace('|', '/')} |")
    report.extend([
        "", "This is a compatibility probe, not conversion. PyFFI inspect and read are used only; no NIF data is written. PyFFI documents Epic Mickey version 0x14060500, but the result must still be evaluated specifically for Epic Mickey 2 assets.",
        "", "No batch conversion is authorized by this test. A full importer trial requires representative coverage of additional block types and visual validation.",
    ])
    (OUT / "DEM2_NIF_PYFFI_PROBE.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    checks = []
    for path in sorted(OUT.iterdir()):
        if path.is_file() and path.name != "SHA256SUMS.txt":
            checks.append(f"{sha256_file(path)}  {path.name}")
    (OUT / "SHA256SUMS.txt").write_text("\n".join(checks) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))

if __name__ == "__main__":
    main()
