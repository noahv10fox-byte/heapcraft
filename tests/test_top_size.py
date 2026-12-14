from heapcraft.allocator import PROFILES, Heap


def test_top_size_initial():
    h = Heap(PROFILES["2.31"])
    snap = h.snapshot()
    assert snap["top_size"] == 0x21000
    assert isinstance(snap["top_size"], int)


def test_top_size_decreases_after_malloc():
    h = Heap(PROFILES["2.31"])
    before = h.snapshot()["top_size"]
    h.malloc(0x48)
    after = h.snapshot()["top_size"]
    assert after == before - 0x50


def test_top_size_single_request():
    h = Heap(PROFILES["2.31"])
    h.malloc(0x18)
    assert h.snapshot()["top_size"] == 0x21000 - 0x20


def test_top_size_tcache_full_does_not_change_top():
    h = Heap(PROFILES["2.31"])
    chunks = [h.malloc(0x48) for _ in range(7)]
    top_after_allocs = h.snapshot()["top_size"]
    for r in chunks:
        h.free(r)
    # malloc from tcache should not move top
    h.malloc(0x48)
    assert h.snapshot()["top_size"] == top_after_allocs


def test_top_size_boundary_minimum():
    h = Heap(PROFILES["2.31"])
    h.malloc(1)
    assert h.snapshot()["top_size"] == 0x21000 - 0x20


def test_top_size_large_request():
    h = Heap(PROFILES["2.31"])
    h.malloc(0x1000)
    assert h.snapshot()["top_size"] == 0x21000 - 0x1010


def test_top_size_custom_arena_size():
    h = Heap(PROFILES["2.31"], arena_size=0x1000)
    assert h.snapshot()["top_size"] == 0x1000
    h.malloc(0x48)
    assert h.snapshot()["top_size"] == 0x1000 - 0x50


def test_top_size_not_negative():
    h = Heap(PROFILES["2.31"], arena_size=0x20)
    h.malloc(0x18)
    assert h.snapshot()["top_size"] == 0
