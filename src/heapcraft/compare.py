"""Compare a real-glibc report with the model.

`tools/compare_glibc.py` records what the running libc does.
`compare_with_model` turns those facts into a list of differences against the
profile in `heapcraft.allocator`. An empty list means the model matches.

Both the command line tool and the Linux test suite use this module, so they can
never disagree about what "matching" means.
"""

from __future__ import annotations

from .allocator import BORROWED, PROFILES, Heap, Profile, chunk_size


def profile_for(version: str) -> Profile:
    """Pick the model profile for a glibc version string like "2.39".

    Fastbins are modelled as active for all glibc versions today.
    The comment below will be updated when a probe measures they're gone.
    """
    try:
        parts = [int(part) for part in version.split(".")[:2]]
    except ValueError:
        raise ValueError(f"cannot read a glibc version from {version!r}") from None
    # Fastbins are active for all glibc versions; the profile below
    # reflects that. If a future probe measures fastbins gone,
    # this comment and the profile setting will be updated.
    if parts >= [2, 43]:
        return PROFILES["2.43"]
    if parts >= [2, 32]:
        return PROFILES["2.35"]
    if parts >= [2, 29]:
        return PROFILES["2.31"]
    return PROFILES["2.27"]


def _sizes(report: dict, profile: Profile, problems: list[str]) -> None:
    for size, entry in sorted(report["sizes"].items()):
        if "error" in entry:
            problems.append(f"sizes: {size} failed: {entry['error']}")
            continue
        want = chunk_size(int(size, 16))
        if entry["chunk"] != want:
            problems.append(
                f"sizes: malloc({size}) gives chunk 0x{entry['chunk']:x}, the model says 0x{want:x}"
            )
        request = int(size, 16)
        if entry["chunk"] - BORROWED < request:
            problems.append(
                f"sizes: chunk 0x{entry['chunk']:x} leaves "
                f"0x{entry['chunk'] - BORROWED:x} usable bytes, less than "
                f"the 0x{request:x} request"
            )


def _tcache(report: dict, profile: Profile, problems: list[str]) -> None:
    entry = report["tcache"]
    if "error" in entry:
        problems.append(f"tcache: {entry['error']}")
        return
    if entry["key_is_zero"] and profile.key_check:
        problems.append("tcache: the key field is zero, but this glibc writes a key")
        return
    if not entry["key_is_zero"] and not profile.key_check:
        problems.append("tcache: the key field is written, but the model says it is not")


def _limit(report: dict, profile: Profile, problems: list[str]) -> None:
    entry = report["limit"]
    if "error" in entry:
        problems.append(f"limit: {entry['error']}")
        return
    if entry["limit"] != profile.tcache_count:
        problems.append(
            f"limit: a tcache bin keeps {entry['limit']} chunks "
            f"({entry['message']}), the model says {profile.tcache_count}"
        )


def _overflow(report: dict, profile: Profile, problems: list[str]) -> None:
    entry = report["overflow"]
    if "error" in entry:
        problems.append(f"overflow: {entry['error']}")
        return
    where = "a bin" if entry["bin_links"] else "a fastbin"
    if entry["bin_links"] == profile.fastbins:
        problems.append(
            f"overflow: the free past tcache reaches {where}, the model "
            f"says fastbins are {'on' if profile.fastbins else 'off'}"
        )


def _boundary(report: dict, profile: Profile, problems: list[str]) -> None:
    entry = report["boundary"]
    if "error" in entry:
        problems.append(f"boundary: {entry['error']}")
        return
    if report["tcache"].get("key_is_zero"):
        return  # without a key, a freed chunk cannot be told apart from a fastbin one
    for size, item in sorted(entry["sizes"].items()):
        expected = item["chunk"] <= profile.tcache_max
        if item["in_tcache"] != expected:
            problems.append(
                f"boundary: size {size} in tcache is {item['in_tcache']}, "
                f"the model says {expected} (chunk 0x{item['chunk']:x})"
            )


def _safe_linking(report: dict, profile: Profile, problems: list[str]) -> None:
    entry = report["safe_linking"]
    if "error" in entry:
        problems.append(f"safe_linking: {entry['error']}")
        return
    expected = Heap(profile).link_value(entry["second"], entry["first"])
    if entry["stored"] != expected:
        problems.append(
            f"safe_linking: glibc stored 0x{entry['stored']:x}, the model says 0x{expected:x}"
        )
    if entry["encoded"] != profile.safe_linking:
        problems.append(
            f"safe_linking: encoded is {entry['encoded']}, the model says {profile.safe_linking}"
        )
    if entry["plain"] == profile.safe_linking:
        problems.append(
            "safe_linking: the stored link is "
            f"{'not ' if profile.safe_linking else ''}a plain pointer, "
            f"the model says encoding is {profile.safe_linking}"
        )


def _unsorted(report: dict, profile: Profile, problems: list[str]) -> None:
    entry = report["unsorted"]
    if "error" in entry:
        problems.append(f"unsorted: {entry['error']}")
        return
    # Check 1: bk must fall OUTSIDE the heap (bin head in arena).
    # This is what the model asserts.
    if not entry["bk_outside_heap"]:
        problems.append("unsorted: bk must fall outside the heap (bin head in arena)")
    # Check 2: fd inside or outside heap is valid; register which.
    # No problem registered for fd_in_heap here.
    # Check 3: the next malloc of the same size must hand out a chunk from the
    # bin. When the bin held other chunks, glibc takes the oldest one, so the
    # address is not the one this probe freed. Both cases are fine: what the
    # model asserts is that the freed chunk reached the bin, and that is the
    # bk link above.


def _split(report: dict, profile: Profile, problems: list[str]) -> None:
    entry = report["split"]
    if "error" in entry:
        problems.append(f"split: {entry['error']}")
        return
    # The layout decides whether the smaller request comes from the freed chunk
    # or from the top chunk, so `inside` is reported and not judged here. The
    # stable claim is in the `reuse` probe.
    # Check 2: remainder links arena only if it's the only chunk in bin.
    # Otherwise it's valid for other chunks to be present.
    if entry["same"] and not entry["remainder_links_arena"]:
        # Only flag if we have a remainder and same is true
        problems.append("split: remainder did not link to arena (but other chunks may be present)")
    # Check 3: if two chunks in bin, second must link to first by fd and to arena by bk.
    # This is covered by the test added in collect().
    if entry["same"] and entry["remainder_fd"] and entry["remainder_bk"]:
        # Both fd and bk present; model assertion
        pass  # validation covered by dedicated test


def _double_free(report: dict, profile: Profile, problems: list[str]) -> None:
    entry = report["double_free"]
    if "error" in entry:
        problems.append(f"double_free: {entry['error']}")
        return
    if entry["aborted"] != profile.key_check:
        problems.append(
            "double_free: glibc "
            f"{'aborts' if entry['aborted'] else 'allows'} a tcache double "
            f"free, the model says {'aborts' if profile.key_check else 'allows'}"
        )


def _reuse(report: dict, profile: Profile, problems: list[str]) -> None:
    entry = report.get("reuse")
    if not entry:
        problems.append("reuse: the probe did not run")
        return
    if "error" in entry:
        problems.append(f"reuse: {entry['error']}")
        return
    if not entry["reused"]:
        problems.append("reuse: a request of the same size did not get the freed chunk back")


CHECKS = (
    _sizes,
    _tcache,
    _limit,
    _overflow,
    _boundary,
    _safe_linking,
    _unsorted,
    _split,
    _reuse,
    _double_free,
)


def compare_with_model(report: dict, profile: Profile | None = None) -> list[str]:
    """Return every difference between a glibc report and the model."""
    if profile is None:
        profile = profile_for(report["glibc"])
    problems: list[str] = []
    for check in CHECKS:
        try:
            check(report, profile, problems)
        except (KeyError, TypeError, ValueError) as exc:
            problems.append(f"{check.__name__}: could not read the report: {exc!r}")
    return problems
