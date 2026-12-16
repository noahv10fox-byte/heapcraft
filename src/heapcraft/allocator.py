"""A model of the glibc heap.

This is a model, not the real allocator. It reproduces the layout rules that
exploitation techniques depend on:

* 16-byte aligned chunks, 0x10 header, 0x20 minimum size;
* tcache bins hold up to 7 chunks, last in first out;
* fastbins hold chunks up to 0x80 bytes, last in first out;
* the unsorted bin is first in first out and its chunk links point at the arena;
* the tcache double-free check from 2.29 (the "key" field);
* safe-linking from 2.32 (tcache and fastbin fd links are stored as
  `ptr ^ (chunk >> 12)`);
* 2.43, which drops the fastbins and keeps 16 chunks per tcache bin, so a small
  chunk that does not fit in tcache takes the unsorted bin path.

It does not reproduce arena locks, mmap chunks, per-thread arenas, the large
bin index tree, or consolidation beyond the next chunk. Bin links live in the
user area, at the same offsets glibc uses, so a write to a freed chunk changes
the bin exactly as it does in the real allocator.

The model works with user pointers: `malloc` returns an address, and the 0x10
header before that address is tracked inside the chunk record.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

MASK64 = (1 << 64) - 1
# A chunk has a 0x10 header, but the prev_size field can be borrowed by the
# previous chunk, so glibc charges 8 bytes: request2size(req) = (req+8+15)&~15.
HEADER = 0x10
BORROWED = 0x8
MIN_CHUNK = 0x20

# Any non-zero pattern works as the tcache key. glibc uses a pointer to
# tcache_key, which is non-zero in practice.
TCACHE_TAG = b"CRAFTKEY"


def p64(value: int) -> bytes:
    return struct.pack("<Q", value & MASK64)


def u64(data: bytes) -> int:
    if len(data) < 8:
        return 0
    return struct.unpack("<Q", data[:8])[0]


def chunk_size(request: int) -> int:
    """Return the chunk size for a request, including the 0x10 header."""
    if request < 1:
        raise HeapError("a request must be at least 1 byte")
    size = (request + BORROWED + 15) & ~15
    return max(size, MIN_CHUNK)


class HeapError(Exception):
    """The operation is not valid for this heap."""


class DoubleFree(HeapError):
    """glibc would abort here."""


@dataclass(frozen=True)
class Profile:
    """The glibc behaviours that change between releases."""

    version: str
    tcache_count: int = 7
    tcache_max: int = 0x410
    fast_max: int = 0x80
    fastbins: bool = True  # removed in 2.43
    key_check: bool = False  # 2.29 and later
    safe_linking: bool = False  # 2.32 and later
    glibc_min: str | None = None
    glibc_max: str | None = None

    def describe(self) -> str:
        fast = f"up to 0x{self.fast_max:x}" if self.fastbins else "removed"
        return (
            f"glibc {self.version}: tcache {self.tcache_count} entries up to "
            f"0x{self.tcache_max:x}, fastbins {fast}, "
            f"key check {'on' if self.key_check else 'off'}, "
            f"safe-linking {'on' if self.safe_linking else 'off'}"
        )


PROFILES = {
    "2.27": Profile("2.27", glibc_min="2.27", glibc_max="2.27"),
    "2.31": Profile("2.31", key_check=True, glibc_min="2.31", glibc_max="2.31"),
    "2.35": Profile("2.35", key_check=True, safe_linking=True, glibc_min="2.35", glibc_max="2.35"),
    # 2.43: fastbins still exist; will change when probe measures they're gone.
    "2.43": Profile(
        "2.43",
        tcache_count=16,
        fast_max=0,
        fastbins=True,
        key_check=True,
        safe_linking=True,
        glibc_min="2.43",
        glibc_max="2.43",
    ),
}


def glibc_version() -> str | None:
    """Return the system glibc version as "X.Y" or None if it cannot be read.

    Used by the CLI to warn when the real glibc is outside a profile's range.
    Test code can replace this function to simulate other glibc versions.
    """
    try:
        import ctypes
        import ctypes.util

        libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6")
        libc.gnu_get_libc_version.restype = ctypes.c_char_p
        raw = libc.gnu_get_libc_version().decode()
        parts = raw.split(".")
        if len(parts) >= 2:
            return f"{parts[0]}.{parts[1]}"
        return None
    except Exception:
        return None


@dataclass
class Chunk:
    """One chunk, seen from its user pointer."""

    addr: int
    size: int
    user: bytearray = field(default_factory=bytearray)
    in_use: bool = True
    where: str = "user"  # user, tcache, fastbin, unsorted, small, outside
    rid: int = -1
    prev_inuse: bool = True
    source: str = "top"  # tcache, fastbin, smallbin, unsorted, top

    @property
    def user_size(self) -> int:
        return max(0, self.size - BORROWED)


class Heap:
    """A single-arena heap with tcache, fastbins and the unsorted bin."""

    def __init__(
        self,
        profile: Profile = PROFILES["2.31"],
        base: int = 0x555555001000,
        arena: int = 0x7F0000000000,
        arena_size: int = 0x21000,
    ):
        self.profile = profile
        self.base = base
        self.top = base
        self.arena = arena
        self.top_size = arena_size
        self.chunks: dict[int, Chunk] = {}
        self.by_rid: dict[int, Chunk] = {}
        self.live_rids: set[int] = set()
        self.tcache: dict[int, int | None] = {}
        self.tcache_count: dict[int, int] = {}
        self.fast: dict[int, int | None] = {}
        self.unsorted: list[int] = []
        self.small: dict[int, list[int]] = {}
        self.next_rid = 0
        self.log: list[str] = []

    # -- internals ---------------------------------------------------------

    def link_value(self, addr: int, pointer: int) -> int:
        """The value to store at `addr` so that a bin link points at `pointer`."""
        return self._encode(addr, pointer)

    def _encode(self, addr: int, pointer: int) -> int:
        if self.profile.safe_linking:
            return (pointer ^ (addr >> 12)) & MASK64
        return pointer

    def _decode(self, addr: int, stored: int) -> int:
        if self.profile.safe_linking:
            return (stored ^ (addr >> 12)) & MASK64
        return stored

    def _at(self, addr: int, size: int) -> Chunk:
        """Return the chunk at an address, or model one that the bins point at."""
        chunk = self.chunks.get(addr)
        if chunk is None:
            chunk = Chunk(
                addr, size, bytearray(max(0, size - BORROWED)), in_use=False, where="outside"
            )
            self.chunks[addr] = chunk
        return chunk

    def _link(self, chunk: Chunk, head: int | None) -> None:
        chunk.user[0:8] = p64(self._encode(chunk.addr, head or 0))

    def _take_tcache(self, nb: int) -> Chunk | None:
        head = self.tcache.get(nb)
        if not head:
            return None
        chunk = self._at(head, nb)
        following = self._decode(
            chunk.addr, u64(bytes(chunk.user[0:8]))
        )  # chunk.user is a bytearray
        self.tcache[nb] = following or None
        self.tcache_count[nb] = max(0, self.tcache_count.get(nb, 0) - 1)
        return chunk

    def _take_fastbin(self, nb: int) -> Chunk | None:
        head = self.fast.get(nb)
        if not head:
            return None
        chunk = self._at(head, nb)
        stored = u64(bytes(chunk.user[0:8]))
        self.fast[nb] = self._decode(chunk.addr, stored) or None
        return chunk

    def fastbin_chain(self, size: int) -> list[int]:
        """Return the addresses in the fastbin for `size`, head first (LIFO).

        `size` may be a request size or a chunk size; it is normalised.
        """
        if size in self.fast:
            nb = size
        else:
            try:
                nb = chunk_size(size)
            except HeapError:
                return []
        if not self.profile.fastbins or nb > self.profile.fast_max:
            return []
        out: list[int] = []
        seen: set[int] = set()
        cur = self.fast.get(nb)
        while cur:
            if cur in seen:
                break
            seen.add(cur)
            out.append(cur)
            chunk = self._at(cur, nb)
            nxt = self._decode(cur, u64(bytes(chunk.user[0:8])))
            cur = nxt or None
        return out

    def _take_small(self, nb: int) -> Chunk | None:
        bin_ = self.small.get(nb)
        if not bin_:
            return None
        return self._at(bin_.pop(0), nb)

    def chunk_info(self, addr: int) -> dict | None:
        """Return metadata for the chunk at `addr`, or None if unknown."""
        chunk = self.chunks.get(addr)
        if chunk is None:
            return None
        return {
            "addr": f"0x{chunk.addr:x}",
            "size": chunk.size,
            "where": chunk.where,
            "in_use": chunk.in_use,
            "rid": chunk.rid,
        }

    def overlaps(self) -> list[dict[str, object]]:
        """Return pairs of live chunks whose memory ranges overlap."""
        live = sorted(
            (self.by_rid[rid] for rid in self.live_rids if rid in self.by_rid),
            key=lambda c: c.addr,
        )
        out: list[dict[str, object]] = []
        for i, a in enumerate(live):
            a_end = a.addr + a.size
            for b in live[i + 1 :]:
                if b.addr >= a_end:
                    break
                out.append(
                    {
                        "a": a.rid,
                        "b": b.rid,
                        "a_addr": f"0x{a.addr:x}",
                        "b_addr": f"0x{b.addr:x}",
                        "bytes": a_end - b.addr,
                    }
                )
        return out

    def _take_unsorted(self, nb: int) -> Chunk | None:
        """Scan the unsorted bin from the most recently freed chunk.

        glibc inserts at the head and starts its scan at `bin->bk`, so the last
        chunk freed is examined first. A chunk that does not fit is sorted into
        a small bin during the same scan.
        """
        index = len(self.unsorted) - 1
        while index >= 0:
            addr = self.unsorted[index]
            chunk = self._at(addr, nb)
            if chunk.size == nb:
                del self.unsorted[index]
                return chunk
            if chunk.size >= nb + MIN_CHUNK:
                del self.unsorted[index]
                remainder = Chunk(
                    chunk.addr + nb,
                    chunk.size - nb,
                    bytearray(max(0, chunk.size - nb - BORROWED)),
                    in_use=False,
                    where="unsorted",
                )
                remainder.user[0:8] = p64(self.arena)
                remainder.user[8:16] = p64(self.arena)
                self.chunks[remainder.addr] = remainder
                self.unsorted.append(remainder.addr)
                chunk.size = nb
                chunk.user = chunk.user[: max(0, nb - BORROWED)]
                chunk.user.extend(b"\x00" * (max(0, nb - BORROWED) - len(chunk.user)))
                return chunk
            del self.unsorted[index]
            self.small.setdefault(chunk.size, []).append(addr)
            index -= 1
        return None

    def _take_top(self, nb: int) -> Chunk:
        chunk = Chunk(self.top, nb, bytearray(nb - BORROWED), in_use=False, where="top")
        self.chunks[chunk.addr] = chunk
        self.top += nb
        self.top_size = max(0, self.top_size - nb)
        return chunk

    # -- public API --------------------------------------------------------

    def _alloc(self, size: int, *, skip_tcache: bool = False) -> tuple[int, Chunk]:
        if size > 0x100000:
            raise HeapError("this model does not handle very large requests")
        nb = chunk_size(size)
        chunk = None
        source = "tcache"
        if not skip_tcache:
            chunk = self._take_tcache(nb)
        if chunk is None:
            chunk = self._take_fastbin(nb)
            source = "fastbin"
        if chunk is None:
            chunk = self._take_small(nb)
            source = "smallbin"
        if chunk is None:
            chunk = self._take_unsorted(nb)
            source = "unsorted"
        if chunk is None:
            chunk = self._take_top(nb)
            source = "top"
        rid = self.next_rid
        self.next_rid += 1
        chunk.in_use = True
        chunk.where = "user"
        chunk.source = source
        chunk.rid = rid
        self.by_rid[rid] = chunk
        self.live_rids.add(rid)
        return rid, chunk

    def malloc(self, size: int) -> int:
        """Allocate a chunk and return its request id."""
        rid, chunk = self._alloc(size)
        self.log.append(f"malloc(0x{size:x}) = 0x{chunk.addr:x}")
        return rid

    def calloc(self, count: int, size: int) -> int:
        """Allocate and clear a chunk. Like glibc, this skips tcache."""
        if count < 0 or size < 0:
            raise HeapError("count and size must not be negative")
        total = count * size
        if total > 0x100000:
            raise HeapError("this model does not handle very large requests")
        rid, chunk = self._alloc(total, skip_tcache=True)
        for i in range(len(chunk.user)):
            chunk.user[i] = 0
        self.log.append(f"calloc(0x{count:x}, 0x{size:x}) = 0x{chunk.addr:x}")
        return rid

    def free(self, rid: int) -> None:
        """Free a request. A second free is allowed unless glibc would abort."""
        chunk = self.by_rid.get(rid)
        if chunk is None:
            raise HeapError(f"no allocation with id {rid}")
        self.live_rids.discard(rid)
        nb = chunk.size
        profile = self.profile

        if nb <= profile.tcache_max and self.tcache_count.get(nb, 0) < profile.tcache_count:
            if profile.key_check and bytes(chunk.user[8:16]) == TCACHE_TAG:
                raise DoubleFree(f"chunk 0x{chunk.addr:x} is already in tcache")
            self._link(chunk, self.tcache.get(nb))
            chunk.user[8:16] = TCACHE_TAG if profile.key_check else b"\x00" * 8
            self.tcache[nb] = chunk.addr
            self.tcache_count[nb] = self.tcache_count.get(nb, 0) + 1
            chunk.in_use = False
            chunk.where = "tcache"
        elif profile.fastbins and nb <= profile.fast_max:
            head = self.fast.get(nb)
            if head == chunk.addr:
                raise DoubleFree(f"chunk 0x{chunk.addr:x} is already in the fastbin")
            chunk.user[0:8] = p64(self._encode(chunk.addr, head or 0))
            self.fast[nb] = chunk.addr
            chunk.in_use = False
            chunk.where = "fastbin"
        else:
            chunk = self._consolidate(chunk)
            self.chunks[chunk.addr] = chunk
            chunk.user[0:8] = p64(self.arena)
            chunk.user[8:16] = p64(self.arena)
            self.unsorted.append(chunk.addr)
            chunk.in_use = False
            chunk.where = "unsorted"
        self.log.append(f"free({rid}) 0x{chunk.addr:x} -> {chunk.where}")

    def _consolidate(self, chunk: Chunk) -> Chunk:
        """Merge with adjacent free chunks (not tcache/fastbin)."""
        # forward
        neighbour = self.chunks.get(chunk.addr + chunk.size)
        if (
            neighbour is not None
            and (not neighbour.in_use)
            and neighbour.where not in ("tcache", "fastbin")
        ):
            if neighbour.addr in self.unsorted:
                self.unsorted.remove(neighbour.addr)
            for bin_ in self.small.values():
                if neighbour.addr in bin_:
                    bin_.remove(neighbour.addr)
            chunk.size += neighbour.size
            del self.chunks[neighbour.addr]
            chunk.user.extend(neighbour.user)
            self.log.append(f"coalesce 0x{chunk.addr:x} + 0x{neighbour.addr:x}")
        # backward
        prev = None
        for c in self.chunks.values():
            if c.addr + c.size == chunk.addr:
                prev = c
                break
        if prev is not None and (not prev.in_use) and prev.where not in ("tcache", "fastbin"):
            if prev.addr in self.unsorted:
                self.unsorted.remove(prev.addr)
            for bin_ in self.small.values():
                if prev.addr in bin_:
                    bin_.remove(prev.addr)
            prev.size += chunk.size
            prev.user.extend(chunk.user)
            # remove the chunk being freed from chunks map; keep prev
            if chunk.addr in self.chunks:
                del self.chunks[chunk.addr]
            self.log.append(f"coalesce 0x{prev.addr:x} + 0x{chunk.addr:x}")
            return prev
        return chunk

    def malloc_consolidate(self) -> list[int]:
        """Move fastbin chunks to the unsorted bin and merge free neighbours.

        Every chunk in every fastbin leaves the fastbin. It is merged with
        adjacent free chunks that are not in tcache or fastbin, then linked
        into the unsorted bin. Tcache chunks are never merged. Returns the
        addresses now in the unsorted bin.
        """
        if not self.fast:
            return [addr for addr in self.unsorted if addr in self.chunks]
        pending: list[int] = []
        for size in sorted(self.fast):
            pending.extend(self.fastbin_chain(size))
        self.fast.clear()
        for addr in pending:
            chunk = self.chunks.get(addr)
            if chunk is None:
                continue
            chunk.in_use = False
            chunk.where = "unsorted"
            merged = self._consolidate(chunk)
            self.chunks[merged.addr] = merged
            merged.user[0:8] = p64(self.arena)
            merged.user[8:16] = p64(self.arena)
            if merged.addr not in self.unsorted:
                self.unsorted.append(merged.addr)
        return list(self.unsorted)

    def realloc(self, rid: int, size: int) -> int | None:
        """Resize an allocation.

        This is a small model:
        - if the new size needs the same chunk size, the chunk stays in place
        - if the chunk is next to the top and there is room, it grows into the top
        - otherwise it allocates a new chunk, copies data, and frees the old one
        - size 0 frees the chunk and returns None
        """
        chunk = self.by_rid.get(rid)
        if chunk is None:
            raise HeapError(f"no allocation with id {rid}")
        if rid not in self.live_rids:
            raise HeapError(f"allocation {rid} is not live")
        if size < 0:
            raise HeapError("size must not be negative")
        if size > 0x100000:
            raise HeapError("this model does not handle very large requests")
        if size == 0:
            self.free(rid)
            return None
        old_size = chunk.size
        nb = chunk_size(size)
        if nb == old_size:
            self.log.append(f"realloc({rid}, 0x{size:x}) in place 0x{chunk.addr:x}")
            return rid
        # grow into top when this chunk sits right before it
        if nb > old_size and chunk.addr + old_size == self.top:
            need = nb - old_size
            if need <= self.top_size:
                chunk.size = nb
                chunk.user.extend(b"\x00" * (max(0, nb - BORROWED) - len(chunk.user)))
                self.top = chunk.addr + nb
                self.top_size -= need
                self.log.append(f"realloc({rid}, 0x{size:x}) grow into top 0x{chunk.addr:x}")
                return rid
        # shrink in place (no split modelled, but keep the same chunk)
        if nb < old_size:
            self.log.append(f"realloc({rid}, 0x{size:x}) shrink in place 0x{chunk.addr:x}")
            return rid
        # move: malloc new, copy, free old
        data = bytes(chunk.user[: max(0, old_size - BORROWED)])
        new_rid = self.malloc(size)
        new_chunk = self.by_rid[new_rid]
        copy = data[: max(0, min(len(data), nb - BORROWED))]
        new_chunk.user[: len(copy)] = copy
        self.free(rid)
        # keep old rid mapping? no: new allocation has new rid; report it
        self.log.append(
            f"realloc({rid}, 0x{size:x}) moved 0x{chunk.addr:x} -> 0x{new_chunk.addr:x} (new rid {new_rid})"
        )
        return new_rid

    def edit(self, rid: int, data: bytes, offset: int = 0) -> None:
        """Write into a chunk. Works on freed chunks, as a use-after-free does."""
        chunk = self.by_rid.get(rid)
        if chunk is None:
            raise HeapError(f"no allocation with id {rid}")
        if offset < 0:
            raise HeapError("a negative offset is not valid")
        end = offset + len(data)
        if end > len(chunk.user):
            chunk.user.extend(b"\x00" * (end - len(chunk.user)))
        chunk.user[offset:end] = data
        self.log.append(f"edit({rid}, 0x{offset:x}, {len(data)} bytes)")

    def unsorted_leaks(self) -> list[dict[str, int | str]]:
        """Return fd/bk pointers of chunks in the unsorted bin.

        These pointers leak arena addresses in a real glibc.
        """
        out: list[dict[str, int | str]] = []
        for addr in self.unsorted:
            chunk = self.chunks.get(addr)
            if chunk is None:
                continue
            fd = u64(bytes(chunk.user[0:8]))
            bk = u64(bytes(chunk.user[8:16]))
            out.append(
                {
                    "chunk": addr,
                    "fd": fd,
                    "bk": bk,
                    "points_to": "arena" if (fd == self.arena or bk == self.arena) else "heap",
                }
            )
        return out

    def unsorted_bin(self) -> list[dict[str, int | str]]:
        """Return chunks in the unsorted bin, in bin order."""
        out: list[dict[str, int | str]] = []
        for addr in self.unsorted:
            chunk = self.chunks.get(addr)
            if chunk is None:
                continue
            out.append({"addr": f"0x{chunk.addr:x}", "size": chunk.size})
        return out

    # -- inspection --------------------------------------------------------

    def live(self) -> list[Chunk]:
        """The chunks the program still holds a pointer to."""
        return [self.by_rid[rid] for rid in sorted(self.live_rids)]

    def tcache_chain(self, size: int) -> list[int]:
        """Return the addresses in the tcache for `size`, head first (LIFO).

        `size` may be a request size or a chunk size; it is normalised.
        Safe-linking is decoded, so the list is the real chunk order.
        """
        if size in self.tcache:
            nb = size
        else:
            try:
                nb = chunk_size(size)
            except HeapError:
                return []
        if nb > self.profile.tcache_max:
            return []
        out: list[int] = []
        seen: set[int] = set()
        cur = self.tcache.get(nb)
        while cur:
            if cur in seen:
                break
            seen.add(cur)
            out.append(cur)
            chunk = self._at(cur, nb)
            stored = u64(bytes(chunk.user[0:8]))
            nxt = self._decode(cur, stored)
            cur = nxt or None
        return out

    def smallbin_chain(self, size: int) -> list[int]:
        """Return the addresses in the small bin for `size` (FIFO order)."""
        if size in self.small:
            nb = size
        else:
            try:
                nb = chunk_size(size)
            except HeapError:
                return []
        return list(self.small.get(nb, []))

    def snapshot(self) -> dict:
        profile = self.profile
        tcache = {
            f"0x{size:x}": (count, f"0x{head:x}" if head else None)
            for size, head in sorted(self.tcache.items())
            for count in [self.tcache_count.get(size, 0)]
            if head or count
        }
        tcache_state = {}
        for size, head in sorted(self.tcache.items()):
            count = self.tcache_count.get(size, 0)
            cap = profile.tcache_count if size <= profile.tcache_max else 0
            if count or cap:
                tcache_state[f"0x{size:x}"] = {
                    "count": count,
                    "capacity": cap,
                    "space_left": max(0, cap - count),
                    "head": f"0x{head:x}" if head else None,
                }
        return {
            "schema_version": 1,
            "profile": profile.version,
            "top": f"0x{self.top:x}",
            "top_size": self.top_size,
            "tcache": tcache,
            "tcache_state": tcache_state,
            "fastbins": {
                f"0x{size:x}": f"0x{head:x}" for size, head in sorted(self.fast.items()) if head
            },
            "tcache_chains": {
                f"0x{size:x}": [f"0x{addr:x}" for addr in self.tcache_chain(size)]
                for size in sorted(self.tcache)
                if self.tcache.get(size)
            },
            "fastbin_chains": {
                f"0x{size:x}": [f"0x{addr:x}" for addr in self.fastbin_chain(size)]
                for size in sorted(self.fast)
                if self.fast.get(size)
            },
            "unsorted": [f"0x{addr:x}" for addr in self.unsorted],
            "unsorted_bin": self.unsorted_bin(),
            "small": {
                f"0x{size:x}": [f"0x{addr:x}" for addr in addrs]
                for size, addrs in sorted(self.small.items())
                if addrs
            },
            "overlaps": self.overlaps(),
            "chunks": [
                {
                    "addr": f"0x{c.addr:x}",
                    "size": c.size,
                    "where": c.where,
                    "in_use": c.in_use,
                    "rid": c.rid,
                }
                for c in sorted(self.chunks.values(), key=lambda x: x.addr)
            ],
            "live": [
                {
                    "id": rid,
                    "addr": f"0x{self.by_rid[rid].addr:x}",
                    "size": f"0x{self.by_rid[rid].size:x}",
                    "source": self.by_rid[rid].source,
                }
                for rid in sorted(self.live_rids)
            ],
        }

    def signature(self) -> tuple:
        """A canonical form, for the planner's visited set."""
        chunks = tuple(
            sorted(
                (rid, chunk.addr, chunk.size, chunk.in_use, chunk.where, bytes(chunk.user[:16]))
                for rid, chunk in self.by_rid.items()
            )
        )
        tcache = tuple(
            sorted(
                (size, head or 0, self.tcache_count.get(size, 0))
                for size, head in self.tcache.items()
            )
        )
        fast = tuple(sorted((size, head or 0) for size, head in self.fast.items()))
        small = tuple(sorted((size, tuple(addrs)) for size, addrs in self.small.items()))
        return (
            chunks,
            tcache,
            fast,
            tuple(self.unsorted),
            small,
            self.top,
            tuple(sorted(self.live_rids)),
        )
