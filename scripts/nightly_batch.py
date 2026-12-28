#!/usr/bin/env python3
"""The pieces the nightly batch is built from: what each builder finished, and what is still being built.

The backlog agents ("builders") no longer open a pull request each. A builder works on its issue's
branch (``agent/issue-<n>`` for a latris issue, ``agent/app-issue-<n>`` for a latris-app one, the same
name in every repo it touches) and, when the piece is done and tested, writes a **hand-over** on the
issue: a comment that starts with a mark naming the head commit of each of its branches, then says in
plain words what was wrong, what changed, how it was tested and what it chose. Each night one agent,
the batch, merges every finished piece into one pull request per repo (CLAUDE.md → "The nightly
batch"; the ``nightly-batch`` skill).

A piece is **ready** when its newest hand-over names exactly the branches that exist and their heads
have not moved since. When the batch can't take a piece (a conflict it may not resolve, a failing
test, the founder's ``drop``), it **sends it back**: a comment on the issue, with its own mark, saying
why. A sent-back piece is the builder's again until it writes a new hand-over.

    python scripts/nightly_batch.py pieces [--json]
    python scripts/nightly_batch.py handover --issue latris#342 --notes notes.md
    python scripts/nightly_batch.py send-back --issue latris-app#252 --why "conflicts with … in …"
    python scripts/nightly_batch.py claim --issue latris#345 --piece latris#342
    python scripts/nightly_batch.py working --issue latris#342

A piece may carry any number of related issues: it is built on the branch of the first (its issue),
and ``claim`` marks each other one as taken into it, so no other builder takes it
(``issue_gate.py candidates`` reads the mark). The hand-over, on the first issue, closes them all.

Before the batch takes a piece, the piece has its **second review** on its own: its builder comments
``/review`` on the issue once it has handed the piece over, and ``pr_review.py`` reviews the public
branches the hand-over names and answers on the issue with a mark (``PIECE_REVIEW``). ``pieces`` reports
it as ``review``: ``passed``, ``disputed`` (with its round), ``missing`` (the reviewer couldn't be
reached), ``answered`` (a piece gets one review: it had it on heads handed over before, and the newest
hand-over is its builder's answer), ``none`` (never asked), or ``not-public`` (nothing in a public
repository, or a latris-app issue's piece, whose reviews would run on that private repository's Actions
minutes). The ``nightly-batch`` skill says which it takes.

A piece may be **built on** other pieces that aren't merged yet, so a series doesn't wait a day
between stages. Its hand-over then also names each piece it is built on, with the heads that piece
had (``on`` lines), and in each repository the commit its own work starts from (``from`` lines: what
the second review reads its diff against). ``handover`` writes both and refuses when the branch
doesn't hold what it says it is built on. While a piece it is built on is still open, ``pieces``
reports the piece as ``base-moved`` (that piece was handed over anew: bring its new head in, test,
hand over again) or ``held`` (that piece was sent back, pushed to, or commented on by the founder:
wait for it), and neither goes into the batch. ``layer`` counts how far a piece is from what is
merged (1: built on the default branch); nothing is built past ``LAYERS``, so little is redone
when a piece underneath changes (``issue_gate.py candidates`` reads ``can_carry``).

``working`` marks a piece as being worked on now, so a second builder run leaves it alone
(``busy`` in ``pieces``, for ``LOCK``; a hand-over or a send-back ends it).

Two pieces that change the same file conflict when the batch combines them (#466). A task says what it
will change: the files it names in backticks under ``## Where to look`` (``task_files``; a whole path in
its own repository; a folder or a bare file name holds nothing, and ``SHARED`` files, which most pieces
change and a batch settles, don't count). An open piece **holds** a file when its branch changes it
against the default branch, or its task names it (a piece just claimed has no commit yet); one with no
commit of its own and no mark for ``STALE`` holds nothing, and so does a ``stepped-back`` one: a claim with no
commit of its own whose builder stepped back (``issue_gate.py clear``), even when its branch couldn't be deleted.
``issue_gate.py candidates`` doesn't offer a task that
names a held file, ``issue_gate.py clear`` tells a builder that has just claimed one whether it keeps it,
and for a sent-back piece ``pieces`` names the open pieces that hold its files and which goes first
(``first``), so only that one is reworked. Each piece's changes are read once in a run (``read_files``).

Only comments from the owner's account count (agents post from it); a mark in anyone else's comment
is text, and a review's mark counts only from GitHub Actions. Standard library and ``gh``
(``GH_TOKEN``).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_report  # noqa: E402  (beside this file; scripts/ is not a package)

OWNER = "Shannon-Bengtson"
REPOS = ("latris", "latris-app", "latris-site", "latris-examples")
# The branch a piece is built on names the repo its issue is in.
PREFIX = {"issue": "latris", "app-issue": "latris-app", "site-issue": "latris-site",
          "examples-issue": "latris-examples"}
BRANCH = re.compile(r"agent/(issue|app-issue|site-issue|examples-issue)-(\d+)")
HANDOVER = "<!-- agent-handover"
SENT_BACK = "<!-- agent-sent-back -->"
CLAIM = "<!-- agent-claim"  # issue_gate.py's CLAIM_MARK: an issue taken into another issue's piece
PIECE_REVIEW = re.compile(r"<!-- piece-review (passed|disputed|missing) round=(\d+)((?: [\w.-]+@[0-9a-f]{7,40})*) -->")
BOT = "github-actions[bot]"  # who posts the second review (pr_review.py)
PUBLIC = ("latris", "latris-site", "latris-examples")
HEAD_LINE = re.compile(r"^([\w.-]+)\s+(agent/[\w./-]+)\s+([0-9a-f]{7,40})\s*$")
ON_LINE = re.compile(r"^on\s+([\w.-]+#\d+)((?:\s+[\w.-]+@[0-9a-f]{7,40})+)\s*$")
FROM_LINE = re.compile(r"^from\s+([\w.-]+)\s+([0-9a-f]{7,40})\s*$")
WORKING = "<!-- agent-working -->"
# ``issue_gate.py clear`` stepping back from a claim that holds no work: the task is free again (#538)
STEPPED_BACK = "<!-- agent-stepped-back -->"
FOUNDER_MARK = "<!-- the-founder-said -->"  # issue_gate.py's: a session passing on the founder's words
AGENT_LINE = re.compile(r"Generated by \[[^\]\n]+\]\([^)\n]*\)_?\s*\Z")
SIGNATURE = "\n\n---\n_Generated by [Claude Code](https://claude.ai/code)_"
LIMIT = 16  # pieces waiting for the founder before the builders stop taking new issues
LAYERS = 2  # how far from what is merged a piece may be built: 1 on the default branch, 2 on such a piece
LOCK = dt.timedelta(hours=4)  # how long a ``working`` mark keeps other builder runs off a piece
STALE = dt.timedelta(days=7)  # a piece with no commit of its own and no mark for this long holds no file (#466)
# Files most pieces change and a batch can settle: they hold nothing. A name ending in ``/`` is a folder,
# every file under it; any Markdown file (docs, the skills, the notes) counts too.
SHARED = ("llms.txt", "worked_example/worked_example.py", "worked_example/worked_example_output.md",
          "src/latris/server/help_topics/", "docs/engineering/CLI_REFERENCE.md",
          # generated in the siblings: the app's API types and snapshots, the site's pages from latris
          "gui/src/api/generated/", "tests/latris_mcp/tool_lists/", "tests/latris_present/explorer_fixtures/",
          "changelog/", "methods/reference/", "examples/gallery/", "library/models/")
PATH = re.compile(r"[\w.-]+(?:/[\w.-]+)+")
# The trailers the batch writes on a piece's commit (the nightly-batch skill; tidy_branches.py reads them too).
PIECE_BRANCH = re.compile(r"^Piece-branch:\s*(\S+)\s*$", re.MULTILINE)
PIECE_HEAD = re.compile(r"^Piece-head:\s*([0-9a-f]{40})\s*$", re.MULTILINE)  # in full: a prefix proves nothing
# A piece in any of these holds no file, counts for nothing and carries on nothing. ``stepped-back``: an empty
# claim a builder stepped back from (``issue_gate.py clear``), whose branch may still be there (#538).
SETTLED = ("closed", "landed", "stepped-back")


def section(body: str | None, name: str) -> str:
    """The text under a task's ``## <name>`` (or ``###``, as GitHub's issue form writes it); "" if none."""
    text = (body or "").replace("\r\n", "\n")
    parts = re.split(r"^#{2,3}[ \t]+(.+?)[ \t]*$", text, flags=re.M)
    return next((parts[i + 1] for i in range(1, len(parts) - 1, 2) if parts[i].strip().lower() == name), "")


def waits_on(body: str | None, repo: str) -> list[tuple[str, int]]:
    """The issues a task says it needs first: every ``#n`` (this repository's) or ``name#n`` (a sibling's,
    same owner) under its ``Waits on`` heading, and only there (``issue_gate.waits_on``)."""
    owner = repo.split("/")[0]
    found = []
    for name, number in re.findall(r"(?<![\w/.])(?:([A-Za-z][\w.-]*)#|(?<![\w-])#)(\d+)\b",
                                   section(body, "waits on")):
        ref = (f"{owner}/{name}" if name else repo, int(number))
        if ref not in found:
            found.append(ref)
    return found


def shared(path: str) -> bool:
    """A file most pieces change and a batch can settle (``SHARED``, or any Markdown file)."""
    return path.lower().endswith(".md") or any(
        path.startswith(name) if name.endswith("/") else path == name for name in SHARED)


def task_files(body: str | None) -> list[str]:
    """The files a task says it will change: each backticked path to a file under its ``## Where to look``,
    in its own repository. A function after the path (``x.py:run``, ``x.py::Run``) is dropped. A folder
    (ending in ``/``, or with no extension), a bare file name, another repository's file (``../``) and a
    ``SHARED`` file name nothing."""
    out = []
    for span in re.findall(r"`([^`\n]+)`", section(body, "where to look")):
        path = re.split(r"::|:|#|\s", span.strip(), maxsplit=1)[0].removeprefix("./")
        if (PATH.fullmatch(path) and not path.startswith("../") and "." in path.rsplit("/", 1)[1].lstrip(".")
                and not shared(path) and path not in out):
            out.append(path)
    return out


def order_key(labels: list[str] | set[str], number: int) -> tuple[int, int, int]:
    """The queue's order, whatever a builder's tier: ``priority`` first, then the oldest, ``low priority``
    last (``issue_gate.best_first`` without the strong builders' ``hard`` first). Both builders of a
    clash read the same answer from it."""
    labels = set(labels)
    return (1 if "low priority" in labels else 0, 0 if "priority" in labels else 1, number)


def branch_for(issue_repo: str, number: int) -> str:
    prefix = {repo: p for p, repo in PREFIX.items()}[issue_repo]
    return f"agent/{prefix}-{number}"


def parse_issue_ref(ref: str) -> tuple[str, int]:
    """``latris#342`` or ``latris-app#252`` (an owner in front is allowed and dropped)."""
    match = re.fullmatch(r"(?:[\w.-]+/)?([\w.-]+)#(\d+)", ref.strip())
    if not match or match.group(1) not in REPOS:
        raise SystemExit(f"not an issue of the four repos: {ref!r} (write it as latris#342)")
    return match.group(1), int(match.group(2))


def handover_heads(body: str) -> dict[str, tuple[str, str]] | None:
    """The branches a hand-over names: {repo: (branch, sha)}; None when the body isn't a hand-over."""
    text = (body or "").replace("\r\n", "\n")
    if not text.startswith(HANDOVER):
        return None
    block = text[len(HANDOVER):].split("-->", 1)[0]
    heads = {}
    for line in block.splitlines():
        match = HEAD_LINE.match(line.strip())
        if match and match.group(1) in REPOS:
            heads[match.group(1)] = (match.group(2), match.group(3))
    return heads


def handover_bases(body: str) -> dict:
    """What a hand-over says its piece is built on: ``{"on": {"latris#358": {repo: sha}}, "from":
    {repo: sha}}``, both empty for a piece built on the default branch alone."""
    out: dict = {"on": {}, "from": {}}
    text = (body or "").replace("\r\n", "\n")
    if not text.startswith(HANDOVER):
        return out
    for line in text[len(HANDOVER):].split("-->", 1)[0].splitlines():
        on, start = ON_LINE.match(line.strip()), FROM_LINE.match(line.strip())
        if on:
            out["on"][on.group(1)] = dict(item.split("@", 1) for item in on.group(2).split())
        elif start and start.group(1) in REPOS:
            out["from"][start.group(1)] = start.group(2)
    return out


def piece_review(body: str) -> dict | None:
    """A piece's second review, from the mark ``pr_review.py`` ends it with: ``{"verdict", "round",
    "heads": {repo: sha}}``; None when the body carries no such mark."""
    found = PIECE_REVIEW.search(body or "")
    if not found:
        return None
    heads = dict(item.split("@", 1) for item in found.group(3).split())
    return {"verdict": found.group(1), "round": int(found.group(2)), "heads": heads}


def review_of(comments_since_handover: list[dict], named: dict[str, tuple[str, str]], *,
              reviewable: bool = True) -> dict:
    """Where a handed-over piece's second review stands: ``{"review", "round"}``. Only a review of the
    heads the hand-over names counts; ``not-public`` when there is nothing it may review."""
    public = {repo: sha for repo, (_, sha) in named.items() if repo in PUBLIC}
    if not reviewable or not public:
        return {"review": "not-public", "round": 0}
    for comment in reversed(comments_since_handover):
        if (comment.get("user") or {}).get("login") != BOT:
            continue
        found = piece_review(comment.get("body") or "")
        if found:
            if found["heads"] != public:
                break
            return {"review": found["verdict"], "round": found["round"]}
    return {"review": "none", "round": 0}


def handover_text(heads: dict[str, tuple[str, str]], notes: str, on: dict[str, dict[str, str]] | None = None,
                  start: dict[str, str] | None = None) -> str:
    lines = [HANDOVER] + [f"{repo} {branch} {sha}" for repo, (branch, sha) in sorted(heads.items())]
    lines += [f"on {ref} " + " ".join(f"{repo}@{sha}" for repo, sha in sorted(shas.items()))
              for ref, shas in sorted((on or {}).items())]
    lines += [f"from {repo} {sha}" for repo, sha in sorted((start or {}).items())]
    return "\n".join(lines + ["-->"]) + "\n" + notes.strip() + SIGNATURE


def _founders(comment: dict, owner: str) -> bool:
    """A comment the founder wrote or had passed on: the owner's account, no agent line (or the relay's
    mark), and not a command (``/review again`` and the like ask for nothing of the piece)."""
    body = (comment.get("body") or "").replace("\r\n", "\n").strip()
    if (comment.get("user") or {}).get("login") != owner or body.startswith("/"):
        return False
    return body.startswith(FOUNDER_MARK) or not AGENT_LINE.search(body)


def status(issue: dict, comments: list[dict], heads_now: dict[str, tuple[str, str]], owner: str = OWNER, *,
           reviewable: bool = True, now: dt.datetime | None = None) -> dict:
    """Where a piece stands, from its issue, the issue's comments (oldest first) and the head of its
    branch in each repo that has one: ``closed`` (its issue is closed: merged, or given up; the branch
    can go), ``building`` (no hand-over yet), ``sent-back`` (the batch sent it back after its newest
    hand-over), ``changed`` (pushed to since its hand-over, or a branch added or gone) or ``ready``
    (``land`` then makes a ready piece that is already merged ``landed``); or ``stepped-back``: no
    hand-over, and the newest mark is ``issue_gate.py clear`` stepping back from an empty claim
    (``read_files`` makes it ``building`` again if its branch has a commit of its own).
    Also ``founder`` (the founder commented since the hand-over), ``busy`` (a builder marked it as being
    worked on within ``LOCK``, and hasn't handed over or sent it back since), ``stepped`` (a builder stepped
    back from it and nobody has handed it over since: ``issue_gate.retaken_by`` applies), and what its hand-over says
    it is built on (``on``, ``from``); ``stack`` then judges a ready piece against those."""
    out = {"state": "", "why": "", "handover": None, "heads": heads_now, "review": "none", "round": 0,
           "founder": False, "busy": False, "on": {}, "from": {}, "layer": 1, "active": "", "stepped": False}
    now = now or dt.datetime.now(dt.UTC)
    if issue.get("state") == "closed":
        out["state"] = "closed"
        return out
    last_handover, last_back, after, working, stepped = None, None, [], None, None
    for comment in comments:
        after.append(comment)
        if (comment.get("user") or {}).get("login") != owner:
            continue
        body = (comment.get("body") or "").replace("\r\n", "\n")
        if (handover_heads(body) is not None or body.startswith((SENT_BACK, WORKING, STEPPED_BACK))) \
                and comment.get("created_at"):
            out["active"] = max(out["active"], comment["created_at"])
        if handover_heads(body) is not None:
            last_handover, last_back, after, working, stepped = comment, None, [], None, None
        elif body.startswith(SENT_BACK) and last_handover is not None:
            last_back, working = comment, None
        elif body.startswith(WORKING):
            working, stepped = comment, None
        elif body.startswith(STEPPED_BACK) and last_handover is None:
            working, stepped = None, comment
    out["stepped"] = stepped is not None or (last_handover is None and any(
        (c.get("user") or {}).get("login") == owner and (c.get("body") or "").startswith(STEPPED_BACK)
        for c in comments))  # a step-back with no hand-over since, whoever has marked it after
    if working is not None and working.get("created_at"):
        out["busy"] = now - dt.datetime.fromisoformat(working["created_at"].replace("Z", "+00:00")) <= LOCK
    if last_handover is None:
        out["state"] = "stepped-back" if stepped is not None else "building"
        return out
    out["handover"] = {"url": last_handover.get("html_url", ""), "body": last_handover["body"],
                       "at": last_handover.get("created_at", "")}
    if last_back is not None:
        out["state"], out["why"] = "sent-back", last_back["body"][len(SENT_BACK):].strip().split("\n\n---")[0]
        return out
    named = handover_heads(last_handover["body"]) or {}
    out.update(handover_bases(last_handover["body"]))
    out["founder"] = any(_founders(comment, owner) for comment in after)
    out.update(review_of(after, named, reviewable=reviewable))
    if out["review"] == "none":  # a piece gets one review: once it has had it, a new hand-over is its answer
        earlier = [found for comment in comments if (comment.get("user") or {}).get("login") == BOT
                   and (found := piece_review(comment.get("body") or ""))]
        if earlier:
            out["review"], out["round"] = "answered", earlier[-1]["round"]
    if named != heads_now:
        moved = sorted(set(named) ^ set(heads_now) | {r for r in named.keys() & heads_now.keys()
                                                       if named[r] != heads_now[r]})
        out["state"], out["why"] = "changed", "pushed to since the hand-over: " + ", ".join(moved)
        return out
    out["state"] = "ready"
    return out


def merged_heads(commits: list[dict]) -> dict[str, str]:
    """Each branch a ``Piece-branch:`` trailer names in these commits of a default branch (newest first),
    with the head the newest commit naming it says went in (its ``Piece-head:``), or "" when that commit
    names more than one branch or head, so which head is whose can't be told."""
    found: dict[str, str] = {}
    for commit in commits:
        message = (commit.get("commit") or {}).get("message") or ""
        names, heads = PIECE_BRANCH.findall(message), PIECE_HEAD.findall(message)
        for name in names:
            found.setdefault(name, heads[0] if len(names) == 1 and len(heads) == 1 else "")
    return found


def land(found: list[dict], merged) -> list[dict]:  # noqa: ANN001
    """Make ``landed`` each ready piece that is merged as it stands: every branch it has is still at the
    head its repository's default branch took (``merged(repo, since)`` gives ``merged_heads`` of that
    branch's commits since a time). Its issue is open because its hand-over said ``Part of``: until its
    builder pushes the rest (it is then ``changed``, a piece again) it holds no file, isn't counted
    against ``LIMIT``, and what waits on it is built from the default branch. Before this (2026-12-27) a
    merged piece held its files and the tasks that wait on it until a person closed the issue."""
    ready = [piece for piece in found if piece["state"] == "ready" and piece["heads"]]
    read: dict[str, dict[str, str]] = {}
    for piece in ready:
        for repo in piece["heads"]:
            if repo not in read:
                since = min((p["handover"] or {}).get("at") or "" for p in ready if repo in p["heads"])
                read[repo] = merged(repo, since)
        if all(read[repo].get(branch) == sha for repo, (branch, sha) in piece["heads"].items()):
            piece["state"] = "landed"
            piece["why"] = "merged as it was handed over; its issue stays open for what is left of it"
    return found


def stack(found: list[dict]) -> list[dict]:
    """Judge each ready piece against the pieces it is built on, and count its layer. A piece it names
    that is closed or landed (merged) or has no branch left is settled. One still open must stand as it did:
    handed over anew since → ``base-moved``; sent back, pushed to, commented on by the founder, or
    itself not ready → ``held``. Pieces are judged bases first, so a held piece holds what is on it."""
    by_issue = {piece["issue"]: piece for piece in found}
    done: set[str] = set()

    def judge(piece: dict) -> None:
        if piece["issue"] in done:
            return
        done.add(piece["issue"])  # first, so a ring of pieces naming each other can't loop
        if piece["state"] != "ready":
            return
        for ref, shas in sorted(piece["on"].items()):
            base = by_issue.get(ref)
            if base is None or base["state"] in SETTLED:
                continue
            judge(base)
            piece["layer"] = max(piece["layer"], base["layer"] + 1)
            now = {repo: sha for repo, (_, sha) in (handover_heads((base["handover"] or {}).get("body", ""))
                                                    or {}).items()}
            if base["state"] == "ready" and not base["founder"] and now != shas:
                piece["state"], piece["why"] = "base-moved", (
                    f"{ref}, which it is built on, was handed over anew: bring its new head in, test, and "
                    "hand over again")
            elif base["state"] != "ready" or base["founder"]:
                reason = "the founder commented on it" if base["founder"] and base["state"] == "ready" \
                    else f"it is {base['state']}"
                piece["state"], piece["why"] = "held", f"it is built on {ref}, and {reason}: wait for that piece"
            if piece["state"] != "ready":
                return

    for piece in found:
        judge(piece)
    return found


def _stamp(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def stale(piece: dict, now: dt.datetime) -> bool:
    """A piece with no commit of its own and no mark (hand-over, send-back, working) for ``STALE``: it
    holds no file. GitHub doesn't say when a branch was pushed, so its newest commit of its own stands for
    that; a piece with neither a readable commit nor a mark goes by its issue's last change, so nothing
    holds for ever."""
    known = [_stamp(t) for t in (piece.get("committed") or "", piece.get("active") or "") if t]
    if not known and piece.get("updated"):
        known = [_stamp(piece["updated"])]
    return bool(known) and now - max(known) > STALE


def holds(piece: dict, repo: str) -> dict[str, str]:
    """The files of ``repo`` an open piece holds, each with how: ``changes`` (its branch there changes it)
    or ``names`` (its task names it, in the task's own repository)."""
    out = {path: "names" for path in (task_files(piece.get("body")) if piece["issue"].split("#")[0] == repo
                                       else [])}
    out.update({path: "changes" for path in piece.get("files", {}).get(repo, []) if not shared(path)})
    return out


def overlaps(repo: str, files: list[str], found: list[dict], skip: set[str] | frozenset = frozenset(),
             now: dt.datetime | None = None) -> list[dict]:
    """The open pieces, other than those in ``skip``, that hold one of ``files`` (paths in ``repo``):
    ``{"issue", "files", "how", "unread", "stale"}``. A stale piece is listed with ``stale`` and holds
    nothing; ``unread`` names the repositories where its changes couldn't be read (it still holds by the
    files its task names)."""
    now = now or dt.datetime.now(dt.UTC)
    out = []
    for piece in found:
        if piece["state"] in SETTLED or piece["issue"] in skip:
            continue
        held = holds(piece, repo)
        common = [path for path in files if path in held]
        if common:
            out.append({"issue": piece["issue"], "files": common, "how": {p: held[p] for p in common},
                        "unread": list(piece.get("unread", [])), "stale": stale(piece, now)})
    return out


def first(a: dict, b: dict) -> str:
    """Which of two pieces that hold the same file goes first: the one the other's ``## Waits on`` names,
    otherwise the queue's order (``order_key``)."""
    def waits(piece: dict) -> set[str]:
        repo = piece["issue"].split("#")[0]
        return {f"{r.split('/')[1]}#{n}" for r, n in waits_on(piece.get("body"), f"{OWNER}/{repo}")}

    if b["issue"] in waits(a):
        return b["issue"]
    if a["issue"] in waits(b):
        return a["issue"]

    def key(piece: dict) -> tuple:
        repo, number = piece["issue"].split("#")
        return (*order_key(piece.get("labels", []), int(number)), REPOS.index(repo))

    return min((a, b), key=key)["issue"]


def rework_order(found: list[dict], now: dt.datetime | None = None) -> list[dict]:
    """For each sent-back piece, the other open pieces that hold a file it holds (``shares``: each with the
    files and which goes ``first``), and whether it goes first of them all (``goes_first``): only then is
    it reworked now. Needs ``read_files`` first."""
    now = now or dt.datetime.now(dt.UTC)
    for piece in found:
        if piece["state"] != "sent-back":
            continue
        piece["shares"], piece["stale_shares"] = [], []
        for repo in REPOS:
            mine = sorted(holds(piece, repo))
            for other in overlaps(repo, mine, found, {piece["issue"]}, now):
                if other["stale"]:
                    piece["stale_shares"] += [other["issue"]] if other["issue"] not in piece["stale_shares"] else []
                    continue
                by_issue = {p["issue"]: p for p in found}
                piece["shares"].append({"issue": other["issue"], "repo": repo, "files": other["files"],
                                        "first": first(piece, by_issue[other["issue"]])})
        piece["goes_first"] = all(share["first"] == piece["issue"] for share in piece["shares"])
    return found


def rework_lines(piece: dict, found: list[dict]) -> list[str]:
    """What ``pieces`` says of a sent-back piece after ``rework_order``: the files it shares and which
    piece goes first, the stale pieces that hold nothing, the changes that couldn't be read, and whether
    to rework it now."""
    if piece.get("state") != "sent-back" or "shares" not in piece:
        return []
    lines = []
    for share in piece["shares"]:
        ahead = "this piece goes first" if share["first"] == piece["issue"] else f"{share['first']} goes first"
        lines.append(f"shares {', '.join(f'`{f}`' for f in share['files'])} ({share['repo']}) with "
                     f"{share['issue']}: {ahead}")
    for ref in piece.get("stale_shares", []):
        lines.append(f"{ref} holds files of this one but is stale (no commit or mark for {STALE.days} days): "
                     "it holds nothing")
    unread = [(p["issue"], p["unread"]) for p in found if p.get("unread") and p["state"] not in SETTLED
              and (p is piece or any(s["issue"] == p["issue"] for s in piece["shares"]) or not piece["shares"])]
    for ref, repos in unread:
        lines.append(f"{ref}: its changes couldn't be read in {', '.join(repos)}, so only the files its task "
                     "names are compared: check them before reworking")
    lines.append("rework it now: it goes first" if piece["goes_first"] else
                 "leave it: rework it once the pieces that go first are merged")
    return lines


def can_carry(found: list[dict]) -> dict[str, dict[str, str]]:
    """The open pieces a new piece may be built on, with the heads to build on: handed over and
    standing, second review passed, no word from the founder since, and not already ``LAYERS`` from
    what is merged. A piece with no second review of its own (a latris-app issue's) carries nothing
    until it is merged."""
    return {piece["issue"]: {repo: sha for repo, (_, sha) in piece["heads"].items()} for piece in found
            if piece["state"] == "ready" and piece["review"] == "passed" and not piece["founder"]
            and piece["layer"] < LAYERS}


# --- GitHub ---------------------------------------------------------------------------------------

class RateLimited(SystemExit):
    """GitHub's hourly limit is used up. It ends the script with a sentence, and as a ``SystemExit`` it
    passes the ``except Exception`` fallbacks that read a refusal as "not there" or "still open"."""


def _reset_time() -> str:
    """When the limit resets, from a refused response's own headers (GitHub's ``rate_limit`` address can
    answer for another allowance than the one that ran out), or "" when they don't say."""
    shown = subprocess.run(["gh", "api", "-i", f"repos/{OWNER}/latris"], check=False, capture_output=True,
                           text=True, encoding="utf-8").stdout or ""
    found = re.search(r"^x-ratelimit-reset:\s*(\d+)", shown, re.IGNORECASE | re.MULTILINE)
    return f"{dt.datetime.fromtimestamp(int(found.group(1)), dt.UTC):%H:%M} UTC" if found else ""


def _gh(*argv: str, stdin: str | None = None) -> str:
    """``gh``, except that a call refused for the REST rate limit raises ``RateLimited``. GraphQL has a
    limit of its own, and its caller falls back to REST, so its refusals are left as they are."""
    try:
        return release_report._gh(*argv, stdin=stdin)
    except subprocess.CalledProcessError as err:
        if "graphql" in argv or "rate limit" not in f"{err.stderr or ''}{err.stdout or ''}".lower():
            raise
        at = _reset_time()
        wait = (f"it resets at {at}. Every agent shares it: don't retry before then." if at else
                "GitHub didn't say when it resets. It is hourly and every agent shares it: don't retry for an hour.")
        raise RateLimited(f"GitHub's API rate limit for this account is used up; {wait}") from err


def _gh_json(*argv: str) -> object:
    return json.loads(_gh(*argv) or "null")


def _pages(path: str) -> list[dict]:
    pages = _gh_json("api", "--paginate", "--slurp", path)
    return [item for page in pages for item in page] if pages else []


def _heads(owner: str, branch: str) -> dict[str, tuple[str, str]]:
    found = {}
    for repo in REPOS:
        for ref in _pages(f"repos/{owner}/{repo}/git/matching-refs/heads/{branch}"):
            if ref["ref"] == f"refs/heads/{branch}":
                found[repo] = (branch, ref["object"]["sha"])
    return found


_DEFAULT: dict[str, str] = {}
_CHANGES: dict[tuple[str, str], dict | None] = {}  # (repo, head sha): what it changes, read once a run


def _changes(owner: str, repo: str, sha: str) -> dict | None:
    """What a branch head changes against its repository's default branch: ``{"files", "ahead"}`` (how
    many commits of its own it has) and ``"committed"`` (when the newest of them was made, or "" with
    none), or None when GitHub can't say. Read once a run for each head."""
    if (repo, sha) not in _CHANGES:
        try:
            if repo not in _DEFAULT:
                _DEFAULT[repo] = (_gh_json("api", f"repos/{owner}/{repo}") or {}).get("default_branch") or "main"
            found = _gh_json("api", f"repos/{owner}/{repo}/compare/{_DEFAULT[repo]}...{sha}") or {}
            ahead = int(found.get("ahead_by") or 0)
            newest = (found.get("commits") or [{}])[-1] if ahead else {}
            _CHANGES[(repo, sha)] = {"files": [f["filename"] for f in found.get("files") or []], "ahead": ahead,
                                     "committed": ((newest.get("commit") or {}).get("committer") or {}).get("date", "")}
        except Exception:  # noqa: BLE001  (RateLimited is a SystemExit, and still ends the run)
            _CHANGES[(repo, sha)] = None
    return _CHANGES[(repo, sha)]


def read_files(found: list[dict], owner: str = OWNER, reader=None) -> list[dict]:
    """Add to each open piece the files its branches change (``files``: {repo: [paths]}), the repositories
    where they couldn't be read (``unread``), how many commits of its own each branch has (``ahead``) and
    when the newest of them was made (``committed``). A ``stepped-back`` piece is read too: one whose branch
    has since had a commit of its own is being built again."""
    reader = reader or (lambda repo, sha: _changes(owner, repo, sha))
    for piece in found:
        if piece["state"] in ("closed", "landed") or "files" in piece:
            continue
        piece["files"], piece["unread"], piece["ahead"], made = {}, [], {}, []
        for repo, (_, sha) in sorted(piece["heads"].items()):
            got = reader(repo, sha)
            if got is None:
                piece["unread"].append(repo)
                continue
            piece["files"][repo], piece["ahead"][repo] = got["files"], got["ahead"]
            made += [got["committed"]] if got["committed"] else []
        piece["committed"] = max(made, key=_stamp) if made else ""
        if piece["state"] == "stepped-back" and any(piece["ahead"].values()):
            piece["state"] = "building"
    return found


def _merged(owner: str, repo: str, since: str) -> dict[str, str]:
    """``merged_heads`` of a repository's default branch since a time; nothing when it can't be read (no
    piece is then taken for merged)."""
    try:
        return merged_heads(_pages(f"repos/{owner}/{repo}/commits?per_page=100" + (f"&since={since}" if since else "")))
    except Exception:  # noqa: BLE001  (RateLimited is a SystemExit, and still ends the run)
        return {}


def pieces(owner: str = OWNER) -> list[dict]:
    """Every piece with a branch in any of the four repos, by its issue.

    Each builder runs this several times and every agent shares one hourly limit, so what it asks of
    GitHub grows with the open pieces only: the branches and the open issues are each listed once per
    repo, and only an open piece's comments are read. A finished piece keeps its branch until it is
    tidied; it is listed as ``closed``, without its title, labels or text. A default branch's commits are
    read only where a ready piece has a branch, and only since the oldest such hand-over (``land``)."""
    heads: dict[str, dict[str, tuple[str, str]]] = {}  # branch: {repo: (branch, sha)}
    for repo in REPOS:
        for ref in _pages(f"repos/{owner}/{repo}/git/matching-refs/heads/agent"):
            name = ref["ref"].removeprefix("refs/heads/")
            if BRANCH.fullmatch(name):
                heads.setdefault(name, {})[repo] = (name, ref["object"]["sha"])
    named = {}
    for name in heads:
        prefix, number = BRANCH.fullmatch(name).groups()  # type: ignore[union-attr]
        named[(PREFIX[prefix], int(number))] = name
    still_open = {(repo, issue["number"]): issue for repo in sorted({repo for repo, _ in named})
                  for issue in _pages(f"repos/{owner}/{repo}/issues?state=open&per_page=100")}
    out = []
    for (issue_repo, number), branch in sorted(named.items()):
        issue = still_open.get((issue_repo, number)) or {"state": "closed"}
        comments = [] if issue["state"] == "closed" else _pages(
            f"repos/{owner}/{issue_repo}/issues/{number}/comments?per_page=100")
        piece = status(issue, comments, heads[branch], owner, reviewable=issue_repo != "latris-app")
        piece.update({"issue": f"{issue_repo}#{number}", "title": issue.get("title", ""), "branch": branch,
                      "url": issue.get("html_url") or f"https://github.com/{owner}/{issue_repo}/issues/{number}",
                      "body": issue.get("body") or "", "updated": issue.get("updated_at") or "",
                      "labels": [label["name"] for label in issue.get("labels", [])]})
        out.append(piece)
    return stack(land(out, lambda repo, since: _merged(owner, repo, since)))


def _contains(owner: str, repo: str, old: str, new: str) -> bool:
    """Whether commit ``new`` holds everything in ``old`` (``old`` is ``new`` or one of its ancestors)."""
    try:
        found = _gh_json("api", f"repos/{owner}/{repo}/compare/{old}...{new}")
    except Exception:  # noqa: BLE001  (an unknown commit: it isn't there)
        return False
    return isinstance(found, dict) and found.get("behind_by") == 0


def built_on(owner: str, waits: list[str], heads: dict[str, tuple[str, str]], named: list[str],
             start: dict[str, str], found: list[dict], contains=_contains) -> tuple[dict, dict, list[str]]:
    """What a hand-over must say its piece is built on: ``(on, from, problems)``. The pieces are the ones
    the task waits on (``waits``, as ``latris#358``) that are still open, handed over and not yet merged, and any named
    with ``--on``. In each repository
    the piece's own work starts from that piece's head, or, with several in one repository, from the
    commit given with ``--from`` that holds them all. A problem is a branch that doesn't hold what it
    is said to be built on; nothing is written while there is one."""
    by_issue = {piece["issue"]: piece for piece in found}
    refs = [ref for ref in waits if ref in by_issue and by_issue[ref]["state"] not in SETTLED
            and by_issue[ref]["handover"]]
    on: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    for ref in dict.fromkeys(refs + [f"{r}#{n}" for r, n in map(parse_issue_ref, named)]):
        base = by_issue.get(ref)
        shas = {r: sha for r, (_, sha) in (handover_heads(((base or {}).get("handover") or {}).get("body", ""))
                                           or {}).items()}
        if not shas:
            problems.append(f"{ref} has no hand-over to build on")
            continue
        on[ref] = shas
    begin: dict[str, str] = {}
    for there, (_, head) in sorted(heads.items()):
        under = {ref: shas[there] for ref, shas in on.items() if there in shas}
        if not under:
            continue
        if there in start:
            begin[there] = start[there]
        elif len(set(under.values())) == 1:
            begin[there] = next(iter(under.values()))
        else:
            problems.append(f"{there}: built on {', '.join(sorted(under))}; say with --from {there}=<sha> the "
                            "commit that merges their heads, where this piece's own work starts")
            continue
        if not contains(owner, there, begin[there], head):
            problems.append(f"{there}: the branch doesn't hold {begin[there][:9]}, where its own work is said "
                            "to start")
        for ref, sha in sorted(under.items()):
            if not contains(owner, there, sha, begin[there]):
                problems.append(f"{there}: {begin[there][:9]} doesn't hold {ref}'s handed-over head "
                                f"{sha[:9]}: merge it in first")
    return on, begin, problems


def waiting(found: list[dict]) -> int:
    """Pieces whose issue is still open and that aren't merged as they stand: what the builders count
    against ``LIMIT``."""
    return sum(1 for piece in found if piece["state"] not in SETTLED)


def _comment(owner: str, repo: str, number: int, body: str) -> str:
    made = json.loads(_gh("api", "-X", "POST", f"repos/{owner}/{repo}/issues/{number}/comments",
                          "-F", "body=@-", stdin=body))
    return made.get("html_url", "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--owner", default=OWNER)
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("pieces", help="every piece and where it stands")
    listing.add_argument("--json", action="store_true")
    hand = sub.add_parser("handover", help="write the hand-over on the issue, naming each branch's head")
    hand.add_argument("--issue", required=True)
    hand.add_argument("--notes", required=True, help="a Markdown file: In short, What changed, Tested, ...")
    hand.add_argument("--on", action="append", default=[], metavar="ISSUE",
                      help="a piece this one is built on besides those its task waits on, e.g. latris#358")
    hand.add_argument("--from", dest="start", action="append", default=[], metavar="REPO=SHA",
                      help="where this piece's own work starts in a repository, when it is built on several "
                           "pieces there: the commit that merges their heads")
    busy = sub.add_parser("working", help="mark a piece as being worked on now, so other runs leave it")
    busy.add_argument("--issue", required=True)
    back = sub.add_parser("send-back", help="hand a piece back to its builder, saying why")
    back.add_argument("--issue", required=True)
    back.add_argument("--why", required=True)
    take = sub.add_parser("claim", help="mark an issue as taken into another issue's piece")
    take.add_argument("--issue", required=True, help="the issue taken in, e.g. latris#345")
    take.add_argument("--piece", required=True, help="the piece's own issue, e.g. latris#342")
    args = parser.parse_args()

    if args.command == "pieces":
        found = pieces(args.owner)
        if any(piece["state"] == "sent-back" for piece in found):
            rework_order(read_files(found, args.owner))
        if args.json:
            print(json.dumps({"pieces": found, "waiting": waiting(found), "limit": LIMIT, "layers": LAYERS,
                              "can_carry": can_carry(found)}, indent=2))
            return 0
        for piece in found:
            review = piece["review"] + (f" (round {piece['round']})" if piece["round"] else "")
            line = f"{piece['state']:<9} {piece['issue']:<20} {piece['branch']:<28} {piece['title']}"
            if piece["state"] in ("ready", "changed", "base-moved", "held"):
                line += f"\n          second review: {review}"
            if piece["on"]:
                line += f"\n          built on: {', '.join(sorted(piece['on']))} (layer {piece['layer']})"
            if piece["founder"]:
                line += "\n          the founder commented since the hand-over"
            if piece["busy"]:
                line += "\n          a builder is working on it now: leave it"
            for said in rework_lines(piece, found):
                line += f"\n          {said}"
            print(line + (f"\n          {piece['why']}" if piece["why"] else ""))
        print(f"{waiting(found)} piece(s) open; builders stop taking new issues at {LIMIT}.")
        return 0

    repo, number = parse_issue_ref(args.issue)
    if args.command == "claim":
        piece_repo, piece_number = parse_issue_ref(args.piece)
        branch = branch_for(piece_repo, piece_number)
        note = (f"{CLAIM} {branch} -->\nTaken into the piece on `{branch}` with "
                f"{piece_repo}#{piece_number}: it is built and handed over there.")
        print(_comment(args.owner, repo, number, note + SIGNATURE))
        return 0
    if args.command == "handover":
        heads = _heads(args.owner, branch_for(repo, number))
        if not heads:
            raise SystemExit(f"no branch {branch_for(repo, number)} in any of the four repos: push it first")
        notes = Path(args.notes).read_text(encoding="utf-8")
        issue: dict = _gh_json("api", f"repos/{args.owner}/{repo}/issues/{number}") or {}  # type: ignore[assignment]
        start = dict(item.split("=", 1) for item in args.start)
        import issue_gate  # beside this file (it imports this one): it reads a task's ``Waits on``
        waits = [f"{r.split('/')[1]}#{n}"
                 for r, n in issue_gate.waits_on(issue.get("body"), f"{args.owner}/{repo}")]
        on, begin, problems = built_on(args.owner, waits, heads, args.on, start, pieces(args.owner))
        if problems:
            raise SystemExit("not handed over:\n- " + "\n- ".join(problems))
        print(_comment(args.owner, repo, number, handover_text(heads, notes, on, begin)))
        return 0
    if args.command == "working":
        print(_comment(args.owner, repo, number, f"{WORKING}\nA builder is working on this piece now."
                       + SIGNATURE))
        return 0
    print(_comment(args.owner, repo, number, f"{SENT_BACK}\n{args.why.strip()}{SIGNATURE}"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
