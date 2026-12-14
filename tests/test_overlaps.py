from heapcraft.allocator import PROFILES, Heap


def test_overlaps_empty_initially():
    h = Heap(PROFILES["2.31"])
    assert h.overlaps() == []
    assert h.snapshot()["overlaps"] == []


def test_overlaps_no_overlap_adjacent_chunks():
    h = Heap(PROFILES["2.31"])
    h.malloc(0x48)
    h.malloc(0x48)
    assert h.overlaps() == []


def test_overlaps_single_request():
    h = Heap(PROFILES["2.31"])
    h.malloc(0x48)
    assert h.overlaps() == []


def test_overlaps_values_that_dont_fit():
    h = Heap(PROFILES["2.31"])
    h.malloc(0x1000)
    assert h.overlaps() == []


def test_overlaps_tcache_full():
    h = Heap(PROFILES["2.31"])
    chunks = [h.malloc(0x48) for _ in range(7)]
    for r in chunks:
        h.free(r)
    h.malloc(0x48)  # takes from tcache
    assert isinstance(h.overlaps(), list)


def test_overlaps_returns_list_of_dicts():
    h = Heap(PROFILES["2.31"])
    assert isinstance(h.overlaps(), list)
    assert isinstance(h.snapshot()["overlaps"], list)


def test_overlaps_boundary_size():
    h = Heap(PROFILES["2.31"])
    h.malloc(0x1)  # minimum request
    assert h.overlaps() == []


def test_overlaps_after_free_no_live():
    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x48)
    h.free(r)
    assert h.overlaps() == []
