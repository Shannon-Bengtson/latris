#!/usr/bin/env python3
"""The nightly rehearsal: do the open pull requests work together?

Each pull request is tested alone, so several can each be green and still clash once they are all
merged. ``.github/workflows/rehearsal.yml`` runs this each night:

    python scripts/rehearsal.py combine --out result.json   # merge them into one throwaway commit
    python scripts/rehearsal.py report --result result.json --tests passed --run-url URL

``combine`` starts from the default branch and merges every open pull request from this repository's
own branches, oldest first. One that conflicts is left out and named, with the files it conflicts in.
A pull request from a fork, one labelled ``hold``, and a release's own branches are not taken. It
leaves the combination checked out; the workflow runs the tests on it and pushes it to the throwaway
branch ``rehearsal/nightly`` (for the sibling check). ``report`` rewrites the one issue labelled
``rehearsal`` with what was combined, what conflicted and how the tests went.

Nothing is merged anywhere a person works: it is a rehearsal, and the order to merge in is still the
founder's. Standard library, ``git`` and ``gh`` (``GH_TOKEN``).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

LABEL = "rehearsal"
BRANCH = "rehearsal/nightly"
SET_MARK = "<!-- rehearsal set {digest} -->"
NOT_TAKEN_PREFIXES = ("rehearsal/", "latris-", "release/")


def taken(pulls: list[dict]) -> list[dict]:
    """The pull requests a rehearsal combines, oldest first: open ones from this repository's own
    branches, not labelled ``hold``, and not a release's or a rehearsal's own branch."""
    chosen = [
        pull for pull in pulls
        if not pull.get("isCrossRepository")
        and not any(label["name"] == "hold" for label in pull.get("labels", []))
        and not pull["headRefName"].startswith(NOT_TAKEN_PREFIXES)
    ]
    return sorted(chosen, key=lambda pull: pull["number"])


def set_digest(base: str, pulls: list[dict]) -> str:
    """Names the exact set rehearsed: the base commit and each pull request's head commit."""
    text = base + "".join(f"\n{pull['number']}:{pull['headRefOid']}" for pull in pulls)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def render(result: dict, *, tests: str, siblings: str, run_url: str) -> str:
    """The rehearsal issue's body."""
    merged, conflicted = result["merged"], result["conflicted"]
    lines = [f"The open pull requests, merged together on top of `{result['base'][:7]}` and tested as one.", ""]
    if not merged and not conflicted:
        lines += ["No pull request was open to rehearse.", ""]
    if merged:
        verdict = {"passed": "**The tests pass on the combination.**",
                   "failed": "**The tests fail on the combination.** Each may pass alone; see the run for which tests.",
                   "skipped": "The tests were not run."}.get(tests, f"The tests ended as `{tests}`.")
        lines += [verdict, ""]
        if siblings not in ("", "skipped"):
            lines += [{"passed": "The app and the examples work against the combination.",
                       "failed": "**The app or the examples fail against the combination** (the sibling check).",
                       "unpushable": "The app and the examples were not tried against it: a pull request in the "
                                     "set changes a workflow file, which this job may not push to its branch."}
                      .get(siblings, f"The sibling check ended as `{siblings}`."), ""]
        lines += ["Combined, in this order:", ""]
        lines += [f"- #{pull['number']} {pull['title']}" for pull in merged]
        lines.append("")
    if conflicted:
        lines += ["**Left out, because they conflict with the ones above** (merge the others first, then these "
                  "need bringing up to date):", ""]
        for pull in conflicted:
            files = ", ".join(f"`{name}`" for name in pull["files"][:6]) or "files git didn't name"
            lines.append(f"- #{pull['number']} {pull['title']}: conflicts in {files}")
        lines.append("")
    if result.get("not_taken"):
        lines += ["Not rehearsed: " + ", ".join(f"#{n}" for n in result["not_taken"])
                  + " (labelled `hold`, from a fork, or a release's own branch).", ""]
    lines += [f"Run: {run_url}", "", "Nothing was merged. This issue is rewritten each night.", "",
              SET_MARK.format(digest=result["digest"])]
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------------


def _run(*argv: str, check: bool = True, cwd: str | None = None) -> subprocess.CompletedProcess:
    done = subprocess.run(argv, capture_output=True, text=True, check=False, cwd=cwd)  # noqa: S603 — fixed argv
    if check and done.returncode != 0:
        raise SystemExit(f"error: {' '.join(argv[:4])} failed: {done.stderr.strip()[-400:]}")
    return done


def merge_all(pulls: list[dict], cwd: str | None = None) -> tuple[list[dict], list[dict]]:
    """Merge each pull request's head (already fetched as ``refs/rehearsal/<number>``) into the checked-out
    commit, in order. Returns the ones merged and the ones left out with the files they conflict in."""
    merged, conflicted = [], []
    for pull in pulls:
        done = _run("git", "merge", "--no-ff", "--no-edit", "-m", f"Rehearsal: #{pull['number']}",
                    f"refs/rehearsal/{pull['number']}", check=False, cwd=cwd)
        if done.returncode == 0:
            merged.append(pull)
            continue
        files = _run("git", "diff", "--name-only", "--diff-filter=U", check=False, cwd=cwd).stdout.split()
        _run("git", "merge", "--abort", check=False, cwd=cwd)
        conflicted.append({**pull, "files": files})
    return merged, conflicted


def combine(out: Path) -> int:
    pulls = json.loads(_run("gh", "pr", "list", "--state", "open", "--limit", "100", "--json",
                            "number,title,headRefName,headRefOid,isCrossRepository,labels").stdout)
    chosen = taken(pulls)
    base = _run("git", "rev-parse", "HEAD").stdout.strip()
    digest = set_digest(base, chosen)
    issue = json.loads(_run("gh", "issue", "list", "--label", LABEL, "--state", "open", "--limit", "1",
                            "--json", "number,body").stdout)
    unchanged = bool(issue) and SET_MARK.format(digest=digest) in (issue[0].get("body") or "")
    merged: list[dict] = []
    conflicted: list[dict] = []
    if not unchanged:
        _run("git", "config", "user.name", "github-actions[bot]")
        _run("git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
        for pull in chosen:
            _run("git", "fetch", "-q", "origin", f"+refs/pull/{pull['number']}/head:refs/rehearsal/{pull['number']}")
        merged, conflicted = merge_all(chosen)
    keep = ("number", "title", "files")
    result = {
        "base": base, "digest": digest, "unchanged": unchanged,
        "merged": [{k: v for k, v in pull.items() if k in keep} for pull in merged],
        "conflicted": [{k: v for k, v in pull.items() if k in keep} for pull in conflicted],
        "not_taken": sorted(pull["number"] for pull in pulls if pull not in chosen),
    }
    out.write_text(json.dumps(result), encoding="utf-8")
    print(f"unchanged={str(unchanged).lower()}")
    print(f"merged={len(merged)}")
    print(f"conflicted={len(conflicted)}")
    return 0


def report(result_file: Path, tests: str, siblings: str, run_url: str) -> int:
    result = json.loads(result_file.read_text(encoding="utf-8"))
    body = render(result, tests=tests, siblings=siblings, run_url=run_url)
    issue = json.loads(_run("gh", "issue", "list", "--label", LABEL, "--state", "open", "--limit", "1",
                            "--json", "number").stdout)
    if issue:
        _run("gh", "issue", "edit", str(issue[0]["number"]), "--body", body)
    else:
        _run("gh", "issue", "create", "--title", "Rehearsal: the open pull requests merged together",
             "--label", LABEL, "--body", body)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("combine")
    one.add_argument("--out", type=Path, required=True)
    two = commands.add_parser("report")
    two.add_argument("--result", type=Path, required=True)
    two.add_argument("--tests", default="skipped")
    two.add_argument("--siblings", default="")
    two.add_argument("--run-url", default="")
    args = parser.parse_args()
    if args.command == "combine":
        return combine(args.out)
    return report(args.result, args.tests, args.siblings, args.run_url)


if __name__ == "__main__":
    sys.exit(main())
