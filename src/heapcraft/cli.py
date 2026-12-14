"""Command-line interface for heapcraft."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .allocator import PROFILES
from .planner import GOALS, plan_with_reason

_EPILOG = (
    "This tool changes nothing: it models the glibc heap in memory and prints a\n"
    "sequence of calls. Nothing is run and no process is touched. Use it only on\n"
    "targets you own or have written permission to test."
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="heapcraft",
        description="Model the glibc heap and plan a known exploitation primitive.",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("-v", "--version", action="version", version="%(prog)s " + __version__)
    sub = parser.add_subparsers(dest="command", required=True)

    planner = sub.add_parser("plan", help="find a sequence of heap calls")
    planner.add_argument(
        "--target",
        default="overlap",
        choices=GOALS,
        help="the primitive to reach (default: overlap)",
    )
    planner.add_argument(
        "--glibc",
        default="2.31",
        choices=sorted(PROFILES),
        help="glibc behaviour to model (default: 2.31)",
    )
    planner.add_argument(
        "--size",
        default="0x48",
        metavar="BYTES",
        help="request size for every malloc (default: 0x48)",
    )
    planner.add_argument(
        "--depth", type=int, default=7, metavar="N", help="longest plan in steps (default: 7)"
    )
    planner.add_argument(
        "--target-addr",
        default="0x7f0000002000",
        metavar="ADDR",
        help="address for the poison goal (default: 0x7f0000002000)",
    )
    planner.add_argument(
        "--max-chunks",
        type=int,
        default=4,
        metavar="N",
        help="stop after this many allocations (default: 4)",
    )
    planner.add_argument("--json", action="store_true", help="machine-readable output")
    planner.add_argument(
        "--explain", action="store_true", help="print the final bins and live chunks"
    )
    planner.add_argument("-q", "--quiet", action="store_true", help="hide the summary")

    profiles = sub.add_parser("profiles", help="list the glibc behaviours")
    profiles.add_argument("--json", action="store_true", help="machine-readable output")
    return parser


def _plan(args) -> int:
    try:
        size = int(args.size, 0)
        target = int(args.target_addr, 0)
    except ValueError as exc:
        print(f"heapcraft: {exc}", file=sys.stderr)
        return 2
    if size < 1:
        print("heapcraft: --size must be positive", file=sys.stderr)
        return 2
    if args.depth < 1 or args.depth > 12:
        print("heapcraft: --depth must be between 1 and 12", file=sys.stderr)
        return 2

    try:
        result, reason = plan_with_reason(
            profile=args.glibc,
            goal=args.target,
            size=size,
            max_depth=args.depth,
            target=target,
            max_chunks=args.max_chunks,
        )
    except ValueError as exc:
        if args.json:
            print(
                json.dumps(
                    {
                        "schema_version": 1,
                        "ok": False,
                        "goal": args.target,
                        "glibc": args.glibc,
                        "size": f"0x{size:x}",
                        "max_depth": args.depth,
                        "max_chunks": args.max_chunks,
                        "reason": str(exc),
                    },
                    indent=2,
                )
            )
        else:
            print(
                f"heapcraft: no plan for {args.target} within {args.depth} steps on glibc {args.glibc}: {exc}",
                file=sys.stderr,
            )
        return 1
    if result is None:
        if args.json:
            print(
                json.dumps(
                    {
                        "schema_version": 1,
                        "ok": False,
                        "goal": args.target,
                        "glibc": args.glibc,
                        "size": f"0x{size:x}",
                        "max_depth": args.depth,
                        "max_chunks": args.max_chunks,
                        "reason": reason,
                    },
                    indent=2,
                )
            )
        else:
            print(
                f"heapcraft: no plan for {args.target} within {args.depth} steps on glibc {args.glibc}: {reason}",
                file=sys.stderr,
            )
        return 1

    if args.json:
        # Build the requirements description for this goal
        if args.target == "overlap":
            requirements = "Two live chunks must share memory (overlap)"
        elif args.target == "poison":
            requirements = f"An allocation must return address 0x{target:x}"
        elif args.target == "leak":
            requirements = "A chunk must be in the unsorted bin"
        else:
            requirements = ""

        # Collect warnings from stderr capture
        warnings: list[str] = []
        payload = {
            "schema_version": 1,
            "ok": True,
            "goal": result.goal,
            "glibc": result.profile.version,
            "profiles": {
                name: {
                    "version": p.version,
                    "tcache_count": p.tcache_count,
                    "tcache_max": f"0x{p.tcache_max:x}",
                    "fast_max": f"0x{p.fast_max:x}" if p.fastbins else "removed",
                    "key_check": p.key_check,
                    "safe_linking": p.safe_linking,
                }
                for name, p in sorted(PROFILES.items())
            },
            "requirements": requirements,
            "warnings": warnings,
            "steps": [
                {"kind": step.kind, "arg": step.arg, "variant": step.variant}
                for step in result.steps
            ],
            "steps_count": len(result.steps),
            "chunks_used": sum(1 for step in result.steps if step.kind == "alloc"),
            "nodes": result.nodes,
            "max_depth": args.depth,
            "max_chunks": args.max_chunks,
            "target": f"0x{result.target:x}",
            "heap": result.heap.snapshot() if result.heap else None,
        }
        if result.goal == "leak":
            payload["leak"] = [
                {
                    "chunk": f"0x{item['chunk']:x}",
                    "fd": f"0x{item['fd']:x}",
                    "bk": f"0x{item['bk']:x}",
                    "points_to": item["points_to"],
                }
                for item in result.leak
            ]
        print(json.dumps(payload, indent=2))
        return 0

    for line in result.lines():
        print(line)
    if args.explain and result.heap is not None:
        print(json.dumps(result.heap.snapshot(), indent=2))
    if not args.quiet:
        print(
            f"heapcraft: {result.goal} on glibc {result.profile.version} in "
            f"{len(result.steps)} steps, {result.nodes} nodes searched",
            file=sys.stderr,
        )
    return 0


def _profiles(args) -> int:
    if args.json:
        print(
            json.dumps(
                {
                    "schema_version": 1,
                    "profiles": {
                        name: {
                            "version": profile.version,
                            "tcache_count": profile.tcache_count,
                            "tcache_max": profile.tcache_max,
                            "fast_max": profile.fast_max,
                            "key_check": profile.key_check,
                            "safe_linking": profile.safe_linking,
                        }
                        for name, profile in sorted(PROFILES.items())
                    },
                },
                indent=2,
            )
        )
        return 0
    for name, profile in sorted(PROFILES.items()):
        print(f"{name}: {profile.describe()}")
    return 0


def _main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "plan":
        return _plan(args)
    return _profiles(args)


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
