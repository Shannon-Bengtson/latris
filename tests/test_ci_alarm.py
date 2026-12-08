"""A red default branch is run once more, then opens the issue that gets it fixed (``scripts/ci_alarm.py``):
what each finished run asks for, what is written, and that a dry run changes nothing."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_scripts = Path(__file__).resolve().parents[1] / "scripts"
_spec = importlib.util.spec_from_file_location("ci_alarm", _scripts / "ci_alarm.py")
assert _spec and _spec.loader
ci_alarm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_alarm)
sys.path.remove(str(_scripts))  # the script put its own folder on the path to find release_report

FAILED = "2026-12-08T10:08:22.3Z FAILED tests/test_b.py::test_two - AssertionError: 1 != 2\n"
PLAYWRIGHT = "2026-12-08T10:08:22.3Z ##[error]1) e2e/tests/a.spec.ts:30:1 › approving a proposal\n"


@pytest.mark.parametrize(("conclusion", "attempt", "what"), [
    ("failure", 1, "rerun"), ("timed_out", 1, "rerun"),
    ("failure", 2, "red"), ("failure", 3, "red"),
    ("success", 2, "flaky"), ("success", 1, "green"),
    ("cancelled", 1, "nothing"), ("cancelled", 2, "nothing"), (None, 1, "nothing"),
])
def test_what_a_finished_run_asks_for(conclusion, attempt, what):
    assert ci_alarm.decide({"conclusion": conclusion, "run_attempt": attempt}) == what


def test_a_failure_is_called_the_same_each_time():
    assert ci_alarm.subject("`tests/test_b.py::test_two`: AssertionError: 1 != 2") == "tests/test_b.py::test_two"
    assert ci_alarm.subject("1) e2e/tests/a.spec.ts:30:1 › approving") == ci_alarm.subject("4) e2e/tests/a.spec.ts:30:1 › approving")


class Calls:
    """Stands in for ``gh``: one run, its attempts' jobs and logs, and the open issues; keeps what would change."""

    def __init__(self, conclusion: str, attempt: int, logs: dict[int, dict[str, str]], red: int | None = None,
                 flaky: list[dict] | None = None):
        self.run = {"conclusion": conclusion, "run_attempt": attempt, "head_sha": "abc1234def", "head_branch": "main"}
        self.logs, self.red, self.flaky, self.made = logs, red, flaky or [], []

    def __call__(self, *argv: str, token: str | None = None, stdin: str | None = None) -> str:
        if argv[0] == "api" and argv[-1].endswith("/jobs?per_page=100"):
            attempt = int(argv[-1].split("/attempts/")[1].split("/")[0])
            return json.dumps([{"jobs": [{"id": attempt * 100 + i, "name": name, "conclusion": "failure" if log else "success"}
                                         for i, (name, log) in enumerate(self.logs[attempt].items())]}])
        if argv[0] == "api" and argv[-1].endswith("/logs"):
            job = int(argv[-1].split("/")[-2])
            return list(self.logs[job // 100].values())[job % 100]
        if argv[0] == "api":
            return json.dumps(self.run)
        if argv[:2] == ("issue", "list"):
            label = argv[argv.index("--label") + 1]
            if label == ci_alarm.RED_LABEL:
                return json.dumps([{"number": self.red, "title": "CI is failing on main"}] if self.red else [])
            return json.dumps(self.flaky)
        self.made.append(argv)
        return "https://example.invalid/issue/1"


def _alarm(monkeypatch, gh: Calls, dry_run: bool = False) -> list[tuple]:
    monkeypatch.setattr(ci_alarm.release_report, "_gh", gh)
    monkeypatch.setattr(ci_alarm.release_report, "job_log",
                        lambda repo, job: gh("api", f"repos/{repo}/actions/jobs/{job}/logs"))
    assert ci_alarm.alarm("o/r", "7", dry_run) == 0
    return gh.made


def test_a_first_failure_runs_the_failed_jobs_again_and_writes_nothing(monkeypatch):
    made = _alarm(monkeypatch, Calls("failure", 1, {1: {"tests (ubuntu-latest, py3.14)": FAILED}}))
    assert made == [("run", "rerun", "7", "-R", "o/r", "--failed")]


def test_a_second_failure_opens_the_priority_issue(monkeypatch):
    logs = {2: {"tests (windows-latest, py3.11)": FAILED, "tests (ubuntu-latest, py3.14)": ""}}
    (argv,) = _alarm(monkeypatch, Calls("failure", 2, logs))
    assert argv[:2] == ("issue", "create")
    assert argv[argv.index("--label") + 1] == "ci-red,bug,priority,agent-ready"
    body = argv[argv.index("--body") + 1]
    assert "`tests/test_b.py::test_two`: AssertionError: 1 != 2 (windows 3.11)" in body
    assert "failed again" in body and "closes by itself" in body


def test_a_branch_still_red_rewrites_its_issue(monkeypatch):
    (argv,) = _alarm(monkeypatch, Calls("failure", 2, {2: {"gui tests": FAILED}}, red=41))
    assert argv[:3] == ("issue", "edit", "41")


def test_a_green_run_closes_the_issue_and_is_otherwise_silent(monkeypatch):
    (argv,) = _alarm(monkeypatch, Calls("success", 1, {}, red=41))
    assert argv[:3] == ("issue", "close", "41") and "abc1234" in argv[argv.index("--comment") + 1]
    assert _alarm(monkeypatch, Calls("success", 1, {})) == []
    assert _alarm(monkeypatch, Calls("cancelled", 1, {}, red=41)) == []


def test_a_pass_on_the_second_attempt_files_the_test_as_one_that_fails_now_and_then(monkeypatch):
    logs = {1: {"tests (macos-latest, py3.12)": FAILED, "e2e tests": PLAYWRIGHT}}
    made = _alarm(monkeypatch, Calls("success", 2, logs))
    assert [argv[:2] for argv in made] == [("issue", "create")] * 2
    titles = [argv[argv.index("--title") + 1] for argv in made]
    assert titles == ["Fails now and then: tests/test_b.py::test_two",
                      "Fails now and then: e2e/tests/a.spec.ts:30:1 › approving a proposal"]
    assert all(argv[argv.index("--label") + 1] == "flaky,bug,agent-ready" for argv in made)
    assert "on macos 3.12," in made[0][made[0].index("--body") + 1]


def test_one_already_on_file_gets_a_comment_not_a_second_issue(monkeypatch):
    known = [{"number": 9, "title": "Fails now and then: tests/test_b.py::test_two"}]
    (argv,) = _alarm(monkeypatch, Calls("success", 2, {1: {"tests (ubuntu-latest, py3.14)": FAILED}}, flaky=known))
    assert argv[:3] == ("issue", "comment", "9") and "Again at `abc1234`" in argv[argv.index("--body") + 1]


def test_many_at_once_is_the_machine_and_asks_nothing_of_an_agent(monkeypatch):
    log = "".join(f"2026-12-08T10:08:22.3Z FAILED tests/test_b.py::test_{n}\n" for n in range(ci_alarm.HANDFUL + 1))
    (argv,) = _alarm(monkeypatch, Calls("success", 2, {1: {"tests (ubuntu-latest, py3.14)": log}}))
    assert argv[argv.index("--label") + 1] == "flaky,bug"
    assert "6 tests" in argv[argv.index("--title") + 1]


@pytest.mark.parametrize(("conclusion", "attempt"), [("failure", 1), ("failure", 2), ("success", 2), ("success", 1)])
def test_a_dry_run_changes_nothing(monkeypatch, capsys, conclusion, attempt):
    logs = {1: {"gui tests": FAILED}, 2: {"gui tests": FAILED}}
    assert _alarm(monkeypatch, Calls(conclusion, attempt, logs, red=41), dry_run=True) == []
    assert "would" in capsys.readouterr().out
