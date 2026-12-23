#!/usr/bin/env python3
"""Check that a change to a public repository names nothing on the private list.

The public repositories (latris, latris-site, latris-examples) must not carry business or sensitive
information. The rule is in each one's CLAUDE.md ("This repo is public"); this script is the part of
it a machine can check: a private list of terms (server addresses, names, figures) that must never
appear in a file, a file's name, a commit message or a pull request's text.

The list itself is private, so it is not in this repository. The script reads it from, in order:

1. ``--denylist FILE``
2. the ``PUBLIC_CONTENT_DENYLIST`` environment variable (the list's text; CI sets it from a secret)
3. ``../latris-app/scripts/public-content-denylist.txt`` (a checkout of the private app repository
   beside this one, which is how it is found on a developer's machine)

With no list it says so and passes, so a contributor without the list isn't blocked. One line of the
list is one term: matched whole and without regard to case, or as a regular expression when the
line starts with ``re:``. Blank lines and lines starting with ``#`` are skipped.

    python scripts/check_public_content.py                    # this branch against origin's default
    python scripts/check_public_content.py --base A --head B  # the commits and diff from A to B
    python scripts/check_public_content.py --all              # every tracked file
    python scripts/check_public_content.py --self-test        # the scanner against a made-up list

A finding names where, and the term's line number in the list, never the term or the text: CI logs
of a public repository are public too. Exit code 1 on a finding, 2 on a usage error.

latris, latris-site and latris-examples each keep a copy of this script (``tools/`` in the other
two); change all three together. Only the standard library, so it runs before anything is installed.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ENV_LIST = "PUBLIC_CONTENT_DENYLIST"
SIBLING_LIST = Path("..") / "latris-app" / "scripts" / "public-content-denylist.txt"
# Text the pull request carries besides its commits; CI passes them in the environment.
ENV_TEXTS = {"PR_TITLE": "the pull request's title", "PR_BODY": "the pull request's description"}


@dataclass(frozen=True)
class Term:
    number: int  # its line in the list, which is how a finding names it
    pattern: re.Pattern[str]


@dataclass(frozen=True)
class Finding:
    where: str
    term: int

    def __str__(self) -> str:
        return f"{self.where}: matches line {self.term} of the private list"


def parse_terms(text: str) -> list[Term]:
    terms: list[Term] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("re:"):
            source = line[3:].strip()
        else:
            # A whole term: not inside a longer word or number.
            source = r"(?<![A-Za-z0-9])" + re.escape(line) + r"(?![A-Za-z0-9])"
        try:
            terms.append(Term(number, re.compile(source, re.IGNORECASE)))
        except re.error:
            # Says which line, not what it holds.
            raise SystemExit(f"line {number} of the private list is not a valid regular expression") from None
    return terms


def load_terms(path: str | None) -> list[Term] | None:
    """The terms, or None when there is no list to read."""
    if path:
        return parse_terms(Path(path).read_text(encoding="utf-8"))
    text = os.environ.get(ENV_LIST, "")
    if text.strip():
        return parse_terms(text)
    if SIBLING_LIST.is_file():
        return parse_terms(SIBLING_LIST.read_text(encoding="utf-8"))
    return None


def scan_text(text: str, where: str, terms: list[Term]) -> list[Finding]:
    return [Finding(where, t.number) for t in terms if t.pattern.search(text)]


def git(*args: str) -> str:
    done = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode != 0:
        raise SystemExit(f"git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout


_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)")


def scan_diff(diff: str, terms: list[Term]) -> list[Finding]:
    """The lines a diff adds, and the names of the files it adds or changes."""
    found: list[Finding] = []
    path, line_no = "", 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else ""
            if path:
                found += scan_text(path, f"{path} (the file's name)", terms)
        elif m := _HUNK.match(line):
            line_no = int(m.group(1))
        elif line.startswith("+") and not line.startswith("+++"):
            found += scan_text(line[1:], f"{path}:{line_no}", terms)
            line_no += 1
        elif line.startswith(" "):
            line_no += 1
    return found


def scan_range(base: str, head: str, terms: list[Term]) -> list[Finding]:
    found = scan_diff(git("diff", "--no-color", "--unified=0", "--no-ext-diff", f"{base}...{head}"), terms)
    for sha in git("rev-list", f"{base}..{head}").split():
        found += scan_text(git("log", "-1", "--format=%an <%ae>%n%B", sha),
                           f"commit {sha[:9]} (its message or author)", terms)
    return found


def scan_tree(terms: list[Term]) -> list[Finding]:
    found: list[Finding] = []
    for name in git("ls-files", "-z").split("\0"):
        if not name:
            continue
        found += scan_text(name, f"{name} (the file's name)", terms)
        try:
            text = Path(name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary, or a link to nowhere
        for line_no, line in enumerate(text.splitlines(), start=1):
            found += scan_text(line, f"{name}:{line_no}", terms)
    return found


def default_base() -> str:
    for ref in ("origin/HEAD", "origin/main", "origin/master"):
        if subprocess.run(["git", "rev-parse", "--verify", "--quiet", ref], capture_output=True).returncode == 0:
            return ref
    raise SystemExit("no origin/main to compare with: pass --base")


def self_test() -> int:
    terms = parse_terms("# a comment\n\nAcme Widgets\n203.0.113.7\nre:\\$\\d+ per seat\n")
    assert [t.number for t in terms] == [3, 4, 5]
    assert scan_text("we met acme widgets today", "x", terms) == [Finding("x", 3)]
    assert scan_text("AcmeWidgetsInc and 1203.0.113.70", "x", terms) == []  # inside a longer word or number
    assert scan_text("at $40 per seat", "x", terms) == [Finding("x", 5)]
    diff = "\n".join(
        [
            "diff --git a/notes.md b/notes.md",
            "--- a/notes.md",
            "+++ b/notes.md",
            "@@ -3,0 +4,2 @@ heading",
            "+a harmless line",
            "+the server is 203.0.113.7",
            "@@ -9 +11 @@",
            "-Acme Widgets left",
            "+nobody left",
        ]
    )
    assert scan_diff(diff, terms) == [Finding("notes.md:5", 4)]  # a removed line isn't a finding
    assert str(Finding("notes.md:5", 4)) == "notes.md:5: matches line 4 of the private list"
    print("self-test passed")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--denylist", help="the private list's file")
    parser.add_argument("--base", help="compare from this commit (default: origin's default branch)")
    parser.add_argument("--head", default="HEAD", help="compare to this commit (default: HEAD)")
    parser.add_argument("--all", action="store_true", help="scan every tracked file, not a change")
    parser.add_argument("--self-test", action="store_true", help="check the scanner against a made-up list")
    args = parser.parse_args(argv)
    if args.self_test:
        return self_test()

    terms = load_terms(args.denylist)
    if terms is None:
        print(f"No private list (no --denylist, no {ENV_LIST}, no {SIBLING_LIST}): nothing checked.")
        return 0

    if args.all:
        found = scan_tree(terms)
    else:
        found = scan_range(args.base or default_base(), args.head, terms)
        # Text typed after the last commit (a pull request's, or work not yet committed).
        if args.head == "HEAD":
            found += scan_diff(git("diff", "--no-color", "--unified=0", "--no-ext-diff", "HEAD"), terms)
    for name, label in ENV_TEXTS.items():
        found += scan_text(os.environ.get(name, ""), label, terms)

    found = list(dict.fromkeys(found))
    if not found:
        print(f"Public content check passed ({len(terms)} terms).")
        return 0
    print("This change names something on the private list. A public repository can't carry it:")
    for f in found:
        print(f"  {f}")
    print(
        "Take it out (and out of the branch's history if it was committed: the branch is public too).\n"
        "The list is scripts/public-content-denylist.txt in the private app repository."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
