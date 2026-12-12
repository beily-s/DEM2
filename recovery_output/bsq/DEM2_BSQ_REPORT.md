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
| `Invalid JPS string size at offset 240` | 12 |
| `Invalid JPS string size at offset 244` | 5 |
| `Invalid JPS string size at offset 276` | 4 |
| `Invalid JPS string size at offset 384` | 4 |
| `Invalid JPS string size at offset 280` | 3 |
| `Invalid JPS string size at offset 300` | 3 |
| `Invalid JPS string size at offset 308` | 3 |
| `Invalid JPS string size at offset 392` | 3 |
| `Invalid JPS string size at offset 456` | 3 |
| `Invalid JPS string size at offset 472` | 3 |
| `Invalid JPS string size at offset 544` | 3 |
| `Invalid JPS string size at offset 552` | 3 |
| `Invalid JPS string size at offset 556` | 3 |
| `Invalid JPS string size at offset 1072` | 2 |
| `Invalid JPS string size at offset 208` | 2 |
| `Invalid JPS string size at offset 224` | 2 |
| `Invalid JPS string size at offset 248` | 2 |
| `Invalid JPS string size at offset 260` | 2 |
| `Invalid JPS string size at offset 312` | 2 |
| `Invalid JPS string size at offset 324` | 2 |
| `Invalid JPS string size at offset 332` | 2 |
| `Invalid JPS string size at offset 408` | 2 |
| `Invalid JPS string size at offset 416` | 2 |
| `Invalid JPS string size at offset 448` | 2 |
| `Invalid JPS string size at offset 632` | 2 |
| `Invalid JPS string size at offset 944` | 2 |
| `Invalid JPS string size at offset 1028` | 1 |
| `Invalid JPS string size at offset 1132` | 1 |
| `Invalid JPS string size at offset 1152` | 1 |
| `Invalid JPS string size at offset 1368` | 1 |
| `Invalid JPS string size at offset 1376` | 1 |
| `Invalid JPS string size at offset 1424` | 1 |
| `Invalid JPS string size at offset 144` | 1 |
| `Invalid JPS string size at offset 1488` | 1 |
| `Invalid JPS string size at offset 1592` | 1 |
| `Invalid JPS string size at offset 1708` | 1 |
| `Invalid JPS string size at offset 1840` | 1 |
| `Invalid JPS string size at offset 1844` | 1 |
| `Invalid JPS string size at offset 252` | 1 |
| `Invalid JPS string size at offset 256` | 1 |
| `Invalid JPS string size at offset 2620` | 1 |
| `Invalid JPS string size at offset 264` | 1 |
| `Invalid JPS string size at offset 272` | 1 |
| `Invalid JPS string size at offset 284` | 1 |
| `Invalid JPS string size at offset 2856` | 1 |
| `Invalid JPS string size at offset 288` | 1 |
| `Invalid JPS string size at offset 296` | 1 |
| `Invalid JPS string size at offset 304` | 1 |
| `Invalid JPS string size at offset 328` | 1 |
| `Invalid JPS string size at offset 336` | 1 |
| `Invalid JPS string size at offset 340` | 1 |
| `Invalid JPS string size at offset 348` | 1 |
| `Invalid JPS string size at offset 352` | 1 |
| `Invalid JPS string size at offset 360` | 1 |
| `Invalid JPS string size at offset 368` | 1 |
| `Invalid JPS string size at offset 380` | 1 |
| `Invalid JPS string size at offset 432` | 1 |
| `Invalid JPS string size at offset 436` | 1 |
| `Invalid JPS string size at offset 464` | 1 |
| `Invalid JPS string size at offset 476` | 1 |
| `Invalid JPS string size at offset 496` | 1 |
| `Invalid JPS string size at offset 504` | 1 |
| `Invalid JPS string size at offset 528` | 1 |
| `Invalid JPS string size at offset 532` | 1 |
| `Invalid JPS string size at offset 536` | 1 |
| `Invalid JPS string size at offset 540` | 1 |
| `Invalid JPS string size at offset 588` | 1 |
| `Invalid JPS string size at offset 624` | 1 |
| `Invalid JPS string size at offset 636` | 1 |
| `Invalid JPS string size at offset 700` | 1 |
| `Invalid JPS string size at offset 732` | 1 |
| `Invalid JPS string size at offset 736` | 1 |
| `Invalid JPS string size at offset 772` | 1 |
| `Invalid JPS string size at offset 780` | 1 |
| `Invalid JPS string size at offset 820` | 1 |
| `Invalid JPS string size at offset 904` | 1 |
| `Invalid JPS string size at offset 928` | 1 |
| `Invalid JPS string size at offset 932` | 1 |
| `JPS string missing NUL terminator at offset 4` | 1 |

The failure CSV records every file and exact parser error. UTF-8 decoding errors are parser failures, not proof that the source binaries are corrupt; investigate parser alignment, padding, and format coverage before changing or replacing any source asset.

See `DEM2_BSQ_FAILURES.csv` for affected paths and exact errors.
