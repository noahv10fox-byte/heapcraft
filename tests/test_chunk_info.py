from heapcraft.allocator import PROFILES, Heap


def test_chunk_info_unknown():
    h = Heap(PROFILES["2.31"])
    assert h.chunk_info(0xDEAD) is None


def test_chunk_info_after_malloc():
    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x48)
    chunk = h.by_rid[r]
    info = h.chunk_info(chunk.addr)
    assert info is not None
    assert info["addr"] == f"0x{chunk.addr:x}"
    assert info["size"] == 0x50
    assert info["where"] == "user"
    assert info["in_use"] is True
    assert info["rid"] == r


def test_chunk_info_after_free():
    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x500)  # goes to unsorted on free (size > tcache max 0x410)
    chunk = h.by_rid[r]
    h.free(r)
    info = h.chunk_info(chunk.addr)
    assert info is not None
    assert info["in_use"] is False
    assert info["where"] == "unsorted"


def test_snapshot_chunks_list():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x48)
    b = h.malloc(0x48)
    snap = h.snapshot()
    assert "chunks" in snap
    addrs = [c["addr"] for c in snap["chunks"]]
    assert f"0x{h.by_rid[a].addr:x}" in addrs
    assert f"0x{h.by_rid[b].addr:x}" in addrs


def test_snapshot_chunks_empty():
    h = Heap(PROFILES["2.31"])
    assert h.snapshot()["chunks"] == []


def test_chunks_after_tcache_full():
    h = Heap(PROFILES["2.31"])
    rs = [h.malloc(0x48) for _ in range(8)]
    for r in rs:
        h.free(r)
    # tcache full -> rest go to fastbin/unsorted depending on profile
    snap = h.snapshot()
    assert isinstance(snap["chunks"], list)
    assert len(snap["chunks"]) >= 8


def test_chunk_info_boundary_minimum_size():
    h = Heap(PROFILES["2.31"])
    r = h.malloc(1)
    info = h.chunk_info(h.by_rid[r].addr)
    assert info["size"] == 0x20


def test_chunk_info_large_request():
    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x1000)
    info = h.chunk_info(h.by_rid[r].addr)
    assert info["size"] == 0x1010
