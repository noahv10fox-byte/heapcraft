from heapcraft.allocator import PROFILES, Heap


def test_backward_coalesce_unsorted():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x500)
    b = h.malloc(0x500)
    h.malloc(0x20)  # keep top from swallowing b
    a_addr = h.by_rid[a].addr
    a_size = h.by_rid[a].size
    b_size = h.by_rid[b].size
    h.free(a)  # unsorted
    h.free(b)  # should merge backward into a
    assert len(h.unsorted) == 1
    merged = h.chunks[h.unsorted[0]]
    assert merged.addr == a_addr
    assert merged.size == a_size + b_size


def test_backward_coalesce_not_when_prev_in_tcache():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x20)
    b = h.malloc(0x500)
    h.malloc(0x20)
    h.free(a)  # tcache
    h.free(b)  # unsorted, cannot merge back into tcache
    assert len(h.unsorted) == 1
    assert h.chunks[h.unsorted[0]].size == h.by_rid[b].size


def test_backward_coalesce_single_request():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x500)
    h.malloc(0x20)
    h.free(a)
    assert len(h.unsorted) == 1
    assert h.chunks[h.unsorted[0]].addr == h.by_rid[a].addr


def test_forward_and_backward_coalesce():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x500)
    b = h.malloc(0x500)
    c = h.malloc(0x500)
    h.malloc(0x20)
    a_addr = h.by_rid[a].addr
    total = h.by_rid[a].size + h.by_rid[b].size + h.by_rid[c].size
    h.free(a)  # unsorted
    h.free(c)  # unsorted (separate)
    h.free(b)  # should merge forward into c and backward into a => one big chunk
    assert len(h.unsorted) == 1
    merged = h.chunks[h.unsorted[0]]
    assert merged.addr == a_addr
    assert merged.size == total
