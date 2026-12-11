# heapcraft

heapcraft models the glibc heap and plans heap-operation sequences that reach a known primitive (overlap, leak, poison).

## Run

```sh
python -m pip install -e .[dev]
python -m pytest --cov --cov-fail-under=85
python -m ruff check .
```

## Structure

`src/heapcraft/allocator.py` — glibc model (tcache, fastbins, unsorted bin, key check, safe-linking).
`src/heapcraft/planner.py` — breadth-first search for a plan.
`src/heapcraft/cli.py` — command line (`plan`, `profiles`).
`tests/` — allocator and planner tests, plus the real-glibc comparison.
`tools/compare_glibc.py` — Linux-only: compare the model with the real libc.

## Adding a primitive

Add the goal to `planner.GOALS`, write a test in `tests/test_planner.py`, and add the relevant allocator rule to `allocator.py`.

## Do not touch

`tools/probe_glibc.py` is Linux-only and not part of CI. Do not make it a hard requirement.
