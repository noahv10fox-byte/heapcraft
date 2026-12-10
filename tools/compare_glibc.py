"""Report what the glibc in this process actually does.

Run it on Linux:

    python tools/compare_glibc.py            # the facts, as JSON
    python tools/compare_glibc.py --check     # also compare with the model

It prints JSON with the facts the model in `heapcraft.allocator` claims to
reproduce: chunk sizes, tcache order, limit and overflow, the tcache key,
safe-linking, the unsorted bin and splitting. `--check` adds the list of
differences and exits 1 when the model and glibc disagree, so CI fails on a real
mismatch.

Every probe frees its chunks and reads them immediately. The process allocates
almost nothing between those calls, so Python's own heap use does not disturb the
bins.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from heapcraft.allocator import chunk_size, u64
from heapcraft.compare import compare_with_model, profile_for

SIZES = (0x18, 0x19, 0x48, 0x58, 0x100, 0x500)
BOUNDARY = (0x3F0, 0x400, 0x410, 0x420)
# More than any glibc keeps in one tcache bin, so the limit shows up.
OVERFLOW_FREES = 66
# A chunk this size is above tcache_max, so it never comes from tcache and it
# always sits after the chunk the probe allocated before it.
GUARD = 0x420


class Allocator:
    """A thin wrapper over the real libc."""

    def __init__(self) -> None:
        name = ctypes.util.find_library("c") or "libc.so.6"
        self.lib = ctypes.CDLL(name)
        self.lib.malloc.restype = ctypes.c_void_p
        self.lib.malloc.argtypes = [ctypes.c_size_t]
        self.lib.free.restype = None
        self.lib.free.argtypes = [ctypes.c_void_p]

    def malloc(self, size: int) -> int:
        pointer = self.lib.malloc(size)
        if not pointer:
            raise MemoryError(f"malloc({size}) failed")
        return int(pointer)

    def free(self, pointer: int) -> None:
        self.lib.free(ctypes.c_void_p(pointer))

    @staticmethod
    def read(pointer: int, size: int) -> bytes:
        return ctypes.string_at(pointer, size)

    def qword(self, pointer: int, offset: int = 0) -> int:
        return u64(self.read(pointer + offset, 8))


def version() -> str:
    lib = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6")
    lib.gnu_get_libc_version.restype = ctypes.c_char_p
    text = lib.gnu_get_libc_version()
    if not text:  # the symbol is there but it returned nothing
        raise RuntimeError("gnu_get_libc_version returned no text")
    return text.decode()


def heap_range() -> tuple[int, int]:
    """The [heap] region of this process, from /proc/self/maps."""
    for line in Path("/proc/self/maps").read_text().splitlines():
        if line.endswith("[heap]"):
            span = line.split()[0]
            start, end = (int(part, 16) for part in span.split("-"))
            return start, end
    raise RuntimeError("[heap] is not in /proc/self/maps")


def probe_sizes(lib: Allocator) -> dict:
    """The real chunk size for a request, read from the header."""
    out = {}
    for size in SIZES:
        pointer = lib.malloc(size)
        header = lib.qword(pointer - 8) & ~0x7
        lib.free(pointer)
        out[f"0x{size:x}"] = {"chunk": header, "model": chunk_size(size)}
    return out


def probe_lifo(lib: Allocator, size: int = 0x48) -> list[int]:
    """Free three chunks, then allocate three. Record the index order."""
    pointers = [lib.malloc(size) for _ in range(3)]
    for pointer in pointers:
        lib.free(pointer)
    order = []
    for _ in range(3):
        pointer = lib.malloc(size)
        if pointer not in pointers:
            raise RuntimeError("malloc returned a chunk that was never freed")
        order.append(pointers.index(pointer))
    for pointer in pointers:
        lib.free(pointer)
    return order


def probe_tcache(lib: Allocator, size: int = 0x70, count: int = OVERFLOW_FREES) -> dict:
    """How many of `count` frees land in tcache, using the key field.

    The first chunk freed is the bottom of the tcache chain, so it always holds
    the key. The free that does not fit in tcache goes to another bin and keeps
    whatever the chunk already had in that slot.
    """
    pointers = [lib.malloc(size) for _ in range(count)]
    for pointer in pointers:
        lib.free(pointer)
    keys = [lib.read(pointer + 8, 8) for pointer in pointers]
    marker = keys[0]
    in_tcache = sum(1 for key in keys if key == marker)
    return {"freed": count, "with_key": in_tcache, "key_is_zero": marker == b"\x00" * 8}


def probe_boundary(lib: Allocator) -> dict:
    """Which size classes reach tcache. The key field says yes or no."""
    out = {}
    for size in BOUNDARY:
        pointer = lib.malloc(size)
        lib.free(pointer)
        out[f"0x{size:x}"] = {"key": lib.read(pointer + 8, 8).hex(),
                              "chunk": chunk_size(size)}
    # Every tcache entry holds the same key, so read one from a known size.
    known = lib.malloc(0x50)
    lib.free(known)
    tcache_key = lib.read(known + 8, 8).hex()
    for entry in out.values():
        entry["in_tcache"] = entry.pop("key") == tcache_key
    return {"tcache_key": tcache_key, "sizes": out}


def probe_overflow(lib: Allocator, size: int = 0x30) -> dict:
    """Where the free after a full tcache bin goes.

    A fastbin entry is a single forward link, so the chunk keeps its old
    backward slot. A chunk in a real bin holds the bin address twice. glibc 2.43
    removed the fastbins, so this probes whether they still exist.
    """
    low, high = heap_range()
    pointers = [lib.malloc(size) for _ in range(OVERFLOW_FREES + 2)]
    for pointer in pointers[:OVERFLOW_FREES]:
        lib.free(pointer)
    overflow = pointers[OVERFLOW_FREES]
    # pointers[-1] stays allocated, so the free cannot merge into the top chunk.
    lib.free(overflow)
    fd = lib.qword(overflow)
    bk = lib.qword(overflow, 8)
    in_heap = low <= fd < high
    return {"size": f"0x{size:x}", "fd": fd, "bk": bk,
            "bin_links": fd == bk and fd != 0 and not in_heap}


def probe_safe_linking(lib: Allocator) -> dict:
    """Free a then b, then read the link b stores. Do not free them again."""
    first = lib.malloc(0x48)
    second = lib.malloc(0x48)
    lib.free(first)
    lib.free(second)
    stored = lib.qword(second)
    return {"first": first, "second": second, "stored": stored,
            "plain": stored == first,
            "encoded": stored == (first ^ (second >> 12))}


def probe_unsorted(lib: Allocator, size: int = 0x500) -> dict:
    """A large free goes to the unsorted bin, whose links point at the arena."""
    low, high = heap_range()
    pointer = lib.malloc(size)
    lib.malloc(GUARD)  # a guard, so the free does not merge into the top chunk
    lib.free(pointer)
    fd = lib.qword(pointer)
    bk = lib.qword(pointer, 8)
    lib.malloc(size)  # take it back, so later probes see a clean bin
    return {"fd": fd, "bk": bk, "fd_equals_bk": fd == bk,
            "fd_in_heap": low <= fd < high, "heap": [low, high]}


def probe_split(lib: Allocator, big: int = 0x500, small: int = 0x2F0) -> dict:
    """Free a big chunk, then allocate a smaller one from it.

    The small size is not used by any other probe, so tcache cannot answer the
    second malloc from a leftover entry: it has to split the freed chunk. A
    guard chunk follows the big one, so the free cannot merge into the top chunk.
    """
    low, high = heap_range()
    # Take any chunk a earlier probe left free in this size class, so the split
    # below can only come from the chunk this probe frees.
    lib.malloc(big)
    base = lib.malloc(big)
    lib.malloc(GUARD)  # guard, above tcache_max so it cannot come from tcache
    lib.free(base)
    taken = lib.malloc(small)
    same = taken == base
    fd = bk = 0
    if same:
        remainder = taken + chunk_size(small)
        fd = lib.qword(remainder)
        bk = lib.qword(remainder, 8)
        lib.free(taken)
    return {"base": base, "taken": taken, "same": same,
            "remainder_fd": fd, "remainder_bk": bk,
            "remainder_links_arena": bool(same) and fd == bk and not (low <= fd < high)}


DOUBLE_FREE = """
import ctypes
libc = ctypes.CDLL(None)
libc.malloc.restype = ctypes.c_void_p
libc.malloc.argtypes = [ctypes.c_size_t]
libc.free.argtypes = [ctypes.c_void_p]
pointer = libc.malloc(0x48)
libc.free(pointer)
libc.free(pointer)
"""


def probe_double_free() -> dict:
    """A second free of a tcache chunk. glibc aborts from 2.29 on."""
    result = subprocess.run([sys.executable, "-c", DOUBLE_FREE],
                            capture_output=True, text=True, check=False)
    error = result.stderr.lower()
    return {"code": result.returncode,
            "aborted": result.returncode != 0,
            "message": "double free detected in tcache" in error}


PROBES = (
    ("sizes", lambda lib: probe_sizes(lib)),
    ("lifo", lambda lib: probe_lifo(lib)),
    ("tcache", lambda lib: probe_tcache(lib)),
    ("overflow", lambda lib: probe_overflow(lib)),
    ("boundary", lambda lib: probe_boundary(lib)),
    ("safe_linking", lambda lib: probe_safe_linking(lib)),
    ("unsorted", lambda lib: probe_unsorted(lib)),
    ("split", lambda lib: probe_split(lib)),
    ("double_free", lambda lib: probe_double_free()),
)


def collect() -> dict:
    """Run every probe. A broken probe is reported, not fatal."""
    lib = Allocator()
    report = {"glibc": version()}
    for name, probe in PROBES:
        print(f"probe {name}", file=sys.stderr)
        try:
            report[name] = probe(lib)
        except Exception as exc:  # a crashed probe must not hide the others
            report[name] = {"error": f"{type(exc).__name__}: {exc}"}
    return report


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not sys.platform.startswith("linux"):
        print("this comparison needs Linux and glibc", file=sys.stderr)
        return 2
    report = collect()
    print(json.dumps(report, indent=2))
    if "--check" not in argv:
        return 0
    tcache = report.get("tcache", {})
    if "with_key" in tcache:
        print(f"tcache keeps {tcache['with_key']} of {tcache['freed']} freed chunks",
              file=sys.stderr)
    problems = compare_with_model(report, profile_for(report["glibc"]))
    if not problems:
        print(f"model matches glibc {report['glibc']}", file=sys.stderr)
        return 0
    print(f"model does NOT match glibc {report['glibc']}:", file=sys.stderr)
    for problem in problems:
        print(f"  - {problem}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
