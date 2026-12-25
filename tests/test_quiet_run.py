"""A run that goes quiet says where it is stuck and stops, and ``--part`` splits the tests with none lost.

``tests/quiet_run.py`` has both. The first tests start a pytest of their own on ``quiet_probe.py``, whose
session fixture hangs as it is torn down, after the last test's result.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests import quiet_run

ROOT = Path(__file__).resolve().parents[1]
PROBE = "tests/quiet_probe.py"


def _run(*arguments: str, limit: str | None, timeout: float = 120) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTEST_ADDOPTS", quiet_run.LIMIT)
           and not k.startswith(("PYTEST_XDIST", "PYTEST_CURRENT", "COV_CORE_"))}
    env["PYTHONWARNDEFAULTENCODING"] = "1"
    if limit is not None:
        env[quiet_run.LIMIT] = limit
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *arguments], cwd=ROOT,
                          env=env, capture_output=True, text=True, encoding="utf-8", timeout=timeout)


@pytest.mark.parametrize("workers", ["0", "2"])
def test_a_run_stuck_after_its_last_test_says_where_and_stops(workers: str) -> None:
    done = _run("-n", workers, PROBE, limit="4")
    out = done.stdout + done.stderr
    assert done.returncode == 1, out
    assert "Timeout (0:00:0" in out, out
    assert "stuck_after_the_last_test" in out, out  # the stack of the process that is stuck
    assert " passed" not in out, out  # it never got to its summary: the stop is the result


def test_with_no_limit_set_nothing_watches() -> None:
    with pytest.raises(subprocess.TimeoutExpired):
        _run("-n", "0", PROBE, limit=None, timeout=8)


@pytest.mark.parametrize(("text", "seconds"), [("600", 600.0), (" 2.5 ", 2.5), ("", None), ("0", None),
                                                 ("-1", None), ("ten minutes", None)])
def test_the_limit_is_a_number_of_seconds_or_off(text: str, seconds: float | None) -> None:
    assert quiet_run.limit({quiet_run.LIMIT: text}) == seconds
    assert quiet_run.limit({}) is None


def test_every_test_is_in_exactly_one_part() -> None:
    ids = [f"tests/a/test_{m}.py::test_it[{n}]" for m in range(40) for n in range(50)]
    for count in (1, 2, 3, 5):
        places = [[which for which in range(1, count + 1) if quiet_run.in_part(i, which, count)] for i in ids]
        assert all(len(p) == 1 for p in places)
        sizes = [sum(p == [which] for p in places) for which in range(1, count + 1)]
        assert min(sizes) > len(ids) / count * 0.8, sizes  # near enough even to share the time


def test_a_test_keeps_its_part_whatever_group_xdist_adds_to_its_id() -> None:
    plain = "tests/test_examples.py::test_it"
    assert [quiet_run.in_part(plain, w, 3) for w in (1, 2, 3)] == [
        quiet_run.in_part(f"{plain}@examples", w, 3) for w in (1, 2, 3)]


@pytest.mark.parametrize("text", ["3", "0/3", "4/3", "a/b", "1/0", "2/"])
def test_a_part_that_makes_no_sense_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match="--part takes I/N"):
        quiet_run.part(text)
    done = _run("-n", "0", "--part", text, PROBE, limit=None)
    assert done.returncode == 4 and "--part takes I/N" in done.stderr, done.stdout + done.stderr


def test_the_parts_of_a_run_hold_each_test_once() -> None:
    assert quiet_run.part("") is None and quiet_run.part("2/3") == (2, 3)
    target = "tests/test_next_version.py"
    whole = _collected("-n", "0", target)
    parts = [_collected("-n", "0", "--part", f"{which}/3", target) for which in (1, 2, 3)]
    assert sorted(i for p in parts for i in p) == sorted(whole) and len(whole) > 3
    assert all(parts), parts


def _collected(*arguments: str) -> list[str]:
    done = _run("--collect-only", *arguments, limit=None)
    assert done.returncode == 0, done.stdout + done.stderr
    return [line for line in done.stdout.splitlines() if "::" in line]
