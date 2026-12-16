from heapcraft.allocator import PROFILES, Heap


def test_tcache_chain_empty_when_no_tcache():
    h = Heap(PROFILES["2.31"])
    assert h.tcache_chain(0x20) == []


def test_tcache_chain_shows_lifo_order():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x20)
    b = h.malloc(0x20)
    c = h.malloc(0x20)
    h.free(a)
    h.free(b)
    h.free(c)
    # tcache is LIFO: c, b, a
    chain = h.tcache_chain(0x20)
    addrs = [h.by_rid[r].addr for r in (c, b, a)]
    assert chain == addrs


def test_tcache_chain_accepts_chunk_size():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x20)
    h.free(a)
    # 0x20 request -> 0x30 chunk size
    assert h.tcache_chain(0x30) == h.tcache_chain(0x20)
    assert len(h.tcache_chain(0x30)) == 1


def test_tcache_chain_respects_capacity():
    h = Heap(PROFILES["2.31"])
    rids = [h.malloc(0x20) for _ in range(10)]
    for r in rids:
        h.free(r)
    # tcache holds 7, the rest go to fastbin/unsorted
    assert len(h.tcache_chain(0x20)) == 7


def test_tcache_chain_empty_above_tcache_max():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x500)
    h.free(a)
    assert h.tcache_chain(0x500) == []


def test_tcache_chain_bad_size_returns_empty():
    h = Heap(PROFILES["2.31"])
    assert h.tcache_chain(-1) == []
    assert h.tcache_chain(0) == []


def test_tcache_chain_safe_linking_decodes():
    h = Heap(PROFILES["2.35"])
    a = h.malloc(0x20)
    b = h.malloc(0x20)
    h.free(a)
    h.free(b)
    chain = h.tcache_chain(0x20)
    addrs = [h.by_rid[r].addr for r in (b, a)]
    assert chain == addrs


def test_tcache_chain_stops_on_cycle():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x20)
    h.free(a)
    chunk = h.by_rid[a]
    # corrupt fd to point to itself
    chunk.user[0:8] = chunk.addr.to_bytes(8, "little")
    chain = h.tcache_chain(0x20)
    assert chain == [chunk.addr]


def test_snapshot_includes_tcache_chains():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x20)
    h.free(a)
    snap = h.snapshot()
    assert "tcache_chains" in snap
    assert snap["tcache_chains"] != {}
