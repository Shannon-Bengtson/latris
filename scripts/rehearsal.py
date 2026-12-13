#!/usr/bin/env python3
"""The nightly rehearsal: do the open pull requests work together?

Each pull request is tested alone, so several can each be green and still clash once they are all
merged. ``.github/workflows/rehearsal.yml`` runs this each night, in separate jobs:

    python scripts/rehearsal.py combine --out result.json      # merge them into one throwaway commit
    python scripts/rehearsal.py rebuild --result result.json   # the same merges again, on a fresh checkout
    python scripts/rehearsal.py report --result result.json --tests passed --run-url URL

``combine`` starts from the default branch and merges every open pull request from this repository's
own branches, oldest first. One that conflicts is left out and named, with the files it conflicts in.
A pull request from a fork, one labelled ``hold``, and a release's own branches are not taken. It
leaves the combination checked out and records each merged pull request's head commit. ``rebuild``
repeats exactly those merges from the record, so the job that runs the pull requests' code can be a
different one, with no write access, from the jobs that push and write the issue. ``report`` rewrites
the one issue labelled ``rehearsal`` with what was combined, what conflicted and how the tests went;
given ``--run`` (the rehearsal's run id), it reads the tests job's log with ``release_report.py`` and
names the tests that failed on the combination.

Nothing is merged anywhere a person works: it is a rehearsal, and the order to merge in is still the
founder's. Standard library, ``git`` and ``gh`` (``GH_TOKEN``).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

LABEL = "rehearsal"
BRANCH = "rehearsal/nightly"
SET_MARK = "<!-- rehearsal set {digest} -->"
NOT_TAKEN_PREFIXES = ("rehearsal/", "latris-", "release/")
MOST_PULLS = 1000  # more open pull requests than this and the rehearsal stops rather than rehearse a part
MOST_TESTS = 10  # failed tests the issue names; the run has the rest
TESTS_JOB = "the test suite on the combination"  # rehearsal.yml's name for the job that runs the suite

TESTS_SAY = {
    "passed": "**The tests pass on the combination.**",
    "failed": "**The tests fail on the combination.** Each may pass alone; see the run for which tests.",
    "skipped": "The tests were not run.",
}
TESTS_FAILED_SAY = "**The tests fail on the combination.** Each may pass alone. These failed:"
SIBLINGS_SAY = {
    "passed": "The app and the examples work against the combination.",
    "failed": "**The app or the examples fail against the combination** (the sibling check).",
    "unpushable": "The app and the examples were not tried against it: a pull request in the set changes a "
                  "workflow file, which this job may not push to its branch.",
    "unavailable": "The app and the examples were not tried against it: the sibling check didn't start or "
                   "didn't finish. That says nothing about the pull requests.",
}
# A pull request's own check runs one machine; a release runs them all (ci.yml). The rehearsal runs them
# all too, so a test that fails only on Windows, macOS or an older Python is found before the merge.
MACHINES_SAY = {
    "passed": "They pass on every machine a release tests on (three operating systems, three Pythons).",
    "unpushable": "",  # the sibling line already says why nothing ran on the throwaway branch
    "unavailable": "The other machines a release tests on were not tried: that run didn't start or didn't "
                   "finish. That says nothing about the pull requests.",
}
MACHINE = re.compile(r"tests \(([a-z0-9.-]+), py([0-9.]+)\)")  # ci.yml's job names; anything else isn't quoted


def machines_line(machines: str, failed_on: str) -> str:
    """What the run on every machine found. ``failed_on`` is the failed jobs' names, as ci.yml names them."""
    if machines != "failed":
        return MACHINES_SAY.get(machines, f"The run on every machine ended as `{machines}`.")
    named = [f"{system.removesuffix('-latest')} with Python {python}" for system, python in MACHINE.findall(failed_on)]
    where = ", ".join(named) if named else "see the run for which"
    return ("**The tests fail on some of the machines a release tests on:** " + where + ". A pull request's own "
            "check runs one machine, so each can be green alone; a release would stop here.")


def _code(text: str) -> str:
    """Text from the pull requests' own code (a test's name, its failure) as a code span, so it can't
    mention anyone or link anywhere in the issue."""
    return "`" + " ".join(text.replace("`", "'").split()) + "`"


def failed_tests_lines(failed: list[str]) -> list[str]:
    """The failed tests as the issue lists them: the first ``MOST_TESTS``, each with the first line of
    its failure, then how many more. ``failed`` is ``release_report.failures``' items; only the tests
    among them (``FAILED``/``ERROR`` lines) are named."""
    tests = []
    for item in failed:
        found = re.match(r"^`(\S+)`(?:: (.*))?$", item)
        if found:
            tests.append(_code(found[1]) + (f": {_code(found[2])}" if found[2] else ""))
    lines = [f"- {test}" for test in tests[:MOST_TESTS]]
    if len(tests) > MOST_TESTS:
        lines.append(f"- and {len(tests) - MOST_TESTS} more; see the run.")
    return lines


def failed_tests(repo: str, run: str, job_name: str = TESTS_JOB) -> list[str]:
    """What the log of the run's tests job names as failing, read by ``release_report.py`` beside this
    script. Nothing when it can't be read (the issue then says to see the run); says why on stderr."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import release_report  # noqa: PLC0415 (only here: latris-app's rehearsal fetches this script alone)

        listed = json.loads(release_report._gh("api", "--paginate", "--slurp",
                                               f"repos/{repo}/actions/runs/{run}/jobs?per_page=100"))
        jobs = [job for page in listed for job in page["jobs"] if job["name"] == job_name]
        if not jobs:
            print(f"no job named {job_name!r} in run {run}", file=sys.stderr)
            return []
        return release_report.failures(release_report.log_or_nothing(repo, jobs[-1]))
    except (ImportError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as err:
        print(f"couldn't read which tests failed: {str(err)[:300]}", file=sys.stderr)
        return []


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


def render(result: dict, *, tests: str, siblings: str, run_url: str, machines: str = "", failed_on: str = "",
           failed: list[str] | None = None) -> str:
    """The rehearsal issue's body. ``failed`` is what the tests job's log names as failing
    (``release_report.failures``); the morning digest quotes the top of the issue, so the verdict and
    the first tests come first."""
    merged, conflicted = result["merged"], result["conflicted"]
    lines = [f"The open pull requests, merged together on top of `{result['base'][:7]}` and tested as one.", ""]
    if not merged and not conflicted:
        lines += ["No pull request was open to rehearse.", ""]
    if merged:
        named = failed_tests_lines(failed or []) if tests == "failed" else []
        if named:
            lines += [TESTS_FAILED_SAY, ""] + named + [""]
        else:
            lines += [TESTS_SAY.get(tests, f"The tests ended as `{tests}`."), ""]
        if machines not in ("", "skipped") and machines_line(machines, failed_on):
            lines += [machines_line(machines, failed_on), ""]
        if siblings not in ("", "skipped"):
            lines += [SIBLINGS_SAY.get(siblings, f"The sibling check ended as `{siblings}`."), ""]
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
    done = subprocess.run(argv, capture_output=True, text=True, check=False, cwd=cwd, encoding="utf-8")  # noqa: S603 — fixed argv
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
        names = _run("git", "diff", "--name-only", "-z", "--diff-filter=U", check=False, cwd=cwd).stdout
        _run("git", "merge", "--abort", check=False, cwd=cwd)
        conflicted.append({**pull, "files": [name for name in names.split("\0") if name]})
    return merged, conflicted


def _identity() -> None:
    _run("git", "config", "user.name", "github-actions[bot]")
    _run("git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")


def combine(out: Path) -> int:
    pulls = json.loads(_run("gh", "pr", "list", "--state", "open", "--limit", str(MOST_PULLS + 1), "--json",
                            "number,title,headRefName,headRefOid,isCrossRepository,labels").stdout)
    if len(pulls) > MOST_PULLS:
        raise SystemExit(f"error: more than {MOST_PULLS} open pull requests; not rehearsing a part of them")
    chosen = taken(pulls)
    base = _run("git", "rev-parse", "HEAD").stdout.strip()
    digest = set_digest(base, chosen)
    issue = json.loads(_run("gh", "issue", "list", "--label", LABEL, "--state", "open", "--limit", "1",
                            "--json", "number,body").stdout)
    unchanged = bool(issue) and SET_MARK.format(digest=digest) in (issue[0].get("body") or "")
    merged: list[dict] = []
    conflicted: list[dict] = []
    if not unchanged:
        _identity()
        for pull in chosen:
            _run("git", "fetch", "-q", "origin", f"+refs/pull/{pull['number']}/head:refs/rehearsal/{pull['number']}")
        merged, conflicted = merge_all(chosen)
    result = {
        "base": base, "digest": digest, "unchanged": unchanged,
        "merged": [{"number": p["number"], "title": p["title"], "head": p["headRefOid"]} for p in merged],
        "conflicted": [{"number": p["number"], "title": p["title"], "files": p["files"]} for p in conflicted],
        "not_taken": sorted(pull["number"] for pull in pulls if pull not in chosen),
    }
    out.write_text(json.dumps(result), encoding="utf-8")
    print(f"unchanged={str(unchanged).lower()}")
    print(f"merged={len(merged)}")
    print(f"conflicted={len(conflicted)}")
    print(f"result={json.dumps(result)}")  # one line: the record the other jobs work from
    return 0


def rebuild(result_file: Path) -> int:
    """The recorded merges again, on a fresh checkout of the same base."""
    result = json.loads(result_file.read_text(encoding="utf-8"))
    here = _run("git", "rev-parse", "HEAD").stdout.strip()
    if here != result["base"]:
        raise SystemExit(f"error: this checkout is at {here[:7]}, and the rehearsal started from {result['base'][:7]}")
    _identity()
    for pull in result["merged"]:
        _run("git", "fetch", "-q", "origin", pull["head"])
        _run("git", "update-ref", f"refs/rehearsal/{pull['number']}", pull["head"])
    merged, conflicted = merge_all(result["merged"])
    if conflicted:
        numbers = ", ".join(f"#{pull['number']}" for pull in conflicted)
        raise SystemExit(f"error: the recorded merges no longer apply: {numbers}")
    print(f"rebuilt {len(merged)} merges")
    return 0


def report(result_file: Path, tests: str, siblings: str, run_url: str, machines: str = "", failed_on: str = "",
           run: str = "", repo: str = "") -> int:
    result = json.loads(result_file.read_text(encoding="utf-8"))
    failed = failed_tests(repo, run) if tests == "failed" and run and repo else []
    body = render(result, tests=tests, siblings=siblings, run_url=run_url, machines=machines, failed_on=failed_on,
                  failed=failed)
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
    two = commands.add_parser("rebuild")
    two.add_argument("--result", type=Path, required=True)
    three = commands.add_parser("report")
    three.add_argument("--result", type=Path, required=True)
    three.add_argument("--tests", default="skipped")
    three.add_argument("--siblings", default="")
    three.add_argument("--machines", default="", help="how the run on every machine ended")
    three.add_argument("--failed-on", default="", help="the names of its jobs that failed")
    three.add_argument("--run-url", default="")
    three.add_argument("--run", default="", help="this run's id: the issue then names the tests that failed")
    three.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""), help="OWNER/NAME, for --run")
    args = parser.parse_args()
    if args.command == "combine":
        return combine(args.out)
    if args.command == "rebuild":
        return rebuild(args.result)
    return report(args.result, args.tests, args.siblings, args.run_url, args.machines, args.failed_on,
                  args.run, args.repo)


if __name__ == "__main__":
    sys.exit(main())
