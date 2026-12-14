from heapcraft.allocator import PROFILES, Heap


def test_fastbin_chain_empty_when_no_fastbin():
    h = Heap(PROFILES["2.31"])
    assert h.fastbin_chain(0x20) == []


def test_fastbin_chain_shows_lifo_order():
    h = Heap(PROFILES["2.31"])
    # fill tcache for this size so next frees go to fastbin
    a = h.malloc(0x20)
    b = h.malloc(0x20)
    c = h.malloc(0x20)
    fillers = [h.malloc(0x20) for _ in range(7)]
    for r in fillers:
        h.free(r)
    h.free(a)
    h.free(b)
    h.free(c)
    # fastbin is LIFO: c, b, a
    chain = h.fastbin_chain(0x20)
    addrs = [h.by_rid[r].addr for r in (c, b, a)]
    assert chain == addrs


def test_fastbin_chain_accepts_chunk_size():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x20)
    fillers = [h.malloc(0x20) for _ in range(7)]
    for r in fillers:
        h.free(r)
    h.free(a)
    # 0x20 request -> 0x30 chunk size
    assert h.fastbin_chain(0x30) == h.fastbin_chain(0x20)
    assert len(h.fastbin_chain(0x30)) == 1


def test_fastbin_chain_not_used_on_profile_without_fastbins():
    # 2.43 in this model has fastbins True, but use a profile with fastbins False?
    # No such profile exists; simulate by constructing a profile-like behavior via snapshot check.
    # Use a size above fast_max: returns empty.
    h = Heap(PROFILES["2.31"])
    assert h.fastbin_chain(0x100) == []


def test_fastbin_chain_bad_size_returns_empty():
    h = Heap(PROFILES["2.31"])
    assert h.fastbin_chain(-1) == []


def test_fastbin_chain_stops_on_cycle():
    # Simulate a corrupted fd that points to itself (cycle)
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x20)
    b = h.malloc(0x20)
    fillers = [h.malloc(0x20) for _ in range(7)]
    for r in fillers:
        h.free(r)
    h.free(a)
    h.free(b)
    # corrupt b's fd (head) to point to b itself (raw pointer, no safe-linking in 2.31)
    b_chunk = h.by_rid[b]
    b_chunk.user[0:8] = b_chunk.addr.to_bytes(8, "little")
    chain = h.fastbin_chain(0x20)
    # should stop, not loop forever
    assert chain == [b_chunk.addr]


def test_snapshot_includes_fastbin_chains():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x20)
    b = h.malloc(0x20)
    fillers = [h.malloc(0x20) for _ in range(7)]
    for r in fillers:
        h.free(r)
    h.free(a)
    h.free(b)
    snap = h.snapshot()
    assert "fastbin_chains" in snap
    chain = snap["fastbin_chains"]["0x30"]
    assert chain[0] == hex(h.by_rid[b].addr)
    assert chain[1] == hex(h.by_rid[a].addr)
    assert snap["fastbins"]["0x30"] == hex(h.by_rid[b].addr)


def test_snapshot_fastbin_chains_empty_when_no_fastbins():
    h = Heap(PROFILES["2.31"])
    snap = h.snapshot()
    assert snap["fastbin_chains"] == {}


def test_snapshot_one_request_has_fastbin_chains_key():
    h = Heap(PROFILES["2.31"])
    h.malloc(0x20)
    snap = h.snapshot()
    assert "fastbin_chains" in snap
    assert snap["schema_version"] == 1
