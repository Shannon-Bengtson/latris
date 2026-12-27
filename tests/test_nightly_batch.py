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
    ([_review("passed", {"latris": "c" * 40})], "answered", 1),  # it reviewed other heads: its one review is spent
    ([_review("passed", {"latris": "a" * 40}, who=OWNER)], "none", 0),  # only GitHub Actions posts a review
])
def test_a_ready_pieces_second_review_is_of_the_heads_it_handed_over(after, review, rounds):
    found = nb.status(OPEN, [said(HANDOVER), *after], HEADS)
    assert found["state"] == "ready" and (found["review"], found["round"]) == (review, rounds)


def test_a_review_before_the_newest_hand_over_makes_the_hand_over_its_answer():
    """A piece gets one review: once it has had it, a new hand-over is its builder's answer, for the batch
    to read, not a reason to review again."""
    early = _review("disputed", {"latris": "c" * 40}, 1)
    found = nb.status(OPEN, [said(HANDOVER), early, said(HANDOVER, at="2026-12-14T12:00:00Z")], HEADS)
    assert (found["review"], found["round"]) == ("answered", 1)
    # Only the reviewer's own mark counts as the review it had.
    forged = _review("disputed", {"latris": "c" * 40}, 1, who=OWNER)
    found = nb.status(OPEN, [said(HANDOVER), forged, said(HANDOVER, at="2026-12-14T12:00:00Z")], HEADS)
    assert found["review"] == "none"


def test_an_answered_piece_carries_nothing():
    """Only a piece whose review passed carries another: an answered one waits for the founder's merge."""
    early = _review("disputed", {"latris": "c" * 40}, 1)
    found = nb.status(OPEN, [said(HANDOVER), early, said(HANDOVER, at="2026-12-14T12:00:00Z")], HEADS)
    assert nb.can_carry([{**found, "issue": "latris#7", "layer": 1}]) == {}


def test_a_piece_with_nothing_public_or_of_an_app_issue_isnt_reviewed_alone():
    app_only = {"latris-app": ("agent/app-issue-7", "b" * 40)}
    handover = nb.handover_text(app_only, "## In short\nApp only.")
    assert nb.status(OPEN, [said(handover)], app_only)["review"] == "not-public"
    assert nb.status(OPEN, [said(HANDOVER)], HEADS, reviewable=False)["review"] == "not-public"


# --- pieces built on pieces that aren't merged yet --------------------------------------------------

A, B, C = "a" * 40, "b" * 40, "c" * 40
NOW = nb.dt.datetime(2026, 12, 14, 12, 0, tzinfo=nb.dt.UTC)


def _piece(ref: str, sha: str, *, on: dict | None = None, after: tuple = (), state: str = "open") -> dict:
    """A piece of a latris issue with one branch, handed over at ``sha``, as ``pieces`` builds it."""
    heads = {"latris": (f"agent/issue-{ref.split('#')[1]}", sha)}
    handover = nb.handover_text(heads, "## In short\nDone.", on, {"latris": next(iter(on.values()))["latris"]}
                                if on else None)
    piece = nb.status({"state": state}, [said(handover), *after], heads, now=NOW)
    piece["issue"] = ref
    return piece


def _passed(sha: str) -> dict:
    return _review("passed", {"latris": sha})


def test_a_handover_says_what_the_piece_is_built_on_and_where_its_own_work_starts():
    text = nb.handover_text(HEADS, "## In short\nDone.", {"latris#358": {"latris": C}}, {"latris": C})
    assert nb.handover_heads(text) == HEADS  # the heads read as before
    assert nb.handover_bases(text) == {"on": {"latris#358": {"latris": C}}, "from": {"latris": C}}
    assert nb.handover_bases(HANDOVER) == {"on": {}, "from": {}}


def test_a_piece_stands_only_while_what_it_is_built_on_stands():
    def judged(base: dict) -> dict:
        top = _piece("latris#360", B, on={"latris#358": {"latris": A}})
        nb.stack([top, base])  # in any order: the piece underneath is judged first
        return top

    top = judged(_piece("latris#358", A, after=(_passed(A),)))
    assert (top["state"], top["layer"]) == ("ready", 2)
    moved = judged(_piece("latris#358", C))  # handed over anew, at another head
    assert moved["state"] == "base-moved" and "latris#358" in moved["why"]
    back = judged(_piece("latris#358", A, after=(said(nb.SENT_BACK + "\nconflicts"),)))
    assert back["state"] == "held" and "sent-back" in back["why"]
    asked = judged(_piece("latris#358", A, after=(said("Please use the other name."),)))
    assert asked["state"] == "held" and "founder" in asked["why"]
    merged = judged(_piece("latris#358", C, state="closed"))  # merged: nothing left to wait for
    assert (merged["state"], merged["layer"]) == ("ready", 1)
    alone = _piece("latris#360", B, on={"latris#358": {"latris": A}})
    assert nb.stack([alone])[0]["state"] == "ready"  # its branch is gone: merged and cleaned up


def test_a_held_piece_holds_what_is_built_on_it():
    bottom = _piece("latris#358", A, after=(said(nb.SENT_BACK + "\nconflicts"),))
    middle = _piece("latris#360", B, on={"latris#358": {"latris": A}})
    top = _piece("latris#363", C, on={"latris#360": {"latris": B}})
    nb.stack([top, middle, bottom])
    assert (middle["state"], top["state"]) == ("held", "held")


def test_pieces_that_name_each_other_dont_loop():
    one = _piece("latris#1", A, on={"latris#2": {"latris": B}})
    two = _piece("latris#2", B, on={"latris#1": {"latris": A}})
    assert len(nb.stack([one, two])) == 2


def test_only_a_reviewed_piece_near_what_is_merged_carries_another():
    bottom = _piece("latris#358", A, after=(_passed(A),))
    top = _piece("latris#360", B, on={"latris#358": {"latris": A}}, after=(_passed(B),))
    unreviewed = _piece("latris#361", C)
    asked = _piece("latris#362", C, after=(_passed(C), said("Hold on, I want to look at this.")))
    carry = nb.can_carry(nb.stack([bottom, top, unreviewed, asked]))
    assert carry == {"latris#358": {"latris": A}}  # the top one is already LAYERS from what is merged
    assert nb.LAYERS == 2


@pytest.mark.parametrize(("body", "founders"), [
    ("Please rename it.", True),
    (nb.FOUNDER_MARK + "\nThe founder said: rename it." + nb.SIGNATURE, True),
    ("Fixed finding 2." + nb.SIGNATURE, False),  # an agent's reply
    ("/review again", False),  # a command asks nothing of the piece
])
def test_which_comments_after_a_hand_over_are_the_founders(body, founders):
    assert nb.status(OPEN, [said(HANDOVER), said(body)], HEADS)["founder"] is founders
    assert nb.status(OPEN, [said(HANDOVER), said("Please rename it.", who="stranger")], HEADS)["founder"] is False


def test_a_working_mark_keeps_other_runs_off_until_it_ends_or_lapses():
    mark = said(nb.WORKING + "\nA builder is working on this piece now.", at="2026-12-14T10:00:00Z")
    back = said(nb.SENT_BACK + "\nfindings 2 and 3")
    assert nb.status(OPEN, [said(HANDOVER), back, mark], HEADS, now=NOW)["busy"] is True
    assert nb.status(OPEN, [mark], HEADS, now=NOW)["busy"] is True  # before any hand-over, too
    assert nb.status(OPEN, [said(HANDOVER), back, mark], HEADS, now=NOW + nb.LOCK)["busy"] is False
    assert nb.status(OPEN, [mark, said(HANDOVER)], HEADS, now=NOW)["busy"] is False  # handed over: done
    stranger = said(nb.WORKING, who="stranger", at="2026-12-14T10:00:00Z")
    assert nb.status(OPEN, [stranger], HEADS, now=NOW)["busy"] is False


def test_a_handover_is_refused_unless_the_branch_holds_what_it_is_built_on():
    heads = {"latris": ("agent/issue-360", B)}
    found = [_piece("latris#358", A), _piece("latris#356", C), _piece("latris#12", A, state="closed")]
    holds = {(A, B), (C, B), (A, "f" * 40), (C, "f" * 40), ("f" * 40, B)}

    def contains(_owner, _repo, old, new):
        return old == new or (old, new) in holds

    # one piece underneath: its own work starts at that piece's head, with nothing to say
    on, start, problems = nb.built_on(OWNER, ["latris#358", "latris#12", "latris#99"], heads, [], {}, found, contains)
    assert (on, start, problems) == ({"latris#358": {"latris": A}}, {"latris": A}, [])
    # two in one repository: the commit that merges them must be named, and must hold both
    _, _, problems = nb.built_on(OWNER, ["latris#358"], heads, ["latris#356"], {}, found, contains)
    assert len(problems) == 1 and "--from latris=" in problems[0]
    on, start, problems = nb.built_on(OWNER, ["latris#358"], heads, ["latris#356"], {"latris": "f" * 40}, found, contains)
    assert (sorted(on), start, problems) == (["latris#356", "latris#358"], {"latris": "f" * 40}, [])
    # a branch that was never brought onto the piece it claims
    _, _, problems = nb.built_on(OWNER, ["latris#358"], heads, [], {}, found, lambda *_: False)
    assert problems and "doesn't hold" in problems[0]
    # a piece named with --on that has no hand-over
    _, _, problems = nb.built_on(OWNER, [], heads, ["latris#77"], {}, found, contains)
    assert problems == ["latris#77 has no hand-over to build on"]


def _github(monkeypatch, branches: dict[str, dict[str, str]], issues: dict[str, list[dict]],
            comments: dict[str, list[dict]], commits: dict[str, list[dict]] | None = None) -> list[str]:
    """A GitHub that answers what ``pieces`` may ask, and the list of what it was asked."""
    asked: list[str] = []

    def pages(path: str) -> list[dict]:
        asked.append(path)
        repo, rest = path.removeprefix(f"repos/{OWNER}/").split("/", 1)
        if rest == "git/matching-refs/heads/agent":
            return [{"ref": f"refs/heads/{name}", "object": {"sha": sha}}
                    for name, sha in branches.get(repo, {}).items()]
        if rest.startswith("issues?state=open"):
            return issues.get(repo, [])
        if rest.startswith("commits?"):
            return (commits or {}).get(repo, [])
        return comments[f"{repo}#{rest.split('/')[1]}"]  # a finished piece's comments: a KeyError

    monkeypatch.setattr(nb, "_pages", pages)
    monkeypatch.setattr(nb, "_gh_json", lambda *argv: pytest.fail(f"asked one at a time: {argv}"))
    return asked


def test_pieces_are_read_from_one_listing_of_the_branches_and_the_open_issues(monkeypatch):
    issue = {"state": "open", "number": 7, "title": "Seven", "body": "text", "html_url": "https://x/7",
             "labels": [{"name": "hard"}]}
    _github(monkeypatch,
            {"latris": {"agent/app-issue-7": "a" * 40, "agent/issue-3": "c" * 40, "agent/batch-2026-12-24": "d" * 40},
             "latris-app": {"agent/app-issue-7": "b" * 40}},
            {"latris-app": [issue]}, {"latris-app#7": [said(HANDOVER)]})
    done, piece = nb.pieces(OWNER)
    assert (piece["issue"], piece["state"], piece["heads"]) == ("latris-app#7", "ready", HEADS)
    assert (piece["title"], piece["body"], piece["url"], piece["labels"]) == ("Seven", "text", "https://x/7", ["hard"])
    # its issue isn't open: finished, whatever its branch still says
    assert (done["issue"], done["state"]) == ("latris#3", "closed")
    assert done["url"] == f"https://github.com/{OWNER}/latris/issues/3"
    assert nb.waiting([done, piece]) == 1


def _took(branch: str, head: str, *more: str) -> dict:
    """A default branch's commit as the batch writes one for a piece."""
    trailers = "".join(f"\n{line}" for line in (f"Piece-branch: {branch}", f"Piece-head: {head}", *more))
    return {"commit": {"message": f"A piece\n\nPart of #7{trailers}"}}


def test_a_merged_piece_whose_issue_stays_open_is_landed_and_holds_nothing(monkeypatch):
    """Its hand-over said ``Part of``, so the issue stays open and the branch is never tidied: until a
    person closed it, it held its files, the tasks that wait on it and a place under the limit."""
    task = "## Where to look\n\n`src/latris/a.py`\n"
    issue = {"state": "open", "number": 7, "title": "Seven", "body": task, "labels": []}
    branches = {"latris": {"agent/app-issue-7": "a" * 40}, "latris-app": {"agent/app-issue-7": "b" * 40}}
    world = (branches, {"latris-app": [issue]}, {"latris-app#7": [said(HANDOVER)]})
    both = {"latris": [_took("agent/app-issue-7", "a" * 40)], "latris-app": [_took("agent/app-issue-7", "b" * 40)]}
    asked = _github(monkeypatch, *world, both)
    (piece,) = nb.pieces(OWNER)
    assert piece["state"] == "landed" and "merged" in piece["why"]
    assert [path for path in asked if "/commits?" in path] == [  # one listing a repo, since the hand-over
        f"repos/{OWNER}/{repo}/commits?per_page=100&since=2026-12-14T10:00:00Z" for repo in ("latris", "latris-app")]
    assert nb.waiting([piece]) == 0 and nb.can_carry([piece]) == {}
    piece["files"] = {"latris": ["src/latris/a.py"]}
    assert nb.overlaps("latris", ["src/latris/a.py"], [piece]) == []
    assert nb.overlaps("latris-app", ["src/latris/a.py"], [piece]) == []  # nor by what its task names
    # a piece built on it is settled, as on a closed one; a later hand-over is built from the default branch
    top = {"issue": "latris#9", "state": "ready", "on": {"latris-app#7": {"latris": "0" * 40}}, "layer": 1,
           "founder": False, "why": ""}
    assert nb.stack([piece, top])[1]["state"] == "ready" and top["layer"] == 1
    assert nb.built_on(OWNER, ["latris-app#7"], HEADS, [], {}, [piece]) == ({}, {}, [])

    # merged in one repository only, at another head, or by a commit that names two pieces: still ready
    for commits in ({"latris": both["latris"]},
                    {**both, "latris-app": [_took("agent/app-issue-7", "c" * 40)]},
                    {**both, "latris-app": [_took("agent/app-issue-7", "b" * 40, "Piece-branch: agent/app-issue-8")]},
                    {}):
        _github(monkeypatch, *world, commits)
        assert nb.pieces(OWNER)[0]["state"] == "ready"
    # the newest commit naming the branch decides
    _github(monkeypatch, *world, {**both, "latris": [_took("agent/app-issue-7", "a" * 40),
                                                     _took("agent/app-issue-7", "9" * 40)]})
    assert nb.pieces(OWNER)[0]["state"] == "landed"
    # its builder pushes the rest: a piece again, holding its files
    _github(monkeypatch, {**branches, "latris": {"agent/app-issue-7": "d" * 40}}, *world[1:], both)
    (again,) = nb.pieces(OWNER)
    assert again["state"] == "changed" and nb.waiting([again]) == 1
    # a default branch that can't be read lands nothing
    monkeypatch.setattr(nb, "_pages", lambda path: 1 / 0)
    assert nb._merged(OWNER, "latris", "") == {}


def test_finished_pieces_cost_no_calls(monkeypatch):
    """Five builders share one hourly limit, and a finished piece keeps its branch for days: on
    2026-12-24 ninety pieces, fifteen of them open, cost 546 calls a run and the limit ran out."""
    def calls(finished: int) -> int:
        asked = _github(monkeypatch, {"latris": {f"agent/issue-{n}": "a" * 40 for n in range(1, finished + 3)}},
                        {"latris": [{"state": "open", "number": n} for n in (1, 2)]}, {"latris#1": [], "latris#2": []})
        assert len(nb.pieces(OWNER)) == finished + 2
        return len(asked)

    assert calls(finished=100) == calls(finished=0) == len(nb.REPOS) + 1 + 2


def _refused(stderr: str):
    def gh(*argv, **_):
        raise nb.subprocess.CalledProcessError(1, ["gh", *argv], stderr=stderr)
    return gh


def test_a_used_up_rate_limit_ends_the_script_saying_when_it_resets(monkeypatch):
    monkeypatch.setattr(nb.release_report, "_gh", _refused("gh: API rate limit exceeded for user ID 1 (HTTP 403)"))
    headers = "HTTP/2.0 403 Forbidden\nX-Ratelimit-Remaining: 0\nX-Ratelimit-Reset: 1798087050\n\n{}"
    monkeypatch.setattr(nb.subprocess, "run", lambda *a, **k: nb.subprocess.CompletedProcess(a, 1, stdout=headers))
    with pytest.raises(SystemExit, match="used up; it resets at 04:37 UTC") as stopped:
        nb._pages("repos/x/y/issues")
    assert not isinstance(stopped.value, Exception)  # no ``except Exception`` reads it as "not there"
    monkeypatch.setattr(nb.subprocess, "run", lambda *a, **k: nb.subprocess.CompletedProcess(a, 1, stdout=""))
    with pytest.raises(SystemExit, match="didn't say when it resets.*don't retry for an hour"):
        nb._pages("repos/x/y/issues")


@pytest.mark.parametrize("argv, stderr", [
    (("api", "repos/x/y/issues/1"), "gh: Not Found (HTTP 404)"),
    (("api", "graphql", "-f", "query=q"), "gh: API rate limit exceeded"),  # its caller falls back to REST
])
def test_any_other_refusal_is_left_to_the_caller(monkeypatch, argv, stderr):
    monkeypatch.setattr(nb.release_report, "_gh", _refused(stderr))
    with pytest.raises(nb.subprocess.CalledProcessError):
        nb._gh(*argv)
