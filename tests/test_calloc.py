import pytest

from heapcraft.allocator import PROFILES, Heap, HeapError


def test_calloc_skips_tcache():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x48)
    h.free(a)  # goes to tcache
    b = h.calloc(1, 0x48)
    # calloc must not take the tcache entry; it should take from fastbin/unsorted/top
    # tcache still holds the freed chunk
    assert h.tcache_count.get(0x50, 0) == 1
    assert h.by_rid[b].addr != h.by_rid[a].addr


def test_calloc_clears_memory():
    h = Heap(PROFILES["2.31"])
    chunks = [h.malloc(0x20) for _ in range(8)]
    for c in chunks:
        h.edit(c, b"SECRET")
    for c in chunks:
        h.free(c)
    # first 7 went to tcache, 8th to fastbin
    assert h.tcache_count.get(0x30, 0) == 7
    fast = [r for r in h.by_rid.values() if r.where == "fastbin" and r.size == 0x30]
    assert len(fast) == 1
    # calloc skips tcache and takes from fastbin; it must clear user data
    r = h.calloc(1, 0x20)
    chunk = h.by_rid[r]
    assert chunk.source == "fastbin"
    assert all(b == 0 for b in chunk.user)


def test_calloc_returns_zeroed_chunk():
    h = Heap(PROFILES["2.31"])
    r = h.calloc(1, 0x48)
    chunk = h.by_rid[r]
    assert all(b == 0 for b in chunk.user)


def test_calloc_single_request():
    h = Heap(PROFILES["2.31"])
    r = h.calloc(1, 0x18)
    assert r == 0
    assert h.by_rid[r].in_use
    assert h.by_rid[r].size == 0x20


def test_calloc_negative():
    h = Heap(PROFILES["2.31"])
    with pytest.raises(HeapError):
        h.calloc(-1, 0x10)
    with pytest.raises(HeapError):
        h.calloc(1, -1)


def test_calloc_too_large():
    h = Heap(PROFILES["2.31"])
    with pytest.raises(HeapError):
        h.calloc(1, 0x200000)


def test_calloc_count_times_size():
    h = Heap(PROFILES["2.31"])
    r = h.calloc(4, 0x10)  # total 0x40
    chunk = h.by_rid[r]
    assert chunk.size == 0x50  # chunk_size(0x40)
