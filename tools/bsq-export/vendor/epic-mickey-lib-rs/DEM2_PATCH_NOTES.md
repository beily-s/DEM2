# DEM2 local BSQ parser patch

This minimal vendored crate contains the upstream `file_manipulator.rs` and
`sequence_file.rs` modules from
[bloticle/epic-mickey-lib-rs](https://github.com/bloticle/epic-mickey-lib-rs),
pinned to commit:

`7171e1cf646393a7a92635f0aaf17b479b15e9ac`

Upstream MIT license is preserved in `LICENSE`.

## Local change

`file_manipulator::FileManipulator::r_str_jps` now uses the JPS string's
explicit total-size and text-length bytes, rather than searching through
alignment padding for a NUL terminator. This is intended to prevent non-zero
fill bytes (including observed `0xCD` bytes) from being misread as string
contents.

The parser still rejects invalid UTF-8 inside the bounded text payload and
does not silently replace bytes. Original game binaries remain separate,
hash-verified, read-only inputs.

## Validation requirement

This patch is not accepted as successful merely because it compiles. The DEM2
BSQ workflow must demonstrate which of the 131 prior parse failures are
resolved, preserve any remaining exact failure details, and retain the
serializer/reparse checks for every successful conversion.
