#!/usr/bin/env python3
"""Regenerate the PAK conflicts CSV without ordinary identical-file deduplications."""
from __future__ import annotations

import csv
import hashlib
import re
from pathlib import Path

INPUT = Path("pak_report_input")
OUT = Path("recovery_output/pakfiles")
ENTRY_CSV = INPUT / "DEM2_PAK_ENTRIES.csv"
SOURCE_SUMS = INPUT / "SHA256SUMS.txt"
CONFLICT_CSV = OUT / "DEM2_PAK_CONFLICTS.csv"
SUMS_OUT = OUT / "SHA256SUMS.txt"

CONFLICT_STATES = {
    "CONTENT_CONFLICT_PRESERVED",
    "DUPLICATE_PATH_PRESERVED",
    "FILE_DIRECTORY_PATH_CONFLICT_PRESERVED",
    "UNSAFE_PATH_REWRITTEN",
}

FIELDS = [
    "pak_path", "pak_filename", "entry_index", "source_path",
    "normalized_path", "output_path", "size", "sha256", "status",
]

def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if not ENTRY_CSV.is_file() or not SOURCE_SUMS.is_file():
        raise FileNotFoundError("Missing PAK entry inventory or original checksum list")

    selected = []
    with ENTRY_CSV.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row.get("status") in CONFLICT_STATES:
                selected.append({field: row.get(field, "") for field in FIELDS})

    with CONFLICT_CSV.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(selected)

    original_lines = SOURCE_SUMS.read_text(encoding="utf-8").splitlines()
    output_lines = []
    found = False
    for line in original_lines:
        match = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", line.strip())
        if match and Path(match.group(2).strip()).name == CONFLICT_CSV.name:
            output_lines.append(f"{sha_file(CONFLICT_CSV)}  {CONFLICT_CSV.name}")
            found = True
        else:
            output_lines.append(line)
    if not found:
        output_lines.append(f"{sha_file(CONFLICT_CSV)}  {CONFLICT_CSV.name}")
    SUMS_OUT.write_text("\n".join(output_lines) + "\n", encoding="utf-8")

    counts = {}
    for row in selected:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    print({
        "conflict_csv_rows": len(selected),
        "status_counts": counts,
        "sha256": sha_file(CONFLICT_CSV),
    }, flush=True)

if __name__ == "__main__":
    main()
