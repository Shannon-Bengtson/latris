"""The weekly health report (``scripts/health_report.py``): the test-time section (the limit it reads, when
a run is over it, and the slowest tests it lists), and the flaky test suspects it reads from CI's past week."""

from __future__ import annotations

import datetime as dt
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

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


# ── Flaky test suspects: the past week's CI runs, from recorded API replies (no network) ──────────────

REPO = "o/latris"
NOW = dt.datetime(2026, 12, 20, tzinfo=dt.UTC)
MC = "tests/operations/test_monte_carlo.py::test_the_psa_gives_what_it_gave[markov_survival-markov-random]"
OTHER = "tests/test_other.py::test_two"


def _run(run_id: int, branch: str, sha: str, conclusion: str, attempt: int = 1) -> dict:
    return {"id": run_id, "head_branch": branch, "head_sha": sha, "conclusion": conclusion, "run_attempt": attempt,
            "html_url": f"https://github.com/{REPO}/actions/runs/{run_id}", "head_repository": {"full_name": REPO}}


class Recorded:
    """GitHub's answers, as recorded: runs, earlier attempts, each failed attempt's jobs and what their
    logs name, and the files each commit changes from the default branch."""

    def __init__(self, runs: list[dict], *, attempts: dict | None = None, failed: dict | None = None,
                 touched: dict | None = None, merged: tuple = (), between: dict | None = None) -> None:
        self.runs, self.attempts, self.failed, self.touched = runs, attempts or {}, failed or {}, touched or {}
        self.merged, self.between = merged, between or {}  # commits main already holds; files changed base...head
        self.asked: list[str] = []

    def api(self, path: str) -> object:
        self.asked.append(path)
        if path == f"repos/{REPO}":
            return {"default_branch": "main"}
        if "/actions/workflows/ci.yml/runs?" in path:
            assert "created=%3E%3D2026-12-13" in path
            return {"workflow_runs": self.runs if path.endswith("page=1") else []}
        if path.endswith("/jobs?per_page=100"):
            run, attempt = path.split("/runs/")[1].split("/attempts/")
            key = (int(run), int(attempt.split("/")[0]))
            return {"jobs": [{"id": key[0] * 10 + key[1], "name": "tests (ubuntu-latest, py3.14)",
                              "conclusion": "failure", "key": key}, {"id": 1, "name": "lint", "conclusion": "success"}]}
        if "/attempts/" in path:
            run, attempt = path.split("/runs/")[1].split("/attempts/")
            return {"conclusion": self.attempts[(int(run), int(attempt))]}
        if "/compare/main..." in path:
            sha = path.rsplit("...", 1)[1]
            if sha in self.merged:  # GitHub's reply once main holds the commit: nothing ahead, no files
                return {"status": "behind", "ahead_by": 0, "files": []}
            return {"status": "diverged", "ahead_by": 1,
                    "files": [{"filename": f} for f in self.touched.get(sha, [])]}
        if "/compare/" in path:
            base, head = path.rsplit("/compare/", 1)[1].split("...")
            files = self.between.get((base, head), [])
            if files is None:
                raise subprocess.CalledProcessError(1, ["gh", "api", path], stderr="HTTP 404: Not Found")
            return {"files": [{"filename": f} for f in files]}
        if "/commits/" in path:
            return {"files": [{"filename": f} for f in self.touched.get(path.rsplit("/", 1)[1], [])]}
        raise AssertionError(path)

    def failed_tests(self, repo: str, job: dict) -> list[str]:
        assert repo == REPO and job["conclusion"] == "failure"
        return self.failed[job["key"]]


def section(recorded: Recorded) -> tuple[str, object]:
    rep = health_report.Report()
    health_report.flaky_tests(rep, REPO, "ci.yml", now=NOW, api=recorded.api, failed_tests=recorded.failed_tests)
    return rep.markdown("t"), rep


def test_a_test_that_failed_and_passed_when_the_run_was_attempted_again_is_a_suspect():
    recorded = Recorded([_run(5, "feature", "aaa1111", "success", attempt=2)],
                        attempts={(5, 1): "failure"}, failed={(5, 1): [MC]})
    text, rep = section(recorded)
    assert not rep.failed
    assert f"| `{MC}` | failed and passed on the same commit |" in text
    assert "[feature @ aaa1111 ✗](https://github.com/o/latris/actions/runs/5/attempts/1)" in text
    assert "[feature @ aaa1111](https://github.com/o/latris/actions/runs/5/attempts/2)" in text
    assert "Flaky test suspects | ⚠️ 1" in text


def test_two_runs_of_one_head_count_as_the_same_commit():
    recorded = Recorded([_run(6, "a", "bbb2222", "failure"), _run(7, "b", "bbb2222", "success")],
                        failed={(6, 1): [OTHER]}, touched={"bbb2222": [OTHER.split("::")[0]]})
    found = health_report.flaky_suspects(*_read(recorded))
    assert [(s.test, s.rules) for s in found] == [(OTHER, [health_report.SAME_COMMIT])]


def _read(recorded: Recorded):  # noqa: ANN202
    attempts, cut = health_report.ci_attempts(recorded.api, recorded.failed_tests, REPO, "ci.yml", "2026-12-13")
    assert not cut
    return attempts, health_report._touched_files(recorded.api, REPO), health_report._compare_files(recorded.api, REPO)


def test_a_failure_on_two_branches_that_dont_touch_its_file_is_a_suspect():
    recorded = Recorded([_run(1, "one", "c1", "failure"), _run(2, "two", "c2", "failure"),
                         _run(3, "one", "c3", "success")],
                        failed={(1, 1): [MC], (2, 1): [MC]},
                        touched={"c1": ["src/latris/a.py"], "c2": ["docs/b.md"]})
    text, _ = section(recorded)
    assert f"| `{MC}` | failed on two or more branches whose own changes don't touch its file |" in text
    assert "[one @ c1 ✗]" in text and "[two @ c2 ✗]" in text and "c3" not in text


def test_a_failure_on_branches_that_change_its_file_is_not_a_suspect():
    path = MC.split("::")[0]
    recorded = Recorded([_run(1, "one", "c1", "failure"), _run(2, "two", "c2", "failure")],
                        failed={(1, 1): [MC], (2, 1): [MC]}, touched={"c1": [path], "c2": ["x.py"]})
    assert health_report.flaky_suspects(*_read(recorded)) == []


def test_two_failures_on_one_branch_are_one_branch():
    recorded = Recorded([_run(1, "one", "c1", "failure"), _run(2, "one", "c2", "failure")],
                        failed={(1, 1): [MC], (2, 1): [MC]})
    assert health_report.flaky_suspects(*_read(recorded)) == []


def test_a_failure_a_later_commit_on_the_same_branch_fixed_is_not_a_suspect():
    recorded = Recorded([_run(1, "fix-me", "old1", "failure"), _run(2, "fix-me", "new2", "success")],
                        failed={(1, 1): [OTHER]})
    text, rep = section(recorded)
    assert "None." in text and "Flaky test suspects | ✅ 0" in text and not rep.failed


def test_failures_on_two_branches_each_fixed_by_a_later_commit_are_not_a_suspect():
    path = OTHER.split("::")[0]
    recorded = Recorded([_run(1, "one", "c1", "failure"), _run(2, "two", "c2", "failure"),
                         _run(3, "one", "c3", "success"), _run(4, "two", "c4", "success")],
                        failed={(1, 1): [OTHER], (2, 1): [OTHER]},
                        touched={"c1": ["src/latris/a.py"], "c2": ["src/latris/b.py"]},
                        between={("c1", "c3"): ["src/latris/a.py", path], ("c2", "c4"): [path]})
    text, _ = section(recorded)
    assert "None." in text and "Flaky test suspects | ✅ 0" in text


def test_a_later_pass_that_didnt_change_the_tests_file_is_the_test_passing_again():
    recorded = Recorded([_run(1, "one", "c1", "failure"), _run(2, "two", "c2", "failure"),
                         _run(3, "one", "c3", "success"), _run(4, "two", "c4", "success")],
                        failed={(1, 1): [MC], (2, 1): [MC]},
                        touched={"c1": ["src/latris/a.py"], "c2": ["docs/b.md"]},
                        between={("c1", "c3"): ["src/latris/a.py"], ("c2", "c4"): ["docs/c.md"]})
    found = health_report.flaky_suspects(*_read(recorded))
    assert [(s.test, s.rules) for s in found] == [(MC, [health_report.UNRELATED])]
    assert {a.sha for a in found[0].evidence} == {"c1", "c2"}


def test_only_the_branchs_next_pass_says_whether_it_was_fixed():
    path = MC.split("::")[0]
    # one: its next pass (c3) changed nothing of the test's; a pass after that (c5) did, but by then the
    # test had already passed again, so the failure wasn't fixed by a later commit
    recorded = Recorded([_run(1, "one", "c1", "failure"), _run(2, "two", "c2", "failure"),
                         _run(3, "one", "c3", "success"), _run(5, "one", "c5", "success")],
                        failed={(1, 1): [MC], (2, 1): [MC]},
                        between={("c1", "c3"): ["x.py"], ("c1", "c5"): [path]})
    assert [s.test for s in health_report.flaky_suspects(*_read(recorded))] == [MC]


def test_a_fix_that_cant_be_read_counts_for_nothing():
    recorded = Recorded([_run(1, "one", "c1", "failure"), _run(2, "two", "c2", "failure"),
                         _run(3, "one", "c3", "success")],
                        failed={(1, 1): [MC], (2, 1): [MC]}, between={("c1", "c3"): None})
    assert health_report.flaky_suspects(*_read(recorded)) == []


def test_a_branch_the_default_branch_already_holds_counts_for_neither_rule():
    # merged with a merge commit: main...<its head> is empty whatever the branch changed, so it can't be told
    path = MC.split("::")[0]
    recorded = Recorded([_run(1, "one", "c1", "failure"), _run(2, "two", "c2", "failure")],
                        failed={(1, 1): [MC], (2, 1): [MC]}, touched={"c1": [path], "c2": [path]},
                        merged=("c1", "c2"))
    assert health_report.flaky_suspects(*_read(recorded)) == []


def test_on_the_default_branch_its_own_changes_are_the_commits():
    path = MC.split("::")[0]
    changed_it = Recorded([_run(1, "main", "m1", "failure"), _run(2, "two", "c2", "failure")],
                          failed={(1, 1): [MC], (2, 1): [MC]}, touched={"m1": [path, "src/x.py"]})
    assert health_report.flaky_suspects(*_read(changed_it)) == []
    assert f"repos/{REPO}/commits/m1" in changed_it.asked
    left_it = Recorded([_run(1, "main", "m1", "failure"), _run(2, "two", "c2", "failure")],
                       failed={(1, 1): [MC], (2, 1): [MC]}, touched={"m1": ["src/x.py"]})
    assert [s.test for s in health_report.flaky_suspects(*_read(left_it))] == [MC]


@pytest.mark.parametrize("main_first", [True, False])
def test_one_commit_on_the_default_branch_and_a_branch_it_holds_is_read_for_each(main_first: bool):
    # m1 ran on main and on a branch main already holds: on main its own change is read; on the branch it
    # can't be told, whichever is read first, so the two can't make up "two unrelated branches"
    runs = [_run(1, "main", "m1", "failure"), _run(2, "merged", "m1", "failure")]
    recorded = Recorded(runs if main_first else runs[::-1], failed={(1, 1): [MC], (2, 1): [MC]},
                        touched={"m1": ["src/x.py"]}, merged=("m1",))
    attempts, touched, changed = _read(recorded)
    assert health_report.flaky_suspects(attempts, touched, changed) == []
    assert touched("m1", "main") == {"src/x.py"} and touched("m1", "merged") is None


def test_a_branch_whose_changes_cant_be_read_counts_for_neither_rule():
    recorded = Recorded([_run(1, "one", "c1", "failure"), _run(2, "two", "c2", "failure")],
                        failed={(1, 1): [MC], (2, 1): [MC]},
                        touched={"c1": [f"f{i}.py" for i in range(health_report.TOUCHED_MOST)]})
    assert health_report.flaky_suspects(*_read(recorded)) == []


def test_cancelled_attempts_say_nothing():
    recorded = Recorded([_run(1, "one", "c1", "cancelled"), _run(2, "one", "c1", "failure")],
                        failed={(2, 1): [MC]})
    attempts, _, _ = _read(recorded)
    assert [a.run for a in attempts] == [2]
    assert health_report.flaky_suspects(attempts, lambda sha, branch: set(), lambda base, head: set()) == []


def test_a_refused_api_is_said_and_the_rest_of_the_report_goes_on():
    def refused(path: str) -> object:
        raise subprocess.CalledProcessError(1, ["gh", "api", path], stderr="HTTP 403: Resource not accessible")

    rep = health_report.Report()
    health_report.flaky_tests(rep, REPO, "ci.yml", now=NOW, api=refused, failed_tests=lambda *a: [])
    rep.section("Next")
    rep.add("still here")
    text = rep.markdown("t")
    assert "_Couldn't read the CI runs of `ci.yml`: CalledProcessError" in text
    assert "Flaky test suspects | not checked" in text and "still here" in text and not rep.failed


def test_a_missing_api_is_said_too():
    def missing(path: str) -> object:
        raise FileNotFoundError("gh")

    rep = health_report.Report()
    health_report.flaky_tests(rep, REPO, "ci.yml", now=NOW, api=missing, failed_tests=lambda *a: [])
    assert "_Couldn't read the CI runs of `ci.yml`: FileNotFoundError" in rep.markdown("t")


def test_the_log_reader_is_the_ci_alarms_and_keeps_only_the_tests_pytest_named(monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import release_report

    log = ("2026-12-07T01:02:03.0000000Z FAILED " + MC + " - AssertionError: 1 != 2\n"
           "##[error]Process completed with exit code 1.\n##[error]mypy: 3 errors\nERROR tests/x.py::test_y\n")
    monkeypatch.setattr(release_report, "log_or_nothing", lambda repo, job: log)
    assert health_report._failed_tests(REPO, {"id": 1, "name": "tests"}) == [MC, "tests/x.py::test_y"]


def test_a_forks_pull_request_is_left_out():
    fork = {**_run(1, "main", "c1", "failure"), "head_repository": {"full_name": "someone/latris"}}
    recorded = Recorded([fork, _run(2, "two", "c2", "failure"), _run(3, "three", "c3", "failure")],
                        failed={(1, 1): ["tests/x.py::`see`"], (2, 1): [MC], (3, 1): [MC]})
    text, _ = section(recorded)
    assert "see" not in text and "c1" not in text and f"`{MC}`" in text
    assert not any("/runs/1/" in path for path in recorded.asked)
