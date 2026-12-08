"""The weekly health report's test-time section (``scripts/health_report.py``): the limit it reads, when
a run is over it, and the slowest tests it lists."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "health_report", Path(__file__).resolve().parents[1] / "scripts" / "health_report.py")
assert _spec and _spec.loader
health_report = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(health_report)

OUTPUT = """
============================= slowest 15 durations =============================
41.20s call     tests/a/test_slow.py::test_the_long_one[ach]
3.05s setup    tests/b/test_other.py::test_two
(12 durations < 1s hidden.  Use -vv to show these durations.)
1254 passed in 512.30s (0:08:32)
"""


def limit_file(tmp_path: Path, text: str) -> str:
    path = tmp_path / "suite_minutes.txt"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_the_limit_is_the_first_line_that_is_not_a_comment(tmp_path: Path):
    assert health_report.read_minutes_limit(limit_file(tmp_path, "# why\n\n20\n")) == 20
    assert health_report.read_minutes_limit(limit_file(tmp_path, "12.5 minutes\n")) == 12.5
    assert health_report.read_minutes_limit("") is None
    assert health_report.read_minutes_limit(str(tmp_path / "missing.txt")) is None


def test_this_repositorys_own_limit_file_reads():
    here = Path(__file__).resolve().parent / "suite_minutes.txt"
    assert health_report.read_minutes_limit(str(here)) > 0


def test_a_run_within_the_limit_passes_and_lists_the_slowest_tests(tmp_path: Path):
    rep = health_report.Report()
    health_report.suite_time(rep, 16 * 60, OUTPUT, limit_file(tmp_path, "20\n"))
    text = rep.markdown("t")
    assert not rep.failed
    assert "**16.0 minutes**" in text and "the limit is 20" in text and "room to lower" not in text
    assert "| 41.20 | call | `tests/a/test_slow.py::test_the_long_one[ach]` |" in text
    assert "| 3.05 | setup | `tests/b/test_other.py::test_two` |" in text
    assert "16.0 min (limit 20)" in text


def test_a_run_over_the_limit_fails_the_check(tmp_path: Path):
    rep = health_report.Report()
    health_report.suite_time(rep, 21 * 60, OUTPUT, limit_file(tmp_path, "20\n"))
    assert rep.failed and "**Over the limit.**" in rep.markdown("t")


def test_a_much_faster_run_says_the_limit_can_come_down(tmp_path: Path):
    rep = health_report.Report()
    health_report.suite_time(rep, 8 * 60, OUTPUT, limit_file(tmp_path, "20\n"))
    assert not rep.failed and "room to lower the limit to 10" in rep.markdown("t")


def test_without_a_limit_file_the_time_is_only_reported():
    rep = health_report.Report()
    health_report.suite_time(rep, 30 * 60, "", "")
    text = rep.markdown("t")
    assert not rep.failed and "**30.0 minutes**" in text and "limit" not in text
