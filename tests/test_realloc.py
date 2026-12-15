import pytest

from heapcraft.allocator import PROFILES, Heap, HeapError


def test_realloc_same_size_in_place():
    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x48)
    addr = h.by_rid[r].addr
    r2 = h.realloc(r, 0x48)
    assert r2 == r
    assert h.by_rid[r].addr == addr
    assert h.by_rid[r].in_use


def test_realloc_grow_into_top():
    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x48)
    addr = h.by_rid[r].addr
    top_before = h.top
    r2 = h.realloc(r, 0x58)
    assert r2 == r
    assert h.by_rid[r].addr == addr
    assert h.by_rid[r].size == 0x60
    assert h.top == top_before + 0x10


def test_realloc_shrink_in_place():
    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x58)
    addr = h.by_rid[r].addr
    r2 = h.realloc(r, 0x18)
    assert r2 == r
    assert h.by_rid[r].addr == addr
    assert h.by_rid[r].size == 0x60


def test_realloc_move_copies_data():
    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x18)
    h.edit(r, b"AAAA")
    h.malloc(0x18)
    r2 = h.realloc(r, 0x48)
    assert r2 != r
    new = h.by_rid[r2]
    assert new.in_use
    assert new.user[:4] == b"AAAA"
    assert r not in h.live_rids


def test_realloc_zero_frees():
    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x48)
    out = h.realloc(r, 0)
    assert out is None
    assert r not in h.live_rids


def test_realloc_unknown():
    h = Heap(PROFILES["2.31"])
    with pytest.raises(HeapError):
        h.realloc(99, 0x20)


def test_realloc_not_live():
    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x48)
    h.free(r)
    with pytest.raises(HeapError):
        h.realloc(r, 0x20)


def test_realloc_negative():
    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x48)
    with pytest.raises(HeapError):
        h.realloc(r, -1)


def test_realloc_too_large():
    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x48)
    with pytest.raises(HeapError):
        h.realloc(r, 0x200000)


def test_realloc_single_request_grow_from_top():
    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x18)
    r2 = h.realloc(r, 0x100)
    assert r2 == r
    assert h.by_rid[r].size == 0x110
