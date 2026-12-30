"""The weekly health report (``scripts/health_report.py``): running one section alone (``--only``), the
slowest tests it lists (and that it no longer times the suite where it runs), the limit file, the flaky test
suspects it reads from CI's past week, and how long CI's suite took (``--ci-suite-time``)."""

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


def test_the_slowest_tests_are_listed():
    rep = health_report.Report()
    health_report.slowest_tests(rep, OUTPUT)
    text = rep.markdown("t")
    assert "| 41.20 | call | `tests/a/test_slow.py::test_the_long_one[ach]` |" in text
    assert "| 3.05 | setup | `tests/b/test_other.py::test_two` |" in text


def _passing_suite(monkeypatch) -> None:  # noqa: ANN001
    """The suite's run, replaced by one that passed: what pytest printed, and a moment's wait."""
    monkeypatch.setattr(health_report, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, OUTPUT, ""))
    monkeypatch.setattr(health_report, "least_covered", lambda rep, cov_json: None)


def test_the_suite_is_not_timed_where_the_report_runs(monkeypatch):
    _passing_suite(monkeypatch)
    rep = health_report.Report()
    health_report.tests_and_coverage(rep, [])
    text = rep.markdown("t")
    assert not rep.failed
    assert "Test time" not in text and "minutes" not in text and "limit" not in text
    assert "1254 passed" in text and "test_the_long_one" in text


def test_the_suite_time_limit_no_longer_turns_the_report_red(monkeypatch, tmp_path: Path, capsys):
    """A limit of a second, which any suite run is over: the report passes, as the suite isn't timed here."""
    _passing_suite(monkeypatch)
    code = _main(monkeypatch, "--only", "Tests and coverage", "--suite-minutes", limit_file(tmp_path, "0.01\n"))
    out = capsys.readouterr().out
    assert code == 0 and "Test time" not in out and "1254 passed" in out


# ── --only: one section alone ────────────────────────────────────────────────


def _main(monkeypatch, *argv: str) -> int:  # noqa: ANN001
    monkeypatch.setattr(sys, "argv", ["health_report.py", "--src", "src/latris", *argv])
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return health_report.main()


def _record_sections(monkeypatch) -> list[str]:  # noqa: ANN001
    """Every section replaced by one that only notes it ran."""
    ran: list[str] = []
    for fn in ("pip_dependencies", "npm_dependencies", "tests_and_coverage", "library_coverage",
               "security_patterns", "complexity", "sizes", "dead_code", "test_only_code", "duplication",
               "lint_breadth", "layering", "ratchets", "stale_status", "flaky_tests", "ci_suite_time",
               "ci_constraints"):
        monkeypatch.setattr(health_report, fn, lambda *a, _fn=fn, **kw: ran.append(_fn))
    return ran


def test_only_runs_the_named_section_alone(monkeypatch, capsys):
    ran = _record_sections(monkeypatch)
    assert _main(monkeypatch, "--only", "Dead code") == 0
    assert ran == ["dead_code"]
    capsys.readouterr()


def test_only_repeats_and_ignores_case(monkeypatch, capsys):
    ran = _record_sections(monkeypatch)
    assert _main(monkeypatch, "--only", "dead code", "--only", "Ratchets") == 0
    assert ran == ["dead_code", "ratchets"]
    capsys.readouterr()


def test_only_refuses_an_unknown_name_and_lists_the_sections(monkeypatch, capsys):
    ran = _record_sections(monkeypatch)
    with pytest.raises(SystemExit) as stopped:
        _main(monkeypatch, "--only", "Dead cod")
    err = capsys.readouterr().err
    assert stopped.value.code == 2 and ran == []
    assert "no section named 'Dead cod'" in err
    assert all(name in err for name in health_report.SECTIONS)


def test_only_refuses_a_section_without_what_it_needs(monkeypatch, capsys):
    ran = _record_sections(monkeypatch)
    with pytest.raises(SystemExit) as stopped:
        _main(monkeypatch, "--only", "CI suite time", "--repo", "")
    assert stopped.value.code == 2 and ran == []
    assert "CI suite time needs --ci-workflow and --repo" in capsys.readouterr().err


def test_a_full_run_leaves_out_what_wasnt_asked_for(monkeypatch, capsys):
    ran = _record_sections(monkeypatch)
    assert _main(monkeypatch, "--repo", "", "--skip-tests") == 0
    assert "tests_and_coverage" not in ran and "ci_suite_time" not in ran and "flaky_tests" not in ran
    assert "npm_dependencies" not in ran and "dead_code" in ran and "pip_dependencies" in ran
    ran.clear()
    assert _main(monkeypatch, "--repo", "o/latris", "--ci-workflow", "ci.yml", "--ci-suite-time", "--skip-tests") == 0
    assert "ci_suite_time" in ran and "flaky_tests" in ran
    assert "ci_constraints" in ran  # this repository pins what CI installs, so the section is in a full run
    capsys.readouterr()


# ── CI constraints: how old the pins are, and what a refresh would move ──────


def _constraints(monkeypatch, tmp_path: Path, *, refreshed: str, code: int, out: str = "", err: str = "") -> list:  # noqa: ANN001
    """A repository with a constraints file, and a refresh script that answers as told."""
    path = tmp_path / health_report.CONSTRAINTS
    path.parent.mkdir(parents=True)
    path.write_text(f"# refreshed: {refreshed}\n# extras: dev\n\nalpha==1\n", encoding="utf-8")
    calls: list[list[str]] = []

    def run(cmd, **kw):  # noqa: ANN001, ANN003, ANN202
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, code, out, err)

    monkeypatch.setattr(health_report, "ROOT", tmp_path)
    monkeypatch.setattr(health_report, "run", run)
    return calls


def test_constraints_that_are_current_say_so_and_how_old_they_are(monkeypatch, tmp_path: Path):
    calls = _constraints(monkeypatch, tmp_path, refreshed="2026-12-27", code=0,
                         out="x is the newest the ranges allow (170 pins, refreshed 2026-12-27).\n")
    rep = health_report.Report()
    health_report.ci_constraints(rep, today=dt.date(2026, 12, 29))
    text = rep.markdown("t")
    assert "| CI constraints | ✅ the newest the ranges allow (refreshed 2 days ago) |" in text
    assert "was last refreshed 2 days ago (2026-12-27)." in text
    assert not rep.failed
    (cmd,) = calls  # the repository's own script, asked what would move, changing nothing
    assert cmd[1].endswith("refresh_constraints.py") and "--check" in cmd and str(tmp_path) in cmd


def test_what_a_refresh_would_move_is_listed_and_fails_nothing(monkeypatch, tmp_path: Path):
    moves = "A refresh of x would move 2 package(s) (of 170 pins):\n- numpy: 2.5.5 -> 2.6.0\n- scipy: 1.18.0 -> 1.18.1\n"
    _constraints(monkeypatch, tmp_path, refreshed="2026-12-28", code=1, out=moves)
    rep = health_report.Report()
    health_report.ci_constraints(rep, today=dt.date(2026, 12, 29))
    text = rep.markdown("t")
    assert "| CI constraints | a refresh would move 2 packages (refreshed 1 day ago) |" in text
    assert "- numpy: 2.5.5 -> 2.6.0" in text and "hand the file over in the week's piece" in text
    assert "more than a week behind" not in text
    assert not rep.failed


def test_constraints_more_than_a_week_behind_are_called_out(monkeypatch, tmp_path: Path):
    _constraints(monkeypatch, tmp_path, refreshed="2026-12-20", code=1, out="A refresh…:\n- numpy: 2.5.5 -> 2.6.0\n")
    rep = health_report.Report()
    health_report.ci_constraints(rep, today=dt.date(2026, 12, 29))
    text = rep.markdown("t")
    assert "| CI constraints | ⚠️ more than a week behind: a refresh would move 1 package (refreshed 9 days ago) |" in text
    assert "**It is more than a week behind.**" in text
    assert not rep.failed
    # Old and current is fine: nothing newer has come out.
    monkeypatch.setattr(health_report, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "current\n", ""))
    rep = health_report.Report()
    health_report.ci_constraints(rep, today=dt.date(2026, 12, 29))
    assert "✅ the newest the ranges allow (refreshed 9 days ago)" in rep.markdown("t")


def test_a_refresh_that_cant_be_checked_says_why_and_fails_nothing(monkeypatch, tmp_path: Path):
    _constraints(monkeypatch, tmp_path, refreshed="2026-12-29", code=2, err="refresh_constraints: uv isn't installed\n")
    rep = health_report.Report()
    health_report.ci_constraints(rep, today=dt.date(2026, 12, 29))
    text = rep.markdown("t")
    assert "| CI constraints | not checked (refreshed today) |" in text
    assert "uv isn't installed" in text and "was last refreshed today." in text
    assert not rep.failed


def test_a_repository_without_a_constraints_file_has_no_such_section(monkeypatch, tmp_path: Path, capsys):
    ran = _record_sections(monkeypatch)
    monkeypatch.setattr(health_report, "ROOT", tmp_path)
    assert _main(monkeypatch, "--repo", "", "--skip-tests") == 0
    assert "ci_constraints" not in ran and "dead_code" in ran
    with pytest.raises(SystemExit):
        _main(monkeypatch, "--only", "CI constraints")
    assert "CI constraints needs a constraints file" in capsys.readouterr().err



# ── Duplication: what each measure leaves out ────────────────────────────────


def _fake_jscpd(monkeypatch) -> list[list[str]]:  # noqa: ANN001
    """jscpd replaced by one that records its command and writes a report, as the real one does."""
    calls: list[list[str]] = []

    def run(cmd, **kw):  # noqa: ANN001, ANN202
        calls.append(cmd)
        out = Path(cmd[cmd.index("--output") + 1])
        (out / "jscpd-report.json").write_text(
            '{"statistics": {"total": {"percentage": 0.9, "clones": 30}}}', encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(health_report, "have", lambda tool: True)
    monkeypatch.setattr(health_report, "run", run)
    return calls


def test_the_python_duplication_leaves_the_step_templates_out_and_says_so(monkeypatch, capsys):
    calls = _fake_jscpd(monkeypatch)
    for fn in ("pip_dependencies", "library_coverage", "security_patterns", "complexity", "sizes", "dead_code",
               "test_only_code", "lint_breadth", "layering", "ratchets", "stale_status"):
        monkeypatch.setattr(health_report, fn, lambda *a, **kw: None)
    assert _main(monkeypatch, "--only", "Duplication", "--skip-tests") == 0
    (cmd,) = calls
    assert cmd[cmd.index("--ignore") + 1] == "**/step_templates/**"
    out = capsys.readouterr().out
    assert "- Python (`src/latris`, leaving out `**/step_templates/**`): 0.9% duplicated, 30 clones" in out


def test_the_step_templates_folder_the_ignore_names_is_the_packages():
    templates = Path(__file__).resolve().parents[1] / "src" / "latris" / "step_templates"
    assert templates.is_dir() and any(templates.glob("*.py"))
    assert f"**/{templates.name}/**" == health_report.PYTHON_DUPLICATION_IGNORE


def test_a_measure_with_nothing_left_out_says_nothing_of_it(monkeypatch):
    _fake_jscpd(monkeypatch)
    rep = health_report.Report()
    health_report.duplication(rep, "Python", "src/x")
    assert rep.lines == ["- Python (`src/x`): 0.9% duplicated, 30 clones"]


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


# ── CI suite time: the past week's pull-request runs, from recorded API replies (no network) ───────────


def _pr_run(run_id: int, created: str, *, fork: bool = False) -> dict:
    return {"id": run_id, "created_at": created, "head_branch": f"b{run_id}",
            "html_url": f"https://github.com/{REPO}/actions/runs/{run_id}",
            "head_repository": {"full_name": "someone/latris" if fork else REPO}}


def _job(minutes: float, *, name: str = "tests (ubuntu-latest, py3.14)", step: str = "Run tests with coverage",
         conclusion: str = "success") -> dict:
    start = dt.datetime(2026, 12, 18, 3, 0, tzinfo=dt.UTC)
    stop = start + dt.timedelta(minutes=minutes)
    return {"name": name, "steps": [
        {"name": "Install package with dev + data + server extras", "conclusion": "success",
         "started_at": "2026-12-18T02:55:00Z", "completed_at": "2026-12-18T03:00:00Z"},
        {"name": step, "conclusion": conclusion, "started_at": start.isoformat().replace("+00:00", "Z"),
         "completed_at": stop.isoformat().replace("+00:00", "Z")}]}


class RecordedTimes:
    """GitHub's answers: the pull-request runs of two weeks, and each run's jobs."""

    def __init__(self, runs: list[dict], jobs: dict[int, list[dict]]) -> None:
        self.runs, self.jobs, self.asked = runs, jobs, []

    def api(self, path: str) -> object:
        self.asked.append(path)
        if "/actions/workflows/ci.yml/runs?" in path:
            assert "event=pull_request" in path and "created=%3E%3D2026-12-06" in path
            size, page = (int(part.split("=")[1]) for part in path.split("&")[-2:])
            return {"workflow_runs": self.runs[(page - 1) * size:page * size]}
        if path.endswith("/jobs?per_page=100"):
            return {"jobs": self.jobs[int(path.split("/runs/")[1].split("/")[0])]}
        raise AssertionError(path)


def _times(recorded: RecordedTimes, limit: str = "") -> tuple[str, object]:
    rep = health_report.Report()
    health_report.ci_suite_time(rep, REPO, "ci.yml", limit, now=NOW, api=recorded.api)
    return rep.markdown("t"), rep


def _two_weeks() -> RecordedTimes:
    runs = [_pr_run(1, "2026-12-19T10:00:00Z"), _pr_run(2, "2026-12-18T10:00:00Z"),
            _pr_run(3, "2026-12-15T10:00:00Z"), _pr_run(4, "2026-12-10T10:00:00Z"),
            _pr_run(5, "2026-12-08T10:00:00Z")]
    jobs = {1: [_job(12.0)], 2: [_job(18.5), {"name": "worked example (--slow)", "steps": []}], 3: [_job(14.0)],
            4: [_job(10.0)], 5: [_job(11.0)]}
    return RecordedTimes(runs, jobs)


def test_the_median_and_slowest_of_the_past_week_with_the_trend(tmp_path: Path):
    text, rep = _times(_two_weeks(), limit_file(tmp_path, "20\n"))
    assert not rep.failed
    assert "3 pull-request runs" in text and "**14.0 minutes** at the median" in text
    assert "the slowest took 18.5 ([b2](https://github.com/o/latris/actions/runs/2))" in text
    assert "The week before: 10.5 minutes at the median, over 2 runs (+3.5)." in text
    assert "The limit is 20 minutes" in text
    assert "| CI suite time | ✅ median 14.0 min, slowest 18.5, week before 10.5 (limit 20) |" in text


def test_a_median_over_the_limit_is_marked_and_fails_the_report(tmp_path: Path):
    text, rep = _times(_two_weeks(), limit_file(tmp_path, "13\n"))
    assert rep.failed and "**Over the limit.**" in text and "| CI suite time | ❌ median 14.0" in text


def test_one_slow_run_over_the_limit_is_not_the_median_over_it(tmp_path: Path):
    text, rep = _times(_two_weeks(), limit_file(tmp_path, "15\n"))
    assert not rep.failed and "Over the limit" not in text


def test_only_the_linux_test_step_that_passed_counts_and_forks_are_left_out():
    runs = [_pr_run(1, "2026-12-19T10:00:00Z"), _pr_run(2, "2026-12-19T11:00:00Z"),
            _pr_run(3, "2026-12-19T12:00:00Z", fork=True), _pr_run(4, "2026-12-19T13:00:00Z")]
    jobs = {1: [_job(9.0)], 2: [_job(30.0, conclusion="failure")], 3: [_job(40.0)],
            4: [_job(50.0, name="tests (windows-latest, py3.14)", step="Run tests")]}
    recorded = RecordedTimes(runs, jobs)
    text, rep = _times(recorded)
    assert "1 pull-request run of" in text and "**9.0 minutes**" in text and "no runs to compare with" in text
    assert not any("/runs/3/" in path for path in recorded.asked)  # a fork's run isn't read at all


def test_a_run_of_two_parts_takes_its_slower_part_and_the_other_pythons_dont_count():
    """Since #540 the coverage job runs as two parts at once: a run's time is the slower one, what a person
    waits for. The jobs on the older Pythons run the suite without coverage (step "Run tests") and aren't it."""
    part = "tests (ubuntu-latest, py3.14), part {}/2"
    runs = [_pr_run(1, "2026-12-19T10:00:00Z"), _pr_run(2, "2026-12-19T11:00:00Z")]
    jobs = {1: [_job(6.0, name=part.format(1)), _job(8.5, name=part.format(2)),
                _job(19.0, name="tests (ubuntu-latest, py3.12)", step="Run tests"),
                _job(0.0, name="tests (ubuntu-latest, py3.12)", conclusion="skipped")],
            2: [_job(5.0, name=part.format(1)), _job(30.0, name=part.format(2), conclusion="failure")]}
    found, _ = health_report.suite_runs(RecordedTimes(runs, jobs).api, REPO, "ci.yml", "2026-12-06")
    assert [(r.minutes, r.url) for r in found] == [(8.5, "https://github.com/o/latris/actions/runs/1")]


def test_a_week_without_runs_says_so():
    text, rep = _times(RecordedTimes([_pr_run(4, "2026-12-10T10:00:00Z")], {4: [_job(10.0)]}))
    assert not rep.failed and "isn't known this week" in text and "| CI suite time | not measured: no runs |" in text


def test_an_api_that_cant_be_read_is_said_plainly_and_fails_nothing():
    def refused(path: str) -> object:
        raise subprocess.CalledProcessError(1, ["gh", "api", path], stderr="HTTP 403")
    rep = health_report.Report()
    health_report.ci_suite_time(rep, REPO, "ci.yml", "", now=NOW, api=refused)
    text = rep.markdown("t")
    assert not rep.failed and "Couldn't read the CI runs of `ci.yml`" in text
    assert "| CI suite time | not checked: CI's runs couldn't be read |" in text


def test_the_step_and_job_names_are_ci_ymls():
    """The names it looks for are the ones ci.yml gives its Linux test job and its test step."""
    ci = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "name: tests (${{ matrix.os }}, py${{ matrix.python-version }})" in ci
    assert "- name: Run tests with coverage" in ci and "matrix.os == 'ubuntu-latest'" in ci
    assert '"os":"ubuntu-latest","python-version":"3.14","part":"1/2"' in ci  # its parts (#540)
    assert '"os":"ubuntu-latest","python-version":"3.14","part":"2/2"' in ci


@pytest.mark.parametrize(("count", "cut"), [(300, False), (301, True)])
def test_three_full_pages_are_cut_short_only_when_a_run_follows(count: int, cut: bool):
    runs = [_pr_run(n, "2026-12-19T10:00:00Z") for n in range(1, count + 1)]
    recorded = RecordedTimes(runs, {n: [_job(10.0)] for n in range(1, count + 1)})
    found, was_cut = health_report.suite_runs(recorded.api, REPO, "ci.yml", "2026-12-06")
    assert len(found) == 300 and was_cut is cut
    text, _ = _times(recorded)
    assert ("only the newest were read" in text) is cut
