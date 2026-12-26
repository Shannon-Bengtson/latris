"""Choosing the next release's version (``scripts/next_version.py``): a patch unless something merged
since the last release is an enhancement, and never a major."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "next_version", Path(__file__).resolve().parents[1] / "scripts" / "next_version.py")
assert _spec and _spec.loader
nv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nv)


def test_a_patch_and_a_minor():
    assert nv.bump("0.25.1", "patch") == "0.25.2"
    assert nv.bump("0.25.1", "minor") == "0.26.0"
    assert nv.bump("v1.9.9", "minor") == "1.10.0"


@pytest.mark.parametrize(("version", "kind"), [("0.25", "patch"), ("1.0.0-beta.1", "patch"), ("0.25.1", "major")])
def test_what_it_will_not_bump(version: str, kind: str):
    with pytest.raises(ValueError):
        nv.bump(version, kind)


def test_pull_requests_are_read_from_the_end_of_squash_subjects():
    subjects = [
        "Fuzzy cognitive map: the structural indices as a result (#282)",
        "Bump version to 0.25.1",
        "Fix #12 in the docs",  # an issue named mid-subject is not the commit's pull request
        "Adjacency matrix and GraphML for the model map (#281) ",
        "Docs: a follow-up to the same change (#282)",
    ]
    assert nv.pr_numbers(subjects) == [282, 281]


def test_a_merge_commit_names_its_pull_request():
    """The nightly batch is merged with a merge commit, so its pieces keep their own subjects."""
    subjects = ["Merge pull request #401 from Shannon-Bengtson/agent/batch-2026-12-15",
                "Workspace: a way back to the project list",  # a piece of #401: no number of its own
                "Merge main into agent/issue-7",  # not a pull request's merge
                "Report: stamp dates with UTC (#343)"]
    assert nv.pr_numbers(subjects) == [401, 343]


def test_an_enhancement_makes_a_minor_by_its_own_label_or_its_issues():
    pulls = [
        {"number": 281, "merged": True, "labels": ["enhancement"], "closes": []},
        {"number": 282, "merged": True, "labels": [], "closes": [["bug"], ["enhancement", "agent-ready"]]},
        {"number": 283, "merged": True, "labels": ["bug"], "closes": [["documentation"]]},
    ]
    assert nv.choose(pulls) == ("minor", [281, 282])


def test_fixes_and_docs_make_a_patch_and_an_unmerged_pull_request_counts_for_nothing():
    pulls = [
        {"number": 283, "merged": True, "labels": ["bug"], "closes": [["documentation"]]},
        {"number": 290, "merged": False, "labels": ["enhancement"], "closes": []},
    ]
    assert nv.choose(pulls) == ("patch", [])
    assert nv.choose([]) == ("patch", [])


class _Done:
    def __init__(self, stdout: str, returncode: int = 0, stderr: str = ""):
        self.stdout, self.returncode, self.stderr = stdout, returncode, stderr


_PULL = {"number": 515, "merged": True, "labels": {"nodes": [{"name": "enhancement"}]},
         "closingIssuesReferences": {"nodes": [{"labels": {"nodes": [{"name": "bug"}]}}]}}


def _answers(monkeypatch: pytest.MonkeyPatch, done: _Done) -> None:
    monkeypatch.setattr(nv.subprocess, "run", lambda *args, **kwargs: done)


def test_a_number_that_is_an_issue_counts_for_nothing(monkeypatch: pytest.MonkeyPatch):
    """A piece's own commits end ``(#<its issue>)``, and a merge commit brings them into the history.
    GitHub answers such a number with null and a NOT_FOUND error, and ``gh`` then exits with an error:
    three releases stopped on it (2026-12-26). The pull requests in the same answer are still read."""
    answer = {"data": {"repository": {"p397": None, "p515": _PULL}},
              "errors": [{"type": "NOT_FOUND", "path": ["repository", "p397"],
                          "message": "Could not resolve to a PullRequest with the number of 397."}]}
    _answers(monkeypatch, _Done(json.dumps(answer), returncode=1,
                                stderr="gh: Could not resolve to a PullRequest with the number of 397."))
    assert nv.read_pulls("o/r", [397, 515]) == [
        {"number": 515, "merged": True, "labels": ["enhancement"], "closes": [["bug"]]}]


@pytest.mark.parametrize("done", [
    _Done("", returncode=1, stderr="gh: HTTP 401: Bad credentials"),
    _Done('{"message": "API rate limit exceeded"}', returncode=1, stderr="gh: API rate limit exceeded"),
    _Done('{"data": {"repository": {"p515": null}}, "errors": [{"type": "FORBIDDEN", "message": "no"}]}',
          returncode=1),
    _Done('{"data": {"repository": null}, "errors": [{"type": "NOT_FOUND", "message": "no repository"}]}',
          returncode=1),
])
def test_labels_that_cannot_be_read_stop_the_release(monkeypatch: pytest.MonkeyPatch, done: _Done):
    _answers(monkeypatch, done)
    with pytest.raises(SystemExit, match="failed"):
        nv.read_pulls("o/r", [515])
