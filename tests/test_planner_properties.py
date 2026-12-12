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

import copy
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from heapcraft.allocator import Heap, PROFILES
from heapcraft.planner import GOALS, Plan, Step, _apply, _candidates, _reaches, plan


def _new_heap(profile=None):
    if profile is None:
        profile = PROFILES["2.31"]
    heap = Heap(profile)
    heap.signature()
    return heap


def _profile_for(state_or_profile):
    if isinstance(state_or_profile, str):
        return PROFILES[state_or_profile]
    if hasattr(state_or_profile, "profile"):
        return state_or_profile.profile
    return PROFILES["2.31"]


def _plan_for_state_and_requests(state_or_profile, requests):
    profile = _profile_for(state_or_profile)
    heap = _new_heap(profile)
    goal = "overlap"
    size = 0x48
    return plan(heap, goal, size=size, max_depth=7, max_chunks=4)


def _chunk_ids_used(plan):
    """Return the ordered list of chunk handles touched in the plan.

    The planner uses rid (request id) as the chunk handle in Step.arg.
    """
    ids = []
    for step in plan.steps:
        ids.append(step.arg)
    return ids


def _request_list_from_plan(plan):
    """Convert a Plan into the list of requests it represents, in order.

    This is the deterministic inverse we check against.
    """
    out = []
    for step in plan.steps:
        if step.kind == "alloc":
            out.append({"type": "alloc", "size": step.arg})
        elif step.kind == "free":
            out.append({"type": "free", "idx": step.arg})
        elif step.kind == "edit":
            out.append({"type": "edit", "idx": step.arg, "variant": step.variant})
        else:
            out.append({"type": "unknown", "kind": step.kind})
    return out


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
        new_heap = copy.deepcopy(heap)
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


# ---- fixtures ----

VALIDATION_FIXTURES = [
    "tests/fixtures/state_basic.json",
    "tests/fixtures/state_tcache.json",
    "tests/fixtures/state_fastbin.json",
]


@pytest.fixture(scope="module")
def fixture_paths():
    root = Path(__file__).resolve().parents[1]
    paths = [root / p for p in VALIDATION_FIXTURES]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        pytest.skip(f"missing planner fixtures: {', '.join(missing)}")
    return paths


@pytest.fixture(scope="module")
def fixture_states(fixture_paths):
    from heapcraft.allocator import PROFILES

    states = []
    for path in fixture_paths:
        data = json.loads(path.read_text())
        profile_name = data.get("profile") or data.get("glibc") or "2.31"
        profile = PROFILES[profile_name]
        heap = Heap(profile)
        heap.signature()
        states.append(heap)
    return states


@pytest.fixture(scope="module")
def fixture_profile():
    return PROFILES["2.31"]


# ---- strategies ----

# We only generate states that we know are valid, by reusing real input files
# as templates and mutating numeric fields inside safe bounds. This keeps the
# tests deterministic enough for CI while still covering many planner inputs.
#
# The planner input is a list of requested primitives. Each primitive is a
# small dict with at least a "type" key and a "size" key when relevant.

primitive_type_strategy = st.sampled_from(["alloc", "free", "realloc", "overflow"])


@st.composite
def primitive_strategy(draw):
    prim_type = draw(primitive_type_strategy)
    item: dict = {"type": prim_type}
    if prim_type in ("alloc", "realloc"):
        item["size"] = draw(st.integers(min_value=0x20, max_value=0x10000))
        if prim_type == "realloc":
            item["old_size"] = draw(st.integers(min_value=0x20, max_value=0x10000))
    if prim_type == "free":
        item["idx"] = draw(st.integers(min_value=0, max_value=7))
    if prim_type == "overflow":
        item["idx"] = draw(st.integers(min_value=0, max_value=7))
        item["pivot"] = draw(st.integers(min_value=1, max_value=0x100))
    return item


@st.composite
def request_strategy(draw):
    count = draw(st.integers(min_value=0, max_value=6))
    requests = [draw(primitive_strategy()) for _ in range(count)]
    return requests


# ---- fixtures ----

VALIDATION_FIXTURES = [
    "tests/fixtures/state_basic.json",
    "tests/fixtures/state_tcache.json",
    "tests/fixtures/state_fastbin.json",
]


@pytest.fixture(scope="module")
def fixture_paths():
    root = Path(__file__).resolve().parents[1]
    paths = [root / p for p in VALIDATION_FIXTURES]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        pytest.skip(f"missing planner fixtures: {', '.join(missing)}")
    return paths


@pytest.fixture(scope="module")
def fixture_states(fixture_paths):
    states = []
    for path in fixture_paths:
        data = json.loads(path.read_text())
        states.append(_state_from_dict(data))
    return states


# ---- invariants ----


def _chunk_ids_used(plan):
    """Return the ordered list of chunk ids touched in the plan, if the plan
    carries chunk id bookkeeping. Falls back to an empty list if the plan
    representation does not include explicit ids.
    """
    ids = []
    for step in plan:
        cid = step.get("chunk_id") or step.get("id") or step.get("chunk")
        if cid is not None:
            ids.append(cid)
    return ids


def _request_satisfied(plan, requests):
    """Best-effort check that each request is answered by a step in the plan.

    This is intentionally lenient: it matches by primitive type and by the
    most visible numeric field (size, old_size, idx, pivot).
    """
    remaining = list(requests)
    used = []
    for step in plan:
        matched = None
        for req in remaining:
            if step.get("type") != req.get("type"):
                continue
            if "size" in req and step.get("size") != req.get("size"):
                continue
            if "old_size" in req and step.get("old_size") != req.get("old_size"):
                continue
            if "idx" in req and step.get("idx") != req.get("idx"):
                continue
            if "pivot" in req and step.get("pivot") != req.get("pivot"):
                continue
            matched = req
            break
        if matched is not None:
            remaining.remove(matched)
            used.append(matched)
    return remaining, used


def _permissible_primitive(state, request):
    """Check whether a state permits a given primitive.

    This is a model-side check: if the planner is correct, it should never
    emit a step that is impossible from the state it was given.
    """
    from heapcraft.model import is_primitive_possible

    return is_primitive_possible(state, request)


@given(requests=request_strategy())
@settings(max_examples=200, deadline=None)
def test_plan_no_chunk_reused_twice(requests, fixture_states):
    """The same chunk must not appear in two different steps of a plan."""
    for state in fixture_states:
        plan = plan_from_state(state, requests)
        ids = _chunk_ids_used(plan)
        if ids:
            assert len(ids) == len(set(ids)), (
                f"chunk reused: {ids}"
            )


@given(requests=request_strategy())
@settings(max_examples=200, deadline=None)
def test_plan_respects_requested_sizes(requests, fixture_states):
    """Every requested primitive must appear in the plan with the requested size.

    We do not assert on unrelated fields; we only check that the planner
    does not silently change a requested size.
    """
    for state in fixture_states:
        plan = plan_from_state(state, requests)
        remaining, used = _request_satisfied(plan, requests)
        assert not remaining, (
            f"requested primitives not in plan: {remaining}"
        )


@given(requests=request_strategy())
@settings(max_examples=200, deadline=None)
def test_plan_does_not_use_impossible_primitive(requests, fixture_states):
    """No step in the plan should use a primitive that the current state forbids."""
    for state in fixture_states:
        plan = plan_from_state(state, requests)
        for step in plan:
            request = step
            if not _permissible_primitive(state, request):
                pytest.fail(f"plan uses impossible primitive from state: {request}")


def test_plan_is_deterministic_across_runs(fixture_states):
    """The same input must yield the same plan on repeated calls."""
    import importlib

    for state in fixture_states:
        requests = [
            {"type": "alloc", "size": 0x100},
            {"type": "free", "idx": 0},
            {"type": "alloc", "size": 0x200},
        ]
        first = plan_from_state(state, requests)
        # Reload the planner module to clear any module-level caches.
        importlib.reload(plan_from_state.__module__)
        second = plan_from_state(state, requests)
        assert first == second, "plan is not deterministic for identical input"


@given(requests=request_strategy())
@settings(max_examples=200, deadline=None)
def test_plan_deterministic_same_input_same_output(requests, fixture_states):
    """Across repeated calls with the same input, the output must be identical."""
    import importlib

    for state in fixture_states:
        first = plan_from_state(state, requests)
        importlib.reload(plan_from_state.__module__)
        second = plan_from_state(state, requests)
        assert first == second, "plan is not deterministic across calls"
