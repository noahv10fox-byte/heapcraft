"""Tests for the glibc heap model."""

import pytest

from heapcraft.allocator import (
    PROFILES,
    DoubleFree,
    Heap,
    HeapError,
    chunk_size,
    p64,
    u64,
)


def address(heap, rid):
    return heap.by_rid[rid].addr


def test_chunk_size_rounds_up():
    assert chunk_size(1) == 0x20
    assert chunk_size(0x18) == 0x20
    assert chunk_size(0x19) == 0x30
    assert chunk_size(0x48) == 0x50


def test_chunk_size_rejects_zero():
    with pytest.raises(HeapError):
        chunk_size(0)


def test_tcache_is_lifo():
    heap = Heap(PROFILES["2.31"])
    a, b, c = (heap.malloc(0x48) for _ in range(3))
    addresses = [address(heap, rid) for rid in (a, b, c)]
    for rid in (a, b, c):
        heap.free(rid)
    assert address(heap, heap.malloc(0x48)) == addresses[2]
    assert address(heap, heap.malloc(0x48)) == addresses[1]
    assert address(heap, heap.malloc(0x48)) == addresses[0]


def test_tcache_keeps_seven_entries():
    heap = Heap(PROFILES["2.31"])
    rids = [heap.malloc(0x70) for _ in range(8)]
    for rid in rids:
        heap.free(rid)
    size = chunk_size(0x70)
    assert heap.tcache_count[size] == 7
    assert heap.fast.get(size) is not None  # the eighth went to a fastbin
    assert heap.by_rid[rids[-1]].where == "fastbin"


def test_fastbin_is_lifo():
    heap = Heap(PROFILES["2.31"])
    rids = [heap.malloc(0x70) for _ in range(9)]
    for rid in rids:
        heap.free(rid)
    first = heap.by_rid[rids[-1]].addr
    size = chunk_size(0x70)
    assert heap.fast[size] == first


def test_243_keeps_more_in_tcache_and_has_no_fastbins():
    heap = Heap(PROFILES["2.43"])
    rids = [heap.malloc(0x70) for _ in range(17)]
    for rid in rids:
        heap.free(rid)
    size = chunk_size(0x70)
    assert heap.tcache_count[size] == 16
    assert not heap.fast
    # the seventeenth free goes past tcache, and there is no fastbin for it
    assert heap.by_rid[rids[-1]].where == "unsorted"


def test_safe_linking_hides_the_next_pointer():
    heap = Heap(PROFILES["2.35"])
    a, b = heap.malloc(0x48), heap.malloc(0x48)
    heap.free(a)
    heap.free(b)
    chunk_b = heap.by_rid[b]
    address_a, address_b = address(heap, a), address(heap, b)
    stored = u64(chunk_b.user[0:8])
    assert stored != address_a
    assert heap._decode(chunk_b.addr, stored) == address_a
    assert address(heap, heap.malloc(0x48)) == address_b
    assert address(heap, heap.malloc(0x48)) == address_a


def test_safe_linking_round_trip():
    heap = Heap(PROFILES["2.35"])
    chunk = heap.by_rid[heap.malloc(0x48)]
    encoded = heap.link_value(chunk.addr, 0xDEADBEEF)
    assert heap._decode(chunk.addr, encoded) == 0xDEADBEEF


def test_double_free_blocked_by_the_key():
    heap = Heap(PROFILES["2.31"])
    a = heap.malloc(0x48)
    heap.free(a)
    with pytest.raises(DoubleFree):
        heap.free(a)


def test_double_free_allowed_without_the_key():
    heap = Heap(PROFILES["2.27"])
    a = heap.malloc(0x48)
    heap.free(a)
    heap.free(a)
    size = chunk_size(0x48)
    assert heap.tcache_count[size] == 2
    assert address(heap, heap.malloc(0x48)) == address(heap, a)
    assert address(heap, heap.malloc(0x48)) == address(heap, a)


def test_clearing_the_key_allows_a_double_free():
    heap = Heap(PROFILES["2.31"])
    a = heap.malloc(0x48)
    heap.free(a)
    heap.edit(a, b"\x00" * 8, 8)  # use-after-free write
    heap.free(a)
    assert address(heap, heap.malloc(0x48)) == address(heap, a)
    assert address(heap, heap.malloc(0x48)) == address(heap, a)


def test_unsorted_bin_points_at_the_arena():
    heap = Heap(PROFILES["2.31"])
    big = heap.malloc(0x500)
    heap.free(big)
    chunk = heap.by_rid[big]
    assert chunk.where == "unsorted"
    assert u64(chunk.user[0:8]) == heap.arena
    assert u64(chunk.user[8:16]) == heap.arena


def test_unsorted_chunk_is_reused():
    heap = Heap(PROFILES["2.31"])
    first = heap.malloc(0x500)
    address = heap.by_rid[first].addr
    heap.free(first)
    second = heap.malloc(0x500)
    assert heap.by_rid[second].addr == address


def test_unsorted_chunk_is_split():
    heap = Heap(PROFILES["2.31"])
    big = heap.malloc(0x500)
    address = heap.by_rid[big].addr
    heap.free(big)
    small = heap.malloc(0x100)
    assert heap.by_rid[small].addr == address
    assert heap.unsorted, "the remainder must go back to the unsorted bin"


def test_edit_on_a_freed_chunk_works():
    heap = Heap(PROFILES["2.31"])
    a = heap.malloc(0x48)
    heap.free(a)
    heap.edit(a, p64(0x41414141), 0)  # use after free
    assert u64(heap.by_rid[a].user[0:8]) == 0x41414141


def test_free_unknown_raises():
    heap = Heap()
    with pytest.raises(HeapError):
        heap.free(7)


def test_malloc_rejects_huge_requests():
    heap = Heap()
    with pytest.raises(HeapError):
        heap.malloc(0x200000)


def test_active_allocation_does_not_use_a_bin():
    heap = Heap(PROFILES["2.31"])
    a = heap.malloc(0x48)
    b = heap.malloc(0x48)
    assert heap.by_rid[a].addr != heap.by_rid[b].addr
    assert heap.by_rid[a].in_use and heap.by_rid[b].in_use


def test_snapshot_lists_live_chunks():
    heap = Heap(PROFILES["2.31"])
    a = heap.malloc(0x48)
    snapshot = heap.snapshot()
    assert snapshot["profile"] == "2.31"
    assert [entry["id"] for entry in snapshot["live"]] == [a]


def test_profile_describe():
    from heapcraft.allocator import Profile

    p = Profile("2.31", key_check=True, safe_linking=False)
    desc = p.describe()
    assert "2.31" in desc
    assert "key check on" in desc


def test_unsorted_leaks():
    from heapcraft.allocator import PROFILES, Heap

    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x500)
    h.free(r)
    leaks = h.unsorted_leaks()
    assert len(leaks) == 1
    assert leaks[0]["points_to"] == "arena"
    assert "fd" in leaks[0]


def test_profile_describe_fastbins_removed():
    from heapcraft.allocator import Profile

    p = Profile("2.43", fastbins=False, fast_max=0)
    desc = p.describe()
    assert "removed" in desc


def test_unsorted_leaks_empty():
    from heapcraft.allocator import PROFILES, Heap

    h = Heap(PROFILES["2.31"])
    assert h.unsorted_leaks() == []


def test_edit_negative_offset_raises():
    from heapcraft.allocator import Heap, HeapError

    h = Heap()
    a = h.malloc(0x40)
    import pytest

    with pytest.raises(HeapError):
        h.edit(a, b"x", offset=-1)


def test_malloc_source_reports_tcache_after_free():
    from heapcraft.allocator import PROFILES, Heap

    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x48)
    h.free(a)
    b = h.malloc(0x48)
    assert h.by_rid[b].source == "tcache"


def test_malloc_source_reports_top_for_first_alloc():
    from heapcraft.allocator import Heap

    h = Heap()
    a = h.malloc(0x48)
    assert h.by_rid[a].source == "top"


def test_malloc_source_reports_unsorted_for_large_chunk():
    from heapcraft.allocator import Heap

    h = Heap()
    a = h.malloc(0x500)
    h.free(a)
    b = h.malloc(0x500)
    assert h.by_rid[b].source == "unsorted"


def test_snapshot_includes_source():
    from heapcraft.allocator import Heap

    h = Heap()
    h.malloc(0x48)
    snap = h.snapshot()
    assert snap["live"][0]["source"] == "top"


def test_chunk_size_limit_sizes():
    import pytest

    from heapcraft.allocator import HeapError, chunk_size

    assert chunk_size(1) == 0x20
    assert chunk_size(0x408) >= 0x410
    with pytest.raises(HeapError):
        chunk_size(0)


def test_edit_value_larger_than_chunk_extends_user_area():
    from heapcraft.allocator import Heap

    h = Heap()
    a = h.malloc(0x8)
    h.free(a)
    h.edit(a, b"\x41" * 0x40, 0)
    assert len(h.by_rid[a].user) >= 0x40


def test_single_chunk_arena_top_allocation():
    from heapcraft.allocator import Heap

    h = Heap()
    a = h.malloc(0x100)
    assert h.by_rid[a].source == "top"
    assert h.top > h.base


def test_alloc_after_chunk_already_in_bin():
    from heapcraft.allocator import PROFILES, Heap

    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x48)
    h.free(a)
    # chunk 'a' is now in tcache; allocating same size reuses it
    b = h.malloc(0x48)
    assert h.by_rid[b].addr == h.by_rid[a].addr
    assert h.by_rid[b].source == "tcache"


def test_snapshot_reports_tcache_state():
    from heapcraft.allocator import PROFILES, Heap

    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x48)
    h.free(a)
    snap = h.snapshot()
    state = snap["tcache_state"]["0x50"]
    assert state["count"] == 1
    assert state["capacity"] == 7
    assert state["space_left"] == 6
    assert state["head"].startswith("0x")


def test_snapshot_tcache_full_space_left_zero():
    from heapcraft.allocator import PROFILES, Heap

    h = Heap(PROFILES["2.31"])
    rids = [h.malloc(0x48) for _ in range(7)]
    for rid in rids:
        h.free(rid)
    snap = h.snapshot()
    state = snap["tcache_state"]["0x50"]
    assert state["count"] == 7
    assert state["space_left"] == 0


def test_snapshot_large_chunk_no_tcache_state():
    from heapcraft.allocator import PROFILES, Heap

    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x500)
    h.free(a)
    snap = h.snapshot()
    # large chunk goes to unsorted, not tcache
    assert "0x510" not in snap.get("tcache_state", {})
    assert snap["unsorted"]


def test_snapshot_one_request_shape():
    from heapcraft.allocator import PROFILES, Heap

    h = Heap(PROFILES["2.31"])
    h.malloc(0x20)
    snap = h.snapshot()
    assert snap["schema_version"] == 1
    assert isinstance(snap["tcache_state"], dict)
