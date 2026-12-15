from heapcraft.allocator import PROFILES, Heap, p64, u64


def _fastbin_pair(h: Heap) -> tuple[int, int]:
    """Fill tcache for 0x30, then put two adjacent chunks in the fastbin."""
    fillers = [h.malloc(0x20) for _ in range(7)]
    a = h.malloc(0x20)
    b = h.malloc(0x20)
    h.malloc(0x20)  # guard so the fastbin chunks do not touch top
    for rid in fillers:
        h.free(rid)
    h.free(a)
    h.free(b)
    return a, b


def test_235_fastbin_stores_encoded_link():
    h = Heap(PROFILES["2.35"])
    a, b = _fastbin_pair(h)
    addr_a = h.by_rid[a].addr
    addr_b = h.by_rid[b].addr
    stored = u64(bytes(h.by_rid[b].user[0:8]))
    assert stored != addr_a
    assert stored == h.link_value(addr_b, addr_a)
    assert h._decode(addr_b, stored) == addr_a


def test_231_fastbin_keeps_plain_link():
    h = Heap(PROFILES["2.31"])
    a, b = _fastbin_pair(h)
    addr_a = h.by_rid[a].addr
    assert bytes(h.by_rid[b].user[0:8]) == p64(addr_a)


def test_235_fastbin_chain_decodes_links():
    h = Heap(PROFILES["2.35"])
    a, b = _fastbin_pair(h)
    addr_a = h.by_rid[a].addr
    addr_b = h.by_rid[b].addr
    assert h.fastbin_chain(0x20) == [addr_b, addr_a]
    snap = h.snapshot()
    assert snap["fastbin_chains"]["0x30"] == [hex(addr_b), hex(addr_a)]
    assert snap["fastbins"]["0x30"] == hex(addr_b)


def test_235_calloc_pops_fastbin_through_encoded_links():
    h = Heap(PROFILES["2.35"])
    a, b = _fastbin_pair(h)
    addr_a = h.by_rid[a].addr
    addr_b = h.by_rid[b].addr
    first = h.calloc(1, 0x20)
    second = h.calloc(1, 0x20)
    assert h.by_rid[first].addr == addr_b
    assert h.by_rid[first].source == "fastbin"
    assert h.by_rid[second].addr == addr_a
    assert h.by_rid[second].source == "fastbin"
    assert h.fastbin_chain(0x20) == []


def test_235_fastbin_consolidate_decodes_links_and_merges():
    h = Heap(PROFILES["2.35"])
    a, b = _fastbin_pair(h)
    addr_a = h.by_rid[a].addr
    addr_b = h.by_rid[b].addr
    merged_size = h.by_rid[a].size + h.by_rid[b].size
    assert h.malloc_consolidate() == [addr_a]
    assert h.fast == {}
    assert h.chunks[addr_a].size == merged_size
    assert addr_b not in h.chunks
    assert h.chunks[addr_a].where == "unsorted"


def test_235_fastbin_chain_stops_on_encoded_cycle():
    h = Heap(PROFILES["2.35"])
    _a, b = _fastbin_pair(h)
    addr_b = h.by_rid[b].addr
    h.by_rid[b].user[0:8] = p64(h.link_value(addr_b, addr_b))
    assert h.fastbin_chain(0x20) == [addr_b]

    # A fresh fastbin with a self-link on the only entry stops as well.
    h2 = Heap(PROFILES["2.35"])
    fillers = [h2.malloc(0x20) for _ in range(7)]
    only = h2.malloc(0x20)
    h2.malloc(0x20)
    for rid in fillers:
        h2.free(rid)
    h2.free(only)
    addr = h2.by_rid[only].addr
    h2.by_rid[only].user[0:8] = p64(h2.link_value(addr, addr))
    assert h2.fastbin_chain(0x20) == [addr]


def test_243_has_no_fastbin_to_encode():
    h = Heap(PROFILES["2.43"])
    chunks = [h.malloc(0x20) for _ in range(17)]
    for rid in chunks:
        h.free(rid)
    assert h.fast == {}
    assert h.fastbin_chain(0x20) == []
