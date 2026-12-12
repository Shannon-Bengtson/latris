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
    assert "wasn't pushed" in rehearsal.render(clean, tests="passed", siblings="unpushable", run_url="u")
    unavailable = rehearsal.render(clean, tests="passed", siblings="unavailable", run_url="u")
    assert "didn't start" in unavailable and "fail against" not in unavailable
    empty = {**clean, "merged": []}
    assert "No pull request was open to rehearse." in rehearsal.render(empty, tests="skipped", siblings="", run_url="u")


def with_workflows(tmp_path: Path, monkeypatch) -> Path:
    """A repository whose ``main`` has a workflow file, and pull request 5 (changes that workflow, adds
    another and changes ``code.py``) and 6 (changes ``code.py``'s neighbour only), at ``refs/rehearsal/<n>``."""
    repo = three_branches(tmp_path, monkeypatch)
    flows = repo / ".github" / "workflows"
    flows.mkdir(parents=True)
    (flows / "ci.yml").write_text("main's\n", encoding="utf-8")
    (repo / "code.py").write_text("x = 1\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "workflows on main")
    git(repo, "checkout", "-q", "-b", "pr5", "main")
    (flows / "ci.yml").write_text("the draft's\n", encoding="utf-8")
    (flows / "new.yml").write_text("added\n", encoding="utf-8")
    (repo / "code.py").write_text("x = 5\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "change 5")
    git(repo, "update-ref", "refs/rehearsal/5", "HEAD")
    git(repo, "checkout", "-q", "-b", "pr6", "main")
    (repo / "other.py").write_text("y = 6\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "change 6")
    git(repo, "update-ref", "refs/rehearsal/6", "HEAD")
    git(repo, "checkout", "-q", "main")
    return repo


def test_a_combination_that_leaves_the_workflows_alone_is_pushed_as_it_is(tmp_path: Path, monkeypatch):
    repo = with_workflows(tmp_path, monkeypatch)
    base = git(repo, "rev-parse", "HEAD").strip()
    rehearsal.merge_all([pull(6, "pr6")], cwd=str(repo))

    assert rehearsal.pushable(base, "m", cwd=str(repo)) == git(repo, "rev-parse", "HEAD").strip()
    assert not rehearsal.changes_workflows(base, "refs/rehearsal/6", cwd=str(repo))


def test_a_workflow_change_is_kept_off_the_pushed_commit_and_nothing_else_is(tmp_path: Path, monkeypatch):
    repo = with_workflows(tmp_path, monkeypatch)
    base = git(repo, "rev-parse", "HEAD").strip()
    merged, _ = rehearsal.merge_all([pull(5, "pr5"), pull(6, "pr6")], cwd=str(repo))
    assert [p["number"] for p in merged] == [5, 6]
    combination = git(repo, "rev-parse", "HEAD").strip()

    push = rehearsal.pushable(base, "Rehearsal: #5, #6", cwd=str(repo))

    assert push != combination
    assert git(repo, "rev-list", "--parents", "-n", "1", push).split() == [push, base]  # one commit, on main
    assert git(repo, "diff", "--name-only", base, push, "--", ".github/workflows") == ""
    assert sorted(git(repo, "diff", "--name-only", base, push).split()) == ["code.py", "other.py"]
    assert git(repo, "diff", "--name-only", combination, push).split() == [".github/workflows/ci.yml",
                                                                         ".github/workflows/new.yml"]
    assert git(repo, "rev-parse", "HEAD").strip() == combination  # the checkout and its index are untouched
    assert git(repo, "status", "--porcelain") == ""
    assert rehearsal.changes_workflows(base, "refs/rehearsal/5", cwd=str(repo))
    assert not rehearsal.changes_workflows(base, "refs/rehearsal/6", cwd=str(repo))


def test_a_workflow_added_where_main_has_none_is_left_off_too(tmp_path: Path, monkeypatch):
    repo = three_branches(tmp_path, monkeypatch)
    base = git(repo, "rev-parse", "HEAD").strip()
    git(repo, "checkout", "-q", "-b", "pr7", "main")
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / ".github" / "workflows" / "x.yml").write_text("x\n", encoding="utf-8")
    (repo / ".github" / "CODEOWNERS").write_text("* @nobody\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "change 7")
    git(repo, "update-ref", "refs/rehearsal/7", "HEAD")
    git(repo, "checkout", "-q", "main")
    rehearsal.merge_all([pull(7, "pr7")], cwd=str(repo))

    push = rehearsal.pushable(base, "m", cwd=str(repo))

    assert git(repo, "diff", "--name-only", base, push).split() == [".github/CODEOWNERS"]


def test_the_issue_names_the_drafts_whose_workflow_changes_were_not_checked():
    clean = {**RESULT, "conflicted": [], "not_taken": [], "workflow_changes": [4]}
    checked = rehearsal.render(clean, tests="passed", siblings="passed", machines="passed", run_url="u")
    assert "the changes to `.github/workflows/` in #4" in checked
    assert "the tests above ran on the whole combination" in checked
    assert checked.index("The app and the examples work") < checked.index("in #4") < checked.index("Combined")
    for siblings in ("failed", "unavailable"):
        assert "in #4" in rehearsal.render(clean, tests="passed", siblings=siblings, run_url="u")
    # Nothing ran on the branch (the push was refused), or there are no siblings to try (the app's rehearsal).
    for siblings in ("unpushable", "skipped", ""):
        assert ".github/workflows" not in rehearsal.render(clean, tests="passed", siblings=siblings, run_url="u")
    assert "wasn't pushed" in rehearsal.render(clean, tests="passed", siblings="unpushable", run_url="u")
    assert ".github/workflows" not in rehearsal.render(RESULT, tests="passed", siblings="passed", run_url="u")


def combine_here(repo: Path, monkeypatch, tmp_path: Path, pulls: list[dict], capsys) -> tuple[dict, dict]:
    """``combine`` in ``repo``, with GitHub stubbed (the open pull requests, no rehearsal issue yet) and the
    heads already at ``refs/rehearsal/<n>``. Returns the record and the printed outputs."""
    real = rehearsal._run

    def run(*argv: str, **kw):
        if argv[0] == "gh":
            out = __import__("json").dumps(pulls if argv[1] == "pr" else [])
            return subprocess.CompletedProcess(argv, 0, out, "")
        if argv[:2] == ("git", "fetch"):
            return subprocess.CompletedProcess(argv, 0, "", "")
        return real(*argv, **kw)

    monkeypatch.setattr(rehearsal, "_run", run)
    monkeypatch.chdir(repo)
    record = tmp_path / "result.json"
    assert rehearsal.combine(record) == 0
    printed = dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines())
    return __import__("json").loads(record.read_text(encoding="utf-8")), printed


def test_combine_records_the_flattened_commit_and_the_drafts_it_left_out(tmp_path: Path, monkeypatch, capsys):
    repo = with_workflows(tmp_path, monkeypatch)
    base = git(repo, "rev-parse", "HEAD").strip()

    result, printed = combine_here(repo, monkeypatch, tmp_path, [pull(6, "pr6"), pull(5, "pr5")], capsys)

    assert [p["number"] for p in result["merged"]] == [5, 6]
    combination = git(repo, "rev-parse", "HEAD").strip()
    assert printed["push"] == result["push"] != combination
    assert git(repo, "rev-list", "--parents", "-n", "1", result["push"]).split() == [result["push"], base]
    assert git(repo, "diff", "--name-only", base, result["push"], "--", ".github/workflows") == ""
    assert result["workflow_changes"] == [5]
    assert "#5" in rehearsal.render(result, tests="passed", siblings="passed", run_url="u").split("Combined")[0]


def test_combine_pushes_a_combination_that_leaves_the_workflows_alone_as_it_is(tmp_path: Path, monkeypatch, capsys):
    repo = with_workflows(tmp_path, monkeypatch)

    result, printed = combine_here(repo, monkeypatch, tmp_path, [pull(6, "pr6"), pull(3, "pr3")], capsys)

    assert [p["number"] for p in result["merged"]] == [3, 6]
    assert printed["push"] == result["push"] == git(repo, "rev-parse", "HEAD").strip()
    assert result["workflow_changes"] == []


def test_combine_with_nothing_merged_pushes_nothing(tmp_path: Path, monkeypatch, capsys):
    repo = with_workflows(tmp_path, monkeypatch)

    result, printed = combine_here(repo, monkeypatch, tmp_path, [], capsys)

    assert printed["push"] == result["push"] == "" and result["workflow_changes"] == []
