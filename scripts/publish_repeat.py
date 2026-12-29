#!/usr/bin/env python3
"""Whether Publish would only repeat a release that already failed its checks.

Publish is started several times a day. While ``main`` holds a commit whose tests fail, every start
used to run the whole matrix again, fail the same way and send another "run failed" email, although
the ``release-failed`` issue said what was wrong after the first. The ``plan`` job of
``.github/workflows/publish.yml`` asks this before it chooses a version:

    python scripts/publish_repeat.py --repo OWNER/latris --sha COMMIT [--version X.Y.Z] [--anyway true]

It prints one line when the run should stop, and nothing when it should go on:

- it stops when the run chose to release by itself (no version, no ``anyway``) and an open issue
  labelled ``release-failed`` records this very commit (``release_report.commit_mark``, which only
  the issue for the library's own failed tests carries);
- it goes on for a new commit, for a closed issue, and for a run with a version or ``anyway``: that
  is how a failure that wasn't the commit's fault is tried again;
- it goes on when the issues can't be read. Not knowing is never a reason not to release.

It always exits 0. Standard library and ``gh`` (``GH_TOKEN``).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_report  # noqa: E402  (beside this file; scripts/ is not a package)


def open_issues(repo: str) -> list[dict]:
    """The open issues labelled ``release-failed``. There is one at most; all are read."""
    return json.loads(release_report._gh(
        "api", f"repos/{repo}/issues?labels={release_report.LABEL}&state=open&per_page=100"))


def repeat(repo: str, sha: str, version: str = "", anyway: bool = False,
           read: Callable[[str], list[dict]] = open_issues) -> str:
    """What to say in place of releasing, or nothing when the release should be tried."""
    if version or anyway or not sha:
        return ""
    try:
        issues = read(repo)
        for issue in issues:
            if "pull_request" in issue or issue.get("state", "open") != "open":
                continue
            if release_report.failed_commit(issue.get("body") or "") == sha:
                return (f"No release: this commit already failed its checks; see #{issue['number']}. "
                        f"A new commit on main is tried as usual; to try `{sha[:7]}` again, run with "
                        "`-f anyway=true` or a version.")
    except Exception as err:  # noqa: BLE001  (whatever went wrong reading, the release goes on)
        print(f"couldn't read the open {release_report.LABEL} issues, so the release is tried: "
              f"{str(err)[:300]}", file=sys.stderr)
    return ""


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--version", default="")
    ap.add_argument("--anyway", default="false", help="`true` when the run was started with `anyway`")
    args = ap.parse_args()
    said = repeat(args.repo, args.sha, args.version.strip(), args.anyway.strip().lower() == "true")
    if said:
        print(said)
    return 0


if __name__ == "__main__":
    sys.exit(main())
