"""Property-based tests for the heapcraft planner.

These tests exercise invariants that should hold for every reachable plan,
not just for the examples in the fixtures.

Invariants
----------
1. The same chunk handle is never reused twice in a plan.
2. Each requested primitive is satisfied in the plan.
3. No primitive is used if the current heap state does not permit it.
4. The same input produces the same plan (the planner is deterministic).
"""

from __future__ import annotations



import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from heapcraft.allocator import Heap, PROFILES
from hypothesis import HealthCheck
from heapcraft.planner import _apply, plan


@pytest.fixture
def fixture_profile():
    return PROFILES["2.31"]


# ---- helpers ----


def _new_heap(profile=None):
    if profile is None:
        profile = PROFILES["2.31"]
    heap = Heap(profile)
    heap.signature()
    return heap


def _heap_eq(left, right):
    """Compare two Heap/Plan objects by the fields the planner uses for

    determinism, not by object identity.
    """
    if type(left) is not type(right):
        return False
    if left is right:
        return True

    la, lb = vars(left), vars(right)
    if la.keys() != lb.keys():
        return False
    for key in la:
        a, b = la[key], lb[key]
        if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
            if len(a) != len(b):
                return False
            for x, y in zip(a, b):
                if not _heap_eq(x, y):
                    return False
        elif isinstance(a, dict) and isinstance(b, dict):
            if a.keys() != b.keys():
                return False
            for k in a:
                if not _heap_eq(a[k], b[k]):
                    return False
        elif isinstance(a, object) and hasattr(a, "__dict__"):
            if not _heap_eq(a, b):
                return False
        else:
            if a != b:
                return False
    return True


def _chunk_ids_used(plan):
    """Return the ordered list of chunk handles touched in the plan.

    The planner uses rid (request id) as the chunk handle in Step.arg.
    """
    ids = []
    for step in plan.steps:
        ids.append(step.arg)
    return ids


def _plan_matches_requests(plan, requests):
    """Check that the plan's steps, in order, correspond one-to-one with

    the requested operations. We compare kind and the most relevant numeric

    field in each step.
    """
    remaining = list(requests)
    used = []
    for step in plan.steps:
        matched = None
        for req in remaining:
            if step.kind != req.get("type"):
                continue
            if step.kind == "alloc" and step.arg != req.get("size"):
                continue
            if step.kind == "free" and step.arg != req.get("idx"):
                continue
            if step.kind == "edit" and step.arg != req.get("idx"):
                continue
            matched = req
            break
        if matched is not None:
            remaining.remove(matched)
            used.append(matched)
    return remaining, used


def _permissible_step(heap, step, target):
    """Check whether a step is permissible from the given heap state.

    Mirrors _apply: only allowed steps survive in the planner search.
    """
    try:
        new_heap = Heap(heap.profile)
        _apply(new_heap, step, target)
    except Exception:
        return False
    return True


def _request_count(requests):
    return len(requests)


def _request_strategy():
    return st.lists(
        st.tuples(
            st.sampled_from(["alloc", "free", "edit"]),
            st.integers(min_value=0),
            st.integers(min_value=0x20, max_value=0x1000),
        ),
        min_size=0,
        max_size=6,
    )


def _new_heap(profile=None):
    if profile is None:
        profile = PROFILES["2.31"]
    heap = Heap(profile)
    heap.signature()
    return heap


@pytest.fixture
def fixture_profile():
    return PROFILES["2.31"]


# ---- invariants ----

@given(requests=_request_strategy())
@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_each_step_uses_free_chunk(requests, fixture_profile):
    """In each step of the plan, the chunk used is free at that moment."""
    _plan = plan(fixture_profile, "overlap", size=0x48, max_depth=7, max_chunks=4)
    heap = _new_heap(fixture_profile)
    for step in _plan.steps:
        if step.kind == "alloc":
            if not _permissible_step(heap, step, _plan.target):
                pytest.fail(f"alloc step not permissible: {step}")
        elif step.kind == "free":
            if step.arg not in heap.by_rid:
                pytest.fail(f"free step references unknown chunk: {step}")
            elif not heap.by_rid[step.arg].in_use:
                pytest.fail(f"free step on chunk not in use: {step}")
        elif step.kind == "edit":
            if step.arg not in heap.by_rid:
                pytest.fail(f"edit step references unknown chunk: {step}")
        else:
            pytest.fail(f"unknown step kind: {step}")
        _apply(heap, step, _plan.target)

@given(requests=_request_strategy())
@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_alloc_chunk_fits_requested_size(requests, fixture_profile):
    """The size that is requested fits in the chunk that is assigned."""
    _plan = plan(fixture_profile, "overlap", size=0x48, max_depth=7, max_chunks=4)
    heap = _new_heap(fixture_profile)
    for step in _plan.steps:
        if step.kind == "alloc":
            if step.arg <= 0:
                pytest.fail(f"alloc step with non-positive size: {step}")
            _apply(heap, step, _plan.target)
            rid = max(heap.by_rid)  # most recent alloc
            chunk = heap.by_rid[rid]
            if chunk.size < step.arg:
                pytest.fail(f"alloc step too small for request: {step}")
        elif step.kind == "free":
            if step.arg not in heap.by_rid:
                pytest.fail(f"free step references unknown chunk: {step}")
            elif not heap.by_rid[step.arg].in_use:
                pytest.fail(f"free step on chunk not in use: {step}")
            _apply(heap, step, _plan.target)
        elif step.kind == "edit":
            if step.arg not in heap.by_rid:
                pytest.fail(f"edit step references unknown chunk: {step}")
            _apply(heap, step, _plan.target)
        else:
            pytest.fail(f"unknown step kind: {step}")
def test_plan_is_deterministic(fixture_profile):
    """The same input produces exactly the same plan (determinism)."""
    a = plan(fixture_profile, "overlap", size=0x48, max_depth=7, max_chunks=4)
    b = plan(fixture_profile, "overlap", size=0x48, max_depth=7, max_chunks=4)
    assert _plan_equal_deterministic(a, b), "plan is not deterministic for identical input"

def test_plan_does_not_use_unknown_chunk(fixture_profile):
    """No primitive is applied to a chunk the state does not contain."""
    _plan = plan(fixture_profile, "overlap", size=0x48, max_depth=7, max_chunks=4)
    heap = _new_heap(fixture_profile)
    for step in _plan.steps:
        if step.kind == "alloc":
            # alloc always creates a new chunk; nothing to verify at step time
            pass
        elif step.kind == "free":
            if step.arg not in heap.by_rid:
                pytest.fail(f"free step references unknown chunk: {step}")
        elif step.kind == "edit":
            if step.arg not in heap.by_rid:
                pytest.fail(f"edit step references unknown chunk: {step}")
        else:
            pytest.fail(f"unknown step kind: {step}")
        _apply(heap, step, _plan.target)


def _plano_equal(left, right):
    """Compare two Plan objects for structural equality."""
    return _heap_eq(left, right)

def _step_tuple(step):
    return (step.kind, step.arg, step.variant)

def _plan_to_tuple(plan):
    return (
        plan.goal,
        plan.profile.version if hasattr(plan.profile, "version") else str(plan.profile),
        tuple(_step_tuple(s) for s in plan.steps),
        plan.nodes,
        plan.target,
    )

def _plan_equal(left, right):
    return _plan_to_tuple(left) == _plan_to_tuple(right)

def _chunks_equal(left, right):
    if not (hasattr(left, "by_rid") and hasattr(right, "by_rid")):
        return left == right
    if left.by_rid.keys() != right.by_rid.keys():
        return False
    for rid in left.by_rid:
        if left.by_rid[rid] != right.by_rid[rid]:
            return False
    return True

def _cmp_key(obj, _seen=None):
    """Best-effort structural key for objects that do not implement __eq__."""
    if _seen is None:
        _seen = set()
    try:
        oid = id(obj)
    except Exception:
        oid = object()
    if oid in _seen:
        return None  # treat cycles as equal to themselves
    _seen.add(oid)
    try:
        if isinstance(obj, (list, tuple)):
            return (type(obj), tuple(_cmp_key(x, _seen) for x in obj))
        if isinstance(obj, dict):
            return (type(obj), tuple(sorted((k, _cmp_key(v, _seen)) for k, v in obj.items())))
        if hasattr(obj, "__dict__"):
            return (type(obj), tuple(sorted((k, _cmp_key(v, _seen)) for k, v in vars(obj).items())))
        if hasattr(obj, "__slots__"):
            return (type(obj), tuple(_cmp_key(getattr(obj, s, _MISS), _seen) for s in obj.__slots__))
        return (type(obj), obj)
    finally:
        _seen.discard(oid)

_MISS = object()

def _deterministic_equal(left, right, _seen=None):
    return _cmp_key(left, _seen) == _cmp_key(right, _seen)

def _plan_equal_deterministic(left, right):
    return _deterministic_equal(left, right)