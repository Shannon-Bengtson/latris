"""The pieces the nightly batch is built from (``scripts/nightly_batch.py``): a hand-over names each
branch's head, a piece is ready only while those heads stand, and the batch's sending back returns it
to its builder."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_scripts = Path(__file__).resolve().parents[1] / "scripts"
_spec = importlib.util.spec_from_file_location("nightly_batch", _scripts / "nightly_batch.py")
assert _spec and _spec.loader
nb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nb)
sys.path.remove(str(_scripts))  # the script put its own folder on the path to find release_report

OWNER = "Shannon-Bengtson"
OPEN = {"state": "open", "number": 7}
HEADS = {"latris": ("agent/app-issue-7", "a" * 40), "latris-app": ("agent/app-issue-7", "b" * 40)}


def said(body: str, who: str = OWNER, at: str = "2026-12-14T10:00:00Z") -> dict:
    return {"user": {"login": who}, "body": body, "created_at": at, "html_url": "https://example.test/c"}


HANDOVER = nb.handover_text(HEADS, "## In short\nThe button did nothing; now it opens Help.")


def test_a_handover_names_each_branch_head_and_reads_back():
    assert HANDOVER.startswith(nb.HANDOVER)
    assert nb.handover_heads(HANDOVER) == HEADS
    assert nb.handover_heads("## In short\nNot a hand-over.") is None
    assert nb.handover_heads("Note: " + HANDOVER) is None  # the mark must lead


@pytest.mark.parametrize(("issue", "comments", "heads", "state"), [
    ({"state": "closed"}, [said(HANDOVER)], HEADS, "closed"),
    (OPEN, [], HEADS, "building"),
    (OPEN, [said(HANDOVER)], HEADS, "ready"),
    # pushed to after the hand-over: the builder is still at it
    (OPEN, [said(HANDOVER)], {**HEADS, "latris": ("agent/app-issue-7", "c" * 40)}, "changed"),
    # a branch added in another repo since the hand-over
    (OPEN, [said(HANDOVER)], {**HEADS, "latris-site": ("agent/app-issue-7", "d" * 40)}, "changed"),
    (OPEN, [said(HANDOVER), said(nb.SENT_BACK + "\nconflicts in x.py")], HEADS, "sent-back"),
    # a new hand-over after being sent back makes it ready again
    (OPEN, [said(HANDOVER), said(nb.SENT_BACK + "\nconflicts"), said(HANDOVER)], HEADS, "ready"),
    # only the owner's account counts: a stranger can't hand over, or send back
    (OPEN, [said(HANDOVER, who="someone-else")], HEADS, "building"),
    (OPEN, [said(HANDOVER), said(nb.SENT_BACK + "\nno", who="someone-else")], HEADS, "ready"),
])
def test_where_a_piece_stands(issue, comments, heads, state):
    assert nb.status(issue, comments, heads, OWNER)["state"] == state


def test_a_sent_back_piece_says_why():
    piece = nb.status(OPEN, [said(HANDOVER), said(nb.SENT_BACK + "\nconflicts in x.py" + nb.SIGNATURE)], HEADS)
    assert piece["why"] == "conflicts in x.py"


def test_branch_names_follow_the_issue_repo():
    assert nb.branch_for("latris", 342) == "agent/issue-342"
    assert nb.branch_for("latris-app", 252) == "agent/app-issue-252"
    assert nb.parse_issue_ref("Shannon-Bengtson/latris-app#252") == ("latris-app", 252)
    with pytest.raises(SystemExit):
        nb.parse_issue_ref("other#1")


def test_the_builders_and_issue_gate_agree_on_branch_names():
    """issue_gate's claim on an issue is the same branch the batch reads."""
    spec = importlib.util.spec_from_file_location("issue_gate", _scripts / "issue_gate.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    sys.path.remove(str(_scripts))
    for repo in ("latris", "latris-app"):
        assert nb.BRANCH.fullmatch(nb.branch_for(repo, 5))
        assert __import__("re").fullmatch(gate.branch_pattern(f"o/{repo}"), nb.branch_for(repo, 5))


def test_the_claim_mark_is_the_one_issue_gate_reads():
    spec = importlib.util.spec_from_file_location("issue_gate", _scripts / "issue_gate.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    sys.path.remove(str(_scripts))
    assert (nb.CLAIM + " ").startswith(gate.CLAIM_MARK.rstrip()) and gate.CLAIM_MARK == nb.CLAIM + " "


def _review(verdict: str, heads: dict[str, str], n: int = 1, who: str = nb.BOT) -> dict:
    mark = f"<!-- piece-review {verdict} round={n} " + " ".join(f"{r}@{h}" for r, h in heads.items()) + " -->"
    return said("## Second review\n\n" + mark, who=who, at="2026-12-14T11:00:00Z")


@pytest.mark.parametrize(("after", "review", "rounds"), [
    ([], "none", 0),
    ([_review("passed", {"latris": "a" * 40})], "passed", 0 + 1),
    ([_review("disputed", {"latris": "a" * 40}, 2)], "disputed", 2),
    ([_review("missing", {"latris": "a" * 40})], "missing", 1),
    ([_review("passed", {"latris": "c" * 40})], "none", 0),  # it reviewed other heads
    ([_review("passed", {"latris": "a" * 40}, who=OWNER)], "none", 0),  # only GitHub Actions posts a review
])
def test_a_ready_pieces_second_review_is_of_the_heads_it_handed_over(after, review, rounds):
    found = nb.status(OPEN, [said(HANDOVER), *after], HEADS)
    assert found["state"] == "ready" and (found["review"], found["round"]) == (review, rounds)


def test_a_review_before_the_newest_hand_over_doesnt_count():
    early = _review("passed", {"latris": "a" * 40})
    found = nb.status(OPEN, [said(HANDOVER), early, said(HANDOVER, at="2026-12-14T12:00:00Z")], HEADS)
    assert found["review"] == "none"


def test_a_piece_with_nothing_public_or_of_an_app_issue_isnt_reviewed_alone():
    app_only = {"latris-app": ("agent/app-issue-7", "b" * 40)}
    handover = nb.handover_text(app_only, "## In short\nApp only.")
    assert nb.status(OPEN, [said(handover)], app_only)["review"] == "not-public"
    assert nb.status(OPEN, [said(HANDOVER)], HEADS, reviewable=False)["review"] == "not-public"
