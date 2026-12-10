# Changelog

All notable changes to this project will be documented in this file.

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
