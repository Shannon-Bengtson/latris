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
FOUNDER_MARK = "<!-- the-founder-said -->"  # issue_gate.py's: a session passing on the founder's words
AGENT_LINE = re.compile(r"Generated by \[[^\]\n]+\]\([^)\n]*\)_?\s*\Z")
SIGNATURE = "\n\n---\n_Generated by [Claude Code](https://claude.ai/code)_"
LIMIT = 16  # pieces waiting for the founder before the builders stop taking new issues
LAYERS = 2  # how far from what is merged a piece may be built: 1 on the default branch, 2 on such a piece
LOCK = dt.timedelta(hours=4)  # how long a ``working`` mark keeps other builder runs off a piece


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
    hand-over), ``changed`` (pushed to since its hand-over, or a branch added or gone) or ``ready``.
    Also ``founder`` (the founder commented since the hand-over), ``busy`` (a builder marked it as being
    worked on within ``LOCK``, and hasn't handed over or sent it back since), and what its hand-over says
    it is built on (``on``, ``from``); ``stack`` then judges a ready piece against those."""
    out = {"state": "", "why": "", "handover": None, "heads": heads_now, "review": "none", "round": 0,
           "founder": False, "busy": False, "on": {}, "from": {}, "layer": 1}
    now = now or dt.datetime.now(dt.UTC)
    if issue.get("state") == "closed":
        out["state"] = "closed"
        return out
    last_handover, last_back, after, working = None, None, [], None
    for comment in comments:
        after.append(comment)
        if (comment.get("user") or {}).get("login") != owner:
            continue
        body = (comment.get("body") or "").replace("\r\n", "\n")
        if handover_heads(body) is not None:
            last_handover, last_back, after, working = comment, None, [], None
        elif body.startswith(SENT_BACK) and last_handover is not None:
            last_back, working = comment, None
        elif body.startswith(WORKING):
            working = comment
    if working is not None and working.get("created_at"):
        out["busy"] = now - dt.datetime.fromisoformat(working["created_at"].replace("Z", "+00:00")) <= LOCK
    if last_handover is None:
        out["state"] = "building"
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


def stack(found: list[dict]) -> list[dict]:
    """Judge each ready piece against the pieces it is built on, and count its layer. A piece it names
    that is closed (merged) or has no branch left is settled. One still open must stand as it did:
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
            if base is None or base["state"] == "closed":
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


def pieces(owner: str = OWNER) -> list[dict]:
    """Every piece with a branch in any of the four repos, by its issue.

    Each builder runs this several times and every agent shares one hourly limit, so what it asks of
    GitHub grows with the open pieces only: the branches and the open issues are each listed once per
    repo, and only an open piece's comments are read. A finished piece keeps its branch until it is
    tidied; it is listed as ``closed``, without its title, labels or text."""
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
                      "body": issue.get("body") or "",
                      "labels": [label["name"] for label in issue.get("labels", [])]})
        out.append(piece)
    return stack(out)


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
    the task waits on (``waits``, as ``latris#358``) that are still open and handed over, and any named
    with ``--on``. In each repository
    the piece's own work starts from that piece's head, or, with several in one repository, from the
    commit given with ``--from`` that holds them all. A problem is a branch that doesn't hold what it
    is said to be built on; nothing is written while there is one."""
    by_issue = {piece["issue"]: piece for piece in found}
    refs = [ref for ref in waits if ref in by_issue and by_issue[ref]["state"] != "closed"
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
    """Pieces whose issue is still open: what the builders count against ``LIMIT``."""
    return sum(1 for piece in found if piece["state"] != "closed")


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
