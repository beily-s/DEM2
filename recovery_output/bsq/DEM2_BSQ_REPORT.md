# DEM2 - BSQ sequence inspection export

- BSQ candidates by type or extension: 2,027
- PAK type-tagged BSQ entries: 2,026
- Paths with .bsq extension: 2,027
- Type/extension discrepancies: 1
- Unique extracted BSQ paths selected for parsing: 1,841
- Identical-content duplicates retained in source inventory: 186
- Parsed into structured sequence objects: 1,710
- Serializer/reparse checks passed: 1,710
- Parse/read failures: 131
- Source bytes parsed: 871,880
- Readable output bytes: 4,053,156

Parser: epic-mickey-lib-rs at revision 7171e1cf646393a7a92635f0aaf17b479b15e9ac, with the DEM2 local patch: DEM2 local r_str_jps explicit-length reader patch.

Each successful output is a readable Rust Debug tree containing the parsed sequence structure, events, expressions, dialog keys, and metadata supported by the parser. A successful reparse check means the library's own serializer output can be parsed again into the same structure; it is not a guarantee of byte-identical reconstruction or game runtime compatibility.

Original PAK-extracted binary inputs remain unchanged. Failed files remain preserved in the original PAK extraction package. Custom Lua bytecode is not converted to fabricated Lua source.

## Inventory reconciliation

| Check | Count |
|---|---:|
| Source candidates (type or extension) | 2,027 |
| PAK type-tagged BSQ entries | 2,026 |
| Paths ending in .bsq | 2,027 |
| Unique extracted paths | 1,841 |
| Identical-content deduplicated source entries | 186 |

Type/extension discrepancy:

- `apprentice/globalstate/ApprenticeGlobalState.bsq`: type=`[empty]`, status=`EXTRACTED`.

## Parser results

| Status | Files |
|---|---:|
| PARSED_ROUNDTRIP_OK | 1,710 |
| PARSE_PANIC | 131 |

## Failure signatures

| Signature | Files |
|---|---:|
| `BSQ event body parse failed` | 117 |
| `JPS string missing NUL terminator` | 11 |
| `Invalid JPS string length header` | 3 |

The failure CSV records every file and exact parser error. UTF-8 decoding errors are parser failures, not proof that the source binaries are corrupt; investigate parser alignment, padding, and format coverage before changing or replacing any source asset.

See `DEM2_BSQ_FAILURES.csv` for affected paths and exact errors.
