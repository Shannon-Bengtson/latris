"""Delete the branches whose work is done, and list the old ones nobody can vouch for.

Branches pile up in the four repositories: pieces built on ``agent/…`` branches and merged through the
nightly batch (no pull request of their own, so GitHub's "delete head branches" never sees them), session
branches whose pull request was closed or never opened, old release follow-ups. A workflow of its
own runs this for the four repositories (``.github/workflows/branches.yml``, started by hand: the weekly
health agent starts it and quotes what it writes, the run's summary page).

A branch is **deleted** only when its work is provably on the default branch or was deliberately closed:

- it has nothing the default branch lacks;
- it is a piece's branch (``agent/issue-<n>`` and the like), its issue is closed, the default branch has
  the commit carrying ``Piece-branch: <the branch>``, and nothing was committed to it after the piece went
  in. That last is shown from GitHub's own records, never from a commit's date (whoever commits sets
  that): the branch is still at the head its issue's newest hand-over names, and that hand-over was
  posted before the pull request that brought the trailer to the default branch was opened, both by
  GitHub's clock. The batch takes a piece only as it was handed over, so that head is what went in;
  when it can't be shown (no hand-over, a newer one, a trailer pushed with no pull request), the branch
  is kept;
- its newest pull request was merged or closed more than ``CLOSED_DAYS`` days ago, and the branch is
  still at the commit that pull request ended on.

It is **never deleted** when it is the default branch, is protected, has an open pull request, is a
piece's branch whose issue is open (or can't be read), or was committed to in the last ``FRESH_DAYS``
days. Anything no rule covers is kept, and **listed** once it is older than ``OLD_DAYS`` days. Each
deleted branch is written with the commit it was at, so it can be restored
(``git push origin <sha>:refs/heads/<name>``).

The summary is public (the run's summary page and log, in a public repository), so a **private** repository's
branches are written without their commit subjects, and by name only when the name is one a machine
gave (a piece, a batch, a release follow-up): any other is written as the commit it was at. Its name is
on that repository's Activity page.

    python scripts/tidy_branches.py --repo Shannon-Bengtson/latris --dry-run
    python scripts/tidy_branches.py --repo Shannon-Bengtson/latris \\
        --repo Shannon-Bengtson/latris-site=SIBLING_TOKEN --out branches.md --previous last-run/branches.md

``--repo OWNER/NAME=VAR`` reads and deletes in that repository with the token in the environment
variable ``VAR`` (the default is ``gh``'s own). ``--dry-run`` prints the decision for every branch and
deletes nothing. ``--previous`` is the last run's summary: what it says was deleted in the last week is
said again, so a second run the same week (a dry run too) doesn't lose the commits to restore from.
``--out`` is rewritten after every delete, so a run that stops part-way has still said what it deleted.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nightly_batch  # noqa: E402  (beside this file; scripts/ is not a package)
import release_report  # noqa: E402

FRESH_DAYS = 14  # committed to this recently: someone may still be at it
CLOSED_DAYS = 7  # a pull request merged or closed this long ago has had its second thoughts
OLD_DAYS = 30  # older than this with no rule to go by: a person is asked
PULL_PAGES = 10  # how far back closed pull requests are read (100 a page); older ones delete nothing
COMMIT_PAGES = 5  # how far back the default branch is read for Piece-branch trailers
TRAILER = re.compile(r"^Piece-branch:\s*(\S+)\s*$", re.MULTILINE)
# Names a machine gives, which say nothing about the work: safe to write for a private repository.
MACHINE_NAME = re.compile(r"agent/(?:issue|app-issue|site-issue|examples-issue)-\d+|agent/batch-[\d-]+"
                          r"|latris-\d+\.\d+\.\d+")
HEADING = "## Branches"
DELETED_HEADER = "| Repository | Branch | Was at | Why | Deleted |"
DELETED_ROW = re.compile(r"^\| (?P<repo>[\w.-]+) \| (?P<name>.+?) \| `(?P<sha>[0-9a-f]{7,40})` \| (?P<why>.+?) \| "
                         r"(?P<day>\d{4}-\d{2}-\d{2}) \|$")


@dataclass(frozen=True)
class Pull:
    number: int
    open: bool
    ended: dt.datetime | None  # when it was merged or closed
    merged: bool
    head_sha: str  # the commit it was at when it ended (or is at now)


@dataclass(frozen=True)
class Branch:
    repo: str  # the repository's name, without its owner
    name: str
    sha: str
    date: dt.datetime  # of its newest commit
    subject: str = ""
    default: bool = False
    protected: bool = False
    ahead: int | None = None  # commits the default branch lacks; None when that couldn't be read
    pulls: tuple[Pull, ...] = ()  # the pull requests from this branch, in any order
    issue: str | None = None  # a piece's branch: its issue ("latris#93"); None for any other branch
    issue_state: str | None = None  # "open", "closed", or None when it couldn't be read
    # When the pull request that brought the commit carrying its trailer to the default branch was opened
    # (GitHub's clock); None when no such commit or pull request was found.
    piece_landed: dt.datetime | None = None
    # The head its issue's newest hand-over (from the owner's account) names for this branch, and when that
    # hand-over was posted (GitHub's clock); None when there is none, or the newest names another head.
    handover: tuple[str, dt.datetime] | None = None


@dataclass(frozen=True)
class Decision:
    action: str  # "delete", "keep" or "list"
    why: str


def decide(branch: Branch, now: dt.datetime) -> Decision:
    """What to do with one branch: the "never deleted" cases first, then the three rules, then age."""
    age = now - branch.date
    if branch.default:
        return Decision("keep", "the default branch")
    if branch.protected:
        return Decision("keep", "a protected branch")
    if any(pull.open for pull in branch.pulls):
        return Decision("keep", "it has an open pull request")
    if branch.issue and branch.issue_state != "closed":
        return Decision("keep", "its issue is open" if branch.issue_state == "open"
                        else "its issue couldn't be read")
    if age <= dt.timedelta(days=FRESH_DAYS):
        return Decision("keep", f"committed to in the last {FRESH_DAYS} days")
    if branch.ahead == 0:
        return Decision("delete", "it has nothing the default branch lacks")
    if branch.issue and went_in_as_handed_over(branch):
        return Decision("delete", "its piece is on the default branch and its issue is closed")
    newest = max(branch.pulls, key=lambda pull: pull.number, default=None)
    if (newest is not None and newest.ended is not None and newest.head_sha == branch.sha
            and now - newest.ended > dt.timedelta(days=CLOSED_DAYS)):
        how = "merged" if newest.merged else "closed"
        return Decision("delete", f"its pull request #{newest.number} was {how} on "
                                  f"{newest.ended.date().isoformat()} and nothing was pushed since")
    if age > dt.timedelta(days=OLD_DAYS):
        return Decision("list", f"older than {OLD_DAYS} days and no rule covers it")
    return Decision("keep", "no rule covers it yet")


def went_in_as_handed_over(branch: Branch) -> bool:
    """Whether a piece's branch is still at what the default branch took: at the head its newest hand-over
    names, posted before the pull request that brought the piece in was opened. Only GitHub's own times
    are compared, so a commit with any date at all, pushed after the hand-over, keeps the branch."""
    if branch.piece_landed is None or branch.handover is None:
        return False
    head, posted = branch.handover
    return len(head) >= 7 and branch.sha.startswith(head) and posted < branch.piece_landed


# --- Reading GitHub -------------------------------------------------------------------------------

def _when(text: str | None) -> dt.datetime | None:
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00")) if text else None


@dataclass
class Repo:
    """One repository, as this run reads it."""
    full: str  # OWNER/NAME
    token: str | None = None
    private: bool = True  # until it says otherwise: what isn't known to be public isn't written
    default: str = ""

    @property
    def name(self) -> str:
        return self.full.split("/", 1)[1]

    def api(self, path: str, *argv: str) -> object:
        return json.loads(release_report._gh("api", *argv, f"repos/{self.full}{path}", token=self.token) or "null")

    def pages(self, path: str, limit: int = 50) -> list[dict]:
        """Every page of a list, asked for one by one (a paginated ``gh api`` can stop after the first)."""
        out: list[dict] = []
        for page in range(1, limit + 1):
            got = self.api(f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
            out += got or []
            if not got or len(got) < 100:
                break
        return out


def pulls_by_branch(repo: Repo) -> dict[str, list[Pull]]:
    """The repository's own pull requests by head branch: every open one, and the closed ones of the last
    ``PULL_PAGES`` pages (an older one is not found, which deletes nothing)."""
    found: dict[str, list[Pull]] = {}
    listed = repo.pages("/pulls?state=open") + repo.pages("/pulls?state=closed&sort=updated&direction=desc",
                                                         limit=PULL_PAGES)
    for pull in listed:
        head = pull.get("head") or {}
        if ((head.get("repo") or {}).get("full_name") or "").casefold() != repo.full.casefold():
            continue  # from a fork: not a branch here
        found.setdefault(head.get("ref", ""), []).append(Pull(
            number=pull["number"], open=pull.get("state") == "open",
            ended=_when(pull.get("merged_at") or pull.get("closed_at")),
            merged=bool(pull.get("merged_at")), head_sha=head.get("sha", "")))
    return found


def pieces_merged(repo: Repo) -> dict[str, str]:
    """Each branch named by a ``Piece-branch:`` trailer on the default branch, with the newest commit that
    names it (the list is newest first, so the first found)."""
    found: dict[str, str] = {}
    for commit in repo.pages(f"/commits?sha={quote(repo.default, safe='')}", limit=COMMIT_PAGES):
        for name in TRAILER.findall((commit.get("commit") or {}).get("message") or ""):
            found.setdefault(name, commit.get("sha", ""))
    return found


def landed(repo: Repo, sha: str) -> dt.datetime | None:
    """When the merged pull request into the default branch that holds commit *sha* was opened, by
    GitHub's clock; None when there is none (a commit pushed straight to it) or it couldn't be read."""
    try:
        pulls = repo.api(f"/commits/{sha}/pulls") or []
    except (subprocess.CalledProcessError, KeyError, TypeError):
        return None
    opened = [_when(pull.get("created_at")) for pull in pulls
              if pull.get("merged_at") and (pull.get("base") or {}).get("ref") == repo.default]
    return max((at for at in opened if at is not None), default=None)


def newest_handover(comments: list[dict], repo: str, name: str) -> tuple[str, dt.datetime] | None:
    """The head the newest hand-over among an issue's *comments* names for branch *name* in *repo*, and
    when it was posted; None when there is no hand-over from the owner's account, or the newest names
    another branch or none in that repository."""
    for comment in sorted(comments, key=lambda c: c.get("created_at") or "", reverse=True):
        if ((comment.get("user") or {}).get("login") or "").casefold() != nightly_batch.OWNER.casefold():
            continue  # anyone can comment on a public issue: only the owner's account hands over
        heads = nightly_batch.handover_heads(comment.get("body") or "")
        if heads is None:
            continue
        branch, head = heads.get(repo, ("", ""))
        posted = _when(comment.get("created_at"))
        return (head, posted) if branch == name and head and posted else None
    return None


def read(repo: Repo, issue_state, comments=lambda ref: None) -> tuple[list[Branch], list[str]]:  # noqa: ANN001
    """Every branch of ``repo`` with what ``decide`` needs, and what couldn't be read (said without the
    branch's name). ``issue_state("latris#93")`` answers "open", "closed" or None; ``comments("latris#93")``
    gives the issue's comments, or None when they couldn't be read. Both are asked about a piece's
    issue only as far as its rule needs: the comments, and when its piece went in, only for a closed
    issue whose piece the default branch has."""
    about = repo.api("")
    repo.private, repo.default = bool(about.get("private", True)), about["default_branch"]
    pulls, merged = pulls_by_branch(repo), pieces_merged(repo)
    branches, unread = [], []
    for listed in repo.pages("/branches"):
        name, safe = listed["name"], quote(listed["name"], safe="")
        try:
            detail = repo.api(f"/branches/{safe}")
            commit = detail["commit"]["commit"]
            date = _when(commit["committer"]["date"])
        except (subprocess.CalledProcessError, KeyError, TypeError, ValueError):
            unread.append(f"{repo.name}: a branch whose newest commit couldn't be read (kept)")
            continue
        try:
            ahead = None if name == repo.default else repo.api(
                f"/compare/{quote(repo.default, safe='')}...{safe}?per_page=1")["ahead_by"]
        except (subprocess.CalledProcessError, KeyError, TypeError):
            ahead = None
        piece = nightly_batch.BRANCH.fullmatch(name)
        issue = f"{nightly_batch.PREFIX[piece.group(1)]}#{piece.group(2)}" if piece else None
        state = issue_state(issue) if issue else None
        piece_landed = handover = None
        if issue and state == "closed" and name in merged:
            piece_landed = landed(repo, merged[name])
            said = comments(issue) if piece_landed else None
            handover = newest_handover(said, repo.name, name) if said is not None else None
        branches.append(Branch(
            repo=repo.name, name=name, sha=listed["commit"]["sha"], date=date,
            subject=(commit.get("message") or "").split("\n", 1)[0], default=name == repo.default,
            protected=bool(listed.get("protected")), ahead=ahead, pulls=tuple(pulls.get(name, ())),
            issue=issue, issue_state=state, piece_landed=piece_landed, handover=handover))
    return branches, unread


def delete(repo: Repo, branch: Branch) -> str:
    """Delete the branch if it is still where it was read. Returns "" or why it wasn't deleted."""
    ref = f"/git/refs/heads/{quote(branch.name, safe='/')}"
    try:
        if repo.api(ref)["object"]["sha"] != branch.sha:
            return "it moved while this ran"
        release_report._gh("api", "-X", "DELETE", f"repos/{repo.full}{ref}", token=repo.token)
    except (subprocess.CalledProcessError, KeyError, TypeError) as err:
        return f"the delete was refused ({_status(err)})"
    return ""


def _status(err: Exception) -> str:
    """An error in a few words that name nothing: the HTTP status when ``gh`` gave one."""
    found = re.search(r"HTTP (\d{3})", getattr(err, "stderr", "") or "")
    return f"HTTP {found.group(1)}" if found else type(err).__name__


# --- Writing --------------------------------------------------------------------------------------

@dataclass
class Outcome:
    """What a run did and found, for the summary."""
    deleted: list[tuple[Branch, Decision]] = field(default_factory=list)
    listed: list[tuple[Branch, Decision]] = field(default_factory=list)
    kept: list[tuple[Branch, Decision]] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)
    private: set[str] = field(default_factory=set)  # names of the repositories that aren't public


def shown(branch: Branch, private: bool) -> str:
    """The branch's name as the summary may write it."""
    if private and not MACHINE_NAME.fullmatch(branch.name):
        return "(name not written: a private repository)"
    return f"`{branch.name}`"


def earlier(previous: str, now: dt.datetime) -> list[str]:
    """The rows of the last summary's "Deleted" table that are less than a week old, as they were written.
    Only that table is read: a row of another (a listed branch, whose subject could look like a date) is
    never taken for a deletion."""
    section = previous.split(HEADING, 1)[1] if HEADING in previous else ""
    rows: list[str] = []
    inside = False
    for line in (line.strip() for line in section.splitlines()):
        if line == DELETED_HEADER:
            inside = True
            continue
        if inside and not line.startswith("|"):
            break
        row = DELETED_ROW.match(line) if inside else None
        if row and now.date() - dt.date.fromisoformat(row["day"]) < dt.timedelta(days=7):
            rows.append(line)
    return rows


def section(outcome: Outcome, now: dt.datetime, *, dry_run: bool = False, previous: str = "",
            unfinished: bool = False) -> str:
    """The run's summary, under the heading "Branches".

    What was deleted is one table, whose rows ``earlier`` reads back the next time: this run's, and the
    last summary's from the last week. What a dry run would delete is another table, of another shape, so
    it is never taken for a deletion; a dry run still repeats what was really deleted earlier.
    ``unfinished`` says the run is still going (or stopped part-way): the summary as it stands so far.
    """
    today = now.date().isoformat()
    lines = [HEADING, ""]
    if unfinished:
        lines += ["**This run didn't finish.** What it had deleted when it stopped is below; the rest of "
                  "this section is missing.", ""]
    found = [(b, d, shown(b, b.repo in outcome.private)) for b, d in outcome.deleted]
    rows = [] if dry_run else [f"| {b.repo} | {name} | `{b.sha}` | {d.why} | {today} |" for b, d, name in found]
    old = [row for row in earlier(previous, now) if row not in rows]
    if rows or old:
        lines += [f"Deleted {len(rows)} branch(es) whose work is on the default branch or was closed"
                  + (f", and {len(old)} earlier this week" if old else "") + ". To restore one: "
                  "`git push origin <sha>:refs/heads/<name>`.", "",
                  DELETED_HEADER, "|---|---|---|---|---|", *rows, *old, ""]
    elif not dry_run:
        lines += ["No branch to delete.", ""]
    if dry_run:
        lines += [f"**A dry run: nothing was deleted.** It would delete {len(found)} branch(es) whose work is on "
                  "the default branch or was closed.", ""]
        if found:
            lines += ["| Repository | Branch | Is at | Why it would go |", "|---|---|---|---|",
                      *[f"| {b.repo} | {name} | `{b.sha}` | {d.why} |" for b, d, name in found], ""]
    if outcome.listed:
        lines += [f"**For a person to look at**: {len(outcome.listed)} branch(es) older than {OLD_DAYS} days "
                  "that no rule covers. Delete the ones that are done; the rest can stay.", "",
                  "| Repository | Branch | At | Last commit | Subject |", "|---|---|---|---|---|"]
        for b, _ in sorted(outcome.listed, key=lambda item: (item[0].repo, item[0].date)):
            private = b.repo in outcome.private
            subject = "(not written)" if private else b.subject.replace("|", "\\|")[:100]
            day = b.date.date().isoformat()
            lines.append(f"| {b.repo} | {shown(b, private)} | `{b.sha[:9]}` | {day} | {subject} |")
        lines.append("")
    if outcome.kept:
        reasons: dict[str, int] = {}
        for _, d in outcome.kept:
            reasons[d.why] = reasons.get(d.why, 0) + 1
        lines += [f"Kept {len(outcome.kept)}: "
                  + "; ".join(f"{count} ({why})" for why, count in sorted(reasons.items(), key=lambda i: -i[1])) + ".",
                  ""]
    if outcome.private:
        lines += [f"{', '.join(sorted(outcome.private))}: a private repository's branches are written without "
                  "their commit subjects, and by name only when a machine named them. The names of the others "
                  "are on its Activity page (branch deletions).", ""]
    if outcome.unread:
        lines += ["Couldn't read:", "", *[f"- {item}" for item in outcome.unread], ""]
    return "\n".join(lines)


def every_decision(decided: list[tuple[Branch, Decision]], private: set[str]) -> str:
    """One line per branch, for ``--dry-run``."""
    return "\n".join(f"{d.action:<6} {b.repo:<16} {b.sha[:9]} {shown(b, b.repo in private):<50} {d.why}"
                     for b, d in sorted(decided, key=lambda item: (item[0].repo, item[1].action, item[0].name)))


# --- The run --------------------------------------------------------------------------------------

def run(repos: list[Repo], now: dt.datetime, *, dry_run: bool,
        deleted=None) -> tuple[Outcome, list[tuple[Branch, Decision]]]:  # noqa: ANN001
    """Decide for every branch of ``repos``, and delete what is to go unless ``dry_run``.
    ``deleted(outcome)`` is called straight after each delete, so the caller can write the record down
    before anything else can go wrong: a branch is never deleted and then lost from the summary."""
    outcome, decided = Outcome(), []
    by_name = {repo.name: repo for repo in repos}
    states: dict[str, str | None] = {}

    def issue_state(ref: str) -> str | None:
        if ref not in states:
            name, number = ref.split("#")
            holder = by_name.get(name)
            try:
                states[ref] = holder.api(f"/issues/{number}").get("state") if holder else None
            except (subprocess.CalledProcessError, AttributeError):
                states[ref] = None
        return states[ref]

    said: dict[str, list[dict] | None] = {}

    def comments(ref: str) -> list[dict] | None:
        if ref not in said:
            name, number = ref.split("#")
            holder = by_name.get(name)
            try:
                said[ref] = holder.pages(f"/issues/{number}/comments") if holder else None
            except (subprocess.CalledProcessError, AttributeError, TypeError):
                said[ref] = None
        return said[ref]

    for repo in repos:
        try:
            branches, unread = read(repo, issue_state, comments)
        except (subprocess.CalledProcessError, KeyError, TypeError, AttributeError) as err:
            outcome.unread.append(f"{repo.name}: the repository couldn't be read ({_status(err)}); nothing "
                                  "was deleted there")
            continue
        outcome.unread += unread
        if repo.private:
            outcome.private.add(repo.name)
        for branch in branches:
            decision = decide(branch, now)
            decided.append((branch, decision))
            if decision.action == "delete" and not dry_run:
                failed = delete(repo, branch)
                if failed:
                    outcome.unread.append(f"{repo.name}: {shown(branch, repo.private)} at `{branch.sha[:9]}` "
                                          f"was to be deleted, but {failed}")
                    outcome.kept.append((branch, Decision("keep", "its delete didn't go through")))
                    continue
            {"delete": outcome.deleted, "list": outcome.listed, "keep": outcome.kept}[decision.action].append(
                (branch, decision))
            if decision.action == "delete" and not dry_run and deleted is not None:
                deleted(outcome)
    unreadable = sorted({b.issue.split("#")[0] for b, d in decided if d.why == "its issue couldn't be read"})
    if unreadable:
        outcome.unread.append(f"the issues of {', '.join(unreadable)}: their pieces' branches are kept until "
                              "the token used there can read issues")
    return outcome, decided


def main(now: dt.datetime | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--repo", action="append", required=True, metavar="OWNER/NAME[=VAR]",
                    help="a repository to tidy, and the environment variable holding its token (repeat)")
    ap.add_argument("--dry-run", action="store_true", help="print the decision for every branch; delete nothing")
    ap.add_argument("--previous", help="the last run's summary, to carry over what it deleted in the last week")
    ap.add_argument("--out", help="write the summary here")
    args = ap.parse_args()
    repos = []
    for spec in args.repo:
        full, _, var = spec.partition("=")
        if var and not os.environ.get(var):
            print(f"{full}: no token in ${var}, so it is left alone", file=sys.stderr)
            continue
        repos.append(Repo(full=full, token=os.environ[var] if var else None))
    now = now or dt.datetime.now(dt.UTC)
    previous = Path(args.previous).read_text(encoding="utf-8") if args.previous and Path(args.previous).exists() else ""

    def so_far(outcome: Outcome) -> None:
        """The section as it stands, written after each delete: if the run stops here (an error, the
        job's time limit), what it deleted is still on record with the commits to restore from."""
        if args.out:
            Path(args.out).write_text(section(outcome, now, previous=previous, unfinished=True), encoding="utf-8")

    outcome, decided = run(repos, now, dry_run=args.dry_run, deleted=so_far)
    named = {spec.partition("=")[0] for spec in args.repo}
    outcome.unread += [f"{full.split('/', 1)[1]}: no token for it, so it was left alone"
                       for full in sorted(named - {repo.full for repo in repos})]
    text = section(outcome, now, dry_run=args.dry_run, previous=previous)
    if args.dry_run:
        print(every_decision(decided, outcome.private), end="\n\n")
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
