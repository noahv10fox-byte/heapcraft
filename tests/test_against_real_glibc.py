"""Compare the model with the glibc that is actually running.

These tests run on Linux only. They start `tools/compare_glibc.py` in a fresh
process, so the probes see a heap that nothing else has touched, and compare its
JSON report with the model through `heapcraft.compare`.

The CI runs them on two Ubuntu releases, which gives two real glibc versions.

These tests are skipped by default because they measure the glibc that runs on
the CI runner. They only make sense in the `glibc` job, where the probes meet
a real glibc. Set `HEAPCRAFT_GLIBC_PROBES=1` to run them locally.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from heapcraft.compare import compare_with_model, profile_for

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux") or os.environ.get("HEAPCRAFT_GLIBC_PROBES") != "1",
    reason="needs Linux and glibc; skip unless HEAPCRAFT_GLIBC_PROBES=1",
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def report():
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "compare_glibc.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.fixture(scope="module")
def profile(report):
    return profile_for(report["glibc"])


def test_glibc_has_tcache(report):
    parts = [int(part) for part in report["glibc"].split(".")[:2]]
    assert parts >= [2, 26], f"glibc {report['glibc']} predates tcache"


def test_every_probe_ran(report):
    failures = {
        name: entry["error"]
        for name, entry in report.items()
        if isinstance(entry, dict) and "error" in entry
    }
    assert not failures, f"probes failed on glibc {report['glibc']}: {failures}"


def test_model_matches_this_glibc(report, profile):
    problems = compare_with_model(report, profile)
    if problems:
        print("\n===== compare_with_model report =====")
        print(
            json.dumps(
                {
                    "glibc": report.get("glibc"),
                    "problems": problems,
                    "report_keys": list(report.keys()),
                    "report": report,
                },
                indent=2,
            )
        )
    assert not problems, "\n".join(problems)


def test_profile_fastbins_active_241_42_43():
    # Ensure profiles 2.41, 2.42 and 2.43 model fastbins as active,
    # so they are not erroneously disabled without measuring.
    for version in ["2.41", "2.42", "2.43"]:
        profile = profile_for(version)
        assert profile.fastbins is True, f"profile {version} should have fastbins active"


def test_lifo_order_is_real(report):
    assert report["lifo"] == [2, 1, 0], "glibc returned the chunks in another order"
