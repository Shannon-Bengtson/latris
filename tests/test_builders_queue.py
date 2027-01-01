"""Two builders aren't put in the same file (#466): what a task says it will change, when ``candidates``
holds a task for a file an open piece holds, the ``clear`` check right after a claim, and which of two
sent-back pieces is reworked first (``scripts/issue_gate.py``, ``scripts/nightly_batch.py``)."""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path

import pytest

_scripts = Path(__file__).resolve().parents[1] / "scripts"
_spec = importlib.util.spec_from_file_location("issue_gate", _scripts / "issue_gate.py")
assert _spec and _spec.loader
issue_gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(issue_gate)
sys.path.remove(str(_scripts))  # the script put its own folder on the path to find nightly_batch
nb = issue_gate.nightly_batch

OWNER = "Shannon-Bengtson"
REPO = f"{OWNER}/latris"
NOW = dt.datetime(2026, 12, 24, 12, 0, tzinfo=dt.UTC)
RECENT = "2026-12-24T10:00:00Z"


def task(*where: str, waits: str = "") -> str:
    body = ("## What and why\nWhy.\n\n## Done when\nA test.\n\n## Where to look\n" + "\n".join(where)
            + "\n\n## Repos\nlatris.\n\n## Out of scope\nNothing.\n\n## Rests on\nnone\n")
    return body + (f"\n## Waits on\n\n{waits}\n" if waits else "")


def piece(number: int, *, state: str = "ready", body: str = "", labels=(), repos=("latris",),
          active: str = RECENT) -> dict:
    return {"issue": f"latris#{number}", "state": state, "body": body, "labels": list(labels),
            "heads": {repo: (f"agent/issue-{number}", f"{number:040x}") for repo in repos},
            "handover": None if state == "building" else {"body": "", "url": "", "at": active},
            "review": "passed", "founder": False, "layer": 1, "active": active, "on": {}, "from": {}}


@pytest.fixture(autouse=True)
def _no_github(monkeypatch):
    def refuse(*argv, **_kwargs):
        raise issue_gate.subprocess.CalledProcessError(1, ["gh", *argv], stderr="no network in tests")
    monkeypatch.setattr(nb, "_gh", refuse)
    nb._CHANGES.clear()
    nb._DEFAULT.clear()


def changes(files: dict[int, list[str]], committed: str = RECENT, unread=(), ahead: dict[int, int] | None = None):
    """A fake reader of what each head changes, by issue number, counting what it is asked. A head has
    one commit of its own when it changes a file, none otherwise, unless ``ahead`` says."""
    asked = []

    def read(repo: str, sha: str):
        asked.append((repo, sha))
        number = int(sha, 16)
        if number in unread:
            return None
        commits = (ahead or {}).get(number, 1 if files.get(number) else 0)
        return {"files": files.get(number, []), "ahead": commits, "committed": committed if commits else ""}
    read.asked = asked  # type: ignore[attr-defined]
    return read


# --- what a task says it will change ------------------------------------------------------------------

def test_a_task_names_the_whole_paths_of_files_under_where_to_look():
    body = task("- `scripts/issue_gate.py`: `candidates`, `best_first`",
                "- `src/latris/operations/recipes.py:_reusable` and `./src/latris/repo/store.py`",
                "- `src/latris/operations/formalisms/` and `src/latris/operations/specs` (folders)",
                "- `issue_gate.py` (a bare name), `../latris-app/gui/src/App.tsx` (another repo)",
                "- `llms.txt`, `docs/engineering/DATA.md`, `worked_example/worked_example.py`, "
                "`src/latris/server/help_topics/data.md`, `src/latris/server/help_topics/_order.txt`")
    body += "\nAlso `src/latris/cli/main.py`, named outside the heading.\n"
    assert nb.task_files(body) == ["scripts/issue_gate.py", "src/latris/operations/recipes.py",
                                   "src/latris/repo/store.py"]
    assert nb.task_files(task("The recipes module.")) == []


def test_a_piece_holds_what_its_branch_changes_and_what_its_task_names():
    found = [piece(5, body=task("`src/latris/a.py`"), repos=("latris", "latris-app"))]
    by_repo = {"latris": ["src/latris/b.py", "README.md"], "latris-app": ["gui/src/x.ts"]}
    nb.read_files(found, reader=lambda repo, _sha: {"files": by_repo[repo], "ahead": 1, "committed": RECENT})
    assert nb.holds(found[0], "latris") == {"src/latris/a.py": "names", "src/latris/b.py": "changes"}
    assert nb.holds(found[0], "latris-app") == {"gui/src/x.ts": "changes"}  # its task names latris files


# --- offered ------------------------------------------------------------------------------------------

def _candidates(monkeypatch, issues: list[dict], found: list[dict], reader) -> tuple[list, list, list]:
    stamp = lambda body: f"<!-- approved-text {issue_gate.text_print(body)} -->"  # noqa: E731
    timelines = {i["number"]: [
        {"event": "commented", "actor": {"login": issue_gate.BOT}, "created_at": "2026-12-11T09:00:00Z",
         "body": issue_gate.READY_MARK + "\nApproved.\n" + stamp(i["body"])},
        {"event": "labeled", "label": {"name": "agent-ready"}, "actor": {"login": issue_gate.BOT},
         "created_at": "2026-12-11T09:00:02Z"}] for i in issues}
    for i in issues:
        i.setdefault("labels", [])
        i["labels"] = [{"name": "agent-ready"}, *i["labels"]]
        i.setdefault("title", f"Task {i['number']}")
    monkeypatch.setattr(issue_gate, "_owner", lambda _repo: OWNER)
    monkeypatch.setattr(issue_gate, "_pages", lambda _path: [])
    monkeypatch.setattr(issue_gate, "_open_ready", lambda _repo: [dict(i) for i in issues])
    monkeypatch.setattr(issue_gate, "_timeline", lambda _repo, n: timelines[n])
    monkeypatch.setattr(issue_gate, "_last_edited", lambda _repo, _n: None)
    monkeypatch.setattr(issue_gate, "_issue", lambda _repo, _n: {"state": "open"})
    reads = []
    monkeypatch.setattr(nb, "pieces", lambda _owner: reads.append(1) or [dict(p) for p in found])
    monkeypatch.setattr(nb, "_changes", lambda _owner, repo, sha: reader(repo, sha))
    notes: list[str] = []
    take, skip = issue_gate.candidates(REPO, notes=notes, now=NOW)
    assert len(reads) <= 1  # the pieces are read once a run
    return take, skip, notes


def test_a_task_naming_a_file_an_open_piece_changes_is_held(monkeypatch):
    issues = [{"number": 20, "body": task("`src/latris/operations/recipes.py`")},
              {"number": 21, "body": task("`src/latris/repo/store.py`")},
              {"number": 22, "body": task("`docs/engineering/DATA.md`, `llms.txt`")}]
    found = [piece(9, body=task("The recipes."))]
    take, skip, _ = _candidates(monkeypatch, issues, found, changes({9: ["src/latris/operations/recipes.py",
                                                                         "llms.txt", "docs/engineering/DATA.md"]}))
    assert [i["number"] for i in take] == [21, 22]  # shared files hold nothing
    (held, why), = skip
    assert held["number"] == 20 and "`src/latris/operations/recipes.py`, which latris#9 changes" in why


def test_a_claimed_piece_with_no_commit_holds_the_files_its_task_names(monkeypatch):
    issues = [{"number": 20, "body": task("`src/latris/repo/store.py`")}]
    found = [piece(9, state="building", body=task("`src/latris/repo/store.py`"))]
    take, skip, _ = _candidates(monkeypatch, issues, found, changes({}))
    assert not take and "latris#9 names in its task" in skip[0][1]


def test_a_piece_the_task_is_built_on_doesnt_hold_it(monkeypatch):
    issues = [{"number": 20, "body": task("`src/latris/repo/store.py`", waits="#9")}]
    found = [piece(9, body=task("`src/latris/repo/store.py`"))]
    monkeypatch.setattr(nb, "can_carry", lambda _found: {"latris#9": {"latris": "9" * 40}})
    take, skip, _ = _candidates(monkeypatch, issues, found, changes({9: ["src/latris/repo/store.py"]}))
    assert [(i["number"], i["on"]) for i in take] == [(20, ["latris#9"])] and not skip


def test_a_stale_piece_holds_nothing_and_is_listed(monkeypatch):
    issues = [{"number": 20, "body": task("`src/latris/repo/store.py`")}]
    old = "2026-12-01T10:00:00Z"
    found = [piece(9, body=task("`src/latris/repo/store.py`"), active=old)]
    take, skip, notes = _candidates(monkeypatch, issues, found, changes({9: ["src/latris/repo/store.py"]}, old))
    assert [i["number"] for i in take] == [20] and not skip
    assert any("latris#9 holds nothing" in n and "stale" in n for n in notes)
    # a commit of its own, or a mark, within STALE makes it hold again
    assert not nb.stale(piece(9, active=old) | {"committed": RECENT}, NOW)
    assert nb.stale(piece(9, active=old) | {"committed": old}, NOW)


def test_a_piece_with_nothing_readable_goes_by_its_issue_so_nothing_holds_for_ever():
    unknown = piece(9, state="building", active="") | {"committed": "", "unread": ["latris"]}
    assert not nb.stale(unknown | {"updated": RECENT}, NOW)
    assert nb.stale(unknown | {"updated": "2026-12-01T10:00:00Z"}, NOW)
    (other,) = nb.overlaps("latris", ["src/latris/x.py"], [unknown | {"updated": "2026-12-01T10:00:00Z",
                                                                       "body": task("`src/latris/x.py`")}], now=NOW)
    assert other["stale"]


def test_an_empty_claim_on_an_old_commit_isnt_stale_once_marked():
    """A claim branch has no commit of its own: the date of the commit it starts from says nothing, so it
    isn't read; the working mark ``clear`` leaves is the claim's date."""
    found = nb.read_files([piece(9, state="building", active="")], reader=changes({}))
    assert found[0]["committed"] == ""
    assert not nb.stale(found[0] | {"active": RECENT}, NOW)


def test_a_piece_whose_changes_cant_be_read_holds_by_its_task_and_says_so(monkeypatch):
    issues = [{"number": 20, "body": task("`src/latris/repo/store.py`")},
              {"number": 21, "body": task("`src/latris/operations/recipes.py`")}]
    found = [piece(9, body=task("`src/latris/repo/store.py`"))]
    take, skip, notes = _candidates(monkeypatch, issues, found, changes({}, unread={9}))
    assert [i["number"] for i in take] == [21]
    assert skip[0][0]["number"] == 20
    assert any("latris#9: its changes couldn't be read in latris" in n for n in notes)


def test_each_pieces_changes_are_read_once_a_run(monkeypatch):
    issues = [{"number": n, "body": task("`src/latris/x.py`")} for n in (20, 21, 22)]
    found = [piece(9), piece(10, repos=("latris", "latris-app"))]
    reader = changes({9: ["src/latris/x.py"]})
    _candidates(monkeypatch, issues, found, reader)
    assert sorted(reader.asked) == sorted([("latris", f"{9:040x}"),
                                           ("latris", f"{10:040x}"), ("latris-app", f"{10:040x}")])


def test_the_reader_of_changes_caches_each_head(monkeypatch):
    asked = []

    def gh_json(*argv):
        asked.append(argv[1])
        if argv[1] == f"repos/{OWNER}/latris":
            return {"default_branch": "main"}
        if argv[1].endswith("b" * 40):  # an empty claim: no commit of its own; the base's date isn't its own
            return {"files": [], "ahead_by": 0, "commits": [],
                    "merge_base_commit": {"commit": {"committer": {"date": "2026-11-01T00:00:00Z"}}}}
        return {"files": [{"filename": "src/latris/x.py"}], "ahead_by": 1,
                "commits": [{"commit": {"committer": {"date": RECENT}}}]}
    monkeypatch.setattr(nb, "_gh_json", gh_json)
    for _ in range(3):
        assert nb._changes(OWNER, "latris", "a" * 40) == {"files": ["src/latris/x.py"], "ahead": 1, "committed": RECENT}
    assert asked == [f"repos/{OWNER}/latris", f"repos/{OWNER}/latris/compare/main...{'a' * 40}"]
    assert nb._changes(OWNER, "latris", "b" * 40) == {"files": [], "ahead": 0, "committed": ""}


# --- starting together --------------------------------------------------------------------------------

def test_of_two_tasks_claimed_together_the_first_in_the_queue_keeps_the_file():
    older = {"number": 20, "body": task("`src/latris/x.py`"), "labels": []}
    newer = {"number": 25, "body": task("`src/latris/x.py`"), "labels": []}
    found = nb.read_files([piece(20, state="building", body=older["body"]),
                           piece(25, state="building", body=newer["body"])], reader=changes({}))
    assert issue_gate.clashes(older, REPO, found, [], NOW) == []
    (why,) = issue_gate.clashes(newer, REPO, found, [], NOW)
    assert "latris#20 holds it and comes first in the queue" in why
    # `priority` goes ahead of the older one, whichever builder asks
    urgent = newer | {"labels": [{"name": "priority"}]}
    found[1]["labels"] = ["priority"]
    assert issue_gate.clashes(urgent, REPO, found, [], NOW) == []
    assert issue_gate.clashes(older, REPO, found, [], NOW)


def test_a_claim_with_commits_that_change_nothing_isnt_fresh():
    """An empty commit, or work that was reverted, is still work: the claim isn't treated as just made."""
    mine = {"number": 20, "body": task("`src/latris/x.py`"), "labels": []}
    found = nb.read_files([piece(20, state="building", body=mine["body"]),
                           piece(30, state="building", body=task("`src/latris/x.py`"))],
                          reader=changes({}, ahead={30: 2}))
    (why,) = issue_gate.clashes(mine, REPO, found, [], NOW)
    assert "latris#30 holds it and was claimed first and has work on it" in why


def test_a_claimed_piece_with_work_on_it_keeps_its_file_against_a_newer_claim():
    newer_older_number = {"number": 20, "body": task("`src/latris/x.py`"), "labels": []}
    found = nb.read_files([piece(20, state="building", body=newer_older_number["body"]),
                           piece(30, state="building", body=task("`src/latris/x.py`"))],
                          reader=changes({30: ["src/latris/x.py"]}))
    (why,) = issue_gate.clashes(newer_older_number, REPO, found, [], NOW)
    assert "latris#30 holds it and was claimed first and has work on it" in why


def test_clear_steps_back_says_so_and_frees_its_empty_claim(monkeypatch):
    mine = {"number": 25, "state": "open", "body": task("`src/latris/x.py`"), "labels": []}
    found = [piece(20, state="building", body=task("`src/latris/x.py`")),
             piece(25, state="building", body=mine["body"])]
    monkeypatch.setattr(issue_gate, "_issue", lambda _repo, _n: mine)
    monkeypatch.setattr(nb, "pieces", lambda _owner: [dict(p) for p in found])  # read anew each run
    ahead = {25: 0}
    monkeypatch.setattr(nb, "_changes", lambda _owner, repo, sha: {"files": [], "ahead": ahead.get(int(sha, 16), 0),
                                                                   "committed": ""})
    sent = []
    monkeypatch.setattr(nb, "_gh", lambda *a, **k: sent.append((a, k.get("stdin") or "")) or "{}")
    assert issue_gate.clear(REPO, 25, now=NOW) == 1
    assert (("api", "-X", "DELETE", f"repos/{OWNER}/latris/git/refs/heads/agent/issue-25"), "") in sent
    (comment,) = [(a, body) for a, body in sent if "comments" in a[3]]
    assert comment[0][3] == f"repos/{REPO}/issues/25/comments" and "Stepped back" in comment[1]
    # a claim with a commit of its own, even one that changes nothing, is never deleted
    sent.clear()
    ahead[25] = 1
    assert issue_gate.clear(REPO, 25, now=NOW) == 1
    assert not [a for a, _ in sent if "DELETE" in a] and "has work on it" in sent[0][1]
    # the first one keeps it, and marks itself as being worked on, so the claim has a date
    sent.clear()
    ahead[25], mine["number"] = 0, 20
    assert issue_gate.clear(REPO, 20, now=NOW) == 0
    (mark,) = [(a, body) for a, body in sent if "POST" in a]  # besides it, the issue's marks are read (#568)
    assert mark[0][3] == f"repos/{REPO}/issues/20/comments" and mark[1].startswith(nb.WORKING)


# --- sent back ----------------------------------------------------------------------------------------

def test_of_two_sent_back_pieces_in_one_file_only_the_first_is_reworked():
    a = piece(370, state="sent-back", body=task("`src/latris/repo/store.py`"), labels=["priority"])
    b = piece(379, state="sent-back", body=task("`src/latris/repo/store.py`"))
    c = piece(400, state="ready", body=task("`src/latris/cli/main.py`"))
    nb.rework_order(nb.read_files([a, b, c], reader=changes({370: ["src/latris/operations/recipes.py"],
                                                                     379: ["src/latris/operations/recipes.py"]})), NOW)
    assert a["goes_first"] and not b["goes_first"]
    assert b["shares"] == [{"issue": "latris#370", "repo": "latris", "first": "latris#370",
                            "files": ["src/latris/operations/recipes.py", "src/latris/repo/store.py"]}]
    assert "shares" not in c  # not sent back
    # the one the other waits on goes first, whatever the queue says
    a2 = piece(370, state="sent-back", body=task("`src/latris/repo/store.py`", waits="#379"), labels=["priority"])
    b2 = piece(379, state="sent-back", body=task("`src/latris/repo/store.py`"))
    nb.rework_order(nb.read_files([a2, b2], reader=changes({})), NOW)
    assert b2["goes_first"] and not a2["goes_first"]


def test_pieces_says_of_a_sent_back_piece_what_it_shares_what_is_stale_and_what_couldnt_be_read():
    a = piece(370, state="sent-back", body=task("`src/latris/repo/store.py`"), labels=["priority"])
    b = piece(379, state="sent-back", body=task("`src/latris/repo/store.py`"))
    old = piece(300, state="building", body=task("`src/latris/repo/store.py`"), active="2026-11-01T00:00:00Z")
    found = nb.read_files([a, b, old], reader=changes({}, unread={379}))
    nb.rework_order(found, NOW)
    lines = nb.rework_lines(b, found)
    assert lines[0] == "shares `src/latris/repo/store.py` (latris) with latris#370: latris#370 goes first"
    assert any(line.startswith("latris#300 holds files of this one but is stale") for line in lines)
    assert any(line.startswith("latris#379: its changes couldn't be read in latris") for line in lines)
    assert lines[-1].startswith("leave it")
    assert nb.rework_lines(a, found)[-1] == "rework it now: it goes first"
    # alone, with its own changes unread, it is told so beside "rework it now"
    lone = piece(400, state="sent-back", body=task("The store."))
    found = nb.rework_order(nb.read_files([lone], reader=changes({}, unread={400})), NOW)
    lines = nb.rework_lines(lone, found)
    assert lines[0].startswith("latris#400: its changes couldn't be read") and lines[-1].startswith("rework it now")
    assert nb.rework_lines(piece(401), found) == []  # not sent back: nothing to say


def test_a_sent_back_piece_sharing_nothing_is_reworked():
    a = piece(370, state="sent-back", body=task("`src/latris/repo/store.py`"))
    b = piece(379, state="ready", body=task("`src/latris/cli/main.py`"))
    nb.rework_order(nb.read_files([a, b], reader=changes({})), NOW)
    assert a["goes_first"] and a["shares"] == []
