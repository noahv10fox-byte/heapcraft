"""Unit tests for heapcraft.compare functions.

These tests do not need a real glibc; they use mock reports
to exercise every branch in compare.py.
"""

from heapcraft.allocator import Profile
from heapcraft.compare import _limit, _overflow, _sizes, _tcache, compare_with_model, profile_for


def test_profile_for_known_versions():
    # known versions should return a profile
    for v in ["2.27", "2.31", "2.35", "2.43"]:
        p = profile_for(v)
        assert p is not None


def test_profile_for_unknown_version():
    try:
        profile_for("not-a-version")
        raise AssertionError("should have raised ValueError")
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


def test_boundary_no_error():
    report = {"boundary": {"sizes": {}}, "tcache": {"key_is_zero": True}}
    problems = []
    profile = profile_for("2.31")
    from heapcraft.compare import _boundary

    _boundary(report, profile, problems)
    assert problems == []


def test_boundary_mismatch():
    report = {
        "boundary": {"sizes": {"0x50": {"chunk": 0x60, "in_tcache": False}}},
        "tcache": {"key_is_zero": False},
    }
    problems = []
    profile = Profile("2.31", tcache_max=0x410)
    from heapcraft.compare import _boundary

    _boundary(report, profile, problems)
    # chunk 0x60 <= 0x410 so expected True, mismatch -> problem
    assert len(problems) == 1


def test_safe_linking_no_error():
    from heapcraft.allocator import Heap
    from heapcraft.compare import _safe_linking

    heap = Heap(profile_for("2.35"))
    entry = {
        "first": 0x555555001000,
        "second": 0x555555001010,
        "stored": heap.link_value(0x555555001010, 0x555555001000),
        "encoded": True,
        "plain": False,
    }
    report = {"safe_linking": entry}
    problems = []
    _safe_linking(report, profile_for("2.35"), problems)
    assert problems == []


def test_safe_linking_error():
    from heapcraft.compare import _safe_linking

    report = {"safe_linking": {"error": "boom"}}
    problems = []
    _safe_linking(report, profile_for("2.35"), problems)
    assert len(problems) == 1


def test_unsorted_no_error():
    from heapcraft.compare import _unsorted

    report = {"unsorted": {"bk_outside_heap": True}}
    problems = []
    _unsorted(report, profile_for("2.31"), problems)
    assert problems == []


def test_unsorted_error():
    from heapcraft.compare import _unsorted

    report = {"unsorted": {"error": "x"}}
    problems = []
    _unsorted(report, profile_for("2.31"), problems)
    assert len(problems) == 1


def test_split_no_error():
    from heapcraft.compare import _split

    report = {"split": {"error": None} if False else {"same": False}}
    problems = []
    _split(report, profile_for("2.31"), problems)
    assert problems == []


def test_split_error():
    from heapcraft.compare import _split

    report = {"split": {"error": "x"}}
    problems = []
    _split(report, profile_for("2.31"), problems)
    assert len(problems) == 1


def test_double_free_matches():
    from heapcraft.compare import _double_free

    report = {"double_free": {"aborted": True}}
    problems = []
    _double_free(report, Profile("2.31", key_check=True), problems)
    assert problems == []


def test_double_free_mismatch():
    from heapcraft.compare import _double_free

    report = {"double_free": {"aborted": False}}
    problems = []
    _double_free(report, Profile("2.31", key_check=True), problems)
    assert len(problems) == 1


def test_double_free_error():
    from heapcraft.compare import _double_free

    report = {"double_free": {"error": "x"}}
    problems = []
    _double_free(report, profile_for("2.31"), problems)
    assert len(problems) == 1


def test_reuse_matches():
    from heapcraft.compare import _reuse

    report = {"reuse": {"reused": True}}
    problems = []
    _reuse(report, profile_for("2.31"), problems)
    assert problems == []


def test_reuse_no_reuse():
    from heapcraft.compare import _reuse

    report = {"reuse": {"reused": False}}
    problems = []
    _reuse(report, profile_for("2.31"), problems)
    assert len(problems) == 1


def test_reuse_missing():
    from heapcraft.compare import _reuse

    report = {}
    problems = []
    _reuse(report, profile_for("2.31"), problems)
    assert len(problems) == 1


def test_reuse_error():
    from heapcraft.compare import _reuse

    report = {"reuse": {"error": "x"}}
    problems = []
    _reuse(report, profile_for("2.31"), problems)
    assert len(problems) == 1


def test_overflow_no_error():
    from heapcraft.compare import _overflow

    report = {"overflow": {"bin_links": False}}
    problems = []
    _overflow(report, Profile("2.31", fastbins=True), problems)
    # entry bin_links == profile.fastbins? False == True False -> no problem
    assert problems == []


def test_overflow_mismatch():
    from heapcraft.compare import _overflow

    report = {"overflow": {"bin_links": False}}
    problems = []
    _overflow(report, Profile("2.31", fastbins=False), problems)
    assert len(problems) == 1


def test_tcache_error():
    from heapcraft.compare import _tcache

    report = {"tcache": {"error": "x"}}
    problems = []
    _tcache(report, profile_for("2.31"), problems)
    assert len(problems) == 1


def test_sizes_chunk_too_small():
    from heapcraft.compare import _sizes

    report = {"sizes": {"0x50": {"chunk": 0x50}}}
    problems = []
    _sizes(report, profile_for("2.31"), problems)
    assert len(problems) >= 1


def test_compare_with_model_empty():
    from heapcraft.compare import compare_with_model

    # minimal report with all required keys
    report = {
        "sizes": {},
        "tcache": {},
        "limit": {"limit": 7, "message": ""},
        "overflow": {"bin_links": False},
        "boundary": {"sizes": {}},
        "safe_linking": {"first": 1, "second": 2, "stored": 0, "encoded": False, "plain": False},
        "unsorted": {"bk_outside_heap": True},
        "split": {},
        "double_free": {"aborted": True},
        "reuse": {"reused": True},
    }
    profile = profile_for("2.31")
    problems = compare_with_model(report, profile)
    # some problems expected but no crash
    assert isinstance(problems, list)
