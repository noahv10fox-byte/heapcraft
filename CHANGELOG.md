# Changelog

All notable changes to this project will be documented in this file.

## [0.20.0] - 2026-12-16

### Added
- `Heap.tcache_chain(size)` returns the addresses in a tcache bin, head first (LIFO order), normalising request/chunk sizes and decoding safe-linking. `snapshot()` and the JSON report now include `tcache_chains` (full list per bin) alongside the existing `tcache` head field. A corrupted `fd` stops the traversal instead of looping. `schema_version` stays 1.

## [0.19.0] - 2026-12-15

### Added
- Fastbin links now use safe-linking on profiles with `safe_linking=True` (glibc 2.32 and later, currently 2.35).
