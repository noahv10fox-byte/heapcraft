from heapcraft.allocator import PROFILES, Heap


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
    assert h.fastbin_chain(0x20) == [h.by_rid[b].addr, h.by_rid[a].addr]
    return a, b


def test_malloc_consolidate_empty_fastbins():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x500)
    h.malloc(0x20)
    h.free(a)
    before = list(h.unsorted)
    assert h.malloc_consolidate() == before


def test_malloc_consolidate_moves_one_fastbin_chunk_to_unsorted():
    h = Heap(PROFILES["2.31"])
    fillers = [h.malloc(0x20) for _ in range(7)]
    a = h.malloc(0x20)
    h.malloc(0x20)
    for rid in fillers:
        h.free(rid)
    h.free(a)
    addr = h.by_rid[a].addr
    assert h.fastbin_chain(0x20) == [addr]
    assert h.malloc_consolidate() == [addr]
    assert h.fast == {}
    assert h.fastbin_chain(0x20) == []
    assert h.unsorted_bin() == [{"addr": f"0x{addr:x}", "size": 0x30}]
    assert h.chunks[addr].where == "unsorted"
    snap = h.snapshot()
    assert snap["schema_version"] == 1
    assert snap["fastbins"] == {}
    assert snap["fastbin_chains"] == {}
    assert snap["unsorted_bin"] == [{"addr": f"0x{addr:x}", "size": 0x30}]


def test_malloc_consolidate_merges_adjacent_fastbin_chunks():
    h = Heap(PROFILES["2.31"])
    a, b = _fastbin_pair(h)
    a_addr = h.by_rid[a].addr
    b_addr = h.by_rid[b].addr
    merged_size = h.by_rid[a].size + h.by_rid[b].size
    assert h.malloc_consolidate() == [a_addr]
    assert h.fast == {}
    assert h.unsorted == [a_addr]
    assert h.chunks[a_addr].size == merged_size
    assert b_addr not in h.chunks
    leaks = h.unsorted_leaks()
    assert leaks == [{"chunk": a_addr, "fd": h.arena, "bk": h.arena, "points_to": "arena"}]


def test_malloc_consolidate_merges_with_unsorted_neighbour():
    h = Heap(PROFILES["2.31"])
    big = h.malloc(0x500)
    b = h.malloc(0x20)
    fillers = [h.malloc(0x20) for _ in range(7)]
    h.malloc(0x20)  # guard
    h.free(big)
    for rid in fillers:
        h.free(rid)
    h.free(b)
    big_addr = h.by_rid[big].addr
    big_size = h.by_rid[big].size
    b_size = h.by_rid[b].size
    assert h.malloc_consolidate() == [big_addr]
    assert h.unsorted == [big_addr]
    assert h.chunks[big_addr].size == big_size + b_size
    assert h.chunks[big_addr].where == "unsorted"


def test_malloc_consolidate_does_not_merge_tcache_chunk():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x20)
    b = h.malloc(0x20)
    fillers = [h.malloc(0x20) for _ in range(6)]
    h.malloc(0x20)  # guard
    h.free(a)  # goes to tcache
    for rid in fillers:
        h.free(rid)
    assert h.tcache_count.get(0x30, 0) == 7
    h.free(b)  # tcache is full, so b goes to the fastbin
    b_addr = h.by_rid[b].addr
    b_size = h.by_rid[b].size
    assert h.malloc_consolidate() == [b_addr]
    assert h.unsorted_bin() == [{"addr": f"0x{b_addr:x}", "size": b_size}]
    assert h.chunks[b_addr].size == b_size
    assert h.tcache_count.get(0x30) == 7
    assert h.chunks[h.by_rid[a].addr].where == "tcache"


def test_malloc_consolidate_keeps_live_neighbour():
    h = Heap(PROFILES["2.31"])
    fillers = [h.malloc(0x20) for _ in range(7)]
    a = h.malloc(0x20)
    live = h.malloc(0x20)
    h.malloc(0x20)  # guard
    for rid in fillers:
        h.free(rid)
    h.free(a)
    a_addr = h.by_rid[a].addr
    a_size = h.by_rid[a].size
    assert h.malloc_consolidate() == [a_addr]
    assert h.chunks[a_addr].size == a_size
    assert h.by_rid[live].where == "user"
    assert h.by_rid[live].in_use


def test_malloc_consolidate_twice_is_idempotent():
    h = Heap(PROFILES["2.31"])
    a, _b = _fastbin_pair(h)
    a_addr = h.by_rid[a].addr
    first = h.malloc_consolidate()
    second = h.malloc_consolidate()
    assert first == [a_addr]
    assert second == [a_addr]
    assert h.unsorted == [a_addr]


def test_malloc_consolidate_without_fastbins_243():
    h = Heap(PROFILES["2.43"])
    chunks = [h.malloc(0x20) for _ in range(8)]
    h.malloc(0x20)  # guard
    for rid in chunks:
        h.free(rid)
    assert h.fast == {}
    assert h.malloc_consolidate() == []
