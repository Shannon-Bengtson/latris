"""Only the founder decides what the agents build, and only a written task is built (``scripts/issue_gate.py``):
how a label's history is read, what a task must say, what an open pull request has taken, and what a
``/ready`` comment asks for."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_scripts = Path(__file__).resolve().parents[1] / "scripts"
_spec = importlib.util.spec_from_file_location("issue_gate", _scripts / "issue_gate.py")
assert _spec and _spec.loader
issue_gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(issue_gate)
sys.path.remove(str(_scripts))  # the script put its own folder on the path to find release_report

OWNER = "Shannon-Bengtson"
TASK = """Short summary.

## What and why
The CLD can't record that one factor moderates another's effect.

## Done when
`pytest tests/operations/test_moderation.py` passes.

## Where to look
`src/latris/operations/specs/cld.py`

## Repos
latris only.

## Out of scope
The GUI.

## Rests on
none
"""


def labelled(who: str, at: str, app: str | None = None, name: str = "agent-ready") -> dict:
    return {"event": "labeled", "actor": {"login": who}, "created_at": at, "label": {"name": name},
            "performed_via_github_app": {"slug": app} if app else None}


def commented(who: str, at: str, body: str, app: str | None = None) -> dict:
    return {"event": "commented", "actor": {"login": who}, "user": {"login": who}, "created_at": at, "body": body,
            "performed_via_github_app": {"slug": app} if app else None}


APPROVED = issue_gate.APPROVAL_MARK + "\nApproved by the founder in a Claude session: “yes, build it”"


@pytest.mark.parametrize(("timeline", "how"), [
    ([labelled(OWNER, "2026-12-11T09:00:00Z")], "founder"),  # the GitHub app or website
    ([labelled("github-actions[bot]", "2026-12-11T09:00:00Z")], "workflow"),  # /ready, ci-red, flaky
    ([labelled(OWNER, "2026-12-11T09:00:00Z", app="claude")], ""),  # a Claude session, saying nothing
    ([commented(OWNER, "2026-12-11T08:59:00Z", APPROVED, app="claude"),
      labelled(OWNER, "2026-12-11T09:00:00Z", app="claude")], "session"),
    ([commented(OWNER, "2026-12-10T08:00:00Z", APPROVED, app="claude"),  # a day away: not this label's
      labelled(OWNER, "2026-12-11T09:00:00Z", app="claude")], ""),
    ([commented("someone-else", "2026-12-11T08:59:00Z", APPROVED),
      labelled(OWNER, "2026-12-11T09:00:00Z", app="claude")], ""),
    ([labelled("someone-else", "2026-12-11T09:00:00Z")], ""),
    ([labelled(OWNER, "2026-12-11T08:00:00Z"),  # the newest label decides
      labelled(OWNER, "2026-12-11T09:00:00Z", app="claude")], ""),
    ([labelled(OWNER, "2026-12-11T09:00:00Z", name="bug")], ""),
    ([], ""),
])
def test_how_the_label_got_there(timeline, how):
    assert issue_gate.approval(timeline, OWNER) == how


def test_a_written_task_lacks_nothing():
    assert issue_gate.missing(TASK, ["proposed"]) == []
    assert issue_gate.missing(TASK.replace("\n", "\r\n"), ["proposed"]) == []


def test_what_a_task_lacks_is_named():
    assert issue_gate.missing(TASK.replace("## Done when", "## Done"), ["proposed"]) == ["Done when"]
    empty_scope = TASK.replace("## Out of scope\nThe GUI.\n", "## Out of scope\n\n")
    assert issue_gate.missing(empty_scope, ["proposed"]) == ["Out of scope"]
    assert issue_gate.missing("", ["proposed"]) == list(issue_gate.SECTIONS)
    assert issue_gate.missing(None, []) == list(issue_gate.SECTIONS)


def test_the_issue_forms_output_is_read_too():
    form = TASK.replace("## ", "### ")
    assert issue_gate.missing(form, ["proposed"]) == []
    assert issue_gate.missing(form.replace("none", "_No response_"), ["proposed"]) == ["Rests on"]


def test_a_workflows_own_issue_keeps_its_shape():
    assert issue_gate.missing("CI is failing on main.", ["ci-red", "bug", "agent-ready"]) == []


def test_what_open_pull_requests_and_claimed_branches_have_taken():
    prs = [{"branch": "agent/issue-12", "title": "Fix it", "body": ""},
           {"branch": "fix-thing", "title": "Thing", "body": "Closes #30, see also https://x.org/#99"}]
    assert issue_gate.taken("o/latris", prs, ["agent/issue-41", "main"]) == {12, 30, 41}
    assert issue_gate.taken("o/latris-app", [], ["agent/app-issue-7", "agent/issue-8"]) == {7}


def test_a_task_is_judged_in_order():
    issue = {"number": 5, "labels": [{"name": "agent-ready"}], "body": TASK}
    by_founder = [labelled(OWNER, "2026-12-11T09:00:00Z")]
    assert issue_gate.judge(issue, by_founder, OWNER, set()) == ""
    assert "pull request" in issue_gate.judge(issue, by_founder, OWNER, {5})
    assert "wasn't applied by the founder" in issue_gate.judge(
        issue, [labelled(OWNER, "2026-12-11T09:00:00Z", app="claude")], OWNER, set())
    assert "`## Done when`" in issue_gate.judge({**issue, "body": TASK.replace("## Done when", "## Done")},
                                                by_founder, OWNER, set())


def test_priority_first_then_the_oldest():
    issues = [{"number": 9, "labels": []}, {"number": 3, "labels": []},
              {"number": 20, "labels": [{"name": "priority"}]}]
    assert [i["number"] for i in issue_gate.best_first(issues)] == [20, 3, 9]


@pytest.mark.parametrize(("body", "labels", "listed", "want", "elsewhere"), [
    ("/ready", ["proposed"], [], [7], []),  # the issue it's on
    ("/ready", ["shape"], [3, 4], [3, 4], []),  # what a shape issue lists
    ("/ready #3", ["shape"], [3, 4], [3], []),  # only those named
    ("/ready #3 latris#12", ["shape"], [3, 4], [3], ["latris#12"]),
    ("/ready latris-app#12", ["proposed"], [], [7], ["latris-app#12"]),
    ("/ready\nthanks, and see #99", ["proposed"], [], [7], []),  # only the first line counts
])
def test_what_a_ready_comment_asks_for(body, labels, listed, want, elsewhere):
    issue = {"number": 7, "labels": [{"name": n} for n in labels]}
    assert issue_gate.ready_targets(body, issue, listed) == (want, elsewhere)


def test_the_rules_name_the_same_headings_and_labels():
    """CLAUDE.md is where an agent learns the task headings and the "who acts next" labels; this script
    is what checks them. Each names what the other does."""
    notes = (Path(__file__).resolve().parents[1] / "CLAUDE.md").read_text(encoding="utf-8")
    for heading in issue_gate.SECTIONS:
        assert f"`## {heading}`" in notes, heading
    for label in issue_gate.OWNER_LABELS:
        assert f"`{label}`" in notes, label
