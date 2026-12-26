#!/usr/bin/env python3
"""Choose the next release's version from what merged since the last one.

A patch by default. A minor when a pull request merged since the last ``v*`` tag is labelled
``enhancement`` or closes an issue labelled ``enhancement``. Never a major: that one is typed by hand
(``gh workflow run publish.yml -f version=X.0.0``).

    python scripts/next_version.py        # prints version=…, bump=…, because=… (one per line)

The Publish workflow runs it when no version was given (``.github/workflows/publish.yml``, the ``plan``
job). It needs the repository's history with its tags, and ``gh`` with a token (``GH_TOKEN``) to read the
labels. A pull request is found from its number at the end of the commit's subject, which is how a
squash merge names it; a commit without one counts for nothing, so a direct push never raises the bump.
A number that turns out to be an issue's (a piece's own commits end ``(#<its issue>)``, and a merge
commit brings them into the history) counts for nothing either. If the labels can't be read it fails,
and nothing is released, rather than guess.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys

MINOR_LABEL = "enhancement"
_RELEASE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
_QUERY_PART = """p{n}: pullRequest(number: {n}) {{
      number merged
      labels(first: 50) {{ nodes {{ name }} }}
      closingIssuesReferences(first: 20) {{ nodes {{ labels(first: 50) {{ nodes {{ name }} }} }} }}
    }}"""


def bump(version: str, kind: str) -> str:
    """``0.25.1`` → ``0.26.0`` for a minor, ``0.25.2`` for a patch."""
    match = _RELEASE.fullmatch(version)
    if not match:
        raise ValueError(f"not a release version: {version!r}")
    major, minor, patch = (int(part) for part in match.groups())
    if kind == "minor":
        return f"{major}.{minor + 1}.0"
    if kind == "patch":
        return f"{major}.{minor}.{patch + 1}"
    raise ValueError(f"not a bump this script makes: {kind!r}")


def pr_numbers(subjects: list[str]) -> list[int]:
    """The pull requests the commits came from, each once, in order: ``… (#281)`` at a subject's end (a
    squash merge), or ``Merge pull request #281 from …`` (a merge commit: the nightly batch's)."""
    found: dict[int, None] = {}
    for subject in subjects:
        match = re.search(r"\(#(\d+)\)\s*$", subject) or re.match(r"Merge pull request #(\d+) from ", subject)
        if match:
            found.setdefault(int(match.group(1)))
    return list(found)


def choose(pulls: list[dict]) -> tuple[str, list[int]]:
    """``("minor", [the pull requests that make it one])`` or ``("patch", [])``. Each pull request is
    ``{"number", "merged", "labels": [...], "closes": [[an issue's labels], ...]}``."""
    minor = [pull["number"] for pull in pulls if pull.get("merged") and (
        MINOR_LABEL in pull.get("labels", []) or any(MINOR_LABEL in labels for labels in pull.get("closes", [])))]
    return ("minor", minor) if minor else ("patch", [])


def _run(*argv: str) -> str:
    done = subprocess.run(argv, capture_output=True, text=True, check=False, encoding="utf-8")  # noqa: S603 — fixed argv
    if done.returncode != 0:
        raise SystemExit(f"error: {' '.join(argv[:3])}… failed: {done.stderr.strip()[-300:]}")
    return done.stdout


def last_release() -> str:
    """The newest ``vX.Y.Z`` tag this commit descends from, without the ``v``."""
    return _run("git", "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*").strip().removeprefix("v")


def _graphql(query: str) -> dict:
    """The ``repository`` part of a GraphQL answer. ``gh`` exits with an error when any field of the
    answer has one, and a number that is an issue's, not a pull request's, is such a field (``NOT_FOUND``,
    its value null): that answer is still read. Any other error fails, as ``_run`` does."""
    argv = ["gh", "api", "graphql", "-f", f"query={query}"]
    done = subprocess.run(argv, capture_output=True, text=True, check=False, encoding="utf-8")  # noqa: S603 — fixed argv
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        answer = {}
    errors = answer.get("errors") or []
    found = (answer.get("data") or {}).get("repository")
    only_missing = all(error.get("type") == "NOT_FOUND" for error in errors)
    if not isinstance(found, dict) or not only_missing or (done.returncode != 0 and not errors):
        said = "; ".join(str(error.get("message", "")) for error in errors) or done.stderr.strip()
        raise SystemExit(f"error: gh api graphql… failed: {said[-300:]}")
    return found


def read_pulls(repository: str, numbers: list[int]) -> list[dict]:
    owner, name = repository.split("/")
    pulls: list[dict] = []
    for start in range(0, len(numbers), 40):
        parts = "\n    ".join(_QUERY_PART.format(n=n) for n in numbers[start:start + 40])
        query = f'query {{\n  repository(owner: "{owner}", name: "{name}") {{\n    {parts}\n  }}\n}}'
        for pull in _graphql(query).values():
            if pull:  # an issue number, not a pull request, reads as null
                pulls.append({
                    "number": pull["number"], "merged": pull["merged"],
                    "labels": [label["name"] for label in pull["labels"]["nodes"]],
                    "closes": [[label["name"] for label in issue["labels"]["nodes"]]
                               for issue in pull["closingIssuesReferences"]["nodes"]],
                })
    return pulls


def main() -> int:
    last = last_release()
    subjects = _run("git", "log", "--format=%s", f"v{last}..HEAD").splitlines()
    repository = _run("gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner").strip()
    numbers = pr_numbers(subjects)
    kind, why = choose(read_pulls(repository, numbers)) if numbers else ("patch", [])
    because = (f"labelled {MINOR_LABEL}, or closing an issue that is: " + ", ".join(f"#{n}" for n in why)
               if why else f"no pull request since {last} is labelled {MINOR_LABEL} or closes an issue that is")
    print(f"version={bump(last, kind)}")
    print(f"bump={kind}")
    print(f"because={because}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
