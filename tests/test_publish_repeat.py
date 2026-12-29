"""Publish doesn't try a release again on a commit that already failed its checks (CLAUDE.md →
"Versioning"; ``scripts/publish_repeat.py``).

The issue a failed release opens for the library's own tests records the commit
(``release_report.commit_mark``). While it is open, a run that chose to release by itself stops at its
first job when ``main`` still holds that commit. Everything else is tried: a new commit, a closed
issue, a run with a version or ``anyway``, and a run that couldn't read the issues at all.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
from ruamel.yaml import YAML

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def _script(name: str):  # noqa: ANN202
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


publish_repeat = _script("publish_repeat")
release_report = publish_repeat.release_report

SHA = "0123456789abcdef0123456789abcdef01234567"
OTHER = "fedcba9876543210fedcba9876543210fedcba98"
JOB = {"name": "the tests on this commit / tests (windows-latest, py3.14)", "side": "library",
       "failures": ["`tests/test_a.py::test_one`"]}


def _issue(sha: str = SHA, number: int = 41, **more: object) -> dict:
    """An open issue as the API lists it, with the text ``release_report`` writes for ``sha``."""
    body = release_report.render_library("0.36.0", "https://example.invalid/run/7", sha, [JOB], [])
    return {"number": number, "state": "open", "body": body, **more}


def _reads(*issues: dict):  # noqa: ANN202
    return lambda repo: list(issues)


def test_the_issue_records_the_commit_and_says_how_to_try_it_again():
    body = release_report.render_library("0.36.0", "https://example.invalid/run/7", SHA, [JOB], [])
    assert release_report.failed_commit(body) == SHA
    assert body.rstrip().endswith(release_report.commit_mark(SHA))
    assert "-f anyway=true" in body and "A new commit on `main` is tried as usual" in body
    # As GitHub hands a body back, with its own line ends.
    assert release_report.failed_commit(body.replace("\n", "\r\n")) == SHA


def test_a_commit_id_that_is_not_whole_is_not_recorded():
    """A run that couldn't name its commit promises nothing about later runs."""
    for sha in ("", "abc1234", SHA + "0", SHA.upper(), f"{SHA[:20]} -->\n<!-- x"):
        assert release_report.commit_mark(sha) == ""
        body = release_report.render_library("0.36.0", "https://example.invalid/run/7", sha, [JOB], [])
        assert release_report.failed_commit(body) == "" and "doesn't try this commit again" not in body


def test_only_the_library_issue_records_a_commit():
    """A first job that failed is retried by the next run, and a failure after the checks is a
    release half done: neither says the commit is at fault."""
    start = release_report.render_start("https://example.invalid/run/7", [JOB])
    after = release_report.render_after("0.36.0", "https://example.invalid/run/7", [JOB])
    assert release_report.failed_commit(start) == "" and release_report.failed_commit(after) == ""


def test_a_commit_only_mentioned_in_the_text_is_not_a_record():
    assert release_report.failed_commit(f"it failed on {SHA}\n`<!-- release-failed-commit: {SHA} -->`\n") == ""


def test_the_same_commit_with_an_open_issue_stops_and_says_where():
    said = publish_repeat.repeat("o/latris", SHA, read=_reads(_issue()))
    assert said.startswith("No release: this commit already failed its checks; see #41.")
    assert "anyway=true" in said and SHA[:7] in said


def test_a_different_commit_goes_on():
    assert publish_repeat.repeat("o/latris", OTHER, read=_reads(_issue())) == ""


def test_a_closed_issue_goes_on():
    """Only open issues are asked for; one that comes back closed all the same doesn't count."""
    assert publish_repeat.repeat("o/latris", SHA, read=_reads()) == ""
    assert publish_repeat.repeat("o/latris", SHA, read=_reads(_issue(state="closed"))) == ""


def test_only_open_issues_with_the_label_are_asked_for(monkeypatch):
    asked = []

    def gh(*argv: str, **_: object) -> str:
        asked.append(argv)
        return json.dumps([_issue()])

    monkeypatch.setattr(release_report, "_gh", gh)
    assert publish_repeat.repeat("o/latris", SHA).startswith("No release")
    (argv,) = asked
    assert argv[0] == "api" and argv[1].startswith("repos/o/latris/issues?")
    assert "labels=release-failed" in argv[1] and "state=open" in argv[1]


@pytest.mark.parametrize(("version", "anyway"), [("0.36.0", False), ("", True), ("0.36.0", True)])
def test_a_version_or_anyway_goes_on_without_asking(version: str, anyway: bool):
    def read(repo: str) -> list[dict]:
        raise AssertionError("a run asked to release doesn't need the issues")

    assert publish_repeat.repeat("o/latris", SHA, version, anyway, read=read) == ""


@pytest.mark.parametrize("error", [
    subprocess.CalledProcessError(1, ["gh"], stderr="HTTP 502"),
    FileNotFoundError("gh"),
    json.JSONDecodeError("not JSON", "", 0),
])
def test_a_failure_to_read_the_issues_goes_on(error: Exception, capsys):
    """Never a reason not to release."""
    def read(repo: str) -> list[dict]:
        raise error

    assert publish_repeat.repeat("o/latris", SHA, read=read) == ""
    assert "the release is tried" in capsys.readouterr().err


@pytest.mark.parametrize("answer", [{"message": "Not Found"}, [None], [{"number": 3}], [{"body": None, "number": 3}],
                                    ["text"]])
def test_an_answer_of_another_shape_goes_on(answer: object):
    assert publish_repeat.repeat("o/latris", SHA, read=lambda repo: answer) == ""


def test_a_pull_request_with_the_label_is_not_the_issue():
    assert publish_repeat.repeat("o/latris", SHA, read=_reads(_issue(pull_request={}))) == ""


def test_the_issue_is_found_among_others():
    said = publish_repeat.repeat("o/latris", SHA, read=_reads(_issue(OTHER, 40), _issue(SHA, 44)))
    assert "see #44." in said


def _run(monkeypatch, capsys, argv: list[str], issues: object) -> tuple[int, str]:
    monkeypatch.setattr(release_report, "_gh", lambda *a, **k: json.dumps(issues))
    monkeypatch.setattr(sys, "argv", ["publish_repeat.py", *argv])
    return publish_repeat.main(), capsys.readouterr().out


def test_the_command_prints_the_message_and_succeeds(monkeypatch, capsys):
    code, out = _run(monkeypatch, capsys, ["--repo", "o/latris", "--sha", SHA, "--anyway", "false"], [_issue()])
    assert code == 0 and out.startswith("No release: this commit already failed its checks; see #41.")


@pytest.mark.parametrize("more", [["--anyway", "true"], ["--version", "0.36.0"], ["--anyway", "false", "--sha", OTHER]])
def test_the_command_prints_nothing_when_the_release_goes_on(monkeypatch, capsys, more: list[str]):
    code, out = _run(monkeypatch, capsys, ["--repo", "o/latris", "--sha", SHA, *more], [_issue()])
    assert (code, out) == (0, "")


def test_the_command_succeeds_when_gh_fails(monkeypatch, capsys):
    def gh(*argv: str, **_: object) -> str:
        raise subprocess.CalledProcessError(1, ["gh"], stderr="rate limited")

    monkeypatch.setattr(release_report, "_gh", gh)
    monkeypatch.setattr(sys, "argv", ["publish_repeat.py", "--repo", "o/latris", "--sha", SHA])
    assert publish_repeat.main() == 0 and capsys.readouterr().out == ""


def _decide() -> tuple[dict, str]:
    plan = YAML(typ="safe").load((ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8"))
    job = plan["jobs"]["plan"]
    (step,) = [s for s in job["steps"] if s.get("id") == "plan"]
    return job, step["run"]


def test_the_plan_job_asks_before_it_chooses_a_version():
    """Through the script, with the commit the run would release, and after the two reasons that
    already stop a run, so "nothing changed" still reads as before."""
    job, run = _decide()
    call = 'python3 scripts/publish_repeat.py --repo "$GITHUB_REPOSITORY" --sha "$GITHUB_SHA" --anyway "$INPUT_ANYWAY"'
    assert run.count(call) == 1
    asked = run.index(call)
    assert run.index("nothing under src/") < asked < run.index("scripts/next_version.py")
    assert run.index("AUTO_RELEASE is not") < asked
    stop = run[asked:run.index("scripts/next_version.py")]
    assert 'out "go=false"' in stop and "exit 0" in stop and "exit 1" not in stop
    assert job["permissions"].get("issues") in ("read", "write")


def test_a_typed_version_never_reaches_the_question():
    _, run = _decide()
    typed = run.index('if [ -n "$INPUT_VERSION" ]')
    assert typed < run.index("exit 0") < run.index("scripts/publish_repeat.py")
