"""Tests for concrete CLI behaviours and for the error paths on corrupted heap
state or input.

Each test checks the real exit code or error message, not the internal model.
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from heapcraft.allocator import PROFILES, DoubleFree, Heap, HeapError, chunk_size

CLI = [sys.executable, "-m", "heapcraft.cli"]


# ---- helpers ----


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(CLI + list(args), capture_output=True, text=True)


def exit_code(*args: str) -> int:
    return run_cli(*args).returncode


def plan_json(*args: str) -> dict:
    r = run_cli("plan", "--json", *args)
    assert r.returncode == 0, (r.returncode, r.stderr)
    return json.loads(r.stdout)


def plan_text(*args: str) -> tuple[str, str]:
    r = run_cli("plan", *args)
    assert r.returncode == 0, (r.returncode, r.stderr)
    return r.stdout, r.stderr


# ---- corrupted heap state ----


def test_free_unknown_id_raises():
    h = Heap()
    with pytest.raises(HeapError, match="no allocation with id"):
        h.free(999)


def test_malloc_huge_raises():
    h = Heap()
    with pytest.raises(HeapError, match="large"):
        h.malloc(0x200000)


def test_chunk_size_zero_raises():
    with pytest.raises(HeapError):
        chunk_size(0)


def test_edit_on_freed_chunk_is_allowed():
    h = Heap()
    a = h.malloc(0x48)
    h.free(a)
    h.edit(a, b"\x41" * 8, 0)
    assert h.by_rid[a].user[:8] == b"\x41" * 8


def test_double_free_with_intact_key_is_rejected():
    h = Heap(PROFILES["2.31"])
    a = h.malloc(0x48)
    h.free(a)
    with pytest.raises(DoubleFree):
        h.free(a)


# ---- CLI error paths and concrete responses ----


def test_cli_empty_heap_produces_plan():
    payload = plan_json()
    assert payload["goal"] == "overlap"
    assert payload["glibc"] == "2.31"
    assert payload["heap"] is not None
    assert len(payload["heap"]["live"]) >= 2


def test_cli_bad_size_exit_2():
    assert exit_code("plan", "--size", "0") == 2
    err = run_cli("plan", "--size", "0").stderr
    assert "positive" in err


def test_cli_bad_depth_exit_2():
    assert exit_code("plan", "--depth", "0") == 2
    assert exit_code("plan", "--depth", "13") == 2


def test_cli_bad_hex_size_exit_2():
    assert exit_code("plan", "--size", "0xGG") == 2


def test_cli_bad_version_exit_2():
    assert exit_code("plan", "--glibc", "not-a-version") == 2


def test_cli_incompatible_arguments_exit_2():
    assert exit_code("plan", "profiles") == 2


def test_cli_nonexistent_path_exit_2():
    assert exit_code("plan", "/nonexistent/file") == 2


def test_cli_no_plan_exit_1():
    assert exit_code("plan", "--target", "poison", "--depth", "2") == 1
    err = run_cli("plan", "--target", "poison", "--depth", "2").stderr
    assert "no plan" in err


def test_cli_size_out_of_range_exit_1():
    assert exit_code("plan", "--size", "0x200000") == 1
    err = run_cli("plan", "--size", "0x200000").stderr
    assert "no plan" in err


def test_cli_rare_size_succeeds():
    payload = plan_json("--size", "0x1")
    assert payload["glibc"] == "2.31"
    assert len(payload["steps"]) >= 2


def test_cli_size_bad():
    from heapcraft.cli import main

    assert main(["plan", "--size", "bad"]) == 2


def test_cli_depth_too_large():
    from heapcraft.cli import main

    assert main(["plan", "--depth", "13"]) == 2


def test_cli_depth_zero():
    from heapcraft.cli import main

    assert main(["plan", "--depth", "0"]) == 2


def test_cli_size_negative():
    from heapcraft.cli import main

    assert main(["plan", "--size", "-5"]) == 2


def test_cli_no_plan():
    from heapcraft.cli import main

    assert main(["plan", "--max-chunks", "1", "--depth", "1"]) == 1


def test_cli_profiles():
    from heapcraft.cli import main

    assert main(["profiles"]) == 0


def test_cli_profiles_json():
    from heapcraft.cli import main

    assert main(["profiles", "--json"]) == 0


def test_cli_plan_explain():
    from heapcraft.cli import main

    assert main(["plan", "--explain", "--size", "0x500"]) == 0


def test_cli_plan_json():
    from heapcraft.cli import main

    assert main(["plan", "--json", "--size", "0x500"]) == 0


def test_cli_plan_leak_json():
    from heapcraft.cli import main

    assert main(["plan", "--target", "leak", "--json", "--size", "0x500"]) == 0


def test_cli_plan_poison_json():
    from heapcraft.cli import main

    assert (
        main(
            [
                "plan",
                "--target",
                "poison",
                "--json",
                "--size",
                "0x500",
                "--target-addr",
                "0x555555001000",
            ]
        )
        == 0
    )


def test_cli_version():
    import pytest

    from heapcraft.cli import main

    with pytest.raises(SystemExit):
        main(["--version"])


def test_cli_quiet():
    from heapcraft.cli import main

    assert main(["plan", "-q", "--size", "0x500"]) == 0


def test_cli_plan_json_has_schema_version_and_source():
    payload = plan_json("--size", "0x48")
    assert payload["schema_version"] == 1
    assert payload["heap"]["live"][0]["source"] in {
        "tcache",
        "fastbin",
        "smallbin",
        "unsorted",
        "top",
    }


def test_cli_profiles_json_has_schema_version():
    payload = json.loads(run_cli("profiles", "--json").stdout)
    assert payload["schema_version"] == 1
