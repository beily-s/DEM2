# DEM2 - PyFFI NIF read-only compatibility probe

- NIF type-tagged entries in source inventory: 22,814
- Selected unique samples: 3
- PyFFI pinned version: 2.2.3
- Documented PyFFI game version: Epic Mickey 0x14060500
- Full parses: 0
- Parse failures: 3

The three samples represent an environment texture, a character mesh, and a larger character texture. All were checked against the original extraction inventory before parsing.

| Sample | Size | SHA-256 verified | Result | Roots | Error |
|---|---:|---|---|---:|---|
| characters/_common/textures/envmaps/G3_Metal_Character_Chrome_ENV_tex.nif | 11,363 | HASH_OK | PARSE_FAILED |  | ValueError: string too long (0x08000000 at 0x0000008F) |
| characters/basherbeetleworx/basherBeetleworx.nif | 292,539 | HASH_OK | PARSE_FAILED |  | ValueError: string too long (0x72656666 at 0x0000008F) |
| characters/basherbeetleworx/textures/basherBeetleworxLonesomeManorNG_D_tex.nif | 1,398,486 | HASH_OK | PARSE_FAILED |  | ValueError: string too long (0xFFFFFFFF at 0x00000093) |

This is a compatibility probe, not conversion. PyFFI inspect and read are used only; no NIF data is written. PyFFI documents Epic Mickey version 0x14060500, but the result must still be evaluated specifically for Epic Mickey 2 assets.

No batch conversion is authorized by this test. A full importer trial requires representative coverage of additional block types and visual validation.
