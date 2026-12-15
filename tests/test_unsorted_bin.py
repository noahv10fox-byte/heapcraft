from heapcraft.allocator import PROFILES, Heap


def test_unsorted_bin_empty():
    h = Heap(PROFILES["2.31"])
    assert h.unsorted_bin() == []


def test_unsorted_bin_lists_chunks_in_order():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x500)
    b = h.malloc(0x500)
    h.malloc(0x20)  # guard
    h.free(a)
    h.free(b)
    # b was merged backward into a
    ub = h.unsorted_bin()
    assert len(ub) == 1
    assert ub[0]["addr"] == f"0x{h.by_rid[a].addr:x}"
    assert ub[0]["size"] == h.by_rid[a].size


def test_unsorted_bin_two_separate_chunks():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x500)
    h.malloc(0x20)
    b = h.malloc(0x500)
    h.malloc(0x20)
    h.free(a)
    h.free(b)
    ub = h.unsorted_bin()
    assert len(ub) == 2
    assert ub[0]["addr"] == f"0x{h.by_rid[a].addr:x}"
    assert ub[1]["addr"] == f"0x{h.by_rid[b].addr:x}"


def test_unsorted_bin_snapshot_field():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x500)
    h.malloc(0x20)
    h.free(a)
    snap = h.snapshot()
    assert snap["schema_version"] == 1
    assert snap["unsorted_bin"] == [{"addr": f"0x{h.by_rid[a].addr:x}", "size": h.by_rid[a].size}]


def test_unsorted_bin_after_tcache_not_listed():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x20)
    h.free(a)
    assert h.unsorted_bin() == []


def test_unsorted_bin_single_large_request():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x1000)
    h.malloc(0x20)
    h.free(a)
    ub = h.unsorted_bin()
    assert len(ub) == 1
    assert ub[0]["size"] == h.by_rid[a].size
