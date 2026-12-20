"""The weekly branch tidy-up (``scripts/tidy_branches.py``): which branches it deletes, which it never
does, which it lists for a person, what it writes, and that a dry run deletes nothing."""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path

import pytest

_scripts = Path(__file__).resolve().parents[1] / "scripts"
_spec = importlib.util.spec_from_file_location("tidy_branches", _scripts / "tidy_branches.py")
assert _spec and _spec.loader
tidy = importlib.util.module_from_spec(_spec)
sys.modules["tidy_branches"] = tidy  # dataclasses look their module up while it is being made
_spec.loader.exec_module(tidy)
sys.path.remove(str(_scripts))  # the script put its own folder on the path to find its neighbours

NOW = dt.datetime(2026, 12, 20, 19, 30, tzinfo=dt.UTC)
SHA = "a" * 40


def ago(days: float) -> dt.datetime:
    return NOW - dt.timedelta(days=days)


def branch(name: str = "claude/old-work", *, days: float = 20, **more) -> tidy.Branch:  # noqa: ANN003
    return tidy.Branch(**{"repo": "latris", "name": name, "sha": SHA, "date": ago(days), "ahead": 3, **more})


def pull(number: int = 7, *, days: float | None = 10, merged: bool = True, sha: str = SHA) -> tidy.Pull:
    return tidy.Pull(number=number, open=days is None, ended=None if days is None else ago(days),
                     merged=merged and days is not None, head_sha=sha)


# --- Deleted: one per rule ------------------------------------------------------------------------

def test_a_branch_with_nothing_the_default_branch_lacks_is_deleted():
    assert tidy.decide(branch(ahead=0), NOW) == tidy.Decision("delete", "it has nothing the default branch lacks")


def went_in(*, handed: float = 17, opened: float = 16, head: str = SHA) -> dict:
    """A piece whose newest hand-over named *head*, posted *handed* days ago, and whose batch's pull
    request was opened *opened* days ago."""
    return {"issue": "latris#93", "issue_state": "closed", "piece_landed": ago(opened), "handover": (head, ago(handed))}


def test_a_merged_pieces_branch_is_deleted_once_its_issue_is_closed():
    piece = branch("agent/issue-93", **went_in())
    assert tidy.decide(piece, NOW) == tidy.Decision(
        "delete", "its piece is on the default branch and its issue is closed")


@pytest.mark.parametrize(("merged", "how"), [(True, "merged"), (False, "closed")])
def test_a_branch_whose_pull_request_ended_over_a_week_ago_is_deleted(merged, how):
    decision = tidy.decide(branch(pulls=(pull(4, days=90, merged=False, sha="b" * 40), pull(7, merged=merged))), NOW)
    assert decision == tidy.Decision(
        "delete", f"its pull request #7 was {how} on 2026-12-10 and nothing was pushed since")


# --- Never deleted: one per case, each on a branch a rule would otherwise delete -------------------

DONE = {"ahead": 0, "pulls": (pull(),)}  # nothing the default branch lacks, and a pull request long merged


def test_the_default_branch_is_never_deleted():
    assert tidy.decide(branch("main", default=True, **DONE), NOW) == tidy.Decision("keep", "the default branch")


def test_a_protected_branch_is_never_deleted():
    assert tidy.decide(branch(protected=True, **DONE), NOW).action == "keep"


def test_a_branch_with_an_open_pull_request_is_never_deleted():
    decision = tidy.decide(branch(ahead=0, pulls=(pull(), pull(8, days=None))), NOW)
    assert decision == tidy.Decision("keep", "it has an open pull request")


@pytest.mark.parametrize(("state", "why"), [("open", "its issue is open"), (None, "its issue couldn't be read")])
def test_a_pieces_branch_is_never_deleted_while_its_issue_is_open_or_unread(state, why):
    piece = branch("agent/app-issue-12", **{**went_in(), "issue": "latris-app#12", "issue_state": state}, **DONE)
    assert tidy.decide(piece, NOW) == tidy.Decision("keep", why)


@pytest.mark.parametrize("more", [
    DONE,
    went_in(),
])
def test_a_branch_committed_to_in_the_last_fortnight_is_never_deleted(more):
    assert tidy.decide(branch(days=13.9, **more), NOW) == tidy.Decision("keep", "committed to in the last 14 days")
    assert tidy.decide(branch(days=14.1, **more), NOW).action == "delete"


# --- What no rule covers is kept, and listed once it is old ----------------------------------------

def test_a_piece_committed_to_after_it_was_merged_is_not_deleted():
    """A commit pushed after the piece went in moves the head off the one the hand-over named, whatever
    date it carries: here one backdated to before the hand-over, which a rule on commit dates would pass."""
    backdated = branch("agent/issue-93", days=30, **went_in(head="b" * 40))
    assert tidy.decide(backdated, NOW) == tidy.Decision("keep", "no rule covers it yet")
    assert tidy.decide(branch("agent/issue-93", days=20, **went_in(head="b" * 40)), NOW).action == "keep"


def test_a_piece_handed_over_again_after_its_batch_was_opened_is_not_deleted():
    """The batch's pull request holds the head handed over before it was opened, not a later one."""
    assert tidy.decide(branch("agent/issue-93", **went_in(handed=15, opened=16)), NOW).action == "keep"


@pytest.mark.parametrize("missing", ["handover", "piece_landed"])
def test_a_piece_whose_hand_over_or_pull_request_wasnt_found_is_not_deleted(missing):
    piece = branch("agent/issue-93", days=20, **{**went_in(), missing: None})
    assert tidy.decide(piece, NOW) == tidy.Decision("keep", "no rule covers it yet")


def test_a_hand_over_names_its_head_in_full_or_by_a_prefix_of_seven():
    assert tidy.decide(branch("agent/issue-93", **went_in(head=SHA[:7])), NOW).action == "delete"
    assert tidy.decide(branch("agent/issue-93", **went_in(head=SHA[:6])), NOW).action == "keep"


def _comment(body: str, days: float, login: str = "Shannon-Bengtson") -> dict:
    return {"user": {"login": login}, "created_at": ago(days).strftime("%Y-%m-%dT%H:%M:%SZ"), "body": body}


def _handover(*heads: str) -> str:
    return "<!-- agent-handover\n" + "\n".join(heads) + "\n-->\n## In short\n\nDone."


def test_the_newest_hand_over_from_the_owner_names_the_head():
    said = [_comment(_handover(f"latris agent/issue-93 {'1' * 40}"), 20),
            _comment(_handover(f"latris agent/issue-93 {SHA}", f"latris-app agent/issue-93 {'2' * 40}"), 18),
            _comment("Looks good.", 17),
            _comment(_handover(f"latris agent/issue-93 {'3' * 40}"), 16, login="someone-else")]
    assert tidy.newest_handover(said, "latris", "agent/issue-93") == (SHA, ago(18))
    assert tidy.newest_handover(said, "latris-app", "agent/issue-93") == ("2" * 40, ago(18))
    # The newest names no branch in this repository, or another branch: nothing is shown.
    assert tidy.newest_handover(said, "latris-site", "agent/issue-93") is None
    assert tidy.newest_handover(said, "latris", "agent/issue-94") is None
    assert tidy.newest_handover([], "latris", "agent/issue-93") is None


def test_a_pieces_branch_the_default_branch_never_took_is_not_deleted():
    piece = branch("agent/issue-93", days=40, issue="latris#93", issue_state="closed")  # closed as given up
    assert tidy.decide(piece, NOW).action == "list"


def test_a_branch_pushed_to_after_its_pull_request_closed_is_not_deleted():
    assert tidy.decide(branch(pulls=(pull(sha="c" * 40),)), NOW).action == "keep"


def test_a_pull_request_closed_this_week_deletes_nothing_yet():
    assert tidy.decide(branch(days=20, pulls=(pull(days=6.9),)), NOW).action == "keep"
    assert tidy.decide(branch(days=20, pulls=(pull(days=7.1),)), NOW).action == "delete"


def test_an_older_merged_pull_request_does_not_stand_for_a_newer_one():
    """The newest pull request decides: an old merged one says nothing about work reopened since."""
    assert tidy.decide(branch(pulls=(pull(7), pull(9, days=2, merged=False))), NOW).action == "keep"


def test_a_branch_whose_comparison_couldnt_be_read_is_not_taken_for_merged():
    assert tidy.decide(branch(ahead=None), NOW).action == "keep"


def test_an_old_branch_no_rule_covers_is_listed_not_deleted():
    assert tidy.decide(branch(days=29), NOW) == tidy.Decision("keep", "no rule covers it yet")
    assert tidy.decide(branch(days=31), NOW) == tidy.Decision("list", "older than 30 days and no rule covers it")


# --- A run, against a made-up GitHub ---------------------------------------------------------------

class FakeGitHub:
    """Answers ``gh api`` for two repositories, and records what was deleted."""

    def __init__(self) -> None:
        self.deleted: list[str] = []
        self.calls: list[tuple[str, ...]] = []
        iso = lambda days: ago(days).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
        self.repos = {
            "o/latris": {
                "private": False,
                "branches": {
                    "main": (0, 0, "Merge"),
                    "agent/issue-93": (20, 2, "Share links: findings keep their check"),
                    "agent/issue-400": (20, 2, "Work on an open issue"),
                    "claude/merged-long-ago": (40, 1, "A fix"),
                    "claude/forgotten": (50, 4, "Half an idea | with a bar"),
                    "claude/same-as-main": (25, 0, "Merge"),
                },
                "pulls": [{"number": 5, "state": "closed", "merged_at": iso(30), "closed_at": iso(30),
                           "head": {"ref": "claude/merged-long-ago", "sha": self.sha("claude/merged-long-ago"),
                                    "repo": {"full_name": "o/latris"}}},
                          {"number": 6, "state": "closed", "merged_at": None, "closed_at": iso(30),
                           "head": {"ref": "claude/forgotten", "sha": self.sha("claude/forgotten"),
                                    "repo": {"full_name": "someone/latris"}}}],  # a fork's branch of that name
                "commits": [{"sha": "f" * 40, "commit": {
                    "committer": {"date": iso(15)},
                    "message": "Nightly batch\n\n* One\n\nPiece-branch: agent/issue-93\n"}}],
                # The pull request that brought that commit in, opened after the piece's hand-over.
                "landed": {"f" * 40: [{"number": 9, "created_at": iso(16), "merged_at": iso(15),
                                       "base": {"ref": "main"}}]},
                "comments": {"93": [{"user": {"login": "Shannon-Bengtson"}, "created_at": iso(17),
                                     "body": "<!-- agent-handover\nlatris agent/issue-93 "
                                             f"{self.sha('agent/issue-93')}\n-->\n## In short\n"}]},
                "issues": {"93": "closed", "400": "open"},
            },
            "o/latris-app": {
                "private": True,
                "branches": {
                    "master": (0, 0, "Merge"),
                    "agent/app-issue-12": (20, 0, "A private subject"),
                    "claude/secret-plan": (25, 0, "Another private subject"),
                    "claude/older-secret": (60, 3, "A third private subject"),
                },
                "pulls": [], "commits": [], "landed": {}, "comments": {}, "issues": {},
            },
        }

    @staticmethod
    def sha(name: str) -> str:
        return f"{abs(hash(name)):040x}"[:40]

    def __call__(self, *argv: str, token: str | None = None, stdin: str | None = None) -> str:
        import json
        import subprocess
        from urllib.parse import unquote

        self.calls.append(argv)
        path = argv[-1].removeprefix("repos/")
        full = "/".join(path.split("/")[:2])
        rest, _, query = path[len(full):].partition("?")
        repo = self.repos[full]
        default = next(iter(repo["branches"]))
        page = int(dict(part.split("=") for part in query.split("&") if "=" in part).get("page", 1))
        if "DELETE" in argv:
            self.deleted.append(f"{full}:{unquote(rest.removeprefix('/git/refs/heads/'))}")
            return ""
        if rest == "":
            return json.dumps({"private": repo["private"], "default_branch": default})
        if rest == "/pulls":
            return json.dumps([p for p in repo["pulls"] if p["state"] in query] if page == 1 else [])
        if rest == "/commits":
            return json.dumps(repo["commits"] if page == 1 else [])
        if rest.startswith("/commits/") and rest.endswith("/pulls"):
            return json.dumps(repo["landed"].get(rest.split("/")[2], []))
        if rest.startswith("/issues/") and rest.endswith("/comments"):
            return json.dumps(repo["comments"].get(rest.split("/")[2], []) if page == 1 else [])
        if rest == "/branches":
            return json.dumps([{"name": name, "protected": False, "commit": {"sha": self.sha(name)}}
                               for name in repo["branches"]] if page == 1 else [])
        if rest.startswith("/branches/"):
            days, _, subject = repo["branches"][unquote(rest.removeprefix("/branches/"))]
            return json.dumps({"commit": {"commit": {"message": subject, "committer": {
                "date": ago(days).strftime("%Y-%m-%dT%H:%M:%SZ")}}}})
        if rest.startswith("/compare/"):
            return json.dumps({"ahead_by": repo["branches"][unquote(rest.split("...", 1)[1])][1]})
        if rest.startswith("/git/refs/heads/"):
            return json.dumps({"object": {"sha": self.sha(unquote(rest.removeprefix("/git/refs/heads/")))}})
        if rest.startswith("/issues/"):
            state = repo["issues"].get(rest.removeprefix("/issues/"))
            if state is None:
                raise subprocess.CalledProcessError(1, "gh", stderr="gh: Not Found (HTTP 404)")
            return json.dumps({"state": state})
        raise AssertionError(f"unexpected call: {argv}")


@pytest.fixture
def github(monkeypatch) -> FakeGitHub:
    fake = FakeGitHub()
    monkeypatch.setattr(tidy.release_report, "_gh", fake)
    return fake


def _repos() -> list:
    return [tidy.Repo("o/latris"), tidy.Repo("o/latris-app", token="t")]  # noqa: S106


def test_a_run_deletes_what_the_rules_allow_and_nothing_else(github):
    outcome, decided = tidy.run(_repos(), NOW, dry_run=False)
    assert sorted(github.deleted) == [
        "o/latris-app:claude/secret-plan", "o/latris:agent/issue-93", "o/latris:claude/merged-long-ago",
        "o/latris:claude/same-as-main",
    ]
    assert len(decided) == 10
    assert [b.name for b, _ in outcome.listed] == ["claude/forgotten", "claude/older-secret"]
    kept = {b.name: d.why for b, d in outcome.kept}
    assert kept == {"main": "the default branch", "master": "the default branch",
                    "agent/issue-400": "its issue is open", "agent/app-issue-12": "its issue couldn't be read"}
    assert any("latris-app" in item and "can read issues" in item for item in outcome.unread)


def test_a_run_keeps_a_piece_pushed_to_after_it_went_in_whatever_the_commits_date(github):
    """The branch's newest commit is dated twenty days ago, before the piece went in fifteen days ago, but
    it isn't the head the hand-over named: someone pushed it afterwards, so the branch stays."""
    hand_over = github.repos["o/latris"]["comments"]["93"][0]
    hand_over["body"] = hand_over["body"].replace(github.sha("agent/issue-93"), "e" * 40)
    outcome, _ = tidy.run(_repos(), NOW, dry_run=False)
    assert "o/latris:agent/issue-93" not in github.deleted
    assert ("agent/issue-93", "no rule covers it yet") in {(b.name, d.why) for b, d in outcome.kept}


def test_a_run_keeps_a_piece_whose_trailer_came_in_with_no_pull_request(github):
    github.repos["o/latris"]["landed"] = {}
    tidy.run(_repos(), NOW, dry_run=False)
    assert "o/latris:agent/issue-93" not in github.deleted


def test_a_dry_run_decides_the_same_and_deletes_nothing(github):
    outcome, decided = tidy.run(_repos(), NOW, dry_run=True)
    assert github.deleted == [] and not any("DELETE" in call for call in github.calls)
    assert len(outcome.deleted) == 4
    lines = tidy.every_decision(decided, outcome.private).splitlines()
    assert len(lines) == 10 and sum(line.startswith("delete") for line in lines) == 4
    text = tidy.section(outcome, NOW, dry_run=True)
    assert text.splitlines()[2] == ("**A dry run: nothing was deleted.** It would delete 4 branch(es) whose work "
                                    "is on the default branch or was closed.")
    assert f"| latris | `agent/issue-93` | `{github.sha('agent/issue-93')}` | its piece is on" in text
    assert "Deleted" not in text and "No branch to delete" not in text


def test_a_branch_that_moved_while_the_run_read_it_is_left(github, monkeypatch):
    monkeypatch.setattr(FakeGitHub, "sha", staticmethod(lambda name, seen=[]: (seen.append(name), f"{len(seen):040x}")[1]))
    outcome, _ = tidy.run([tidy.Repo("o/latris")], NOW, dry_run=False)
    assert github.deleted == [] and outcome.deleted == []
    assert any("it moved while this ran" in item for item in outcome.unread)


def test_a_repository_that_cant_be_read_is_left_alone_and_said(github):
    github.repos["o/latris"] = {}  # every question about it fails
    outcome, _ = tidy.run(_repos(), NOW, dry_run=False)
    assert github.deleted == ["o/latris-app:claude/secret-plan"]
    assert any(item.startswith("latris: the repository couldn't be read") for item in outcome.unread)


# --- What is written -------------------------------------------------------------------------------

def test_the_report_says_what_was_deleted_with_the_commit_to_restore_it_from(github):
    outcome, _ = tidy.run(_repos(), NOW, dry_run=False)
    text = tidy.section(outcome, NOW)
    assert text.startswith("## Branches\n\nDeleted 4 branch(es)")
    assert "git push origin <sha>:refs/heads/<name>" in text
    row = (f"| latris | `agent/issue-93` | `{github.sha('agent/issue-93')}` | its piece is on the default branch "
           "and its issue is closed | 2026-12-20 |")
    assert row in text.splitlines()
    assert "**For a person to look at**: 2 branch(es) older than 30 days" in text
    assert "| latris | `claude/forgotten` |" in text and "Half an idea \\| with a bar" in text
    assert "Kept 4: 2 (the default branch); " in text


def test_a_private_repositorys_names_and_subjects_are_not_written(github):
    """The report is public: a private repository's branch is named only when a machine named it."""
    outcome, decided = tidy.run(_repos(), NOW, dry_run=False)
    for text in (tidy.section(outcome, NOW), tidy.every_decision(decided, outcome.private),
                 "\n".join(outcome.unread)):
        assert "secret" not in text and "private subject" not in text
    text = tidy.section(outcome, NOW)
    assert f"| latris-app | (name not written: a private repository) | `{github.sha('claude/secret-plan')}` |" in text
    assert "`agent/app-issue-12`" in tidy.every_decision(decided, outcome.private)  # a machine's name
    assert "latris-app: a private repository's branches are written without" in text


def test_a_repository_is_private_until_it_says_otherwise():
    assert tidy.Repo("o/anything").private is True


def test_a_second_run_the_same_week_keeps_what_the_first_deleted(github):
    first = tidy.section(tidy.run(_repos(), NOW, dry_run=False)[0], NOW)
    report = f"# latris health report\n\n## Tests\n\nfine\n\n{first}"
    later = NOW + dt.timedelta(days=1)
    again = tidy.section(tidy.Outcome(), later, previous=report)
    assert again.splitlines()[2].startswith("Deleted 0 branch(es) whose work is on the default branch or was "
                                            "closed, and 4 earlier this week.")
    assert all(row in again for row in first.splitlines() if row.endswith("| 2026-12-20 |"))
    # A week on, they are no longer repeated; and a report with no such section carries nothing.
    assert "No branch to delete." in tidy.section(tidy.Outcome(), NOW + dt.timedelta(days=7), previous=report)
    assert tidy.earlier("# a report\n\n| latris | `x` | `abc1234` | why | 2026-12-20 |", NOW) == []


def test_what_a_dry_run_would_delete_is_never_read_back_as_deleted(github):
    """A dry run, then the real run the same week: the report says once what was deleted, on its day."""
    outcome, _ = tidy.run(_repos(), NOW, dry_run=True)
    tried = tidy.section(outcome, NOW, dry_run=True)
    assert tidy.earlier(tried, NOW + dt.timedelta(days=1)) == []
    real = tidy.section(tidy.run(_repos(), NOW, dry_run=False)[0], NOW + dt.timedelta(days=1), previous=tried)
    assert real.splitlines()[2].startswith("Deleted 4 branch(es) whose work is on the default branch or was "
                                           "closed. To restore")
    assert real.count("`agent/issue-93`") == 1 and "2026-12-20 |" not in real and "earlier this week" not in real


def test_a_dry_run_after_a_real_run_keeps_what_was_deleted(github):
    first = tidy.section(tidy.run(_repos(), NOW, dry_run=False)[0], NOW)
    rows = [row for row in first.splitlines() if row.endswith("| 2026-12-20 |")]
    github.repos["o/latris"]["branches"]["claude/another-done"] = (25, 0, "Merge")
    outcome, _ = tidy.run([tidy.Repo("o/latris")], NOW + dt.timedelta(days=2), dry_run=True)
    text = tidy.section(outcome, NOW + dt.timedelta(days=2), dry_run=True, previous=first)
    assert len(rows) == 4 and all(row in text.splitlines() for row in rows)
    assert "Deleted 0 branch(es) whose work is on the default branch or was closed, and 4 earlier this week." in text
    assert "It would delete " in text and "`claude/another-done`" in text
    # And the run after that still finds them: a dry run's report passes them on.
    assert tidy.earlier(text, NOW + dt.timedelta(days=3)) == rows


def test_a_run_that_stops_part_way_has_already_said_what_it_deleted(github, tmp_path, monkeypatch):
    """Each delete is written down before the next thing can go wrong (an error, the job's time limit)."""
    out = tmp_path / "branches.md"
    real = github.__call__
    state = {"deleted": 0}

    def breaks_after_two(*argv, **more):  # noqa: ANN002, ANN003, ANN202
        if state["deleted"] == 2 and "DELETE" not in argv:
            raise RuntimeError("the runner went away")
        state["deleted"] += "DELETE" in argv
        return real(*argv, **more)

    monkeypatch.setattr(tidy.release_report, "_gh", breaks_after_two)
    monkeypatch.setattr(sys, "argv", ["tidy_branches.py", "--repo", "o/latris", "--out", str(out)])
    with pytest.raises(RuntimeError):
        tidy.main(NOW)
    text = out.read_text(encoding="utf-8")
    assert len(github.deleted) == 2 and "**This run didn't finish.**" in text
    for gone in github.deleted:
        name = gone.split(":", 1)[1]
        assert f"| latris | `{name}` | `{github.sha(name)}` |" in text
    assert len(tidy.earlier(text, NOW + dt.timedelta(days=1))) == 2  # and the next run passes them on


def test_a_finished_run_overwrites_what_it_wrote_on_the_way(github, tmp_path, monkeypatch, capsys):
    out = tmp_path / "branches.md"
    monkeypatch.setattr(sys, "argv", ["tidy_branches.py", "--repo", "o/latris", "--out", str(out)])
    assert tidy.main(NOW) == 0
    text = out.read_text(encoding="utf-8")
    assert "This run didn't finish" not in text and text.startswith("## Branches\n\nDeleted 3 branch(es)")
    assert capsys.readouterr().out.strip() == text.strip()


def test_every_machine_name_is_one_the_batch_or_a_release_gives():
    for name in ("agent/issue-9", "agent/app-issue-12", "agent/site-issue-3", "agent/examples-issue-4",
                 "agent/batch-2026-12-17", "latris-0.27.0"):
        assert tidy.MACHINE_NAME.fullmatch(name), name
    for name in ("claude/pricing", "agent/issue-9-notes", "agent/plan", "latris-next"):
        assert not tidy.MACHINE_NAME.fullmatch(name), name


def test_a_listed_branch_whose_subject_looks_like_a_day_is_never_read_back_as_deleted():
    """A branch listed for a person has a short sha and its commit's subject in the last cell: a subject
    that is a recent date must not make it a deletion in the next run's summary."""
    stale = tidy.Branch(repo="latris", name="old-idea", sha="d" * 40, date=NOW - dt.timedelta(days=60),
                        subject="2026-12-19")
    listed = tidy.Outcome(listed=[(stale, tidy.Decision("list", "no rule covers it"))], private=set())
    text = tidy.section(listed, NOW)
    assert "| latris | `old-idea` | `ddddddddd` |" in text and "2026-12-19 |" in text
    assert tidy.earlier(text, NOW + dt.timedelta(days=1)) == []
    assert "earlier this week" not in tidy.section(tidy.Outcome(), NOW + dt.timedelta(days=1), previous=text)


def test_the_workflow_reads_back_a_run_that_failed_part_way_too():
    """What a run deleted before it failed is in the summary it kept; the next run must read that one,
    not only the last run that succeeded."""
    workflow = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "branches.yml").read_text(
        encoding="utf-8")
    assert "--status completed" in workflow and "--status success" not in workflow
    assert "--previous last-run/branches.md" in workflow
    keep = workflow.split("- name: Keep the summary", 1)[1]
    assert "if: always()" in keep.split("uses:", 1)[0]
