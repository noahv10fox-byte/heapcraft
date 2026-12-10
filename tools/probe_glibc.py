"""Print what the real glibc does, to compare with the model.

Run this on Linux, on the libc you care about:

    python tools/probe_glibc.py

It allocates four 0x48 chunks, frees three of them, and prints the user data of
the freed chunks. The last freed chunk holds the link to the previous one, which
is a plain address before 2.32 and an encoded value from 2.32 on.

This script calls libc through ctypes. It does not exploit anything: it visits
its own heap.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import struct
import sys


def u64(data: bytes) -> int:
    return struct.unpack("<Q", data[:8])[0]


def main() -> int:
    if not sys.platform.startswith("linux"):
        print("this probe needs Linux; the model itself is platform independent")
        return 2
    name = ctypes.util.find_library("c")
    if name is None:
        print("cannot find libc")
        return 2
    libc = ctypes.CDLL(name)
    libc.malloc.restype = ctypes.c_void_p
    libc.malloc.argtypes = [ctypes.c_size_t]
    libc.free.argtypes = [ctypes.c_void_p]

    base = ctypes.addressof(ctypes.create_string_buffer(1))
    print(f"glibc: {ctypes.gnu_get_libc_version().decode()}")
    print(f"a stack address for reference: 0x{base:x}")

    pointers = [libc.malloc(0x48) for _ in range(4)]
    for index, pointer in enumerate(pointers):
        print(f"chunk {index}: 0x{pointer:x}")
        ctypes.memset(pointer, 0x41 + index, 0x48)

    for pointer in pointers[:3]:
        libc.free(pointer)

    for index in range(3):
        data = ctypes.string_at(pointers[index], 16)
        first, second = u64(data[0:8]), u64(data[8:16])
        print(f"freed chunk {index}: first qword 0x{first:016x}  second 0x{second:016x}")

    head = pointers[2]
    stored = u64(ctypes.string_at(head, 8))
    previous = pointers[1]
    print(f"stored link 0x{stored:016x}, previous chunk 0x{previous:x}")
    print(f"decoded   0x{stored ^ (head >> 12):016x}")
    print("before 2.32 the stored link equals the previous chunk address.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
