#!/usr/bin/env python3
"""The weekly spot-check: two of the library's published values for a person to compare with their source.

Every expected value of a library model (``src/latris/replications/*/replication.yaml``) records who
compared it with its source, in ``checked``: ``no``, ``ai`` or ``person``. The library is how Latris shows
that its engines reproduce published results, so a value a person has read in the source makes that
stronger. Two a week gets there.

``open`` (run each week by the scheduled agent that runs the health report, right after it, and by
``.github/workflows/health.yml`` after the report when that is started by hand; latris#442) opens one
issue labelled ``decision`` naming two values: published ones (``basis: published``) that no person
has checked, from the model types with the fewest person-checked values first, and never one an open
spot-check already names. The person answers in a comment, in plain words; what a builder then does
with the answer is in docs/engineering/REPLICATIONS.md → "Spot-checks by a person".

    python scripts/library_spot_check.py open --repo OWNER/REPO   # the week's issue (--dry-run prints it)
    python scripts/library_spot_check.py table                     # rewrite REPLICATIONS.md's table

The choosing (``choose``) and the issue's text (``issue_body``) read nothing but what they are given, so
the tests run them on a made-up library.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

COUNT = 2  # values a week
LABEL = "decision"  # so it is listed with the questions waiting on a person, and its answer is taken as work
MARK = "library-spot-check"  # the comment at the end of the issue that names its values
# A run within this many days of the last spot-check (started by hand, or twice) opens nothing. Six, not
# seven: a weekly run that starts a few hours earlier than the last one still opens the week's.
DAYS_APART = 6
PER_PAGE, MAX_PAGES = 100, 50  # how the issues are listed: every page, up to a number no repository reaches
OPENER = "github-actions[bot]"  # who opens it; a marker in anyone else's issue (bar the owner's) counts for nothing

DOC = Path(__file__).resolve().parents[1] / "docs" / "engineering" / "REPLICATIONS.md"
TABLE_START = "<!-- person-checked:start (generated: python scripts/library_spot_check.py table) -->"
TABLE_END = "<!-- person-checked:end -->"

Value = tuple[Any, Any]  # (a library model, one of its checks)


# ── Which values ──────────────────────────────────────────────────────────────


def marker(values: Iterable[Value]) -> str:
    """The comment that says which values an issue names: one ``<model id> <check id>`` a line."""
    return "\n".join([f"<!-- {MARK}", *(f"{m.id} {c.id}" for m, c in values), "-->"])


def named_in(body: str) -> set[tuple[str, str]]:
    """The (model id, check id) pairs an issue's text names in its marker; none when it has no marker."""
    match = re.search(rf"<!-- {MARK}\n(.*?)-->", body or "", re.S)
    if not match:
        return set()
    pairs = (line.split() for line in match.group(1).splitlines())
    return {(p[0], p[1]) for p in pairs if len(p) == 2}


def choose(models: Iterable[Any], named: Iterable[tuple[str, str]] = (), count: int = COUNT) -> list[Value]:
    """The values to ask a person about next.

    Only a published value no person has checked, and never one in ``named`` (the values the open
    spot-checks name). One at a time, from the model type with the fewest person-checked values that still
    has one to offer; a value named in an open spot-check counts for its model type as though it were
    checked already, and so does each value chosen here, so the types take turns from week to week and
    within a week. Ties go to the model type first by name. Within a model type: a value nobody has
    compared with the source (``no``) before one an AI has (``ai``), then the library's own order.

    ``models``: each needs ``id``, ``model_type`` and ``checks`` (each with ``id``, ``basis``, ``checked``).
    """
    models = list(models)
    named = set(named)
    done: dict[str, int] = {}
    waiting: dict[str, list[Value]] = {}
    for model in models:
        done.setdefault(model.model_type, 0)
        for check in model.checks:
            if check.checked == "person" or (model.id, check.id) in named:
                done[model.model_type] += 1
            elif check.basis == "published":
                waiting.setdefault(model.model_type, []).append((model, check))
    for values in waiting.values():
        values.sort(key=lambda v: v[1].checked != "no")  # stable: the library's order within each
    chosen: list[Value] = []
    while len(chosen) < count and any(waiting.values()):
        model_type = min((t for t, values in waiting.items() if values), key=lambda t: (done[t], t))
        chosen.append(waiting[model_type].pop(0))
        done[model_type] += 1
    return chosen


# ── The issue ─────────────────────────────────────────────────────────────────


def _number(value: float) -> str:
    return f"{value:.12g}"


def expected_words(check: Any) -> str:
    """A check's expected value and how close Latris must come, in words."""
    expected = check.expected
    if isinstance(expected, bool) or not isinstance(expected, (int, float)):
        return f"`{json.dumps(expected, ensure_ascii=False)}`"
    abs_tol, rel_tol = float(check.abs_tol or 0), float(check.rel_tol or 0)
    if abs_tol and rel_tol:
        within = f"to within {_number(abs_tol)} or {_number(100 * rel_tol)}% of it, whichever is more"
    elif abs_tol:
        within = f"to within {_number(abs_tol)}"
    elif rel_tol:
        within = f"to within {_number(100 * rel_tol)}% of it"
    else:
        within = "exactly"
    return f"`{_number(expected)}`, which Latris must reproduce {within}"


def source_link(source: Any) -> str:
    """Where to open the source: its DOI as a link, its URL, or that it records neither."""
    links = [f"https://doi.org/{source.doi}"] if getattr(source, "doi", None) else []
    if getattr(source, "url", None):
        links.append(source.url)
    return " or ".join(links) or "none recorded: find it from the citation"


def _one_line(text: str) -> str:
    return " ".join(str(text).split())


def issue_title(today: dt.date) -> str:
    return f"Spot-check: do these library values match their sources? ({today.isoformat()})"


def issue_body(values: list[Value]) -> str:
    """The spot-check issue's text: what to do in one sentence, then each value with all a person needs, and
    last the marker that names the values."""
    n = len(values)
    these = "the value below" if n == 1 else f"each of the {n} values below"
    lines = [
        "## In short",
        "",
        f"For {these}, open the source at the place named, compare the number printed there with the one "
        'here, and reply in a comment: "matches", or what the source says.',
        "",
        "These are expected values of the library of textbook models: the published results Latris must "
        "reproduce. Each was transcribed from its source and has not yet been compared with it by a person.",
    ]
    for i, (model, check) in enumerate(values, 1):
        lines += [
            "",
            f"## {i}. {_one_line(model.title)}: {_one_line(check.claim)}",
            "",
            f"- **Library model:** {_one_line(model.title)} (`{model.id}`); `latris init --from {model.id}` "
            "starts a project from it.",
            f"- **Check:** `{check.id}`: {_one_line(check.claim)}",
            f"- **Expected value:** {expected_words(check)}.",
            f"- **Source:** {_one_line(model.source.citation)}",
            f"- **Link:** {source_link(model.source)}",
            f"- **Where in the source:** {_one_line(check.where)}",
            f'- **Reply:** "{i} matches", or "{i}:" and what the source says there.',
        ]
    lines += [
        "",
        "## What happens next",
        "",
        "A builder takes the answered issue. A value that matches is recorded as checked by a person. One "
        "that differs is corrected to what the source says and the library is run again; if Latris then "
        "disagrees with the source, a bug is opened for the engine, linking this issue. The steps are in "
        '`docs/engineering/REPLICATIONS.md` → "Spot-checks by a person". An unanswered spot-check can be '
        "closed: its values are offered again in a later week.",
        "",
        marker(values),
    ]
    return "\n".join(lines) + "\n"


# ── The record in REPLICATIONS.md ─────────────────────────────────────────────


def person_checked_markdown(models: Iterable[Any]) -> str:
    """The values a person has checked, as a Markdown table (or a sentence saying there are none yet)."""
    rows = [
        f"| `{m.id}` | `{c.id}` | {_one_line(c.claim).replace('|', chr(92) + '|')} | "
        f"{_one_line(c.where).replace('|', chr(92) + '|')} |"
        for m in models
        for c in m.checks
        if c.checked == "person"
    ]
    if not rows:
        return "No value has been checked by a person yet."
    return "\n".join(["| Replication | Check | What it checks | Where in the source |", "|---|---|---|---|", *rows])


def render(text: str, models: Iterable[Any]) -> str:
    """``text`` (REPLICATIONS.md) with its person-checked table rewritten."""
    head, _, rest = text.partition(TABLE_START)
    _, _, tail = rest.partition(TABLE_END)
    return f"{head}{TABLE_START}\n\n{person_checked_markdown(models)}\n\n{TABLE_END}{tail}"


# ── GitHub ────────────────────────────────────────────────────────────────────


def _gh(args: list[str], stdin: str | None = None) -> str:
    out = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True, timeout=120, encoding="utf-8")
    if out.returncode:
        raise RuntimeError(f"gh {' '.join(args[:2])} failed: {out.stderr.strip()[:300]}")
    return out.stdout


def _listed(query: str) -> list[dict[str, Any]]:
    """Every issue ``query`` (an issues listing of GitHub's API) gives, page after page."""
    found: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        batch = json.loads(_gh(["api", f"{query}&per_page={PER_PAGE}&page={page}"]))
        found += batch
        if len(batch) < PER_PAGE:
            break
    return found


def spot_checks(issues: Iterable[dict[str, Any]], owner: str) -> list[dict[str, Any]]:
    """Those of ``issues`` (as GitHub's API lists them) that are spot-checks: not pull requests, carrying the
    marker, and opened by the workflow or the repository's owner. Anyone can open an issue on a public
    repository, so a marker in a stranger's issue holds no value back."""
    return [
        i for i in issues
        if "pull_request" not in i
        and (i.get("user") or {}).get("login") in (OPENER, owner)
        and named_in(i.get("body") or "")
    ]  # fmt: skip


def opened_recently(issues: Iterable[dict[str, Any]], now: dt.datetime, days: int = DAYS_APART) -> dict | None:
    """The newest of ``issues`` opened within ``days`` days of ``now``, if any."""
    recent = [i for i in issues if now - dt.datetime.fromisoformat(i["created_at"].replace("Z", "+00:00"))
              < dt.timedelta(days=days)]  # fmt: skip
    return max(recent, key=lambda i: i["created_at"]) if recent else None


def open_issue(repo: str, *, dry_run: bool = False, now: dt.datetime | None = None) -> str:
    """Open the week's spot-check on ``repo``; returns what happened, in words."""
    from latris.operations.replications import list_replications

    now = now or dt.datetime.now(dt.UTC)
    owner = repo.split("/")[0]
    listing = f"repos/{repo}/issues?labels={LABEL}&sort=created&direction=desc"
    still_open = spot_checks(_listed(f"{listing}&state=open"), owner)
    since = (now - dt.timedelta(days=DAYS_APART + 1)).strftime("%Y-%m-%dT%H:%M:%SZ")  # touched since: a superset
    recent = opened_recently(spot_checks(_listed(f"{listing}&state=all&since={since}"), owner), now)
    if recent and not dry_run:
        return f"Nothing opened: #{recent['number']} was opened within the last {DAYS_APART} days."
    named = {pair for i in still_open for pair in named_in(i["body"])}
    values = choose(list_replications(), named)
    if not values:
        return "Nothing opened: every published value is checked by a person or named in an open spot-check."
    title, body = issue_title(now.date()), issue_body(values)
    if dry_run:
        return f"{title}\n\n{body}"
    made = _gh(["api", "-X", "POST", f"repos/{repo}/issues", "--input", "-"],
               json.dumps({"title": title, "body": body, "labels": [LABEL]}))  # fmt: skip
    return f"Opened #{json.loads(made)['number']}: " + ", ".join(f"{m.id} {c.id}" for m, c in values)


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    op = sub.add_parser("open", help="open the week's spot-check issue")
    op.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""), help="owner/name")
    op.add_argument("--dry-run", action="store_true", help="print the issue; open nothing")
    sub.add_parser("table", help="rewrite REPLICATIONS.md's table of the values a person has checked")
    args = ap.parse_args()
    if args.command == "table":
        from latris.operations.replications import list_replications

        DOC.write_text(render(DOC.read_text(encoding="utf-8"), list_replications()), encoding="utf-8")
        print(f"wrote {DOC}")
        return 0
    if not args.repo:
        ap.error("--repo is needed (or GITHUB_REPOSITORY)")
    print(open_issue(args.repo, dry_run=args.dry_run))
    return 0


if __name__ == "__main__":
    sys.exit(main())
