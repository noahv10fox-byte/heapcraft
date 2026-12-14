"""Tests for the planner and the command line."""

import json

import pytest

from heapcraft.cli import main
from heapcraft.planner import plan


def test_unknown_goal_is_rejected():
    with pytest.raises(ValueError):
        plan("2.31", "not-a-goal")


def test_unknown_profile_is_rejected():
    with pytest.raises(ValueError):
        plan("1.0", "overlap")


def test_leak_plan():
    result = plan("2.31", "leak", size=0x500, max_depth=3)
    assert result is not None
    assert result.steps[0].kind == "alloc"
    assert result.steps[1].kind == "free"
    assert result.heap.unsorted


def test_overlap_plan_without_key_check():
    result = plan("2.27", "overlap", size=0x48, max_depth=6)
    assert result is not None, "glibc 2.27 allows the tcache double free"
    assert any(line.startswith(" 2.") for line in result.lines())


def test_overlap_plan_needs_the_key_clear():
    result = plan("2.31", "overlap", size=0x48, max_depth=7)
    assert result is not None
    variants = [step.variant for step in result.steps if step.kind == "edit"]
    assert "clear_key" in variants
    addresses = [chunk.addr for chunk in result.heap.live()]
    assert len(addresses) != len(set(addresses)), "two live chunks overlap"


def test_poison_plan_with_safe_linking():
    target = 0x7F0000002000
    result = plan("2.35", "poison", size=0x48, max_depth=8, target=target)
    assert result is not None
    variants = [step.variant for step in result.steps if step.kind == "edit"]
    assert "poison" in variants
    assert any(chunk.addr == target for chunk in result.heap.live())


def test_plan_lines_have_addresses():
    result = plan("2.31", "overlap", size=0x48, max_depth=7)
    lines = result.lines()
    assert lines[0].startswith(" 1. a = malloc(0x48)")
    assert "0x" in lines[0]
    assert any("free(a)" in line for line in lines)


def test_plan_respects_the_depth():
    shallow = plan("2.31", "poison", size=0x48, max_depth=2)
    assert shallow is None


def test_cli_plan(capsys):
    assert main(["plan", "--target", "overlap", "--glibc", "2.27"]) == 0
    out = capsys.readouterr()
    assert "malloc(0x48)" in out.out
    assert "overlap" in out.err


def test_cli_plan_json(capsys):
    assert main(["plan", "--target", "overlap", "--glibc", "2.31", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["goal"] == "overlap"
    assert payload["glibc"] == "2.31"
    assert payload["steps"]


def test_cli_no_plan(capsys):
    assert main(["plan", "--target", "poison", "--depth", "2"]) == 1
    assert "no plan" in capsys.readouterr().err


def test_cli_profiles(capsys):
    assert main(["profiles"]) == 0
    out = capsys.readouterr().out
    assert "2.35" in out
    assert "safe-linking on" in out


def test_cli_bad_size(capsys):
    assert main(["plan", "--size", "0"]) == 2
    assert "positive" in capsys.readouterr().err


def test_cli_help():
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0


def test_glibc_range_no_warning_when_in_range(capsys):
    """The planner does not warn when glibc_min <= version <= glibc_max."""
    from heapcraft.allocator import Profile

    result = plan(
        Profile("2.35", key_check=True, safe_linking=True, glibc_min="2.30", glibc_max="2.40"),
        "leak",
        size=0x500,
        max_depth=3,
    )
    assert result is not None
    err = capsys.readouterr().err
    assert "warning" not in err


def test_glibc_range_warns_when_below_min(capsys):
    """The planner warns when the model version is below glibc_min."""
    from heapcraft.allocator import Profile

    result = plan(
        Profile("2.27", glibc_min="2.31", glibc_max="2.35"), "overlap", size=0x48, max_depth=6
    )
    assert result is not None
    err = capsys.readouterr().err
    assert "warning" in err
    assert "2.27" in err
    assert "2.31" in err


def test_glibc_range_warns_when_above_max(capsys):
    """The planner warns when the model version is above glibc_max."""
    from heapcraft.allocator import Profile

    result = plan(
        Profile("2.43", glibc_min="2.27", glibc_max="2.31"),
        "poison",
        size=0x48,
        max_depth=8,
        target=0x7F0000002000,
    )
    assert result is not None
    err = capsys.readouterr().err
    assert "warning" in err
    assert "2.43" in err
    assert "2.31" in err


def test_system_glibc_no_warning_when_in_range(capsys):
    """No warning when the system glibc is within the profile's verified range."""
    from heapcraft.allocator import Profile

    result = plan(
        Profile("2.31", key_check=True, glibc_min="2.31", glibc_max="2.31"),
        "overlap",
        size=0x48,
        max_depth=7,
        system_glibc="2.31",
    )
    assert result is not None
    err = capsys.readouterr().err
    assert "warning" not in err


def test_system_glibc_warns_when_below_min(capsys):
    """Warning when the system glibc is below the profile's glibc_min."""
    from heapcraft.allocator import Profile

    result = plan(
        Profile("2.31", key_check=True, glibc_min="2.33", glibc_max="2.35"),
        "overlap",
        size=0x48,
        max_depth=7,
        system_glibc="2.31",
    )
    assert result is not None
    err = capsys.readouterr().err
    assert "warning" in err
    assert "2.31" in err
    assert "2.33" in err


def test_system_glibc_warns_when_above_max(capsys):
    """Warning when the system glibc is above the profile's glibc_max."""
    from heapcraft.allocator import Profile

    result = plan(
        Profile("2.31", key_check=True, glibc_min="2.27", glibc_max="2.31"),
        "overlap",
        size=0x48,
        max_depth=7,
        system_glibc="2.35",
    )
    assert result is not None
    err = capsys.readouterr().err
    assert "warning" in err
    assert "2.35" in err
    assert "2.31" in err


def test_cli_plan_json_enhanced(capsys):
    """--json output includes profiles, requirements, and warnings."""
    assert (
        main(
            [
                "plan",
                "--target",
                "poison",
                "--glibc",
                "2.35",
                "--target-addr",
                "0x7f0000002000",
                "--json",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["goal"] == "poison"
    assert payload["glibc"] == "2.35"
    # Profiles section
    assert "profiles" in payload
    assert "2.27" in payload["profiles"]
    assert "2.35" in payload["profiles"]
    p235 = payload["profiles"]["2.35"]
    assert p235["safe_linking"] is True
    assert p235["key_check"] is True
    # Requirements section
    assert "requirements" in payload
    assert "0x7f0000002000" in payload["requirements"]
    # Warnings section (empty when no warnings)
    assert "warnings" in payload
    assert payload["warnings"] == []
    # Steps still present
    assert payload["steps"]
    assert payload["nodes"] > 0
    assert "heap" in payload


def test_leak_plan_lines_includes_leak_info():
    from heapcraft.allocator import PROFILES, Heap
    from heapcraft.planner import Plan, Step

    p = Plan("leak", PROFILES["2.31"], [Step("alloc", 0x500), Step("free", 0)])
    h = Heap(PROFILES["2.31"])
    r = h.malloc(0x500)
    h.free(r)
    p.heap = h
    p.leak = h.unsorted_leaks()
    lines = p.lines()
    assert any("leak:" in line for line in lines)


def test_planner_unknown_goal():
    import pytest

    from heapcraft.planner import plan

    with pytest.raises(ValueError):
        plan(goal="nope")


def test_planner_size_invalid():
    import pytest

    from heapcraft.planner import plan

    with pytest.raises(ValueError):
        plan(size=0)


def test_planner_unknown_profile():
    import pytest

    from heapcraft.planner import plan

    with pytest.raises(ValueError):
        plan(profile="9.9")


def test_planner_no_plan():
    from heapcraft.planner import plan

    assert plan(goal="overlap", max_depth=1) is None


def test_plan_lines():
    from heapcraft.planner import plan

    p = plan(goal="overlap", max_depth=7)
    assert p is not None
    lines = p.lines()
    assert any("malloc" in line for line in lines)


def test_plan_poison_lines():
    from heapcraft.planner import plan

    p = plan(goal="poison", max_depth=7, target=0x7F0000002000)
    assert p is not None
    lines = p.lines()
    assert any("fd ->" in line for line in lines)


def test_plan_leak_lines():
    from heapcraft.planner import plan

    p = plan(goal="leak", size=0x500, max_depth=7)
    assert p is not None
    lines = p.lines()
    assert any("leak:" in line for line in lines)


def test_profile_name_glibc_versions(monkeypatch):
    import heapcraft.allocator as alloc

    monkeypatch.setattr(alloc, "glibc_version", lambda: "2.36")
    from heapcraft import planner

    # should not raise
    planner.plan(goal="overlap", profile="2.31", max_depth=2)


def test_plan_with_reason_reports_failure():
    from heapcraft.planner import plan_with_reason

    result, reason = plan_with_reason(goal="overlap", profile="2.31", size=0x48, max_depth=2)
    assert result is None
    assert "no plan" in reason


def test_plan_with_reason_reports_success():
    from heapcraft.planner import plan_with_reason

    result, reason = plan_with_reason(goal="overlap", profile="2.31", size=0x48, max_depth=7)
    assert result is not None
    assert reason == "ok"
    assert result.nodes > 0


def test_plan_validates_size_too_large():
    import pytest

    from heapcraft.planner import plan_with_reason

    with pytest.raises(ValueError, match="very large"):
        plan_with_reason(goal="overlap", profile="2.31", size=0x200000)


def test_plan_validates_max_chunks():
    import pytest

    from heapcraft.planner import plan_with_reason

    with pytest.raises(ValueError, match="max_chunks"):
        plan_with_reason(goal="overlap", profile="2.31", max_chunks=0)


def test_cli_plan_json_reports_failure_reason():
    import contextlib
    import io

    from heapcraft.cli import main

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(["plan", "--target", "overlap", "--glibc", "2.31", "--depth", "2", "--json"])
    assert rc == 1
    import json

    payload = json.loads(buf.getvalue())
    assert payload["ok"] is False
    assert "reason" in payload


def test_cli_plan_json_reports_success_metadata():
    import contextlib
    import io
    import json

    from heapcraft.cli import main

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(["plan", "--target", "overlap", "--glibc", "2.31", "--json"])
    assert rc == 0
    payload = json.loads(buf.getvalue())
    assert payload["ok"] is True
    assert payload["steps_count"] == len(payload["steps"])
    assert payload["chunks_used"] >= 1
    assert payload["nodes"] > 0
