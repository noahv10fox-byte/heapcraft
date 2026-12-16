# heapcraft

[![CI](https://github.com/noahv10fox-byte/heapcraft/actions/workflows/ci.yml/badge.svg)](https://github.com/noahv10fox-byte/heapcraft/actions/workflows/ci.yml)
[![Coverage: 87%](https://img.shields.io/badge/coverage-87%25-brightgreen.svg?style=flat-square)](https://github.com/noahv10fox-byte/heapcraft/actions/workflows/ci.yml?query=Test)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)

_Threshold: `--cov-fail-under=85` (coverage minus 2)_  
_Version: 0.21.0_

> **Model the glibc heap, then plan the shortest sequence of calls that reaches**
> **a known primitive.**

`heapcraft` is a small, readable model of glibc `malloc`: tcache, fastbins, the
unsorted bin, the tcache key check and safe-linking. On top of it sits a planner
that searches for heap operations that produce an overlap, a leak, or an
allocation at an address you choose.

It does not attack anything and it does not run a target. It shows you which
`malloc`/`free`/write sequence produces the primitive you want, with the exact
addresses and the exact bytes for the poisoned link.

```sh
$ heapcraft plan --target poison --glibc 2.35 --size 0x48
 1. a = malloc(0x48)        -> 0x555555001000 (top)
 2. free(a)  (0x555555001000) -> tcache
 3. edit(a, 0, 0x7f0555557001)  fd -> 0x7f0000002000
 4. b = malloc(0x48)        -> 0x555555001000 (tcache)
 5. c = malloc(0x48)        -> 0x7f0000002000 (tcache)
```

---

## ⚠️ Scope note: read this first

This tool is a **model and a planner**.

- 🧠 It **simulates** the allocator in Python. No process starts, no memory is
  allocated on a real heap, nothing is written to disk except your report.
- 🌐 It opens **no sockets**.
- 🛡️ It contains **no exploit, payload or shellcode**. The output is a list of
  calls and addresses.
- 🔒 A plan is a **hypothesis**, not a working exploit. Heap techniques depend on
  the exact libc build, allocator version and application behaviour. Test in your
  own lab.

**Allowed use:** your own programs, CTF challenges, lab machines and targets
inside a signed engagement scope.

**Not allowed:** systems you do not own or have no written permission to test.
Follow the law where you live. The authors accept no liability for misuse.

---

## 🧩 What the model reproduces

| Rule | Detail |
| --- | --- |
| 📐 **Chunk size** | `request2size(req) = (req + 8 + 15) & ~15`, minimum `0x20` |
| 🗂️ **tcache** | 7 entries per size, LIFO, sizes up to `0x410`; 16 entries from 2.43 |
| ⚡ **fastbins** | LIFO, sizes up to `0x80`, used after tcache is full; removed in 2.43 |
| 🔁 **unsorted bin** | FIFO, links point at the arena, split when a smaller request fits |
| 🔑 **Key check** | 2.29 and later abort on a tcache double free with the key intact |
| 🔗 **Safe-linking** | 2.32 and later store `fd ^ (chunk >> 12)` for tcache and fastbin links |

Modelled profiles: **2.27**, **2.31**, **2.35**, **2.43**. `heapcraft profiles`
prints them. The CI runs `tools/compare_glibc.py --check` on Ubuntu 22.04, 24.04
and 26.04, so every profile is compared with a real glibc.

### What it does not reproduce

Per-thread arenas, mmap chunks, the large bin index tree, automatic
`malloc_consolidate` calls during `malloc`/`calloc` (run `Heap.malloc_consolidate()`
explicitly when a technique needs it), `MALLOC_PERTURB_`, and the exact
`tcache_key` value. A model can be wrong about a real build. That is why it is a
planner and not a proof.

---

## 🚀 Quick start

```sh
python -m pip install .
heapcraft plan --target overlap --glibc 2.31 --explain
```

```
 1. a = malloc(0x48)        -> 0x555555001000
 2. free(a)  (0x555555001000) -> tcache
 3. edit(a, 0, "")  clear the tcache key at 0x555555001000
 4. b = malloc(0x48)        -> 0x555555001000
 5. c = malloc(0x48)        -> 0x555555001000
```

`b` and `c` now point at the same memory. The plan also works when step 5 frees
the stale handle: that is exactly what a use-after-free does.

---

## Tcache state

`snapshot()` and the JSON report now include `tcache_state` for each tcache
bin: `count`, `capacity`, and `space_left`. This tells you if tcache is full
before a free (a full tcache sends the next free to fastbin/unsorted).

```json
{
  "count": 7,
  "capacity": 7,
  "space_left": 0,
  "head": "0x5555550011e0"
}
```

The old `tcache` field stays the same for compatibility. `schema_version`
is `1`.

## Fastbin chains

`snapshot()` and the JSON report now also include `fastbin_chains`: the full
list of chunk addresses in each fastbin, head first (LIFO order). The old
`fastbins` field (head only) stays for compatibility. Useful when the tcache
is full and the next free lands in a fastbin, to see every chunk that could
be reused.

```json
{
  "fastbins": { "0x30": "0x555555001160" },
  "fastbin_chains": {
    "0x30": ["0x555555001160", "0x555555001130"]
  }
}
```

Limits: fastbins have no fixed capacity in glibc, so there is no `space_left`
for them. On profiles without fastbins the chain is always empty. A corrupted
`fd` stops the traversal instead of looping.

`Heap.fastbin_leaks(size)` exposes the raw stored `fd` and the decoded next
pointer for each chunk in a fastbin, useful for recovering the safe-linking
key. `snapshot()` and the JSON report now also include `fastbin_leaks`
(keyed by chunk size), alongside `fastbin_chains`.

## Tcache chains

`snapshot()` and the JSON report now also include `tcache_chains`: the full
list of chunk addresses in each tcache bin, head first (LIFO order). The old
`tcache` field (head only) stays for compatibility. Useful to see every chunk
that could be reused from tcache, including under safe-linking.

```json
{
  "tcache": { "0x30": [7, "0x5555550011e0"] },
  "tcache_chains": {
    "0x30": ["0x5555550011e0", "0x5555550011b0"]
  }
}
```

Limits: a tcache bin holds at most `tcache_count` chunks (7 on 2.31/2.35,
16 on 2.43). A corrupted `fd` stops the traversal instead of looping. On
profiles without tcache the chain is always empty.

## Fastbin consolidation

`malloc_consolidate()` moves every fastbin chunk to the unsorted bin and merges
it with adjacent free chunks that are not in tcache. It returns the addresses
now in the unsorted bin. Tcache chunks are never merged, and a live neighbour
keeps its size.

```python
from heapcraft.allocator import PROFILES, Heap

h = Heap(PROFILES["2.31"])
fillers = [h.malloc(0x20) for _ in range(7)]
a = h.malloc(0x20)
b = h.malloc(0x20)
h.malloc(0x20)  # guard
for rid in fillers:
    h.free(rid)  # fill tcache
h.free(a)
h.free(b)  # both a and b are now in the fastbin
print([hex(addr) for addr in h.malloc_consolidate()])
print(h.unsorted_bin())
# ['0x555555001150']
# [{'addr': '0x555555001150', 'size': 96}]
```

Limits: this is an explicit call. `malloc()` and `calloc()` do not trigger it
automatically. Fastbin chunks are not merged into the top chunk.

## Safe-linked fastbins

On profiles with safe-linking (glibc 2.32 and later, currently 2.35), a freed
fastbin chunk stores its `fd` as `next ^ (chunk_addr >> 12)`, the same encoding
tcache uses. `fastbin_chain()`, `malloc()`, `calloc()` and
`malloc_consolidate()` decode the link. Profiles 2.27 and 2.31 keep plain
fastbin links; 2.43 has no fastbins in this model.

```python
from heapcraft.allocator import PROFILES, Heap, u64

h = Heap(PROFILES["2.35"])
fillers = [h.malloc(0x20) for _ in range(7)]
a = h.malloc(0x20)
b = h.malloc(0x20)
h.malloc(0x20)  # guard
for rid in fillers:
    h.free(rid)
h.free(a)
h.free(b)
addr_a, addr_b = h.by_rid[a].addr, h.by_rid[b].addr
stored = u64(bytes(h.by_rid[b].user[0:8]))
print(hex(addr_a), hex(addr_b))
print(hex(stored), stored != addr_a)
print([hex(x) for x in h.fastbin_chain(0x20)])
# 0x555555001150 0x555555001180
# 0x555000554151 True
# ['0x555555001180', '0x555555001150']
```

Limits: an encoded link points only at the next chunk; corrupt links are
decoded the same way as real safe-linking, so `fastbin_chain()` still stops on a
cycle. The model does not reproduce the `tcache_key` value or glibc's
`malloc_printerr` checks.

## Small bins

`snapshot()` now also includes `small`: the chunks sorted into small bins during
an unsorted-bin scan, keyed by chunk size (FIFO order). Useful for unlink-style
primitives. The list is empty until an unsorted chunk that does not fit is
sorted. `smallbin_chain(size)` exposes the same list.

```json
{
  "small": {
    "0x110": ["0x555555001000"]
  }
}
```

Limits: small bins only receive chunks during an unsorted scan; a chunk that
fits exactly is consumed, not sorted. Consolidation with a free neighbour is
not modelled backwards.

## Unsorted bin

`unsorted_bin()` lists chunks in the unsorted bin in bin order. `snapshot()`
also includes this list as `unsorted_bin`.

```python
from heapcraft.allocator import Heap, PROFILES

h = Heap(PROFILES["2.31"])
a = h.malloc(0x500)
guard = h.malloc(0x20)
b = h.malloc(0x500)
h.malloc(0x20)
h.free(a)
h.free(b)
print(h.unsorted_bin())
# [{'addr': '0x555555001000', 'size': 1296}, {'addr': '0x555555001540', 'size': 1296}]
```

Limit: this shows address and size only. It does not show fd/bk pointers
(use `unsorted_leaks()` for that).

## Backward consolidation

When a chunk goes to the unsorted bin, the model merges it with free neighbours
that are not in tcache or fastbin (forward and backward).

```python
from heapcraft.allocator import Heap, PROFILES

h = Heap(PROFILES["2.31"])
a = h.malloc(0x500)
b = h.malloc(0x500)
guard = h.malloc(0x20)
h.free(a)
h.free(b)
merged = h.chunks[h.unsorted[0]]
print(len(h.unsorted))
print(hex(merged.addr), hex(merged.size))
# 1
# 0x555555001000 0xa20
```

Limits: no merge into top. No merge with tcache or fastbin chunks.

## Calloc

`calloc(count, size)` allocates and clears memory. Like glibc, it skips tcache
and takes a chunk from fastbin, small bin, unsorted or top.

```python
from heapcraft.allocator import Heap, PROFILES

h = Heap(PROFILES["2.31"])
a = h.malloc(0x48)
h.free(a)
b = h.calloc(1, 0x48)
print(h.by_rid[b].addr != h.by_rid[a].addr)
print(h.tcache_count.get(0x50, 0))
# True
# 1
```

Limits: the model does not call `malloc_consolidate()` automatically, as real
glibc may for large calloc requests; call it explicitly when needed.

## Realloc

`realloc(rid, size)` resizes a live allocation. If the new size fits the same
chunk, it stays in place. If the chunk is next to the top and there is room,
it grows into the top. Otherwise the model allocates a new chunk, copies data,
and frees the old one. `realloc(rid, 0)` frees the chunk.

```python
from heapcraft.allocator import Heap, PROFILES

h = Heap(PROFILES["2.31"])
r = h.malloc(0x48)
r2 = h.realloc(r, 0x100)  # grows into top (only chunk)
print(r2 == r, h.by_rid[r].size)
# True 272
```

Limits: this is a small model. It does not split a chunk on shrink, and it does
not merge with a free neighbour except the top case.

## Chunk inspection

`snapshot()` now includes `chunks`: every chunk the heap tracks, with its
address, size, location (user, tcache, fastbin, unsorted, small, top) and
whether it is still in use. `chunk_info(addr)` returns the same data for one
chunk.

```json
{
  "chunks": [
    {"addr": "0x555555001000", "size": 80, "where": "user", "in_use": true, "rid": 0}
  ]
}
```

Limits: chunks created by the bins (modelled chunks) are included. The model
does not track chunks that were never allocated or freed into an unknown bin.

## Top chunk size

`snapshot()` now includes `top_size`: the number of bytes left in the top
(wilderness) chunk. This helps plan House of Force style attacks and to see
how much space remains before the heap would grow.

```json
{
  "top": "0x555555001050",
  "top_size": 135088
}
```

Limits: `top_size` only goes down when the top chunk is split. The model does
not merge freed chunks back into the top chunk.

## Overlapping chunks

`snapshot()` now includes `overlaps`: pairs of live chunks whose memory ranges
overlap, with the number of overlapping bytes. Useful to confirm a primitive
actually produced an overlap. `overlaps()` returns the same list.

```json
{
  "overlaps": [
    {"a": 0, "b": 1, "a_addr": "0x555555001000", "b_addr": "0x555555001020", "bytes": 16}
  ]
}
```

Limits: only chunks tracked in `live_rids` are considered. The model does not
detect partial overlaps caused by out-of-bounds writes beyond the recorded
chunk size.

## Ejemplo real

Salida real de `heapcraft plan --target overlap --glibc 2.31 --depth 2 --json`
(cuando no hay plan, el JSON explica por qué):

```sh
$ python -m heapcraft.cli plan --target overlap --glibc 2.31 --depth 2 --json
{
  "schema_version": 1,
  "ok": false,
  "goal": "overlap",
  "glibc": "2.31",
  "size": "0x48",
  "max_depth": 2,
  "max_chunks": 4,
  "reason": "no plan within max_depth=2, max_nodes=60000, max_chunks=4"
}
```

Con más profundidad, el plan incluye metadatos (`ok`, `steps_count`,
`chunks_used`, `nodes`, `max_depth`, `max_chunks`) y la fuente de cada
asignación (`source` en `heap.live`).

Y `--json` para el objetivo poison con safe-linking:

```sh
$ python -m heapcraft.cli plan --target poison --glibc 2.35 --target-addr 0x7f0000002000 --json
{
  "schema_version": 1,
  "goal": "poison",
  "glibc": "2.35",
  "profiles": {
    "2.27": {
      "version": "2.27",
      "tcache_count": 7,
      "tcache_max": "0x410",
      "fast_max": "0x80",
      "key_check": false,
      "safe_linking": false
    },
    "2.31": {
      "version": "2.31",
      "tcache_count": 7,
      "tcache_max": "0x410",
      "fast_max": "0x80",
      "key_check": true,
      "safe_linking": false
    },
    "2.35": {
      "version": "2.35",
      "tcache_count": 7,
      "tcache_max": "0x410",
      "fast_max": "0x80",
      "key_check": true,
      "safe_linking": true
    },
    "2.43": {
      "version": "2.43",
      "tcache_count": 16,
      "tcache_max": "0x410",
      "fast_max": "0x0",
      "key_check": true,
      "safe_linking": true
    }
  },
  "requirements": "An allocation must return address 0x7f0000002000",
  "warnings": [],
  "steps": [
    {
      "kind": "alloc",
      "arg": 72,
      "variant": ""
    },
    {
      "kind": "free",
      "arg": 0,
      "variant": ""
    },
    {
      "kind": "edit",
      "arg": 0,
      "variant": "poison"
    },
    {
      "kind": "alloc",
      "arg": 72,
      "variant": ""
    },
    {
      "kind": "alloc",
      "arg": 72,
      "variant": ""
    }
  ],
  "nodes": 155,
  "target": "0x7f0000002000",
  "heap": {
    "profile": "2.35",
    "top": "0x555555001050",
    "tcache": {
      "0x50": [
        0,
        "0x7f0000002"
      ]
    },
    "fastbins": {},
    "unsorted": [],
    "live": [
      {
        "id": 1,
        "addr": "0x555555001000",
        "size": "0x50",
        "source": "top"
      },
      {
        "id": 2,
        "addr": "0x7f0000002000",
        "size": "0x50",
        "source": "tcache"
      }
    ]
  }
}
```

La sección `profiles` lista cada versión de glibc con sus campos clave.
`requirements` describe qué necesita el objetivo. `warnings` está vacío cuando
no hay advertencias (p.ej. cuando la versión del sistema está dentro del rango
verificado del perfil).

`schema_version` (ahora `1`) identifica el formato del JSON; campos nuevos se
añaden sin romper consumidores antiguos. Cada entrada de `live` incluye
`source` con el bin del que salió la asignación: `tcache`, `fastbin`,
`smallbin`, `unsorted` o `top`. Útil para comprobar que un `malloc` viene del
bin esperado antes de envenenar un enlace.

---

## 📏 Límites

- El planificador usa una sola talla de petición. Los trucos de tamaños
  distintos (split, mismatch) necesitan una sesión manual.
- Solo tres cargas de `edit` se prueban: borrar la clave, envenenar el enlace,
  basura. No hay lectura ni primitivas auxiliares.
- Un paso del plan es una sola operación. Un exploit real suele necesitar una
  lectura antes de la escritura.
- `--depth` por encima de 8 explora un espacio grande; el planificador deja en
  60.000 nodos.
- El modelo no cubre arenas por hilo, chunks `mmap`, el árbol de bins grandes,
  `malloc_consolidate` automático durante `malloc`/`calloc`, `MALLOC_PERTURB_`
  ni el valor exacto de `tcache_key`.

### Arquitectura del modelo

El modelo no es el allocador real. Reproduce las reglas de disposición que las
técnicas de explotación usan:

- Chunk de 16 bytes alineados, cabecera de 0x10, tamaño mínimo 0x20.
- Tcache: hasta 7 chunks por tamaño, LIFO; 16 desde la 2.43.
- Fastbins: LIFO, tamaños hasta 0x80, se usan cuando el tcache está lleno;
  desaparecen en la 2.43.
- Unsorted bin: FIFO, los enlaces apuntan al arena, se parte cuando una
  petición más pequeña entra.
- Clave del tcache desde la 2.29: doble free con la clave intacta aborta.
- Safe-linking desde la 2.32: `fd` se guarda como `ptr ^ (chunk >> 12)`.

Los perfiles modelados son 2.27, 2.31, 2.35 y 2.43. El CLI los imprime con
`heapcraft profiles`. El CI ejecuta `tools/compare_glibc.py --check` en
Ubuntu 22.04 y 24.04 para comparar cada perfil con un glibc real.

### Versiones probadas

El flujo de CI cubre:

- Linux: Ubuntu 22.04 y 24.04, con Python 3.10, 3.11, 3.12 y 3.13 en
  ubuntu-24.04.
- Windows: `windows-latest` con Python 3.12.
- macOS: `macos-latest` con Python 3.12.
- glibc real: Ubuntu 22.04 y 24.04 con `HEAPCRAFT_GLIBC_PROBES=1`.

Los tests contra glibc real se saltan salvo si `HEAPCRAFT_GLIBC_PROBES=1`, por
lo que no corren en máquinas sin glibc o fuera del job `glibc`.

### Qué no detecta

- Errores de tiempo real en un binario concreto: el modelo puede no coincidir
  con una construcción de libc específica.
- Técnicas que necesitan lectura, fugas de info o primitivas auxiliares.
- Casos con tamaños mezclados dentro del mismo plan.
- Arena locks, mmap chunks ni comportamiento por hilo.
- Cualquier exploit listo para usar: esto es una planificación, no un payload.

---

## 🛠️ Options

| Option | Meaning |
| --- | --- |
| `--target overlap` | Two live chunks share memory (default) |
| `--target poison` | An allocation returns a chosen address |
| `--target leak` | A chunk in the unsorted bin (its links point at the arena) |
| `--glibc 2.27\|2.31\|2.35` | Behaviour to model (default 2.31) |
| `--size BYTES` | Request size for every `malloc` (default `0x48`) |
| `--depth N` | Longest plan in steps (default 7) |
| `--target-addr ADDR` | Address for the poison goal (default `0x7f0000002000`) |
| `--max-chunks N` | Stop after this many allocations (default 4) |
| `--explain` | Print the final bins and live chunks |
| `--json` | Machine-readable output |

Exit codes: `0` plan found, `1` no plan, `2` bad input.

---

## 🧠 How the planner works

1. **State.** A heap is a set of chunks, bins, a top pointer and the ids the
   program still holds. Bins are linked through the user area, at the same
   offsets glibc uses, so a write to a freed chunk changes the bin.
2. **Search.** Breadth first over `malloc(size)`, `free(id)` and
   `edit(id, bytes)`. An edit is only tried on a freed chunk, because that is the
   use-after-free the technique needs. The first plan that reaches the goal is
   the shortest.
3. **Report.** The plan is replayed on a fresh heap so every line shows the real
   address, the bin the chunk went to, and the exact value written.

---

## 📏 Limits

- The planner tries a fixed request size. Mixed-size tricks (splitting, size
  mismatch) need a manual session.
- Only three edit payloads are tried: clear the key, poison the link, junk.
- One operation per plan step. A real exploit usually needs a read primitive
  before the write.
- `--depth` above 8 searches a large space. The planner stops at 60,000 nodes.

### Compare against a real glibc (Linux)

`tools/compare_glibc.py` calls the real `malloc`/`free` through `ctypes` and
prints the tcache order, the tcache limit, safe-linking, the unsorted bin and
the split result. Run it on a Linux box to check that the model matches your
libc:

```sh
python tools/compare_glibc.py
python tools/compare_glibc.py --check
```

It is not part of the test suite, because it needs the target libc. In CI the
`glibc` job (ubuntu-24.04) runs `--check` as a blocking check, and the
`glibc-report` job (ubuntu-22.04, glibc 2.35) publishes `glibc-2.35.json` on
the `glibc-report` branch without failing CI. The 2.35 probe was compared with
the model and no difference was found.

---

## 🧑‍💻 Development

```sh
python -m pip install -e .[dev]
python -m pytest -q
```

Tests must cover changed logic; coverage is checked in CI (>= 90%).

```src/heapcraft/allocator.py   the glibc model
src/heapcraft/planner.py     search and plan reporting
src/heapcraft/cli.py         command line
tests/                       allocator and planner tests, plus the glibc comparison
tools/probe_glibc.py         Linux-only comparison against the real libc
```

## Publicar una versión

1. Update the version in `pyproject.toml` and `src/heapcraft/__init__.py`.
2. Add a section to `CHANGELOG.md`.
3. Commit and push to `main`.
4. Create and push a tag: `git tag v0.4.0 && git push origin v0.4.0`.
5. The `release.yml` workflow checks that the tag matches `pyproject.toml`,
   builds wheel and sdist, and uploads them to the GitHub release.

## 📄 License

MIT. See [LICENSE](LICENSE).
