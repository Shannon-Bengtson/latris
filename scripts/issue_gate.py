#!/usr/bin/env python3
"""Who decides what the agents build, and whether a task is written well enough to build overnight.

The founder decides what gets built; agents build it (CLAUDE.md → "Open work lives in GitHub issues").
An issue is built only when it is labelled ``agent-ready`` by the founder, and only when it carries the
headings of a task. Every agent posts from the founder's account, so "by the founder" is read from how
the label got there:

- by the founder's own hand, in GitHub's app or website (the label event carries no app);
- by a workflow (``github-actions[bot]``): the ``/ready`` command, and the issues a workflow opens
  (``ci-red``, ``flaky``, ``release-failed``);
- by a Claude session the founder is in, which runs ``approve`` with the founder's words: it comments
  them on the issue, then labels it. GitHub marks what a Claude session does "via claude", the same as
  the scheduled agents, so ``audit`` lists every such label with the words it quotes, for the digest.

The founder answers an agent's ``decision`` issue the same two ways: a comment of their own, or their
words passed on by a session (``relay``), which ``answered`` counts as theirs and ``audit`` lists.

    python scripts/issue_gate.py template                                  (a task's headings, to fill in)
    python scripts/issue_gate.py propose --repo OWNER/REPO --title T --body-file FILE [--label L ...] [--check]
    python scripts/issue_gate.py candidates --repo OWNER/REPO [--tier strong|standard] [--json]
    python scripts/issue_gate.py clear --repo OWNER/REPO --issue N                (right after claiming it)
    python scripts/issue_gate.py missing --repo OWNER/REPO --issue N
    python scripts/issue_gate.py approve --repo OWNER/REPO --issue N [N ...] --words "what the founder said"
    python scripts/issue_gate.py relay --repo OWNER/REPO --issue N --words "the founder's answer"
    python scripts/issue_gate.py ready --repo OWNER/REPO --issue N --comment ID      (the /ready workflow)
    python scripts/issue_gate.py audit --repo OWNER/REPO [--hours 26] [--json]

``template`` and ``propose`` are how an agent or a session writes a task: fill in the template, and
``propose`` opens the issue as ``proposed`` only if every heading has something real under it and every
issue it waits on can be read; otherwise it opens nothing and says what to fix. A task is never opened
with a bare API call, so none is opened malformed.

``candidates`` is what a backlog agent may take, best first, and why each other ``agent-ready`` issue
can't be taken. A task that needs another's work first lists it under ``## Waits on``; it is approved
like any other and offered only once every issue named there is closed, so approval never has to wait for
the order of work. ``approve`` and ``relay`` are run only in a session with the founder, on what they said
there; a scheduled agent never runs either. Standard library and ``gh`` (``GH_TOKEN``).

The builders come in two tiers (CLAUDE.md → "Other labels", ``hard``). A task that needs the stronger
builders is labelled ``hard``, any other ``standard``: every task carries one of the two, and ``propose``
and ``approve`` refuse a task without (``/ready`` labels it ``standard``). ``candidates --tier strong``
offers ``hard`` tasks first and then the rest; ``--tier standard`` leaves ``hard`` tasks out, except a
``priority`` one that has been free to start for ``HARD_WAIT`` with no strong builder taking it, so the
critical path never stalls when the strong builders can't run. With no ``--tier``, every task is offered as before.

Two builders aren't put in the same file (#466). ``candidates`` holds a task that names, under
``## Where to look``, a file an open piece holds (its branch changes it, or its task names it:
``nightly_batch.holds``), unless it is a piece the task is built on. Builders that start together can
still claim two such tasks at once, so ``clear``, run right after claiming, says whether the task is still
clear: of two just-claimed tasks naming one file, the one first in the queue keeps it, and the other steps
back, saying so on its issue and freeing its empty branch.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nightly_batch  # noqa: E402  (beside this file: where each piece stands)

READY = "agent-ready"
PROPOSED = "proposed"
# Who acts next: exactly one of these on every open issue.
OWNER_LABELS = (READY, PROPOSED, "decision", "shape", "chore", "waiting")
# What a task says, as `## <heading>`, each with something under it.
SECTIONS = ("What and why", "Done when", "Where to look", "Repos", "Out of scope", "Rests on")
# What ``template`` puts under each heading; a heading still holding only this counts as empty.
HINTS = {
    "What and why": "<what is wrong or wanted, why, and where it came from>",
    "Done when": "<the command or check that proves it: a test, an output, a figure>",
    "Where to look": "<the files it will change, each a whole path in backticks (`src/latris/x.py`), and the modules>",
    "Repos": "<which of latris, latris-app, latris-site, latris-examples, in order>",
    "Out of scope": "<what this task does not do>",
    "Rests on": "<the decisions and docs it follows, linked, or: none>",
}
WAITS_HINT = ("<the issues whose work this builds on, by number (#12, latris#12), and nothing else; "
              "or delete this heading>")
PLACEHOLDER = re.compile(r"<[^<>\n]{3,}>")
KINDS = ("bug", "enhancement", "documentation")
# Opened by a workflow, in a shape of their own.
EXEMPT = ("ci-red", "flaky", "release-failed")
BOT = "github-actions[bot]"
FOUNDER_MARK = "<!-- the-founder-said -->"  # a session passing on the founder's answer (relay)
APPROVAL_MARK = "<!-- approved-by-the-founder -->"  # a session's approval (approve), and only that
APPROVAL_TEXT = "Approved by the founder in a Claude session: “"
READY_MARK = "<!-- approved-by-ready -->"  # the /ready workflow's note on each task it approves
TEXT_MARK = re.compile(r"<!-- approved-text (sha256:[0-9a-f]{64}) -->")  # what the approved text hashed to
APPROVAL_WINDOW = dt.timedelta(minutes=15)  # an approval comment this close to the label is its approval
TOUCH_SLACK = dt.timedelta(minutes=1)  # the label itself moves ``updated_at``
QUEUE = 20  # about a day of work for the five builders: each copy hands over at most one piece a run, four runs a day
AGENT_LINE = re.compile(r"Generated by \[[^\]\n]+\]\([^)\n]*\)_?\s*\Z")
SIGNATURE = "\n\n---\n_Generated by [Claude Code](https://claude.ai/code)_"
# A builder taking this issue into a piece on another issue's branch (nightly_batch.py claim).
CLAIM_MARK = "<!-- agent-claim "
CLAIM_FRESH = dt.timedelta(days=2)  # a claim whose branch can't be seen here holds this long
# A task for the stronger builders; the standard ones take it only as a fallback (``candidates``).
HARD = "hard"
STANDARD = "standard"  # a task any builder takes; every task carries this or ``hard``
TIER_LABELS = (HARD, STANDARD)
TIERS = ("strong", "standard")
HARD_WAIT = dt.timedelta(hours=12)  # a free `priority` + `hard` task waits this long for a strong builder


def _when(stamp: str) -> dt.datetime:
    return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _app(item: dict) -> str:
    return ((item.get("performed_via_github_app") or {}).get("slug")) or ""


def _who(item: dict) -> str:
    return ((item.get("actor") or item.get("user")) or {}).get("login", "")


def missing(body: str | None, labels: list[str] | set[str]) -> list[str]:
    """The task headings an issue lacks, or has with nothing under them. A workflow's own issue lacks none.
    ``##`` as written by hand or by a session, ``###`` as GitHub's issue form writes it ("_No response_"
    for a field left empty)."""
    if set(labels) & set(EXEMPT):
        return []
    text = (body or "").replace("\r\n", "\n")
    parts = re.split(r"^#{2,3}[ \t]+(.+?)[ \t]*$", text, flags=re.M)
    found = {parts[i].strip().lower(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
    found = {k: ("" if v == "_No response_" else PLACEHOLDER.sub("", v).strip()) for k, v in found.items()}
    return [name for name in SECTIONS if not found.get(name.lower())]


def no_tier(labels: list[str] | set[str]) -> str:
    """Why a task's builder tier isn't settled, or "": every task carries exactly one of ``hard`` and
    ``standard``. A workflow's own issue needs none (a builder reads it as ``standard``)."""
    if set(labels) & set(EXEMPT) or len(set(labels) & set(TIER_LABELS)) == 1:
        return ""
    return f"it needs exactly one builder tier: --label {HARD} or --label {STANDARD}"


def template() -> str:
    """A task's headings with what goes under each: the one text a task is written from."""
    parts = [f"## {name}\n\n{HINTS[name]}" for name in SECTIONS]
    return "\n\n".join([*parts, f"## Waits on\n\n{WAITS_HINT}"]) + "\n"


def unfit(title: str, body: str, labels: list[str], repo: str, exists) -> list[str]:
    """Why a text can't be opened as a task, or [] when it can. ``exists`` answers whether one
    ``(repo, number)`` it says it waits on can be read."""
    problems = []
    if not title.strip():
        problems.append("it has no title")
    gaps = missing(body, labels)
    if gaps:
        problems.append("nothing under " + ", ".join(f"`## {g}`" for g in gaps))
    if PLACEHOLDER.search(_section(body, "waits on")):
        problems.append("`## Waits on` still holds the template's hint: name the issues, or delete the heading")
    if len(set(labels) & set(KINDS)) != 1:
        problems.append("it needs exactly one kind: --label " + ", ".join(KINDS))
    if no_tier(labels):
        problems.append(no_tier(labels))
    if READY in labels:
        problems.append(f"`{READY}` is the founder's to give: a task is opened `{PROPOSED}`")
    for where, number in waits_on(body, repo):
        if not exists(where, number):
            problems.append(f"it waits on {where.split('/')[1]}#{number}, which can't be read: check the number")
    return problems


def _section(body: str | None, name: str) -> str:
    return nightly_batch.section(body, name)


def founder_said(comment: dict, owner: str) -> bool:
    """A comment of the founder's: made from their account and either written by them (no agent's line)
    or their answer passed on by a session they were in (the mark ``relay`` writes)."""
    if _who(comment) != owner:
        return False
    body = comment.get("body") or ""
    return FOUNDER_MARK in body or not AGENT_LINE.search(body.rstrip())


def answered(comments: list[dict], owner: str) -> bool:
    """Whether a ``decision`` issue has the founder's answer: the newest comment from the owner's account
    is the founder's. Other accounts' comments are passed over (anyone can comment on a public repo)."""
    ours = [c for c in comments if _who(c) == owner]
    return bool(ours) and founder_said(ours[-1], owner)


def _approval_comment(event: dict, owner: str) -> bool:
    """The comment ``approve`` writes, exactly: the mark, then the approval in the founder's words."""
    body = (event.get("body") or "").replace("\r\n", "\n")
    return (event.get("event") == "commented" and _who(event) == owner
            and body.startswith(f"{APPROVAL_MARK}\n{APPROVAL_TEXT}"))


def approved_at(timeline: list[dict], owner: str) -> str:
    """When the founder approved the text: the newest ``agent-ready`` label, or the session's approval
    comment when that came first (``approve`` comments, then labels). "" when nothing approved it."""
    labelled = [e for e in timeline if e.get("event") == "labeled" and (e.get("label") or {}).get("name") == READY]
    if not labelled:
        return ""
    at = labelled[-1]["created_at"]
    if approval(timeline, owner) == "session":
        near = [e["created_at"] for e in timeline if _approval_comment(e, owner)
                and abs(_when(e["created_at"]) - _when(at)) <= APPROVAL_WINDOW]
        at = min([at, *near], key=_when)
    return at


def text_print(body: str | None) -> str:
    """The fingerprint of a task's text, written into its approval: line endings and outer blank space aside."""
    text = (body or "").replace("\r\n", "\n").strip()
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def approved_text(timeline: list[dict], owner: str) -> str:
    """The fingerprint of the text the newest approval was of, or "" when that approval recorded none (the
    founder's own hand on the label, or an approval made before fingerprints). Read only from the comment
    that is the approval: a session's (``approve``), or the ``/ready`` workflow's own, beside the label."""
    how = approval(timeline, owner)
    if how not in ("session", "workflow"):
        return ""
    at = _label_at(timeline)
    for event in reversed(timeline):
        if event.get("event") != "commented" or abs(_when(event["created_at"]) - at) > APPROVAL_WINDOW:
            continue
        body = (event.get("body") or "").replace("\r\n", "\n")
        ours = (_approval_comment(event, owner) if how == "session"
                else _who(event) == BOT and body.startswith(READY_MARK))
        found = TEXT_MARK.search(body) if ours else None
        if found:
            return found.group(1)
    return ""


def approval(timeline: list[dict], owner: str) -> str:
    """How the issue's newest ``agent-ready`` label got there: ``founder``, ``workflow`` or ``session``,
    or "" when none of those (an agent applied it, or it isn't there)."""
    labelled = [e for e in timeline if e.get("event") == "labeled" and (e.get("label") or {}).get("name") == READY]
    if not labelled:
        return ""
    last = labelled[-1]
    who, app = _who(last), _app(last)
    if who == BOT:
        return "workflow"
    if who != owner:
        return ""
    if not app:
        return "founder"
    at = _when(last["created_at"])
    for event in timeline:
        if _approval_comment(event, owner) and abs(_when(event["created_at"]) - at) <= APPROVAL_WINDOW:
            return "session"
    return ""


CLAIM = re.compile(r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|part of)[ \t]*:?[ \t]+#(\d+)\b")


def branch_pattern(repo: str) -> str:
    name = repo.rsplit("/", 1)[-1]
    return {"latris": r"agent/issue-(\d+)", "latris-app": r"agent/app-issue-(\d+)"}.get(
        name, r"agent/[a-z]+-issue-(\d+)")


def taken(repo: str, prs: list[dict], branches: list[str], owner: str) -> set[int]:
    """Issues that an open pull request from this repository's own branches, opened from the owner's
    account, works on (by its branch, or ``Closes #n``, ``Fixes #n``, ``Resolves #n`` or ``Part of #n`` in
    its title or body; a mere mention claims nothing), or that an agent has claimed by
    pushing the issue's branch. A pull request from a fork or another account claims nothing: on a
    public repository anyone can open one, and naming every issue would block the queue."""
    pattern = branch_pattern(repo)
    ours = [pr for pr in prs if pr.get("same_repo") and pr.get("author") == owner]
    out: set[int] = set()
    for name in [pr.get("branch", "") for pr in ours] + list(branches):
        match = re.fullmatch(pattern, name or "")
        if match:
            out.add(int(match.group(1)))
    for pr in ours:
        out.update(int(n) for n in CLAIM.findall(f"{pr.get('title', '')}\n{pr.get('body') or ''}"))
    return out


def claimed_by(timeline: list[dict], owner: str, branches: list[str], now: dt.datetime) -> str:
    """The branch a builder claimed this issue for, as part of another issue's piece, or "" when none
    holds: a claim comment from the owner's account whose branch still exists here, or that is newer than
    ``CLAIM_FRESH`` (the branch may be in another of the four repos)."""
    for event in reversed(timeline):
        body = (event.get("body") or "").replace("\r\n", "\n")
        if event.get("event") != "commented" or _who(event) != owner or not body.startswith(CLAIM_MARK):
            continue
        branch = body[len(CLAIM_MARK):].split("-->", 1)[0].strip()
        if branch in branches or now - _when(event["created_at"]) <= CLAIM_FRESH:
            return branch
        return ""
    return ""


def judge(issue: dict, timeline: list[dict], owner: str, busy: set[int], last_edited: str | None = None,
          touched: str | None = None) -> str:
    """Why an open ``agent-ready`` issue can't be taken tonight, or "" when it can. ``last_edited`` is when
    its text last changed: an approval is of the text as it was, so a later edit needs a new one.

    ``touched`` stands in for ``last_edited`` where that can't be read (GraphQL is refused in a Claude
    Code session): the issue's ``updated_at``. It moves with a comment or a label as well as an edit, and
    those can't be told apart over REST, so anything after the newest ``agent-ready`` label (with a minute
    for the label itself) counts as a change, and the founder approves again (the cautious reading).

    Neither is needed when the approval recorded the fingerprint of the text (``approved_text``): the text
    is compared itself, so a comment, a mention or a label on a task that waits its turn for days doesn't
    undo its approval."""
    labels = [label["name"] for label in issue.get("labels", [])]
    if issue["number"] in busy:
        return "an open pull request or an agent's branch already has it"
    if not approval(timeline, owner):
        return "agent-ready wasn't applied by the founder (see CLAUDE.md, \"Who may do what\")"
    stamp = approved_text(timeline, owner)
    if stamp and stamp != text_print(issue.get("body")):
        return "its text changed after the founder approved it; it needs approving again"
    if stamp:
        last_edited = touched = None  # the text is what was approved, whatever was said or labelled since
    if last_edited and _when(last_edited) > _when(approved_at(timeline, owner)):
        return "its text changed after the founder approved it; it needs approving again"
    if touched and not last_edited and _when(touched) > _label_at(timeline) + TOUCH_SLACK:
        return ("it changed after the founder approved it (a comment, a label or an edit: they can't be told "
                "apart here); it needs approving again")
    gaps = missing(issue.get("body"), labels)
    if gaps:
        return "the task lacks " + ", ".join(f"`## {g}`" for g in gaps)
    return ""


def waits_on(body: str | None, repo: str) -> list[tuple[str, int]]:
    """The issues a task says it needs first: every ``#n`` (this repository's) or ``name#n`` (a sibling's,
    same owner) under its ``Waits on`` heading, and only there. Approval says the founder is no longer
    needed; this says whether what the task builds on is there yet. Read as ``nightly_batch`` reads it."""
    return nightly_batch.waits_on(body, repo)


def still_waiting(issue: dict, repo: str, is_open, carries=None) -> str:
    """Why an approved task can't be started yet, or "": an issue it waits on is still open. ``is_open``
    answers for one ``(repo, number)``; one that can't be read counts as open (the cautious reading).

    ``carries`` answers whether an open issue's piece can be built on as it stands (handed over, its
    second review passed, not too far from what is merged: ``nightly_batch.can_carry``). With it, a task
    waits only on the issues that are neither closed nor such a piece, so a series is built a stage
    ahead of the founder's merge."""
    held = [(r, n) for r, n in waits_on(issue.get("body"), repo) if is_open(r, n)]
    if carries is not None:
        held = [(r, n) for r, n in held if not carries(r, n)]
    if not held:
        return ""
    names = ", ".join(f"#{n}" if r == repo else f"{r.split('/')[1]}#{n}" for r, n in held)
    if carries is not None:
        return (f"it waits on {names}; it is offered once that work has been handed over and passed its "
                "second review (it is then built on that piece), or is merged")
    return f"it waits on {names}, still open; it is offered once that work is merged and the issue closed"


def builds_on(issue: dict, repo: str, is_open) -> list[str]:
    """The issues a task that can start is to be built on: the ones it waits on that are still open
    (their pieces carry it; ``still_waiting`` said so). Short names: ``latris#358``."""
    return [f"{r.split('/')[1]}#{n}" for r, n in waits_on(issue.get("body"), repo) if is_open(r, n)]


def _label_at(timeline: list[dict]) -> dt.datetime:
    labelled = [e for e in timeline if e.get("event") == "labeled" and (e.get("label") or {}).get("name") == READY]
    return _when(labelled[-1]["created_at"])


def best_first(issues: list[dict], tier: str | None = None) -> list[dict]:
    """``priority`` first, then the oldest; a strong builder takes ``hard`` tasks before the rest.
    ``low priority`` comes after everything else, whatever its tier."""
    def key(issue: dict) -> tuple[int, int, int, int]:
        labels = {label["name"] for label in issue.get("labels", [])}
        low_last = 1 if "low priority" in labels else 0
        hard_first = 0 if tier == "strong" and HARD in labels else 1
        return (low_last, hard_first, 0 if "priority" in labels else 1, issue["number"])
    return sorted(issues, key=key)


def _labelled_at(timeline: list[dict], name: str) -> dt.datetime | None:
    stamps = [_when(e["created_at"]) for e in timeline
              if e.get("event") == "labeled" and (e.get("label") or {}).get("name") == name]
    return max(stamps) if stamps else None


def free_since(timeline: list[dict], closed: list[str | None]) -> dt.datetime | None:
    """When a task that can start became free: the latest of its approval, its ``hard`` label and the
    closing of each issue it waits on. ``None`` in ``closed`` is one still open (it rides on a piece not
    yet merged): free only from now."""
    if any(stamp is None for stamp in closed):
        return dt.datetime.now(dt.UTC)
    stamps = [s for s in (_labelled_at(timeline, READY), _labelled_at(timeline, HARD)) if s]
    stamps += [_when(stamp) for stamp in closed if stamp]
    return max(stamps) if stamps else None


def tier_skip(issue: dict, tier: str | None, since: dt.datetime | None, now: dt.datetime) -> str:
    """Why a builder of this tier leaves a task that can start, or ""."""
    labels = {label["name"] for label in issue.get("labels", [])}
    if tier != "standard" or HARD not in labels:
        return ""
    if "priority" in labels and since is not None and now - since >= HARD_WAIT:
        return ""
    hours = int(HARD_WAIT.total_seconds() // 3600)
    if "priority" in labels:
        return (f"it is labelled `{HARD}`: a strong builder takes it; a standard one only once it has been "
                f"free for {hours} hours with nobody taking it")
    return f"it is labelled `{HARD}`: a strong builder takes it"


def tasks_listed(body: str | None) -> list[int]:
    """The issues of this repository a ``shape`` issue lists under its ``Tasks`` heading, and only there:
    a link elsewhere in it, or in any comment, approves nothing."""
    text = (body or "").replace("\r\n", "\n")
    parts = re.split(r"^#{2,3}[ \t]+(.+?)[ \t]*$", text, flags=re.M)
    section = next((parts[i + 1] for i in range(1, len(parts) - 1, 2) if parts[i].strip().lower() == "tasks"), "")
    return sorted({int(n) for n in re.findall(r"(?<![\w/.-])#(\d+)\b", section)})


def ready_targets(body: str, issue: dict, listed: list[int]) -> tuple[list[int], list[str]]:
    """What a ``/ready`` comment asks to approve: the issues it names in this repo (``#12``); else, when it
    names none at all, those a ``shape`` issue lists, or the issue it's on. Issues of another repo are
    refused by name, and a comment naming only those approves nothing here."""
    words = body.strip().split("\n", 1)[0][len("/ready"):]
    elsewhere = re.findall(r"[\w.-]+(?:/[\w.-]+)?#\d+", words)
    named = [int(n) for n in re.findall(r"(?<![\w/.-])#(\d+)\b", words)]
    if named or elsewhere:
        return named, elsewhere
    labels = {label["name"] for label in issue.get("labels", [])}
    if "shape" in labels:
        return listed, elsewhere
    return [issue["number"]], elsewhere


# --- GitHub ---------------------------------------------------------------------------------------

def _gh_json(*argv: str) -> object:
    return json.loads(nightly_batch._gh(*argv) or "null")


def _pages(path: str) -> list[dict]:
    pages = _gh_json("api", "--paginate", "--slurp", path)
    return [item for page in pages for item in page] if pages else []


def _timeline(repo: str, number: int) -> list[dict]:
    return _pages(f"repos/{repo}/issues/{number}/timeline?per_page=100")


def _issue(repo: str, number: int) -> dict:
    return _gh_json("api", f"repos/{repo}/issues/{number}")


class NoGraphQL(Exception):
    """GraphQL was refused: a Claude Code session can use only the REST API."""


def _last_edited(repo: str, number: int) -> str | None:
    """When the issue's text last changed, from GraphQL; ``NoGraphQL`` where that is refused."""
    owner, name = repo.split("/", 1)
    query = "query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){issue(number:$n){lastEditedAt}}}"
    try:
        found = _gh_json("api", "graphql", "-f", f"query={query}", "-f", f"o={owner}", "-f", f"r={name}",
                         "-F", f"n={number}")
    except subprocess.CalledProcessError as err:
        raise NoGraphQL(err.stderr or "") from err
    return ((((found or {}).get("data") or {}).get("repository") or {}).get("issue") or {}).get("lastEditedAt")


def _owner(repo: str) -> str:
    return repo.split("/", 1)[0]


def _open_ready(repo: str) -> list[dict]:
    return [i for i in _pages(f"repos/{repo}/issues?labels={READY}&state=open&per_page=100") if "pull_request" not in i]


def _relabel(repo: str, number: int, labels: list[str]) -> None:
    """``agent-ready`` in place of whichever "who acts next" label the issue had.

    A label the issue already carries is taken off and put on again: adding one that is there records
    nothing, and the approval is read from the newest time the label was applied, so a task edited and
    approved a second time would still read as approved at the first."""
    for name in labels:
        if name in OWNER_LABELS:
            nightly_batch._gh("api", "-X", "DELETE", f"repos/{repo}/issues/{number}/labels/{name}")
    nightly_batch._gh("api", "-X", "POST", f"repos/{repo}/issues/{number}/labels", "-f", f"labels[]={READY}")


def _comment(repo: str, number: int, body: str) -> int | None:
    """Post a comment; its id, when GitHub says."""
    made = nightly_batch._gh("api", "-X", "POST", f"repos/{repo}/issues/{number}/comments", "-F", "body=@-",
                             stdin=body)
    try:
        return (json.loads(made or "{}") or {}).get("id")
    except (ValueError, AttributeError):
        return None


def _claims_path() -> Path:
    """Where ``clear`` keeps the ids of the marks it posted from this checkout, so a builder knows its own
    mark from another's (they post from one account): beside the checkout's git data, never committed."""
    try:
        found = subprocess.run(["git", "rev-parse", "--git-path", "latris-claims.json"], capture_output=True,
                               text=True, encoding="utf-8", check=True).stdout.strip()
        return Path(found)
    except (OSError, subprocess.CalledProcessError):
        return Path.home() / ".latris-claims.json"


def _own_marks(key: str, add: int | None = None) -> list[int]:
    path = _claims_path()
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = {}
    mine = list(kept.get(key, []))
    if add is not None:
        mine.append(add)
        kept[key] = mine
        with contextlib.suppress(OSError):
            path.write_text(json.dumps(kept), encoding="utf-8")
    return mine


def retaken_by(comments: list[dict], owner: str) -> int | None:
    """Who took a task back after a builder stepped back from it (#538): the id of the first ``working``
    mark from the owner's account after the newest step-back, or None when there is no step-back (or a
    hand-over came after it) or no mark yet. Its branch may be one that couldn't be deleted, so pushing
    to it proves nothing: the first mark is the claim."""
    first = None
    for comment in comments:
        if (comment.get("user") or {}).get("login") != owner:
            continue
        body = (comment.get("body") or "").replace("\r\n", "\n")
        if body.startswith(nightly_batch.STEPPED_BACK):
            first = 0
        elif nightly_batch.handover_heads(body) is not None:
            first = None
        elif body.startswith(nightly_batch.WORKING) and first == 0:
            first = comment.get("id")
    return first or None


def claimed_first(comments: list[dict], owner: str, now: dt.datetime) -> int | None:
    """Who claimed a task whose claim branch holds no commit of its own, when nobody stepped back from it
    (#568): the id of the first ``working`` mark from the owner's account since the newest hand-over,
    send-back or step-back, of those made within ``nightly_batch.LOCK`` (an older one is a run that
    stopped, whose claim another may take over), or None when there is none. Builders that start together
    push the default branch's one commit: the first creates the branch, and the others' pushes say
    "Everything up-to-date", no error, so only the first mark tells them apart."""
    first = None
    for comment in comments:
        if (comment.get("user") or {}).get("login") != owner:
            continue
        body = (comment.get("body") or "").replace("\r\n", "\n")
        if nightly_batch.handover_heads(body) is not None or body.startswith(
                (nightly_batch.SENT_BACK, nightly_batch.STEPPED_BACK)):
            first = None
        elif body.startswith(nightly_batch.WORKING) and first is None:
            stamp = comment.get("created_at")
            if not stamp or now - _when(stamp) <= nightly_batch.LOCK:
                first = comment.get("id")
    return first


def _is_open(states: dict[tuple[str, int], bool], where: str, number: int,
             closed_at: dict[tuple[str, int], str | None] | None = None) -> bool:
    """Whether an issue is still open; one that can't be read from here counts as open (it waits).
    ``closed_at``, when given, is filled with when each closed one closed."""
    if (where, number) not in states:
        try:
            found = _issue(where, number)
            states[(where, number)] = found.get("state") != "closed"
            if closed_at is not None:
                closed_at[(where, number)] = found.get("closed_at")
        except Exception:  # noqa: BLE001
            states[(where, number)] = True
    return states[(where, number)]


def _held_note(issue: dict, repo: str) -> str:
    refs = waits_on(issue.get("body"), repo)
    if not refs:
        return ""
    names = ", ".join(f"#{n}" if r == repo else f"{r.split('/')[1]}#{n}" for r, n in refs)
    return f" (starts by itself once {names} {'is' if len(refs) == 1 else 'are'} closed)"


def queue_line(repo: str) -> str:
    """How much approved work there is: what can start now, and what waits its turn behind other tasks."""
    states: dict[tuple[str, int], bool] = {}
    issues = _open_ready(repo)
    held = sum(1 for i in issues if still_waiting(i, repo, lambda r, n: _is_open(states, r, n)))
    now = len(issues) - held
    line = (f"{now} `agent-ready` issue{'s' if now != 1 else ''} can start now; about {QUEUE} is a day's work "
            "for the five builders.")
    if held:
        line += (f" {held} more {'is' if held == 1 else 'are'} approved and start as what they wait on is "
                 "reviewed or merged.")
    return line


def file_hold(issue: dict, repo: str, found: list[dict], built_on: list[str],
              now: dt.datetime) -> tuple[str, list[str]]:
    """Why a task is held for a file an open piece holds, or "", and the notes to print (a stale piece,
    changes that couldn't be read). A piece the task is built on holds nothing against it."""
    name = repo.split("/")[1]
    files = nightly_batch.task_files(issue.get("body"))
    notes, held = [], []
    for other in nightly_batch.overlaps(name, files, found, {f"{name}#{issue['number']}", *built_on}, now):
        if other["stale"]:
            notes.append(f"{other['issue']} holds nothing: no commit of its own and no mark for "
                         f"{nightly_batch.STALE.days} days (stale)")
            continue
        if other["unread"]:
            notes.append(f"{other['issue']}: its changes couldn't be read in {', '.join(other['unread'])}; it "
                         "holds the files its task names")
        how = "; ".join(f"`{f}`, which {other['issue']} " + ("changes" if other["how"][f] == "changes"
                                                             else "names in its task") for f in other["files"])
        held.append(how)
    if not held:
        return "", notes
    return (f"it names {'; '.join(held)}: held until that piece is merged, so two builders aren't in one file",
            notes)


def candidates(repo: str, tier: str | None = None, notes: list[str] | None = None,
               now: dt.datetime | None = None) -> tuple[list[dict], list[tuple[dict, str]]]:
    """The ``agent-ready`` issues a builder may take, best first, and the rest with why not. A taken
    issue carries ``on``: the open pieces it is to be built on (empty for most). ``tier`` is the
    builder's: ``strong`` takes ``hard`` tasks first, ``standard`` leaves them to the strong builders.
    ``notes``, when given, gets what the output says besides (a stale piece, changes not read)."""
    owner = _owner(repo)
    prs = [{"branch": p["head"]["ref"], "title": p["title"], "body": p.get("body") or "",
            "author": (p.get("user") or {}).get("login", ""),
            "same_repo": ((p["head"].get("repo") or {}).get("full_name") == repo)}
           for p in _pages(f"repos/{repo}/pulls?state=open&per_page=100")]
    branches = [b["name"] for b in _pages(f"repos/{repo}/branches?per_page=100")]
    busy = taken(repo, prs, branches, owner)
    by_pr = taken(repo, prs, [], owner)
    take, skip = [], []
    states: dict[tuple[str, int], bool] = {}
    closed_at: dict[tuple[str, int], str | None] = {}

    def is_open(where: str, number: int) -> bool:
        """Whether a task still waits on this issue: open, and its piece not merged as it stands (a
        ``landed`` piece: ``nightly_batch.land``)."""
        if not _is_open(states, where, number, closed_at):
            return False
        return not (where.startswith(f"{owner}/") and any(
            piece["state"] == "landed" and piece["issue"] == f"{where.split('/')[1]}#{number}"
            for piece in open_pieces()))

    carry: dict | None = None
    found: list[dict] | None = None
    unreadable = False

    def open_pieces() -> list[dict]:
        nonlocal found, unreadable
        if found is None:  # read once, and only when some task needs it
            try:
                found = nightly_batch.pieces(owner)
            except Exception:  # noqa: BLE001  (pieces can't be read: say so below)
                found, unreadable = [], True
                notes.append("the open pieces couldn't be read: no task is held for a file, nor offered on a "
                             "piece; run `clear` after claiming")
        return found

    def carries(where: str, number: int) -> bool:
        nonlocal carry
        if carry is None:  # read once, and only when some task waits on an open issue
            pieces_now = open_pieces()  # none read: wait for the merge, as before
            carry = {} if unreadable else nightly_batch.can_carry(pieces_now)
        return where.startswith(f"{owner}/") and f"{where.split('/')[1]}#{number}" in carry

    def empty_claim(number: int) -> bool:
        """Whether this issue's only branches are a claim a builder stepped back from, with no commit of its
        own since (#538): it takes nothing, though its branch couldn't be deleted. Can't tell: it takes it."""
        mine = [p for p in open_pieces() if p["issue"] == f"{repo.split('/')[1]}#{number}"]
        if len(mine) != 1 or mine[0]["state"] != "stepped-back":
            return False
        nightly_batch.read_files(mine, owner)
        return mine[0]["state"] == "stepped-back" and not mine[0]["unread"]

    read = False
    notes = notes if notes is not None else []

    graphql = True
    now = now or dt.datetime.now(dt.UTC)
    for issue in best_first(_open_ready(repo), tier):
        timeline = _timeline(repo, issue["number"])
        edited = touched = None
        if approval(timeline, owner):
            if graphql:
                try:
                    edited = _last_edited(repo, issue["number"])
                except NoGraphQL:
                    graphql = False  # refused once, refused for the rest: read REST from here on
            if not graphql:
                touched = issue.get("updated_at")
        held_by = busy
        if issue["number"] in busy and issue["number"] not in by_pr and empty_claim(issue["number"]):
            held_by = busy - {issue["number"]}
            issue["reclaim"] = nightly_batch.branch_for(repo.split("/")[1], issue["number"])
        why = judge(issue, timeline, owner, held_by, edited, touched)
        if not why:
            why = still_waiting(issue, repo, is_open, carries)
        if not why and tier:
            refs = waits_on(issue.get("body"), repo)
            closed = [None if is_open(r, n) else closed_at.get((r, n)) or "" for r, n in refs]
            why = tier_skip(issue, tier, free_since(timeline, closed), now)
        claim = claimed_by(timeline, owner, branches, now)
        if claim and not why:
            why = f"a builder took it into the piece on `{claim}`"
        if not why and nightly_batch.task_files(issue.get("body")):
            pieces_now = open_pieces()
            if not read:
                nightly_batch.read_files(pieces_now, owner)  # each piece's changes, once a run
                read = True
            why, said = file_hold(issue, repo, pieces_now, builds_on(issue, repo, is_open), now)
            notes.extend(n for n in said if n not in notes)
        if not why:
            issue["on"] = builds_on(issue, repo, is_open)
        (skip.append((issue, why)) if why else take.append(issue))
    return take, skip


def clashes(issue: dict, repo: str, found: list[dict], built_on: list[str], now: dt.datetime) -> list[str]:
    """What keeps a task a builder has just claimed from being clear, or [] when it is clear: every file it
    names that an open piece holds, unless that piece is also just claimed (no hand-over, no commit of its
    own) and comes after this task in the queue: then that one steps back."""
    name = repo.split("/")[1]
    mine = f"{name}#{issue['number']}"
    me = {"issue": mine, "body": issue.get("body"), "labels": [label["name"] for label in issue.get("labels", [])]}
    by_issue = {piece["issue"]: piece for piece in found}
    out = []
    for other in nightly_batch.overlaps(name, nightly_batch.task_files(issue.get("body")), found,
                                        {mine, *built_on}, now):
        piece = by_issue[other["issue"]]
        if other["stale"]:
            continue
        fresh = (piece["state"] == "building" and not piece["unread"]
                 and not any(piece.get("ahead", {}).values()))  # no commit of its own, empty or not
        if fresh and nightly_batch.first(me, piece) == mine:
            continue  # claimed at the same moment, and later in the queue: it steps back
        why = "comes first in the queue" if fresh else (
            "was claimed first and has work on it" if piece["state"] == "building" else f"is {piece['state']}")
        out.append(f"{', '.join(f'`{f}`' for f in other['files'])}: {other['issue']} holds it and {why}")
    return out


def clear(repo: str, number: int, now: dt.datetime | None = None) -> int:
    """Run by a builder right after it claims a task's branch: 0 when the task is clear (it then marks
    the piece as being worked on, so the claim has a date others can read), else 1, after stepping back:
    a comment on the issue saying why, and the claim's branch deleted where it holds no commit of its own,
    so the task is offered again once the piece in its way is merged. A delete the session may not make
    doesn't stop the step-back (#538): when no branch holds work, the comment carries
    ``nightly_batch.STEPPED_BACK`` and says which branch is still there, and ``candidates`` reads that
    empty claim as taking nothing. A task taken back after such a step-back is had by the first builder
    to mark it after it (``retaken_by``), and one whose claim branch holds no commit of its own by the
    first to mark it (``claimed_first``, #568): a later one is told so, and 1."""
    owner, name = _owner(repo), repo.split("/")[1]
    now = now or dt.datetime.now(dt.UTC)
    issue = _issue(repo, number)
    found = nightly_batch.read_files(nightly_batch.pieces(owner), owner)
    carry = nightly_batch.can_carry(found)
    states: dict[tuple[str, int], bool] = {}
    built = [ref for ref in builds_on(issue, repo, lambda r, n: _is_open(states, r, n)) if ref in carry]
    problems = clashes(issue, repo, found, built, now)
    _, said = file_hold(issue, repo, found, built, now)
    for note in said:
        print(f"note: {note}")
    if not problems:
        mark = _comment(repo, number, f"{nightly_batch.WORKING}\nA builder is working on this piece now." + SIGNATURE)
        own = _own_marks(f"{repo}#{number}", mark)
        piece = next((p for p in found if p["issue"] == f"{name}#{number}"), {})
        path = f"repos/{repo}/issues/{number}/comments?per_page=100"
        empty = bool(piece) and not piece.get("handover") and not piece.get("unread") \
            and not any(piece.get("ahead", {}).values())  # the claim is all there is: no commit of its own
        if piece.get("stepped"):
            first = retaken_by(nightly_batch._pages(path), owner)
            said = "was stepped back from, and another builder marked it first after that"
        else:
            first = claimed_first(nightly_batch._pages(path), owner, now) if empty else None
            said = "was claimed by another builder at the same moment, and its mark came first"
        if first is not None and mark is not None and first not in own:
            print(f"{name}#{number} {said} (comment {first}): it has the task. Choose the next.")
            return 1
        print(f"{name}#{number} is clear: no open piece holds a file its task names.")
        return 0
    branch = nightly_batch.branch_for(name, number)
    freed, kept, worked = [], [], []
    mine = next((p for p in found if p["issue"] == f"{name}#{number}"), None)
    for there in nightly_batch.REPOS:
        if not mine or there not in mine["heads"]:
            continue
        if mine["ahead"].get(there) == 0 and there not in mine["unread"] and not mine["handover"]:
            try:
                nightly_batch._gh("api", "-X", "DELETE", f"repos/{owner}/{there}/git/refs/heads/{branch}")
                freed.append(there)
            except subprocess.CalledProcessError:  # refused in this session: the claim is freed all the same
                kept.append(there)
        else:
            worked.append(there)
    lines = ["Stepped back from this task: another builder's piece holds a file it names.",
             *[f"- {p}" for p in problems]]
    if worked:
        lines.append(f"`{branch}` has work on it and was left as it is.")
    else:
        if freed:
            lines.append(f"The claim on `{branch}` is freed ({', '.join(freed)}).")
        if kept:
            lines.append(f"`{branch}` couldn't be deleted ({', '.join(kept)}): it holds no work, only the commit it "
                         "was claimed from, and the claim is freed all the same.")
        lines.append("The task is offered again once that piece is merged.")
        lines.insert(0, nightly_batch.STEPPED_BACK)
    _comment(repo, number, "\n".join(lines) + SIGNATURE)
    print("\n".join(lines))
    return 1


def propose(repo: str, title: str, body: str, labels: list[str], check: bool) -> int:
    """Open a task as ``proposed``, or nothing: every heading filled, one kind, what it waits on readable."""
    def exists(where: str, number: int) -> bool:
        try:
            return bool(_issue(where, number).get("number"))
        except Exception:  # noqa: BLE001
            return False

    body = body.replace("\r\n", "\n").strip()
    problems = unfit(title, body, labels, repo, exists)
    if problems:
        print("Not opened:", file=sys.stderr)
        for line in problems:
            print(f"- {line}", file=sys.stderr)
        return 1
    if check:
        print("It can be opened as a task.")
        return 0
    if not AGENT_LINE.search(body):
        body += SIGNATURE
    payload = json.dumps({"title": title.strip(), "body": body + "\n", "labels": sorted({PROPOSED, *labels})})
    made = json.loads(nightly_batch._gh("api", "-X", "POST", f"repos/{repo}/issues", "--input", "-", stdin=payload))
    print(f"#{made['number']}: proposed. {made['html_url']}")
    return 0


def approve(repo: str, numbers: list[int], words: str) -> int:
    """Run in a session with the founder, on what they approved there: comment their words, then label."""
    if not words.strip():
        print("Give the founder's words (--words): what they said that approves these.", file=sys.stderr)
        return 2
    failed = 0
    for number in numbers:
        issue = _issue(repo, number)
        labels = [label["name"] for label in issue.get("labels", [])]
        gaps = missing(issue.get("body"), labels)
        if issue.get("state") != "open" or "pull_request" in issue:
            print(f"#{number}: not an open issue; left alone.")
            failed += 1
        elif gaps:
            print(f"#{number}: not approved; it lacks " + ", ".join(f"## {g}" for g in gaps) + ".")
            failed += 1
        elif no_tier(labels):
            print(f"#{number}: not approved; {no_tier(labels)} (ask the founder, or suggest one and say so).")
            failed += 1
        else:
            quoted = " ".join(words.split())
            stamp = f"<!-- approved-text {text_print(issue.get('body'))} -->"
            _comment(repo, number, f"{APPROVAL_MARK}\n{APPROVAL_TEXT}{quoted}”\n{stamp}" + SIGNATURE)
            _relabel(repo, number, labels)
            print(f"#{number}: agent-ready." + _held_note(issue, repo))
    print(queue_line(repo))
    return 1 if failed else 0


def ready(repo: str, number: int, comment_id: int) -> int:
    """The ``/ready`` command: checked again here, whatever the workflow's own condition let through."""
    owner = _owner(repo)
    comment = _gh_json("api", f"repos/{repo}/issues/comments/{comment_id}")
    body = comment.get("body") or ""
    if (_who(comment) != owner or comment.get("author_association") != "OWNER" or _app(comment)
            or AGENT_LINE.search(body.rstrip()) or not body.lstrip().startswith("/ready")):
        print("Not the founder's own /ready (another account, a Claude session or an agent's line); ignored.")
        return 0
    issue = _issue(repo, number)
    listed: list[int] = []
    if "shape" in {label["name"] for label in issue.get("labels", [])}:
        listed = [n for n in tasks_listed(issue.get("body")) if n != number]
    targets, elsewhere = ready_targets(body, issue, listed)
    done, refused = [], []
    for target in targets:
        other = issue if target == number else _issue(repo, target)
        labels = [label["name"] for label in other.get("labels", [])]
        gaps = missing(other.get("body"), labels)
        if other.get("state") != "open" or "pull_request" in other:
            if target in listed and target != number:
                continue  # a shape issue's list names closed issues and pull requests too
            refused.append(f"#{target}: not an open issue")
        elif PROPOSED not in labels:
            if target in listed and target != number:
                continue  # only what is proposed is approved from a list
            refused.append(f"#{target}: not `proposed`" + (" (already `agent-ready`)" if READY in labels else ""))
        elif gaps:
            refused.append(f"#{target}: lacks " + ", ".join(f"`## {g}`" for g in gaps))
        else:
            _comment(repo, target, f"{READY_MARK}\nApproved by the founder's `/ready` on #{number}.\n"
                                   f"<!-- approved-text {text_print(other.get('body'))} -->")
            _relabel(repo, target, labels)
            tier = ""
            if no_tier(labels) and not set(labels) & set(TIER_LABELS):
                nightly_batch._gh("api", "-X", "POST", f"repos/{repo}/issues/{target}/labels",
                                  "-f", f"labels[]={STANDARD}")
                tier = f" (no tier: labelled `{STANDARD}`; change it to `{HARD}` for the strong builders)"
            done.append(f"#{target}" + tier + _held_note(other, repo))
    lines = [f"Approved: {', '.join(done)}." if done else "Nothing approved."]
    lines += [f"- {line}" for line in refused]
    lines += [f"- {ref}: another repository; approve it with `/ready` there or in a session." for ref in elsewhere]
    lines.append(queue_line(repo))
    _comment(repo, number, "\n".join(lines))
    return 0


def relay(repo: str, number: int, words: str) -> int:
    """Run in a session with the founder: their answer, in their words, on a ``decision`` issue."""
    quoted = " ".join(words.split())
    if not quoted:
        print("Give the founder's words (--words).", file=sys.stderr)
        return 2
    _comment(repo, number, f"{FOUNDER_MARK}\nThe founder, in a Claude session: “{quoted}”" + SIGNATURE)
    print(f"#{number}: the founder's answer is on the issue.")
    return 0


def relayed(repo: str, hours: float) -> list[dict]:
    """The founder's words a session passed on in the window (answers and approvals), for the digest."""
    since = (dt.datetime.now(dt.UTC) - dt.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    owner = _owner(repo)
    return [{"number": int(c["issue_url"].rsplit("/", 1)[1]), "at": c["created_at"], "url": c["html_url"],
             "words": (c.get("body") or "").split("\n", 1)[-1].split("\n---\n", 1)[0].strip()}
            for c in _pages(f"repos/{repo}/issues/comments?since={since}&per_page=100")
            if _who(c) == owner and FOUNDER_MARK in (c.get("body") or "")]


def session_labels(events: list[dict], since: dt.datetime) -> list[dict]:
    """The ``agent-ready`` labels a Claude session (any app) applied at or after ``since``, in any order."""
    return [e for e in events if _when(e["created_at"]) >= since and e.get("event") == "labeled"
            and (e.get("label") or {}).get("name") == READY and _app(e)]


def audit(repo: str, hours: float) -> list[dict]:
    """Every ``agent-ready`` label a Claude session applied in the window, with the approval it quotes.
    GitHub lists a repository's issue events newest first; each page is read whole, and reading stops at
    a page with nothing in the window."""
    since = dt.datetime.now(dt.UTC) - dt.timedelta(hours=hours)
    owner, out, page, found = _owner(repo), [], 1, []
    while True:
        batch = _gh_json("api", f"repos/{repo}/issues/events?per_page=100&page={page}") or []
        found += session_labels(batch, since)
        if len(batch) < 100 or all(_when(e["created_at"]) < since for e in batch):
            break
        page += 1
    for event in found:
        number = event["issue"]["number"]
        timeline = _timeline(repo, number)
        words = ""
        if approval(timeline, owner) == "session":
            words = next((e.get("body") or "" for e in reversed(timeline) if _approval_comment(e, owner)), "")
            words = words.split("\n", 1)[1].split("\n---\n", 1)[0].strip() if "\n" in words else words
        out.append({"number": number, "title": event["issue"]["title"], "at": event["created_at"],
                    "approved": bool(words), "words": words})
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="what", required=True)
    sub.add_parser("template")
    new = sub.add_parser("propose")
    new.add_argument("--repo", required=True)
    new.add_argument("--title", required=True)
    new.add_argument("--body-file", required=True, help="the filled-in template; - for standard input")
    new.add_argument("--label", action="append", default=[], help="its kind, and any other label (cross-repo, ...)")
    new.add_argument("--check", action="store_true", help="say whether it could be opened; open nothing")
    for name in ("candidates", "clear", "missing", "approve", "relay", "ready", "audit"):
        p = sub.add_parser(name)
        p.add_argument("--repo", required=True)
        if name in ("missing", "ready", "relay", "clear"):
            p.add_argument("--issue", type=int, required=True)
        if name == "approve":
            p.add_argument("--issue", type=int, nargs="+", required=True)
        if name in ("approve", "relay"):
            p.add_argument("--words", required=True)
        if name == "ready":
            p.add_argument("--comment", type=int, required=True)
        if name in ("candidates", "audit"):
            p.add_argument("--json", action="store_true")
        if name == "candidates":
            p.add_argument("--tier", choices=TIERS,
                           help="the builder's tier: strong takes `hard` tasks first; standard leaves them")
        if name == "audit":
            p.add_argument("--hours", type=float, default=26)
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):  # issue titles carry any character; a Windows console's code page doesn't
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.what == "template":
        print(template(), end="")
        return 0
    if args.what == "propose":
        text = sys.stdin.read() if args.body_file == "-" else Path(args.body_file).read_text(encoding="utf-8")
        return propose(args.repo, args.title, text, args.label, args.check)
    if args.what == "missing":
        issue = _issue(args.repo, args.issue)
        names = [label["name"] for label in issue.get("labels", [])]
        gaps = [f"## {g}" for g in missing(issue.get("body"), names)]
        if no_tier(names):
            gaps.append(f"a builder tier (`{HARD}` or `{STANDARD}`)")
        print("Nothing missing." if not gaps else "Missing: " + ", ".join(gaps))
        return 1 if gaps else 0
    if args.what == "approve":
        return approve(args.repo, args.issue, args.words)
    if args.what == "ready":
        return ready(args.repo, args.issue, args.comment)
    if args.what == "relay":
        return relay(args.repo, args.issue, args.words)
    if args.what == "clear":
        return clear(args.repo, args.issue)
    if args.what == "audit":
        found, words = audit(args.repo, args.hours), relayed(args.repo, args.hours)
        if args.json:
            print(json.dumps({"labels": found, "relayed": words}, indent=1))
            return 0
        for item in found:
            said = f"approved: {item['words']}" if item["approved"] else "NO APPROVAL FROM THE FOUNDER"
            print(f"label #{item['number']} {item['title']} ({item['at']}): {said}")
        for item in words:
            print(f"said #{item['number']} ({item['at']}): {item['words']}")
        return 0
    notes: list[str] = []
    take, skip = candidates(args.repo, args.tier, notes)
    if args.json:
        print(json.dumps({"take": [{"number": i["number"], "title": i["title"], "on": i.get("on", []),
                                    "reclaim": i.get("reclaim", "")}
                                   for i in take],
                          "skip": [{"number": i["number"], "title": i["title"], "why": why} for i, why in skip],
                          "notes": notes},
                         indent=1))
        return 0
    for issue in take:
        on = f" (build it on {', '.join(issue['on'])}: not merged yet)" if issue.get("on") else ""
        if issue.get("reclaim"):
            on += (f" (`{issue['reclaim']}` is an empty claim a builder stepped back from: claim it by moving "
                   "that branch, as the skill says)")
        print(f"take #{issue['number']}: {issue['title']}{on}")
    for issue, why in skip:
        print(f"skip #{issue['number']}: {why}")
    for note in notes:
        print(f"note: {note}")
    if not take:
        print("No agent-ready issue can be taken: nothing the founder approved is free.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
