# Changelog

All notable changes to this project will be documented in this file.

## [0.21.0] - 2026-12-16

### Added
- `Heap.fastbin_leaks(size)` returns the raw stored fd and decoded next pointer
  for each chunk in a fastbin, useful for recovering the safe-linking key.
  `snapshot()` now includes `fastbin_leaks` (keyed by chunk size) alongside
  `fastbin_chains`. A corrupted link stops the traversal instead of looping.
  `schema_version` stays 1.

## [0.20.0] - 2026-12-16

### Added
- `Heap.tcache_chain(size)` returns the addresses in a tcache bin, head first
  (LIFO order), normalising request/chunk sizes and decoding safe-linking.
  `snapshot()` and the JSON report now include `tcache_chains` (full list per
  bin) alongside the existing `tcache` head field. A corrupted `fd` stops the
  traversal instead of looping. `schema_version` stays 1.

## [0.19.0] - 2026-12-15

### Added
- Fastbin links now use safe-linking on profiles with `safe_linking=True`
  (glibc 2.32 and later, currently 2.35). Freed fastbin chunks store
  `fd ^ (chunk_addr >> 12)`. `fastbin_chain()`, `malloc()`, `calloc()` and
  `malloc_consolidate()` decode the link. Profiles 2.27 and 2.31 keep plain
  fastbin links; 2.43 still has no fastbins in this model. `schema_version`
  stays 1.

## [0.18.0] - 2026-12-15

### Added
- `Heap.malloc_consolidate()` moves every fastbin chunk to the unsorted bin and
  merges it with adjacent free chunks that are not in tcache. It returns the
  addresses now in the unsorted bin. Tcache chunks and live neighbours are not
  merged. `schema_version` stays 1.

## [0.17.0] - 2026-12-15

### Added
- `unsorted_bin()` lists chunks in the unsorted bin in bin order. `snapshot()`
  includes the list as `unsorted_bin`. `schema_version` stays 1.

## [0.16.0] - 2026-12-14

### Added
- Backward consolidation: when a chunk goes to the unsorted bin, the model
  merges it with free neighbours that are not in tcache or fastbin.

## [0.15.0] - 2026-12-14

### Added
- `Heap.calloc(count, size)`: allocate and clear memory. It skips tcache,
  like glibc.

## [0.14.0] - 2026-12-14

### Added
- `Heap.realloc(rid, size)`: resize a live allocation (in place, grow into top,
  or move). `realloc(rid, 0)` frees the chunk.

## [0.13.0] - 2026-12-14

### Added
- `snapshot()` now includes `chunks`: every tracked chunk with address, size,
  location (user, tcache, fastbin, unsorted, small, top) and in-use flag.
- `Heap.chunk_info(addr)` returns metadata for one chunk.

## [0.12.0] - 2026-12-14

### Added
- `snapshot()` now includes `top_size`: remaining bytes in the top (wilderness)
  chunk. `Heap` accepts `arena_size` to set the initial top size.

## [0.11.0] - 2026-12-14

### Added
- `snapshot()` now includes `overlaps`: pairs of live chunks whose memory
  ranges overlap, with the number of overlapping bytes. `overlaps()`
  returns the same list.

## [0.10.0] - 2026-12-14

### Added
- `snapshot()` now includes `small`: chunks sorted into small bins during an
  unsorted-bin scan, keyed by chunk size (FIFO). `smallbin_chain(size)`
  exposes the same list.

## [0.9.0] - 2026-12-14

### Added
- `snapshot()` and the JSON report now include `fastbin_chains`: the full
  list of chunk addresses in each fastbin, head first (LIFO). The old
  `fastbins` field (head only) stays for compatibility. `fastbin_chain(size)`
  exposes the same traversal, normalising request/chunk sizes and stopping on
  a corrupted cycle.

## [0.8.0] - 2026-12-14

### Added
- `snapshot()` now includes `tcache_state` per bin: `count`, `capacity`,
  `space_left` and `head`. `schema_version` is `1`.
- The old `tcache` field is kept for compatibility.

### Changed
- `snapshot()` now carries `schema_version: 1`.

## [0.7.0] - 2026-12-14

### Added
- `plan_with_reason(profile, goal, ...)` returns `(Plan | None, reason)` so callers
  know why no plan was found (depth, node limit or chunk limit).
- `heapcraft plan --json` now carries `ok`, `steps_count`, `chunks_used`,
  `nodes`, `max_depth`, `max_chunks` and `reason` (on failure). `schema_version`
  stays `1`.
- Validation of `size` (must be <= 0x100000) and `max_chunks` (>= 1).

### Changed
- `plan()` keeps returning `Plan | None` for backward compatibility.

## [0.6.0] - 2026-12-14

### Added

- Each `malloc` in a plan now reports which bin it came from (`top`, `tcache`,
  `fastbin`, `smallbin`, `unsorted`) in the text plan line and in the JSON
  `heap.live[].source` field.
- JSON output now carries `schema_version: 1` (plan and profiles), so consumers
  can detect the format. New fields are added without breaking old ones.

### Changed

- Coverage threshold remains 85% in CI; local check uses 90%.

## [0.5.1] - 2026-12-13

### Changed

- Tests expanded to raise coverage above 90%.

## [0.5.0] - 2026-12-13

### Changed

- `leak` plans now report the actual fd/bk pointers of the unsorted bin chunk,
  so the leaked arena address is visible without re-running the plan.
