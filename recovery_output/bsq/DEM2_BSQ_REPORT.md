# DEM2 - BSQ sequence inspection export

- BSQ candidates by type or extension: 2,027
- PAK type-tagged BSQ entries: 2,026
- Paths with .bsq extension: 2,027
- Type/extension discrepancies: 1
- Unique extracted BSQ paths selected for parsing: 1,841
- Source entries without a separate output path: 186
- Parsed into structured sequence objects: 1,710
- Serializer/reparse checks passed: 1,710
- Parse/read failures: 131
- Source bytes parsed: 871,880
- Readable output bytes: 4,053,156

Parser: epic-mickey-lib-rs at revision 7171e1cf646393a7a92635f0aaf17b479b15e9ac.

Each successful output is a readable Rust Debug tree containing the parsed sequence structure, events, expressions, dialog keys, and metadata supported by the parser. A successful reparse check means the library's own serializer output can be parsed again into the same structure; it is not a guarantee of byte-identical reconstruction or game runtime compatibility.

Original PAK-extracted binary inputs remain unchanged. Failed files remain preserved in the original PAK extraction package. Custom Lua bytecode is not converted to fabricated Lua source.

## Status counts

| Status | Files |
|---|---:|
Type/extension mismatches are listed in the summary JSON for review.
| Source: EXTRACTED | 1,841 |
| Source: IDENTICAL_CONTENT_DEDUPLICATED | 186 |
| Parser: PARSED_ROUNDTRIP_OK | 1,710 |
| Parser: PARSE_PANIC | 131 |
