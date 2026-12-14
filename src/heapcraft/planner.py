"""Plan a short sequence of heap operations that reaches a known primitive.

The planner is breadth first over three operations: `malloc`, `free` and `edit`
(write to a chunk, including a freed one). A goal is a property of the heap
state. The search stops at the first plan that reaches it, so the result is the
shortest plan for that goal, in this model.
"""

from __future__ import annotations

import copy
import sys
from collections import deque
from dataclasses import dataclass, field

from .allocator import PROFILES, Heap, HeapError, Profile, p64

MAX_NODES = 60_000

GOALS = ("overlap", "poison", "leak")
EDIT_VARIANTS = ("clear_key", "poison", "junk")


@dataclass
class Step:
    kind: str  # "alloc", "free" or "edit"
    arg: int = 0  # size for alloc, request id for free and edit
    variant: str = ""  # edit only


@dataclass
class Plan:
    goal: str
    profile: Profile
    steps: list[Step] = field(default_factory=list)
    heap: Heap | None = None
    nodes: int = 0
    target: int = 0
    leak: list[dict[str, int | str]] = field(default_factory=list)

    def lines(self) -> list[str]:
        """Replay the plan and describe every step with real addresses."""
        heap = Heap(self.profile)
        out = []
        for index, step in enumerate(self.steps, 1):
            if step.kind == "alloc":
                rid = heap.malloc(step.arg)
                out.append(
                    f"{index:2}. {_name(rid)} = malloc(0x{step.arg:x})"
                    f"        -> 0x{heap.by_rid[rid].addr:x} ({heap.by_rid[rid].source})"
                )
            elif step.kind == "free":
                chunk = heap.by_rid[step.arg]
                where = chunk.addr
                heap.free(step.arg)
                out.append(f"{index:2}. free({_name(step.arg)})  (0x{where:x}) -> {chunk.where}")
            else:
                chunk = heap.by_rid[step.arg]
                if step.variant == "clear_key":
                    heap.edit(step.arg, b"\x00" * 8, 8)
                    out.append(
                        f'{index:2}. edit({_name(step.arg)}, 0, "")  '
                        f"clear the tcache key at 0x{chunk.addr:x}"
                    )
                elif step.variant == "poison":
                    value = heap.link_value(chunk.addr, self.target)
                    heap.edit(step.arg, p64(value), 0)
                    out.append(
                        f"{index:2}. edit({_name(step.arg)}, 0, "
                        f"0x{value:x})  fd -> 0x{self.target:x}"
                    )
                else:
                    heap.edit(step.arg, b"A" * 8, 0)
                    out.append(f"{index:2}. edit({_name(step.arg)}, 0, junk)")
        if self.goal == "leak":
            leaks = heap.unsorted_leaks()
            for leak in leaks:
                out.append(
                    f"    leak: chunk 0x{leak['chunk']:x} fd=0x{leak['fd']:x} bk=0x{leak['bk']:x}"
                )
        return out


def _name(rid: int) -> str:
    return chr(ord("a") + rid) if rid < 26 else f"c{rid}"


def _overlaps(heap: Heap) -> bool:
    live = sorted(
        (chunk.addr, chunk.size, rid) for rid, chunk in zip(sorted(heap.live_rids), heap.live())
    )
    for index in range(len(live) - 1):
        start, size, _rid = live[index]
        next_start, _next_size, _next_rid = live[index + 1]
        if start + size - 0x8 > next_start:
            return True
    return False


def _reaches(goal: str, heap: Heap, target: int) -> bool:
    if goal == "overlap":
        return _overlaps(heap)
    if goal == "poison":
        return any(chunk.addr == target for chunk in heap.live())
    if goal == "leak":
        return bool(heap.unsorted)
    raise ValueError(f"unknown goal {goal!r}")


def _apply(heap: Heap, step: Step, target: int) -> None:
    if step.kind == "alloc":
        heap.malloc(step.arg)
        return
    if step.kind == "free":
        heap.free(step.arg)
        return
    if step.kind == "edit":
        chunk = heap.by_rid.get(step.arg)
        if chunk is None:
            raise HeapError(f"no allocation {step.arg}")
        if step.variant == "clear_key":
            heap.edit(step.arg, b"\x00" * 8, 8)
        elif step.variant == "poison":
            heap.edit(step.arg, p64(heap.link_value(chunk.addr, target)), 0)
        else:
            heap.edit(step.arg, b"A" * 8, 0)
        return
    raise ValueError(f"unknown step {step.kind!r}")


def _candidates(heap: Heap, size: int, max_chunks: int = 4) -> list[Step]:
    """Operations to try, in the order most likely to help."""
    out = [Step("alloc", size)] if heap.next_rid < max_chunks else []
    for rid in sorted(heap.by_rid):
        out.append(Step("free", rid))
    for rid, chunk in sorted(heap.by_rid.items()):
        if chunk.in_use:
            continue  # an edit only matters once the chunk is in a bin
        for variant in EDIT_VARIANTS:
            out.append(Step("edit", rid, variant))
    return out


def plan(
    profile: Profile | str = PROFILES["2.31"],
    goal: str = "overlap",
    size: int = 0x48,
    max_depth: int = 7,
    target: int = 0x7F0000002000,
    max_nodes: int = MAX_NODES,
    max_chunks: int = 4,
    system_glibc: str | None = None,
) -> Plan | None:
    """Find the shortest plan, or None. Raises ValueError for unknown goals."""
    result, _reason = plan_with_reason(
        profile=profile,
        goal=goal,
        size=size,
        max_depth=max_depth,
        target=target,
        max_nodes=max_nodes,
        max_chunks=max_chunks,
        system_glibc=system_glibc,
    )
    return result


def plan_with_reason(
    profile: Profile | str = PROFILES["2.31"],
    goal: str = "overlap",
    size: int = 0x48,
    max_depth: int = 7,
    target: int = 0x7F0000002000,
    max_nodes: int = MAX_NODES,
    max_chunks: int = 4,
    system_glibc: str | None = None,
) -> tuple[Plan | None, str]:
    """Find the shortest plan, or (None, reason). Raises ValueError for bad input."""
    if isinstance(profile, str):
        if profile not in PROFILES:
            raise ValueError(
                f"unknown glibc profile {profile!r}; choose from {', '.join(sorted(PROFILES))}"
            )
        profile = PROFILES[profile]
    if profile.glibc_min or profile.glibc_max:
        # Compare glibc versions as "2.27" style strings
        ver = profile.version
        mn = profile.glibc_min or "0"
        mx = profile.glibc_max or "99"
        # Simple comparison: split on dot and compare major.minor
        try:
            v_parts = ver.split(".")
            m_parts = mn.split(".")
            x_parts = mx.split(".")
            v_key = (
                int(v_parts[0]) * 1000 + int(v_parts[1])
                if len(v_parts) > 1
                else int(v_parts[0]) * 1000
            )
            m_key = (
                int(m_parts[0]) * 1000 + int(m_parts[1])
                if len(m_parts) > 1
                else int(m_parts[0]) * 1000
            )
            x_key = (
                int(x_parts[0]) * 1000 + int(x_parts[1])
                if len(x_parts) > 1
                else int(x_parts[0]) * 1000
            )
            if not (m_key <= v_key <= x_key):
                print(
                    f"warning: {goal} primitive only verified for glibc {profile.glibc_min or '?'}-{profile.glibc_max or '?'}, "
                    f"modeling {ver} may give incomplete results",
                    file=sys.stderr,
                )
        except (ValueError, IndexError):
            pass

    if system_glibc is None:
        from .allocator import glibc_version

        system_glibc = glibc_version()

    if system_glibc and profile.glibc_min and profile.glibc_max:
        try:
            s_parts = system_glibc.split(".")
            s_key = (
                int(s_parts[0]) * 1000 + int(s_parts[1])
                if len(s_parts) > 1
                else int(s_parts[0]) * 1000
            )
            mn = profile.glibc_min
            mx = profile.glibc_max
            m_parts = mn.split(".")
            x_parts = mx.split(".")
            m_key = (
                int(m_parts[0]) * 1000 + int(m_parts[1])
                if len(m_parts) > 1
                else int(m_parts[0]) * 1000
            )
            x_key = (
                int(x_parts[0]) * 1000 + int(x_parts[1])
                if len(x_parts) > 1
                else int(x_parts[0]) * 1000
            )
            if not (m_key <= s_key <= x_key):
                print(
                    f"warning: {goal} primitive verified for glibc {mn}-{mx}, "
                    f"but this system runs glibc {system_glibc} which is outside that range",
                    file=sys.stderr,
                )
        except (ValueError, IndexError):
            pass
    if goal not in GOALS:
        raise ValueError(f"unknown goal {goal!r}; choose from {', '.join(GOALS)}")
    if size < 1:
        raise ValueError("size must be positive")
    if size > 0x100000:
        raise ValueError(
            "size must be <= 0x100000 (this model does not handle very large requests)"
        )
    if max_depth < 1:
        raise ValueError("max_depth must be at least 1")
    if max_chunks < 1:
        raise ValueError("max_chunks must be at least 1")

    start = Heap(profile)
    start.signature()
    queue: deque[tuple[Heap, list[Step]]] = deque([(start, [])])
    nodes = 0
    seen: set[tuple] = {start.signature()}
    while queue:
        heap, steps = queue.popleft()
        if len(steps) >= max_depth:
            continue
        for step in _candidates(heap, size, max_chunks):
            nodes += 1
            if nodes > max_nodes:
                return None, f"node limit reached ({max_nodes}) before finding a plan"
            new_heap = copy.deepcopy(heap)
            try:
                _apply(new_heap, step, target)
            except HeapError:
                continue
            new_steps = [*steps, step]
            if _reaches(goal, new_heap, target):
                leak_info = new_heap.unsorted_leaks() if goal == "leak" else []
                return Plan(goal, profile, new_steps, new_heap, nodes, target, leak_info), "ok"
            signature = new_heap.signature()
            if signature in seen:
                continue
            seen.add(signature)
            queue.append((new_heap, new_steps))
    return (
        None,
        f"no plan within max_depth={max_depth}, max_nodes={max_nodes}, max_chunks={max_chunks}",
    )
