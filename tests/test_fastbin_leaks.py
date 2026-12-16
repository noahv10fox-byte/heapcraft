from heapcraft.allocator import PROFILES, Heap


def test_fastbin_leaks_empty():
    h = Heap(PROFILES["2.31"])
    assert h.fastbin_leaks(0x20) == []


def test_fastbin_leaks_returns_stored_and_decoded():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x20)
    b = h.malloc(0x20)
    fillers = [h.malloc(0x20) for _ in range(7)]
    for r in fillers:
        h.free(r)
    h.free(a)
    h.free(b)
    leaks = h.fastbin_leaks(0x20)
    assert len(leaks) == 2
    assert leaks[0]["chunk"] == h.by_rid[b].addr
    assert leaks[0]["decoded"] == h.by_rid[a].addr
    assert leaks[0]["points_to"] == "heap"


def test_fastbin_leaks_snapshot_field():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x20)
    fillers = [h.malloc(0x20) for _ in range(7)]
    for r in fillers:
        h.free(r)
    h.free(a)
    snap = h.snapshot()
    assert "fastbin_leaks" in snap
    assert "0x30" in snap["fastbin_leaks"]
    assert snap["fastbin_leaks"]["0x30"][0]["chunk"] == hex(h.by_rid[a].addr)


def test_fastbin_leaks_empty_snapshot_when_no_fastbins():
    h = Heap(PROFILES["2.31"])
    snap = h.snapshot()
    assert snap["fastbin_leaks"] == {}


def test_fastbin_leaks_bad_size_returns_empty():
    h = Heap(PROFILES["2.31"])
    assert h.fastbin_leaks(-1) == []
    assert h.fastbin_leaks(0x100) == []
