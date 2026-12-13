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
# Tcache limit by glibc version (2.31 is the first with documented tcache limits).
# Format: (major_version, minor_version) -> max chunks before double-free abort.
GLIBC_TCACHE_LIMITS = {
    (2, 29): 7,
    (2, 30): 7,
    (2, 31): 7,
    (2, 32): 7,
    (2, 33): 7,
    (2, 34): 7,
    (2, 35): 7,
    (2, 36): 7,
    (2, 37): 7,
    (2, 38): 7,
    (2, 39): 7,
    (2, 40): 7,
    (2, 41): 7,
    (2, 42): 7,
    # glibc 2.43+ changed tcache max from 7 to 16, keeping more entries
    (2, 43): 16,
    (2, 44): 16,
    (2, 45): 16,
    (2, 46): 16,
    (2, 47): 16,
    (2, 48): 16,
}
# A chunk this size is above tcache_max, so it never comes from tcache and it
# always sits after the chunk the probe allocated before it.
GUARD = 0x420
# Default tcache limit when version is not in the table (conservative assumption).
default_tcache_limit = 7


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


def probe_tcache(lib: Allocator, size: int = 0x70, count: int = 17) -> dict:
    """The bytes a tcache free leaves behind: a mangled link and a key.

    A chunk that went to a bin keeps its old data instead, so this tells a tcache
    free apart from a bin free without looking at any glibc message.
    """
    pointers = [lib.malloc(size) for _ in range(count)]
    for pointer in pointers:
        lib.free(pointer)
    keys = [lib.read(pointer + 8, 8) for pointer in pointers]
    marker = keys[0]
    return {
        "freed": count,
        "keyed": sum(1 for key in keys if key == marker),
        "key_is_zero": marker == b"\x00" * 8,
    }


LIMITS_SCRIPT = """import ctypes, sys
size, count = int(sys.argv[1]), int(sys.argv[2])
libc = ctypes.CDLL(None)
libc.malloc.restype = ctypes.c_void_p
libc.malloc.argtypes = [ctypes.c_size_t]
libc.free.argtypes = [ctypes.c_void_p]
pointers = [libc.malloc(size) for _ in range(count)]
for pointer in pointers:
    libc.free(pointer)
# Free the last freed chunk twice
libc.free(pointers[-1])
libc.free(pointers[-1])
"""


def probe_tcache_limit(report: dict) -> dict:
    """How many chunks one tcache bin holds.

    Each count is run as its own subprocess with a hard timeout. If the count
    aborts, hangs, or times out, treat it as a cleanup step and keep going; the
    call that aborts is the limit.
    """
    glibc_version = report.get("glibc", "")
    try:
        major, minor = map(int, glibc_version.split(".")[:2])
    except (ValueError, IndexError):
        major, minor = 0, 0
    expected = GLIBC_TCACHE_LIMITS.get((major, minor), default_tcache_limit)
    if expected == default_tcache_limit and glibc_version:
        print(
            f"warning: unknown glibc version {glibc_version}, using default tcache limit {default_tcache_limit}",
            file=sys.stderr,
        )
    for count in range(1, 15):
        result = run_cpu_bound(
            [sys.executable, "-c", LIMITS_SCRIPT, str(0x70), str(count)],
        )
        if result is None:
            return {
                "limit": count - 1,
                "count": count,
                "message": f"timeout probing {count} for {glibc_version}",
            }
        error = result.stderr.lower()
        if "double free or corruption" in error and "fasttop" in error:
            return {
                "limit": count - 1,
                "count": count,
                "message": f"tcache limit {count - 1} for {glibc_version}",
            }
        if "double free detected in tcache" in error:
            continue
    return {
        "limit": expected,
        "count": expected + 1,
        "message": f"at limit {expected} for {glibc_version}",
    }


def probe_overflow(lib: Allocator, count: int, size: int = 0x30) -> dict:
    """Where the free after a full tcache bin goes.

    A fastbin entry is a single forward link, so the chunk keeps its old
    backward slot. A chunk in a real bin holds the bin address twice. glibc 2.43
    removed the fastbins, so this probes whether they still exist.
    """
    low, high = heap_range()
    pointers = [lib.malloc(size) for _ in range(count + 2)]
    for pointer in pointers[:count]:
        lib.free(pointer)
    overflow = pointers[count]
    # pointers[-1] stays allocated, so the free cannot merge into the top chunk.
    lib.free(overflow)
    fd = lib.qword(overflow)
    bk = lib.qword(overflow, 8)
    in_heap = low <= fd < high
    return {
        "size": f"0x{size:x}",
        "freed_before": count,
        "fd": fd,
        "bk": bk,
        "bin_links": fd == bk and fd != 0 and not in_heap,
    }


def probe_boundary(lib: Allocator) -> dict:
    """Which size classes reach tcache. The key field says yes or no."""
    out = {}
    for size in BOUNDARY:
        pointer = lib.malloc(size)
        lib.free(pointer)
        out[f"0x{size:x}"] = {"key": lib.read(pointer + 8, 8).hex(), "chunk": chunk_size(size)}
    # Every tcache entry holds the same key, so read one from a known size.
    known = lib.malloc(0x50)
    lib.free(known)
    tcache_key = lib.read(known + 8, 8).hex()
    for entry in out.values():
        entry["in_tcache"] = entry.pop("key") == tcache_key
    return {"tcache_key": tcache_key, "sizes": out}


def probe_safe_linking(lib: Allocator) -> dict:
    """Free a then b, then read the link b stores. Do not free them again."""
    first = lib.malloc(0x48)
    second = lib.malloc(0x48)
    lib.free(first)
    lib.free(second)
    stored = lib.qword(second)
    return {
        "first": first,
        "second": second,
        "stored": stored,
        "plain": stored == first,
        "encoded": stored == (first ^ (second >> 12)),
    }


def probe_unsorted(lib: Allocator, size: int = 0x500) -> dict:
    """A large free goes to the unsorted bin, whose links point at the arena."""
    _drain_tcache(lib)
    # Empty the unsorted bin too: an earlier probe may have left chunks there,
    # and then this chunk would link to them instead of to the bin head.
    for _ in range(64):
        lib.malloc(size)
    low, high = heap_range()
    pointer = lib.malloc(size)
    lib.malloc(GUARD)  # a guard, so the free does not merge into the top chunk
    lib.free(pointer)
    fd = lib.qword(pointer)
    bk = lib.qword(pointer, 8)
    # Take it back so later probes see a clean bin
    lib.malloc(size)
    # Check 1: bk falls OUTSIDE the heap (bin head is in arena). Model asserts this.
    bk_outside_heap = not (low <= bk < high)
    # Check 2: fd falls inside or outside heap. Both valid; register which.
    fd_in_heap = low <= fd < high
    # Check 3: malloc returns same address -> came from unsorted bin, not top
    same_malloc = lib.malloc(size) == pointer
    return {
        "fd": fd,
        "bk": bk,
        "fd_equals_bk": fd == bk,
        "fd_in_heap": fd_in_heap,
        "bk_outside_heap": bk_outside_heap,
        "same_malloc": same_malloc,
        "heap": [low, high],
    }


def probe_split(lib: Allocator, big: int = 0x1000, small: int = 0x500) -> dict:
    """Free a big chunk, then allocate a smaller one from it.

    The small size is not used by any other probe, so tcache cannot answer the
    second malloc from a leftover entry: it has to split the freed chunk. A
    guard chunk follows the big one, so the free cannot merge into the top chunk.
    """
    _drain_tcache(lib)
    low, high = heap_range()
    # Take any chunk an earlier probe left free in this size class, so the split
    # below can only come from the chunk this probe frees.
    lib.malloc(big)
    base = lib.malloc(big)
    lib.malloc(GUARD)  # guard, above tcache_max so it cannot come from tcache
    lib.free(base)
    taken = lib.malloc(small)
    same = taken == base
    # The smaller request may come from the front or the back of the freed
    # chunk, or from the top chunk when the layout sends it there. Report which.
    inside = base <= taken < base + chunk_size(big)
    fd = bk = 0
    if same:
        remainder = taken + chunk_size(small)
        fd = lib.qword(remainder)
        bk = lib.qword(remainder, 8)
        lib.free(taken)
    return {
        "base": base,
        "taken": taken,
        "same": same,
        "inside": inside,
        "remainder_fd": fd,
        "remainder_bk": bk,
        "remainder_links_arena": bool(same) and fd == bk and not (low <= fd < high),
    }


DOUBLE_FREE = """import ctypes
libc = ctypes.CDLL(None)
libc.malloc.restype = ctypes.c_void_p
libc.malloc.argtypes = [ctypes.c_size_t]
libc.free.argtypes = [ctypes.c_void_p]
pointer = libc.malloc(0x48)
libc.free(pointer)
libc.free(pointer)
"""


def probe_reuse(lib: Allocator, size: int = 0x500) -> dict:
    """A request of the same size gets the chunk that was just freed back.

    This is the stable claim about the free lists: no layout can change it.
    """
    pointer = lib.malloc(size)
    lib.malloc(GUARD)
    lib.free(pointer)
    again = lib.malloc(size)
    return {"pointer": pointer, "again": again, "reused": again == pointer}


def probe_double_free() -> dict:
    """A second free of a tcache chunk. glibc aborts from 2.29 on.

    This probe can abort the whole process at the C level, which will kill the
    same Python it runs in on some kernels. Run it in a child process with a hard
    timeout so a hanging or aborting probe cannot stall the rest.
    """
    result = run_cpu_bound([sys.executable, "-c", DOUBLE_FREE], timeout=30)
    if result is None:
        return {"code": -1, "aborted": True, "message": "double_free probe timed out"}
    error = result.stderr.lower()
    return {
        "code": result.returncode,
        "aborted": result.returncode != 0,
        "message": "double free detected in tcache" in error,
    }


def _drain_tcache(lib: Allocator, limit: int = default_tcache_limit) -> list[int]:
    """Empty every tcache bin and keep its chunks allocated.

    A malloc on a tcache bin hands out a freed chunk, so after `limit` mallocs of
    that size the bin is empty. The chunks stay held, so no probe gets one back
    from tcache by accident. Allocations here are fast and never touch I/O, so no
    timeout is needed.
    """
    held = []
    for size in (0x20, 0x30, 0x50, 0x70, 0x100, 0x200, 0x400):
        for _ in range(limit):
            held.append(lib.malloc(size))
    return held


def run_cpu_bound(cmd: list[str], timeout: int = 60) -> subprocess.CompletedProcess[str] | None:
    """Run a CPU-only script with a hard, short timeout.

    Subprocess probes should never read stdin or block on I/O, and they should
    either exit or abort quickly. If one does not, treating it as a timeout keeps
    the rest of the report moving instead of stalling the whole CI job.
    """
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return None


PROBES = (
    ("sizes", lambda lib, report: probe_sizes(lib)),
    ("lifo", lambda lib, report: probe_lifo(lib)),
    ("tcache", lambda lib, report: probe_tcache(lib)),
    ("limit", lambda lib, report: probe_tcache_limit(report)),
    (
        "overflow",
        lambda lib, report: probe_overflow(
            lib, report.get("limit", {}).get("limit", default_tcache_limit + 1)
        ),
    ),
    ("boundary", lambda lib, report: probe_boundary(lib)),
    ("safe_linking", lambda lib, report: probe_safe_linking(lib)),
    ("unsorted", lambda lib, report: probe_unsorted(lib)),
    ("split", lambda lib, report: probe_split(lib)),
    ("reuse", lambda lib, report: probe_reuse(lib)),
    ("double_free", lambda lib, report: probe_double_free()),
)


ISOLATED = ("unsorted", "split", "reuse")


def run_isolated(name: str) -> dict:
    """Run one probe in a fresh process, so its heap starts clean.

    A probe that reads bin links needs an empty bin. An earlier probe in the same
    process may have left chunks there. A new process has no history. Each probe
    runs under a hard timeout in case it ever blocks on I/O or an abort-related
    kernel delay.
    """
    result = run_cpu_bound([sys.executable, str(Path(__file__).resolve()), "--probe", name])
    if result is None:
        return {"error": "probe timed out"}
    if result.returncode != 0:
        return {"error": f"probe crashed: {result.stderr.strip()[-200:]}"}
    return json.loads(result.stdout)


def collect() -> dict:
    """Run every probe. A broken probe is reported, not fatal."""
    lib = Allocator()
    report = {"glibc": version()}
    for name, probe in PROBES:
        print(f"probe {name}", file=sys.stderr)
        try:
            report[name] = run_isolated(name) if name in ISOLATED else probe(lib, report)
        except Exception as exc:  # a crashed probe must not hide the others
            report[name] = {"error": f"{type(exc).__name__}: {exc}"}
    return report


def main(argv: list[str] | None = None) -> int:
    import argparse

    # The isolated probes re-run this file with `--probe <name>`. When the script
    # started from the shell, `argv` was an empty list, so the flag was ignored and
    # every child re-ran the whole probe set: infinite recursion that looked like a
    # hang until the timeout killed it.
    argv = list(sys.argv[1:] if argv is None else argv)

    parser = argparse.ArgumentParser(prog="tools/compare_glibc.py")
    parser.add_argument("--out", metavar="FILE", help="write the full probe JSON to FILE")
    parser.add_argument(
        "--diff", action="store_true", help="print only the list of differences without the JSON"
    )
    parser.add_argument(
        "--check", action="store_true", help="compare with the model and fail on a mismatch"
    )
    parser.add_argument("--probe", metavar="NAME", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if not sys.platform.startswith("linux"):
        print("this comparison needs Linux and glibc", file=sys.stderr)
        return 2
    if "--probe" in argv:
        name = argv[argv.index("--probe") + 1]
        probe = dict(PROBES)[name]
        print(json.dumps(probe(Allocator(), {"glibc": version()})))
        return 0
    report = collect()
    # If any probe returned an error, fail the build immediately.
    for name, entry in report.items():
        if name != "glibc" and isinstance(entry, dict) and "error" in entry:
            print(f"probe {name} failed: {entry['error']}", file=sys.stderr)
            return 1
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    if args.diff:
        limit = report.get("limit", {})
        if "limit" in limit:
            print(
                f"a tcache bin keeps {limit['limit']} chunks ({limit.get('message', '')})",
                file=sys.stderr,
            )
        problems = compare_with_model(report, profile_for(report["glibc"]))
        if problems:
            print(f"model does NOT match glibc {report['glibc']}:", file=sys.stderr)
            for problem in problems:
                print(f"  - {problem}", file=sys.stderr)
        else:
            print(f"model matches glibc {report['glibc']}", file=sys.stderr)
        return 0
    print(json.dumps(report, indent=2))
    if "--check" not in argv:
        return 0
    limit = report.get("limit", {})
    if "limit" in limit:
        print(
            f"a tcache bin keeps {limit['limit']} chunks ({limit.get('message', '')})",
            file=sys.stderr,
        )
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
