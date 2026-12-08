#!/usr/bin/env python3
"""When CI fails on the default branch, run it once more, then open the issue that gets it fixed.

A red default branch stops everything built on it: every pull request fails the same way, a release
stops at its checks, and the app can't be deployed. And a test that fails now and then does the same
for a night, for no reason in the change in front of it. ``.github/workflows/ci-alarm.yml`` runs this
each time a CI run on the default branch ends:

    python scripts/ci_alarm.py --repo OWNER/REPO --run RUN_ID

- **Failed, first attempt:** the failed jobs are started again, once. Nothing else.
- **Failed again:** it is broken, not unlucky. The one open issue labelled ``ci-red`` is opened or
  rewritten, with ``bug``, ``priority`` and ``agent-ready``, naming what failed and on which machines.
- **Passed on the second attempt:** what failed the first time is a test that fails now and then.
  Each gets an issue labelled ``flaky`` (``bug``, ``agent-ready``), or a comment on the one already
  open for it. More than a handful at once is the machine, not the tests: one issue, for a person.
- **Passed:** an open ``ci-red`` issue is closed.

``--dry-run`` prints what it would do and changes nothing (the workflow's "Run workflow" button does
that for any past run). The same script serves the app's repository, which calls the workflow.
Standard library and ``gh`` (``GH_TOKEN``); the log reader is ``release_report.py``'s.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_report  # noqa: E402  (beside this file; scripts/ is not a package)

RED_LABEL = "ci-red"
FLAKY_LABEL = "flaky"
RED = ("failure", "timed_out")
HANDFUL = 5  # more tests than this failing once and passing on the rerun is the machine, not the tests
NAMED = re.compile(r"^`([^`]+)`")
COUNTED = re.compile(r"^\d+\) ")  # Playwright numbers its failures: "1) file:line › title"


def decide(run: dict) -> str:
    """What a finished run asks for: ``rerun``, ``red``, ``flaky``, ``green`` or ``nothing``."""
    attempt, conclusion = int(run.get("run_attempt") or 1), run.get("conclusion")
    if conclusion in RED:
        return "rerun" if attempt == 1 else "red"
    if conclusion == "success":
        return "flaky" if attempt > 1 else "green"
    return "nothing"  # cancelled (a newer push took its place), skipped, still running


def subject(item: str) -> str:
    """What an issue about one failure is called, the same each time it happens: the test's id, or the
    start of an error line without the number its runner gave it."""
    named = NAMED.match(item)
    return named[1] if named else COUNTED.sub("", item)[:120]


def render_red(branch: str, sha: str, run_url: str, jobs: list[dict]) -> str:
    lines = [
        f"CI failed on `{branch}` at `{sha[:7]}`, and failed again when the failed jobs were run a second "
        "time. So this is not a test that fails now and then: the branch is broken, and every pull "
        "request built on it fails the same way until it is fixed.",
        "",
        "## What failed",
        "",
    ]
    lines += [f"- {item} ({', '.join(machines)})" for item, machines in release_report.by_test(jobs)]
    lines += [
        "",
        "## Done means",
        "",
        "- CI passes on the default branch, with the cause fixed where it is wrong. No test is skipped "
        "or loosened to get there.",
        "- A pull request runs one machine. Where a failure above names another, start CI by hand on "
        "the branch to see it there (Actions → CI → Run workflow).",
        "",
        f"Run: {run_url}",
        "",
        "This issue is rewritten while the branch stays red, and closes by itself at the next green run.",
    ]
    return "\n".join(lines) + "\n"


def render_flaky(item: str, machines: list[str], sha: str, run_url: str) -> str:
    return "\n".join([
        f"{COUNTED.sub('', item)} failed on the default branch at `{sha[:7]}`, on {' and '.join(machines)}, "
        "and passed when the same commit was run again. Nothing changed between the two, so the test, or "
        "what it tests, depends on something that varies: timing, order, the machine.",
        "",
        "## Done means",
        "",
        "- The cause is named in the pull request.",
        "- The fix is in the code or in what the test waits for: not a longer timeout, a retry or a "
        "skipped test.",
        "- The test passes run many times over (pytest: `--count` or a loop; Playwright: "
        "`--repeat-each 20`).",
        "",
        f"Run: {run_url} (the first attempt has the failure)",
        "",
        "Each time it happens again while this is open, a comment is added here.",
    ]) + "\n"


def render_many(found: list[tuple[str, list[str]]], sha: str, run_url: str) -> str:
    lines = [
        f"{len(found)} tests failed on the default branch at `{sha[:7]}` and all passed when the same "
        "commit was run again. That many at once points at the machine or a service the run depends "
        "on, not at the tests. Listed for the record; nothing here is asked of an agent.",
        "",
    ]
    lines += [f"- {item} ({', '.join(machines)})" for item, machines in found[:release_report.MOST]]
    lines += ["", f"Run: {run_url} (the first attempt has the failures)"]
    return "\n".join(lines) + "\n"


def failed_jobs(repo: str, run: str, attempt: int) -> list[dict]:
    """One attempt's failed jobs, each with what its log names as failing."""
    listed = json.loads(release_report._gh(
        "api", "--paginate", "--slurp", f"repos/{repo}/actions/runs/{run}/attempts/{attempt}/jobs?per_page=100"))
    out = []
    for job in (job for page in listed for job in page["jobs"]):
        if job.get("conclusion") not in RED:
            continue
        try:
            log = release_report._gh("api", f"repos/{repo}/actions/jobs/{job['id']}/logs")
        except subprocess.CalledProcessError as err:
            # Say why: an issue that names no test is worth far less, and nothing else would show it.
            print(f"couldn't read the log of job {job['name']!r}: {(err.stderr or '').strip()[:300]}",
                  file=sys.stderr)
            log = ""
        print(f"DEBUG {job['name']!r}: {len(log)} chars, {log.count(chr(10))} lines, starts {log[:160]!r}", file=sys.stderr)
        import os, urllib.request, urllib.error
        print("DEBUG gh:", subprocess.run(["gh", "--version"], capture_output=True, text=True).stdout.splitlines()[0], file=sys.stderr)
        r = subprocess.run(["gh", "api", "-i", f"repos/{repo}/actions/jobs/{job['id']}/logs"], capture_output=True, text=True, encoding="utf-8")
        head = r.stdout[:3000]
        print("DEBUG gh -i rc", r.returncode, "stderr", r.stderr[:200].strip(), file=sys.stderr)
        for h in head.splitlines()[:25]:
            print("DEBUG hdr:", h.split("?")[0][:110], file=sys.stderr)
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k): return None
        req = urllib.request.Request(f"https://api.github.com/repos/{repo}/actions/jobs/{job['id']}/logs",
                                     headers={"Authorization": "Bearer " + os.environ.get("GH_TOKEN", ""), "Accept": "application/vnd.github+json"})
        try:
            urllib.request.build_opener(NoRedirect).open(req, timeout=30)
            print("DEBUG urllib: no redirect?", file=sys.stderr)
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location", "")
            print("DEBUG urllib status", e.code, "location host", loc.split("/")[2] if loc else None, file=sys.stderr)
            if loc:
                try:
                    body = urllib.request.urlopen(loc, timeout=60).read()
                    print("DEBUG fetched without auth:", len(body), "bytes", file=sys.stderr)
                except urllib.error.HTTPError as e2:
                    print("DEBUG fetch failed", e2.code, e2.read()[:200], file=sys.stderr)
        mid = [l for l in log.splitlines() if "FAILED" in l or "##[error]" in l][:3]
        print(f"DEBUG matching-ish lines: {mid!r}", file=sys.stderr)
        out.append({"name": job["name"], "failures": release_report.failures(log)})
    return out


def _issues(repo: str, label: str) -> list[dict]:
    return json.loads(release_report._gh("issue", "list", "-R", repo, "--label", label, "--state", "open",
                                         "--limit", "100", "--json", "number,title"))


def alarm(repo: str, run_id: str, dry_run: bool = False) -> int:
    gh = release_report._gh
    run = json.loads(gh("api", f"repos/{repo}/actions/runs/{run_id}"))
    attempt, sha, branch = int(run.get("run_attempt") or 1), run.get("head_sha", ""), run.get("head_branch", "")
    run_url = f"https://github.com/{repo}/actions/runs/{run_id}"
    what = decide(run)
    print(f"run {run_id}, attempt {attempt}, {run.get('conclusion')}: {what}")

    if what == "rerun":
        if dry_run:
            print("would run the failed jobs again")
        else:
            gh("run", "rerun", run_id, "-R", repo, "--failed")
        return 0

    red = _issues(repo, RED_LABEL)
    if what == "red":
        title = f"CI is failing on {branch}"
        body = render_red(branch, sha, run_url, failed_jobs(repo, run_id, attempt))
        if dry_run:
            print(f"would write the `{RED_LABEL}` issue:\n\n# {title}\n\n{body}")
        elif red:
            gh("issue", "edit", str(red[0]["number"]), "-R", repo, "--title", title, "--body", body)
        else:
            print(gh("issue", "create", "-R", repo, "--title", title, "--body", body,
                     "--label", f"{RED_LABEL},bug,priority,agent-ready").strip())
        return 0

    if what in ("green", "flaky") and red:
        if dry_run:
            print(f"would close #{red[0]['number']}")
        else:
            gh("issue", "close", str(red[0]["number"]), "-R", repo,
               "--comment", f"CI passes on `{branch}` again at `{sha[:7]}`: {run_url}")

    if what == "flaky":
        found = release_report.by_test([job for job in failed_jobs(repo, run_id, 1) if job["failures"]])
        if len(found) > HANDFUL:
            title = f"CI failed once and passed when run again: {len(found)} tests"
            body = render_many(found, sha, run_url)
            if dry_run:
                print(f"would open:\n\n# {title}\n\n{body}")
            else:
                print(gh("issue", "create", "-R", repo, "--title", title, "--body", body,
                         "--label", f"{FLAKY_LABEL},bug").strip())
            return 0
        known = _issues(repo, FLAKY_LABEL)
        for item, machines in found:
            name = subject(item)
            already = next((issue for issue in known if name in issue["title"]), None)
            if dry_run:
                print(f"would {'comment on #' + str(already['number']) if already else 'open an issue'} for {name}")
            elif already:
                gh("issue", "comment", str(already["number"]), "-R", repo, "--body",
                   f"Again at `{sha[:7]}` ({', '.join(machines)}): failed, then passed on the rerun. {run_url}")
            else:
                print(gh("issue", "create", "-R", repo, "--title", f"Fails now and then: {name}",
                         "--body", render_flaky(item, machines, sha, run_url),
                         "--label", f"{FLAKY_LABEL},bug,agent-ready").strip())
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    return alarm(args.repo, args.run, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
