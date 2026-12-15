# Changelog

All notable changes to this project will be documented in this file.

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

## [v0.1.0] - 2026-12-10

### Added
- Multi-version CI matrix (Ubuntu 22.04, 24.04, Debian bookworm)
- Glibc version detection via `gnu_get_libc_version`
- Tcache limit modeling per glibc version
- Coverage threshold enforcement >= 75%
- Python 3.9 removal from ubuntu-latest CI matrix
- Initial v0.1.0 release with sdist and wheel

### Changed
- `LIMIT_COUNTS` extended from 8 to 13 values for glibc 2.43+ detection
- CI: glibc job now only runs on Linux (`if: runner.os == 'Linux'`)
- `compare_glibc.py`: version-based tcache limit table instead of constant

### Fixed
- Python version compatibility across CI runners
- Glibc version reporting in CI logs

## [v0.2.0] - 2026-12-10

### Added
- `probe_reuse`: new stable probe checks same-size reallocation
- Deterministic overflow probe with 0xAA pattern classification
- Profile fastbins modelled as active for all glibc versions
- Test checks profiles 2.41/2.42/2.43 have fastbins active
- Pinned Ubuntu versions in CI (ubuntu-22.04, ubuntu-24.04)

### Changed
- `_unsorted`: layout-dependent behavior reported but not judged
- `_split`: list type reported as data, not model judgment
- `_overflow`: list_type reported as data, no model mandate
- `profile_for`: fastbins active; version table updated
- CHANGELOG and release v0.2.0 with measurement change notes

### Fixed
- `probe_tcache_limit`: counts 1 upward, returns count-1 on corruption
- `import sys` removed from `probe_tcache_limit` (UnboundLocalError)
- `same_malloc` check dropped from `_unsorted`
- Overflow probe: qword pattern deterministically classifies fastbin vs bin
- Ubuntu-latest replaced with ubuntu-22.04 in CI matrix


## [v0.3.0] - 2026-12-11

### Added
- CI matrix extended: Python 3.10, 3.11, 3.12, 3.13 on ubuntu-24.04; 3.12 on Windows and macOS
- dependabot.yml for pip and github-actions (weekly updates)
- CodeQL analysis workflow (python)
- `py.typed` marker for PEP 561 typed distributions
- `--json` output for `plan`: includes `profiles`, `requirements`, `warnings` sections
- Real example section in README with actual command output

### Changed
- `__version__` corrected to 0.2.0 (was 0.1.0 in __init__.py, now matches pyproject.toml)
- CI matrix uses ubuntu-24.04 for Linux runners (was ubuntu-22.04)
- AGENTS.md rewritten to a short practical version

### Fixed
- Version coherence: pyproject.toml == __init__.py

## [0.5.0] - 2026-12-13

### Changed

- `leak` plans now report the actual fd/bk pointers of the unsorted bin chunk,
  so the leaked arena address is visible without re-running the plan.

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

## [v0.4.0] - 2026-12-13

### Added
- Release workflow triggered by `v*` tags (wheel + sdist via `python -m build`,
  published with `softprops/action-gh-release` and `GITHUB_TOKEN`).
- glibc 2.35 report published on the `glibc-report` branch
  (`glibc-2.35.json`) by the `glibc-report` CI job.

### Changed
- Version bumped to 0.4.0.
- `glibc` CI job runs on ubuntu-24.04; the `glibc-report` job runs on
  ubuntu-22.04 (glibc 2.35) with `continue-on-error: true` and publishes the
  probe JSON via the GitHub Contents API.

### Fixed
- glibc 2.35 probe no longer hangs the CI: isolated probes with timeouts, and
  the `glibc-report` job is non-blocking.

## [v0.3.1] - 2026-12-12

### Added
- `tests/test_against_real_glibc.py` is skipped unless `HEAPCRAFT_GLIBC_PROBES=1`.
  The `glibc` CI job sets that env var; the `test` jobs ignore the file.
- Property-based planner tests (`Hypothesis`) cover replay invariants:
  no chunk reused twice, requested sizes respected, planner never emits an
  impossible step, deterministic identical output for identical input.
- Planner benchmark `bench/bench_planner.py` and results in `bench/RESULTS.md`.

### Changed
- `plan()` no longer depends on a `Heap` argument for profile checks; the
  profile range warnings use only the profile object, so `Heap.glibc_min` is
  not accessed. This keeps the planner importable without the heap state.
- `tests/test_planner_properties.py` uses real planner profiles and a minimal
  JSON fixture `tests/fixtures/state_basic.json` instead of a fake state model.

### Fixed
- Property and deterministic replay tests added explicitly; no test is marked flaky.
