"""The nightly rehearsal (``scripts/rehearsal.py``): which pull requests it combines, what it does with
one that conflicts, and what it writes."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "rehearsal", Path(__file__).resolve().parents[1] / "scripts" / "rehearsal.py")
assert _spec and _spec.loader
rehearsal = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rehearsal)


def pull(number: int, branch: str, *, fork: bool = False, labels: tuple[str, ...] = (), head: str = "h") -> dict:
    return {"number": number, "title": f"Change {number}", "headRefName": branch, "headRefOid": head + str(number),
            "isCrossRepository": fork, "labels": [{"name": name} for name in labels]}


def test_it_takes_this_repositorys_open_branches_oldest_first():
    pulls = [pull(9, "agent/issue-3"), pull(4, "fix-a"), pull(7, "someone/patch", fork=True),
             pull(5, "agent/issue-1", labels=("hold", "bug")), pull(6, "rehearsal/nightly"),
             pull(8, "release/v1.2.3"), pull(3, "feature", labels=("enhancement",))]
    assert [p["number"] for p in rehearsal.taken(pulls)] == [3, 4, 9]


def test_the_set_is_named_by_the_base_and_every_head():
    pulls = [pull(3, "a"), pull(4, "b")]
    same = rehearsal.set_digest("base", pulls)
    assert same == rehearsal.set_digest("base", [pull(3, "a"), pull(4, "b")])
    assert same != rehearsal.set_digest("base2", pulls)
    assert same != rehearsal.set_digest("base", [pull(3, "a"), pull(4, "b", head="moved")])
    assert same != rehearsal.set_digest("base", pulls[:1])


def git(repo: Path, *args: str) -> str:
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_CONFIG_GLOBAL": str(repo / "none"),
           "GIT_CONFIG_SYSTEM": str(repo / "none"), "PATH": __import__("os").environ["PATH"]}
    return subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, text=True, check=True, encoding="utf-8").stdout  # noqa: S603, S607


def three_branches(tmp_path: Path, monkeypatch) -> Path:
    """A repository where pull requests 1 and 2 change the same file and 3 another; each head is at
    ``refs/rehearsal/<n>``, and ``main`` is checked out."""
    for name in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(name, "t")
    for name in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(name, "t@example.invalid")
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "commit.gpgsign", "false")
    git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    (repo / "a file.txt").write_text("one\n", encoding="utf-8")
    (repo / "b.txt").write_text("one\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    for number, name, text in ((1, "a file.txt", "from 1\n"), (2, "a file.txt", "from 2\n"), (3, "b.txt", "from 3\n")):
        git(repo, "checkout", "-q", "-b", f"pr{number}", "main")
        (repo / name).write_text(text, encoding="utf-8")
        git(repo, "commit", "-q", "-am", f"change {number}")
        git(repo, "update-ref", f"refs/rehearsal/{number}", "HEAD")
    git(repo, "checkout", "-q", "main")
    return repo


def test_a_conflicting_pull_request_is_left_out_and_the_rest_combined(tmp_path: Path, monkeypatch):
    repo = three_branches(tmp_path, monkeypatch)

    merged, conflicted = rehearsal.merge_all([pull(1, "pr1"), pull(2, "pr2"), pull(3, "pr3")], cwd=str(repo))

    assert [p["number"] for p in merged] == [1, 3]
    assert [(p["number"], p["files"]) for p in conflicted] == [(2, ["a file.txt"])]  # one name, space and all
    assert (repo / "a file.txt").read_text(encoding="utf-8") == "from 1\n"  # the conflict was backed out whole
    assert (repo / "b.txt").read_text(encoding="utf-8") == "from 3\n"
    assert git(repo, "status", "--porcelain") == ""


def test_the_merges_can_be_repeated_from_the_record_on_a_fresh_checkout(tmp_path: Path, monkeypatch):
    repo = three_branches(tmp_path, monkeypatch)
    base = git(repo, "rev-parse", "HEAD").strip()
    heads = {n: git(repo, "rev-parse", f"refs/rehearsal/{n}").strip() for n in (1, 3)}
    for n in (1, 2, 3):
        git(repo, "update-ref", "-d", f"refs/rehearsal/{n}")
    git(repo, "remote", "add", "origin", str(repo))
    record = tmp_path / "result.json"
    record.write_text(__import__("json").dumps({"base": base, "merged": [
        {"number": 1, "title": "Change 1", "head": heads[1]}, {"number": 3, "title": "Change 3", "head": heads[3]}]}),
        encoding="utf-8")
    monkeypatch.chdir(repo)

    assert rehearsal.rebuild(record) == 0

    assert (repo / "a file.txt").read_text(encoding="utf-8") == "from 1\n"
    assert (repo / "b.txt").read_text(encoding="utf-8") == "from 3\n"
    git(repo, "checkout", "-q", "pr2")  # a checkout that isn't the recorded base is refused
    try:
        rehearsal.rebuild(record)
    except SystemExit as stopped:
        assert "started from" in str(stopped)
    else:
        raise AssertionError("rebuilt on the wrong base")


RESULT = {"base": "0123456789abcdef", "digest": "feedfacefeedface", "not_taken": [7],
          "merged": [{"number": 3, "title": "Change 3"}, {"number": 4, "title": "Change 4"}],
          "conflicted": [{"number": 9, "title": "Change 9", "files": ["src/a.py", "docs/b.md"]}]}


def test_the_issue_says_what_combined_what_conflicted_and_how_the_tests_went():
    text = rehearsal.render(RESULT, tests="failed", siblings="passed", run_url="https://example.invalid/run/1")
    assert "on top of `0123456`" in text
    assert "**The tests fail on the combination.**" in text
    assert "The app and the examples work against the combination." in text
    assert text.index("- #3 Change 3") < text.index("- #4 Change 4") < text.index("- #9 Change 9")
    assert "conflicts in `src/a.py`, `docs/b.md`" in text
    assert "Not rehearsed: #7" in text and "Nothing was merged." in text
    assert rehearsal.SET_MARK.format(digest="feedfacefeedface") in text


def test_the_issue_names_the_machines_the_combination_fails_on():
    clean = {**RESULT, "conflicted": [], "not_taken": []}
    say = lambda **how: rehearsal.render(clean, tests="passed", siblings="passed", run_url="u", **how)  # noqa: E731
    failed = say(machines="failed", failed_on="tests (windows-latest, py3.11); tests (macos-latest, py3.14)")
    assert "**The tests fail on some of the machines a release tests on:** windows with Python 3.11, macos with Python 3.14." in failed
    assert failed.index("The tests pass on the combination") < failed.index("fail on some of the machines")
    # A job name is text from the pull requests' own workflow file: only ci.yml's pattern is quoted.
    odd = say(machines="failed", failed_on="[click](https://example.invalid) @someone")
    assert "see the run for which" in odd and "example.invalid" not in odd and "@someone" not in odd
    assert "They pass on every machine a release tests on" in say(machines="passed")
    assert "didn't start" in say(machines="unavailable") and "fail on some" not in say(machines="unavailable")
    for quiet in ("", "skipped", "unpushable"):
        assert "machine" not in say(machines=quiet)


def test_a_passing_night_and_an_empty_one():
    clean = {**RESULT, "conflicted": [], "not_taken": []}
    text = rehearsal.render(clean, tests="passed", siblings="", run_url="u")
    assert "**The tests pass on the combination.**" in text and "Left out" not in text and "sibling" not in text
    assert "changes a workflow file" in rehearsal.render(clean, tests="passed", siblings="unpushable", run_url="u")
    unavailable = rehearsal.render(clean, tests="passed", siblings="unavailable", run_url="u")
    assert "didn't start" in unavailable and "fail against" not in unavailable
    empty = {**clean, "merged": []}
    assert "No pull request was open to rehearse." in rehearsal.render(empty, tests="skipped", siblings="", run_url="u")


# The tests job's log as GitHub serves it: timestamps, colour, reruns, and the line that gives only the exit code.
TESTS_LOG = "".join(f"2026-12-08T20:{i:02d}:00.0000000Z {line}\n" for i, line in enumerate([
    "##[group]Run python -m pytest -n auto --reruns 2 --reruns-delay 1 --only-rerun GitError -q",
    "\x1b[31mFAILED\x1b[0m tests/test_layering.py::test_the_import_contracts_hold - No cycles are allowed in latris.operations.",
    "RERUN tests/repo/test_git.py::test_flaky",
    *[f"FAILED tests/test_many.py::test_{n} - AssertionError: {n}" for n in range(11)],
    "ERROR tests/test_setup.py::test_fixture - OSError: no such file",
    "1 error, 12 failed, 6493 passed in 371.82s",
    "##[error]Process completed with exit code 1.",
]))


def failed_from(log: str) -> list[str]:
    """What release_report.py reads out of a log: the one reader of failed tests."""
    return _release_report().failures(log)


def _release_report():
    spec = importlib.util.spec_from_file_location(
        "release_report", Path(__file__).resolve().parents[1] / "scripts" / "release_report.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_issue_names_the_tests_that_failed_on_the_combination_first():
    clean = {**RESULT, "conflicted": [], "not_taken": []}
    text = rehearsal.render(clean, tests="failed", siblings="passed", run_url="u", failed=failed_from(TESTS_LOG))
    lines = text.splitlines()
    top = "\n".join(lines[:12])  # what the morning digest quotes
    assert "**The tests fail on the combination.**" in top
    assert ("- `tests/test_layering.py::test_the_import_contracts_hold`: "
            "`No cycles are allowed in latris.operations.`") in top
    named = [line for line in lines if line.startswith("- `")]
    assert len(named) == rehearsal.MOST_TESTS  # the first ten
    assert "- and 3 more; see the run." in text  # 13 failed, errors included; reruns and the exit code aren't tests
    assert "test_flaky" not in text and "exit code" not in text and "see the run for which tests" not in text
    assert text.index("These failed:") < text.index("The app and the examples") < text.index("- #3 Change 3")


def test_a_failed_tests_name_can_neither_mention_nor_link():
    failed = ["`tests/test_x.py::test_[@someone`]`: see [here](https://example.invalid) @someone `x`"]
    text = rehearsal.render({**RESULT, "conflicted": []}, tests="failed", siblings="", run_url="u", failed=failed)
    line = next(line for line in text.splitlines() if "test_x" in line)
    assert line.startswith("- `") and line.count("`") == 4  # two code spans, no backtick of the log's own left


def test_without_names_the_issue_says_to_see_the_run():
    clean = {**RESULT, "conflicted": [], "not_taken": []}
    for failed in (None, [], ["src/a.py:1:1: F401 unused import"]):  # nothing read, or nothing that names a test
        text = rehearsal.render(clean, tests="failed", siblings="", run_url="u", failed=failed)
        assert "see the run for which tests" in text and "These failed" not in text
    passed = rehearsal.render(clean, tests="passed", siblings="", run_url="u", failed=failed_from(TESTS_LOG))
    assert "These failed" not in passed and "test_layering" not in passed


def test_the_failed_tests_are_read_from_the_tests_jobs_log(monkeypatch):
    import sys

    module = _release_report()
    asked: list[str] = []
    jobs = [{"id": 1, "name": "merge them together"}, {"id": 2, "name": rehearsal.TESTS_JOB},
            {"id": 3, "name": "rewrite the rehearsal issue"}]
    monkeypatch.setattr(module, "_gh", lambda *argv, **_: asked.append(argv[-1]) or __import__("json").dumps([{"jobs": jobs}]))
    monkeypatch.setattr(module, "job_log", lambda repo, job: TESTS_LOG if job == 2 else "")
    monkeypatch.setitem(sys.modules, "release_report", module)

    failed = rehearsal.failed_tests("o/r", "77")

    assert asked == ["repos/o/r/actions/runs/77/jobs?per_page=100"]
    assert failed[0].startswith("`tests/test_layering.py::test_the_import_contracts_hold`")
    assert rehearsal.failed_tests("o/r", "77", job_name="no such job") == []

    def refused(*_argv, **_kw):
        raise subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(module, "_gh", refused)
    assert rehearsal.failed_tests("o/r", "77") == []  # the issue is still written; it says to see the run
