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