"""Benchmark the heapcraft planner for time and memory.

Run:
    python -m bench.bench_planner
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from heapcraft.allocator import PROFILES
from heapcraft.planner import plan


def _bench_one(profile_name, goal, size, max_depth, target, max_nodes, max_chunks, repeat=3):
    profile = PROFILES[profile_name]

    times = []

    for _ in range(repeat):
        start = time.perf_counter()

        result = plan(
            profile,
            goal,
            size=size,
            max_depth=max_depth,
            target=target,
            max_nodes=max_nodes,
            max_chunks=max_chunks,
        )

        elapsed = time.perf_counter() - start
        times.append(elapsed)

    return {
        "profile": profile_name,
        "goal": goal,
        "size": size,
        "max_depth": max_depth,
        "target": target,
        "max_nodes": max_nodes,
        "max_chunks": max_chunks,
        "repeat": repeat,
        "times_s": times,
        "time_min_s": min(times),
        "time_max_s": max(times),
        "time_mean_s": sum(times) / len(times),
        "plan_found": result is not None,
        "steps_in_plan": len(result.steps) if result else 0,
        "nodes_explored": result.nodes if result else 0,
    }


def main():
    bench_dir = Path(__file__).resolve().parents[1] / "bench"
    bench_dir.mkdir(parents=True, exist_ok=True)

    cases = [
        # small workload
        ("2.31", "overlap", 0x48, 7, 0x7F0000002000, 60_000, 4),
        # medium workload: leak goal with large allocation
        ("2.31", "leak", 0x500, 3, 0x7F0000002000, 60_000, 4),
        # larger search space
        ("2.35", "poison", 0x48, 8, 0x7F0000002000, 60_000, 4),
    ]

    results = [_bench_one(*c) for c in cases]

    out_path = bench_dir / "RESULTS.md"
    with out_path.open("w", encoding="utf-8") as f:
        f.write("# Planner benchmarks\n\n")
        f.write("```\n")
        f.write(f"run time: {time.strftime('%Y-%m-%d %H:%M:%S %Z')}\n")
        f.write("platform: local\n\n")
        f.write(json.dumps(results, indent=2))
        f.write("\n```\n\n")
        for r in results:
            f.write(f"## {r['profile']} {r['goal']} size=0x{r['size']:x}\n\n")
            f.write(f"- goal: {r['goal']}\n")
            f.write(f"- size: 0x{r['size']:x}\n")
            f.write(f"- max_depth: {r['max_depth']}\n")
            f.write(f"- plan found: {r['plan_found']}\n")
            f.write(f"- steps: {r['steps_in_plan']}\n")
            f.write(f"- nodes explored: {r['nodes_explored']}\n")
            if r["plan_found"]:
                f.write(f"- time min: {r['time_min_s']:.6f}s\n")
                f.write(f"- time max: {r['time_max_s']:.6f}s\n")
                f.write(f"- time mean: {r['time_mean_s']:.6f}s\n")
            else:
                f.write("- time: n/a (no plan)\n")
            f.write("\n")

    print("Wrote", out_path)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
