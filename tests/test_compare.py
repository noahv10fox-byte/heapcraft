"""Unit tests for heapcraft.compare functions.

These tests do not need a real glibc; they use mock reports
to exercise every branch in compare.py.
"""
import json

from heapcraft.compare import compare_with_model, profile_for, _sizes, _tcache, _limit, _overflow
from heapcraft.allocator import Profile, BORROWED


def test_profile_for_known_versions():
    # known versions should return a profile
    for v in ["2.27", "2.31", "2.35", "2.43"]:
        p = profile_for(v)
        assert p is not None


def test_profile_for_unknown_version():
    try:
        profile_for("not-a-version")
        assert False, "should have raised ValueError"
    except ValueError:
        pass  # expected


def test_sizes_no_error():
    """_sizes: no error when entry has no error key and chunk matches model."""
    # chunk_size(0x50) = 0x60, so chunk must be 0x60 to match model
    report = {"sizes": {"0x50": {"chunk": 0x60, "key_is_zero": False}}, "tcache": {}}
    problems = []
    profile = profile_for("2.31")
    _sizes(report, profile, problems)
    assert problems == []


def test_sizes_with_error():
    """_sizes: problem reported when entry has error."""
    report = {"sizes": {"0x50": {"error": "bad size"}}, "tcache": {}}
    problems = []
    profile = profile_for("2.31")
    _sizes(report, profile, problems)
    assert len(problems) == 1
    assert "sizes: 0x50 failed: bad size" in problems[0]


def test_tcache_key_is_zero():
    """_tcache: problem when key_is_zero and profile has key_check."""
    report = {"tcache": {"key_is_zero": True}, "glibc": "2.31"}
    problems = []
    profile = Profile("2.31", key_check=True)
    _tcache(report, profile, problems)
    assert len(problems) == 1
    assert "tcache: the key field is zero" in problems[0]


def test_tcache_key_not_zero():
    """_tcache: problem when key not zero and profile says no key_check."""
    report = {"tcache": {"key_is_zero": False}, "glibc": "2.31"}
    problems = []
    profile = Profile("2.31", key_check=False)
    _tcache(report, profile, problems)
    assert len(problems) == 1
    assert "tcache: the key field is written" in problems[0]


def test_limit_matches():
    """_limit: no problem when limit matches profile."""
    report = {"limit": {"limit": 7, "message": ""}, "glibc": "2.31"}
    problems = []
    profile = Profile("2.31", tcache_count=7)
    _limit(report, profile, problems)
    assert problems == []


def test_limit_mismatch():
    """_limit: problem when limit differs from profile."""
    report = {"limit": {"limit": 5, "message": ""}, "glibc": "2.31"}
    problems = []
    profile = Profile("2.31", tcache_count=7)
    _limit(report, profile, problems)
    assert len(problems) == 1
    assert "limit: a tcache bin keeps 5 chunks" in problems[0]


def test_overflow_fastbin():
    """_overflow: fastbin case (bin_links=True, fastbins=True)."""
    report = {"overflow": {"bin_links": True}, "glibc": "2.31"}
    problems = []
    profile = Profile("2.31", fastbins=True)
    _overflow(report, profile, problems)
    # With fastbins on, model reports that free past tcache reaches a bin
    assert len(problems) >= 1


def test_overflow_no_problem():
    """_overflow: no problem case (bin_links=False, fastbins=True).

    When fastbins are on and bin_links is False, the model says the free
    past tcache reaches a fastbin, which is expected behavior - no problem.
    """
    report = {"overflow": {"bin_links": False}, "glibc": "2.31"}
    problems = []
    profile = Profile("2.31", fastbins=True)
    _overflow(report, profile, problems)
    # No problem expected: fastbins on + bin_links=False = expected model behavior
    assert len(problems) == 0


def test_overflow_error():
    """_overflow: error case."""
    report = {"overflow": {"error": "bad bin"}, "glibc": "2.31"}
    problems = []
    profile = Profile("2.31", fastbins=True)
    _overflow(report, profile, problems)
    assert len(problems) == 1
    assert "overflow: bad bin" in problems[0]


def test_compare_with_model_basic():
    """compare_with_model: returns list (possibly empty)."""
    report = {
        "glibc": "2.31",
        "sizes": {"0x50": {"chunk": 0x50}},
        "tcache": {"key_is_zero": False},
        "limit": {"limit": 7, "message": ""},
        "overflow": {"bin_links": True, "bin": "a bin"},
        "boundary": {},
        "safe_linking": {},
        "unsorted": {"bk_outside_heap": True},
        "split": {"same": False},
        "double_free": {"aborted": True},
    }
    problems = compare_with_model(report)
    assert isinstance(problems, list)


def test_compare_with_model_with_errors():
    """compare_with_model: reports errors from checks."""
    report = {
        "glibc": "2.31",
        "sizes": {"0x50": {"error": "corrupt"}},
        "tcache": {"error": "key check failed"},
        "limit": {"error": "out of range"},
        "overflow": {"error": "index out of range"},
        "boundary": {"error": "corrupt"},
        "safe_linking": {"error": "corrupt"},
        "unsorted": {"bk_outside_heap": False},
        "split": {"same": True, "remainder_fd": True, "remainder_bk": True},
        "double_free": {"aborted": False},
    }
    problems = compare_with_model(report)
    assert len(problems) > 0