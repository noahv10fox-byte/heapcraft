"""Compare the model with the glibc that is actually running.

These tests run on Linux only. They start `tools/compare_glibc.py` in a fresh
process, so the probes see a heap that nothing else has touched, and compare its
JSON report with the model in `heapcraft.allocator`.

The CI runs them on two Ubuntu releases, which gives two real glibc versions.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from heapcraft.allocator import BORROWED, PROFILES, Heap, chunk_size

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"),
                                reason="needs Linux and glibc")

ROOT = Path(__file__).resolve().parents[1]


def profile_for(version: str):
    """Pick the model profile that matches a glibc version."""
    parts = [int(part) for part in version.split(".")[:2]]
    if parts >= [2, 32]:
        return PROFILES["2.35"]
    if parts >= [2, 29]:
        return PROFILES["2.31"]
    return PROFILES["2.27"]


@pytest.fixture(scope="module")
def report():
    result = subprocess.run([sys.executable, str(ROOT / "tools" / "compare_glibc.py")],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.fixture(scope="module")
def profile(report):
    return profile_for(report["glibc"])


def test_glibc_has_tcache(report):
    parts = [int(part) for part in report["glibc"].split(".")[:2]]
    assert parts >= [2, 26], f"glibc {report['glibc']} predates tcache"


def test_chunk_sizes_match(report):
    for size, entry in report["sizes"].items():
        assert entry["chunk"] == entry["model"], (
            f"malloc({size}): glibc uses chunk 0x{entry['chunk']:x}, "
            f"the model says 0x{entry['model']:x}")
        assert entry["model"] == chunk_size(int(size, 16))


def test_tcache_is_lifo(report):
    assert report["lifo"] == [2, 1, 0], "glibc returned the chunks in another order"


def test_tcache_key_matches(report, profile):
    if not profile.key_check:
        pytest.skip("this glibc does not write a tcache key")
    assert not report["tcache"]["key_is_zero"]


def test_tcache_limit_matches(report, profile):
    if report["tcache"]["key_is_zero"]:
        pytest.skip("the key is not written, so the count cannot be read this way")
    assert report["tcache"]["with_key"] == profile.tcache_count, (
        f"glibc kept {report['tcache']['with_key']} chunks in tcache, "
        f"the model says {profile.tcache_count}")


def test_tcache_size_boundary_matches(report, profile):
    if report["tcache"]["key_is_zero"]:
        pytest.skip("the key is not written, so the boundary cannot be read this way")
    for size, entry in report["boundary"]["sizes"].items():
        expected = entry["chunk"] <= profile.tcache_max
        assert entry["in_tcache"] == expected, (
            f"size {size}: glibc put it in tcache = {entry['in_tcache']}, "
            f"the model says {expected}")


def test_safe_linking_matches(report, profile):
    entry = report["safe_linking"]
    expected = Heap(profile).link_value(entry["second"], entry["first"])
    assert entry["stored"] == expected, (
        f"glibc stored 0x{entry['stored']:x}, the model says 0x{expected:x}")
    assert entry["encoded"] == profile.safe_linking
    assert entry["plain"] != profile.safe_linking


def test_unsorted_bin_matches(report):
    entry = report["unsorted"]
    assert entry["fd_equals_bk"], "a single chunk in the unsorted bin must link to itself"
    assert not entry["fd_in_heap"], "the unsorted bin links point at the arena, not the heap"


def test_split_matches(report):
    entry = report["split"]
    assert entry["same"], "malloc of a smaller size must reuse the freed chunk"
    assert entry["remainder_links_arena"], "the remainder must go back to the unsorted bin"


def test_double_free_matches(report, profile):
    entry = report["double_free"]
    assert entry["aborted"] == profile.key_check, (
        "the model says a tcache double free "
        f"{'aborts' if profile.key_check else 'is allowed'}, glibc says otherwise")


def test_chunk_header_is_modelled(report):
    chunk = report["sizes"]["0x48"]["chunk"]
    assert chunk - BORROWED == 0x48
