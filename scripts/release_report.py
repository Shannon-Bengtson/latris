#!/usr/bin/env python3
"""When a release fails, open the issue that gets it fixed.

Publish (``.github/workflows/publish.yml``) checks a release before anything is published: the full
test matrix on the commit, then the app's tests and the examples' build against it. A failure there
publishes nothing, and until this script nothing asked anyone to fix it. Publish's last job runs:

    python scripts/release_report.py --repo OWNER/latris --run RUN_ID --version X.Y.Z

It reads the run's failed jobs and their logs, and:

- for the library's own tests, opens (or rewrites) the one open issue here labelled ``release-failed``,
  with ``bug``, ``priority`` and ``agent-ready``, naming the tests that failed and on which machines.
  The issue records the commit in a line a script reads (``commit_mark``), and while it is open a run
  that chose to release by itself doesn't try that commit again (``scripts/publish_repeat.py``);
- for the app or the examples, sends the app's repository a ``latris-release-failed`` event, and that
  repository opens its own issue. What failed there is not written here: this repository is public;
- for a failure of the first job, which decides whether to release and which version (so before any
  check), opens the issue here like the library's: every later run stops the same way until it is fixed;
- for a failure after the checks (the upload, the follow-up requests), opens the issue here with
  ``priority`` and without ``agent-ready``: that takes an account or a release, which an agent has not.

The scheduled backlog agents take ``priority`` issues first, so the fix is in the nightly batch by
the next morning. Standard library and ``gh`` (``GH_TOKEN``; ``DISPATCH_TOKEN`` for the app's event).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

LABEL = "release-failed"
APP = "Shannon-Bengtson/latris-app"
EVENT = "latris-release-failed"
MOST = 40  # failures listed for one job; the run has the rest

ANSI = re.compile(r"\x1b\[[0-9;]*m")
STAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ")
TEST = re.compile(r"^(?:FAILED|ERROR) (\S+)(?: - (.*))?$")
ERROR = re.compile(r"^##\[error\](.*)$")
NOT_A_CAUSE = re.compile(r"^Process completed with exit code \d+\.$")
MATRIX = re.compile(r"tests \((\S+?)(?:-latest)?, py(\S+)\)")
# The commit a library issue was written for, as ``scripts/publish_repeat.py`` reads it. Only a whole
# commit id counts: the text above it gives seven characters for a person.
COMMIT = re.compile(r"^<!-- release-failed-commit: ([0-9a-f]{40}) -->$", re.M)


def commit_mark(sha: str) -> str:
    """The line that records which commit failed its checks, or nothing when the id isn't a whole one."""
    mark = f"<!-- release-failed-commit: {sha} -->"
    return mark if COMMIT.match(mark) else ""


def failed_commit(body: str) -> str:
    """The commit an issue's text says failed its checks; empty when it records none."""
    found = COMMIT.search(body.replace("\r\n", "\n"))
    return found[1] if found else ""


def failures(log: str) -> list[str]:
    """What a failed job's log names as failing: pytest's ``FAILED test - why`` lines, and the lines
    GitHub marks as errors (a type error, a build error), without the one that only gives the exit
    code. In the order they came, each once."""
    found: list[str] = []
    for raw in log.splitlines():
        line = STAMP.sub("", ANSI.sub("", raw)).rstrip()
        test, error = TEST.match(line), ERROR.match(line)
        if test:
            item = f"`{test[1]}`" + (f": {test[2][:200]}" if test[2] else "")
        elif error and not NOT_A_CAUSE.match(error[1].strip()):
            item = error[1].strip()[:300]
        else:
            continue
        if item not in found:
            found.append(item)
    return found


def side(job: str) -> str:
    """Whose fault a failed job points at: ``start`` (the job that decides whether to release, before any
    check), ``library`` (the tests on this commit), ``app`` or ``examples`` (the sibling check), or
    ``after`` (the upload and what follows it)."""
    if job.startswith("whether to release"):
        return "start"
    if "latris-app against" in job:
        return "app"
    if "latris-examples against" in job:
        return "examples"
    if job.startswith("the tests on this commit"):
        return "library"
    return "after"


def by_test(jobs: list[dict]) -> list[tuple[str, list[str]]]:
    """The library's failures, each with the machines it failed on: a test that fails only on Windows
    or only on one Python is a different fault from one that fails everywhere."""
    where: dict[str, list[str]] = {}
    for job in jobs:
        machine = MATRIX.search(job["name"])
        name = f"{machine[1]} {machine[2]}" if machine else job["name"].split(" / ")[-1]
        for item in job["failures"][:MOST] or ["(the log names no failing test; see the run)"]:
            where.setdefault(item, []).append(name)
    return list(where.items())


def render_library(version: str, run_url: str, sha: str, jobs: list[dict], elsewhere: list[str]) -> str:
    lines = [
        f"Publish stopped before releasing {version}: the tests failed on the commit it checked "
        f"(`{sha[:7]}`). Nothing was published.",
        "",
        "## What failed",
        "",
    ]
    lines += [f"- {item} ({', '.join(machines)})" for item, machines in by_test(jobs)]
    if elsewhere:
        lines += ["", "Also failing in the same run: " + ", ".join(elsewhere)
                  + ". That is followed in the app's repository."]
    lines += [
        "",
        "## Done means",
        "",
        "- Each test above passes on the machines named, with the cause fixed: in the library where "
        "the library is wrong, in the test where the test assumed one machine. No test is skipped "
        "or loosened to get there.",
        "- A pull request runs one machine. The others run when CI is started by hand on the "
        "branch (Actions → CI → Run workflow), each week, and in the next release.",
        "",
        f"Run: {run_url}",
        "",
        "This issue is rewritten if the next release fails the same way, and closes with the fix.",
    ]
    if commit_mark(sha):
        lines += [
            "",
            "While this issue is open, Publish doesn't try this commit again by itself: its morning "
            "and evening runs stop at their first job and say so. A new commit on `main` is tried as "
            "usual. If the failure wasn't the commit's fault (a server that was down), try the same "
            "commit again with `gh workflow run publish.yml -f anyway=true`, or with a version.",
            "",
            commit_mark(sha),
        ]
    return "\n".join(lines) + "\n"


def render_start(run_url: str, jobs: list[dict]) -> str:
    lines = [
        "Publish stopped in its first job, which decides whether to release and which version. Nothing "
        "was tested or published, and every run stops the same way until this is fixed, so nothing "
        "merged since the last release reaches anyone.",
        "",
        "## What failed",
        "",
    ]
    for job in jobs:
        lines.append(f"- **{job['name']}**")
        lines += [f"  - {item}" for item in job["failures"][:MOST] or ["(the log names no error; see the run)"]]
    lines += [
        "",
        "## Done when",
        "",
        "The cause is fixed with a test that would have caught it (the job runs "
        "`scripts/next_version.py`; its tests are `tests/test_next_version.py`). If the log shows GitHub "
        "refusing a call that would pass when tried again, say so here and change nothing: the next "
        "run is the retry. An agent never starts a release.",
        "",
        f"Run: {run_url}",
    ]
    return "\n".join(lines) + "\n"


def render_after(version: str, run_url: str, jobs: list[dict]) -> str:
    lines = [
        f"Publish passed its checks for {version} and then failed. The release may be half done: "
        "a version commit and tag pushed without the upload, or an upload without the follow-up "
        "pull requests.",
        "",
        "## What failed",
        "",
    ]
    for job in jobs:
        lines.append(f"- **{job['name']}**")
        lines += [f"  - {item}" for item in job["failures"][:MOST]]
    lines += [
        "",
        "This needs the founder: finishing it takes the package index or a sibling repository's "
        "token. The run's summary says how to finish each part.",
        "",
        f"Run: {run_url}",
    ]
    return "\n".join(lines) + "\n"


def payload(version: str, run_url: str, sha: str, jobs: list[dict]) -> dict:
    """The event the app's repository turns into its own issue."""
    return {
        "event_type": EVENT,
        "client_payload": {
            "version": version, "run_url": run_url, "sha": sha,
            "failed": [{"side": job["side"], "failures": job["failures"][:MOST]} for job in jobs],
        },
    }


def _gh(*argv: str, token: str | None = None, stdin: str | None = None) -> str:
    env = {**os.environ, **({"GH_TOKEN": token} if token else {})}
    return subprocess.run(["gh", *argv], check=True, capture_output=True, text=True, encoding="utf-8",
                          env=env, input=stdin).stdout


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: ANN002, ANN003, ANN201
        return None


def job_log(repo: str, job: int | str) -> str:
    """A job's log, asked of the API directly and not through ``gh``: a log has colour codes in it, and
    ``gh api`` from 2.106 on prints nothing for a response that contains them. The API answers with
    a signed address on another host; the token is sent to the API only, never on to that address."""
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or _gh("auth", "token").strip()
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    ask = urllib.request.Request(f"{api}/repos/{repo}/actions/jobs/{job}/logs",
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(ask, timeout=60) as reply:
            return reply.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        where = err.headers.get("Location") if err.code in (301, 302, 303, 307, 308) else None
        if not where:
            raise
    with urllib.request.urlopen(where, timeout=120) as reply:  # noqa: S310  (the address GitHub gave)
        return reply.read().decode("utf-8", "replace")


def log_or_nothing(repo: str, job: dict) -> str:
    """The job's log, or nothing when it can't be read. Says why on stderr: an issue that names no
    test is worth far less, and nothing else would show the reason."""
    try:
        log = job_log(repo, job["id"])
    except (OSError, subprocess.CalledProcessError) as err:
        print(f"couldn't read the log of job {job['name']!r}: {str(err)[:300]}", file=sys.stderr)
        return ""
    if not log.strip():
        print(f"the log of job {job['name']!r} came back empty", file=sys.stderr)
    return log


def failed_jobs(repo: str, run: str) -> list[dict]:
    """The run's failed jobs, each with what its log names as failing."""
    listed = json.loads(_gh("api", "--paginate", "--slurp", f"repos/{repo}/actions/runs/{run}/jobs?per_page=100"))
    out = []
    for job in (job for page in listed for job in page["jobs"]):
        if job.get("conclusion") != "failure":
            continue
        log = log_or_nothing(repo, job)
        out.append({"name": job["name"], "side": side(job["name"]), "failures": failures(log)})
    return out


def write_issue(repo: str, title: str, body: str, labels: list[str]) -> None:
    """Rewrite the open ``release-failed`` issue, or open one."""
    found = json.loads(_gh("issue", "list", "-R", repo, "--label", LABEL, "--state", "open", "--limit", "1",
                           "--json", "number"))
    if found:
        _gh("issue", "edit", str(found[0]["number"]), "-R", repo, "--title", title, "--body", body,
            "--add-label", ",".join(labels))
        print(f"rewrote #{found[0]['number']}")
    else:
        print(_gh("issue", "create", "-R", repo, "--title", title, "--body", body,
                  "--label", ",".join(labels)).strip())


def report(repo: str, run: str, version: str, sha: str) -> int:
    run_url = f"https://github.com/{repo}/actions/runs/{run}"
    jobs = failed_jobs(repo, run)
    if not jobs:
        print("no failed job in this run; nothing to report")
        return 0
    library = [job for job in jobs if job["side"] == "library"]
    siblings = [job for job in jobs if job["side"] in ("app", "examples")]
    after = [job for job in jobs if job["side"] == "after"]
    start = [job for job in jobs if job["side"] == "start"]
    failed = 0
    if library:
        elsewhere = sorted({"the app's tests" if job["side"] == "app" else "the examples' build" for job in siblings})
        write_issue(repo, f"The release of {version} stopped: tests fail on the commit",
                    render_library(version, run_url, sha, library, elsewhere),
                    [LABEL, "bug", "priority", "agent-ready"])
    elif start:
        write_issue(repo, "The release stopped before its checks: Publish couldn't decide what to release",
                    render_start(run_url, start), [LABEL, "bug", "priority", "agent-ready"])
    elif after:
        write_issue(repo, f"The release of {version} failed after its checks",
                    render_after(version, run_url, after), [LABEL, "bug", "priority"])
    if siblings:
        token = os.environ.get("DISPATCH_TOKEN", "")
        if not token:
            print("::error::DISPATCH_TOKEN isn't set, so the app's repository wasn't told the release failed there.")
            failed = 1
        else:
            _gh("api", "-X", "POST", f"repos/{APP}/dispatches", "--input", "-", token=token,
                stdin=json.dumps(payload(version, run_url, sha, siblings)))
            print("told the app's repository")
    return failed


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--version", default="the next version")
    ap.add_argument("--sha", default=os.environ.get("GITHUB_SHA", ""))
    args = ap.parse_args()
    return report(args.repo, args.run, args.version or "the next version", args.sha)


if __name__ == "__main__":
    sys.exit(main())
