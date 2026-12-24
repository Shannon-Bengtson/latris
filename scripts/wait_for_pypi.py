#!/usr/bin/env python3
"""Wait until pip itself can install a version of latris from PyPI.

PyPI's JSON page (``/pypi/latris/<version>/json``) can show a new release minutes before the package
index pip reads (``/simple/latris/``) does, so a sibling asked to follow a release as soon as the JSON
page answers can fail with "No matching distribution found". This asks pip: it downloads the version's
wheel (no dependencies, no cache), and tries again after a pause until it succeeds or the tries run out.

    python scripts/wait_for_pypi.py 0.32.0                        # 80 tries, 15 s apart: 20 minutes
    python scripts/wait_for_pypi.py 0.32.0 --tries 3 --interval 5

Exit status 0 once pip finds it, 1 when it never did. The Publish workflow's ``follow-ups`` job runs it
before it asks the sibling repos for their pull requests (``.github/workflows/publish.yml``).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable

TRIES = 80
INTERVAL = 15.0


def pip_finds(package: str, version: str) -> bool:
    """Whether pip, asking the index with no cache, can download ``package==version``'s wheel."""
    with tempfile.TemporaryDirectory() as dest:
        done = subprocess.run(
            [sys.executable, "-m", "pip", "download", "--no-deps", "--no-cache-dir",
             "--only-binary=:all:", "--disable-pip-version-check", "--quiet",
             "--dest", dest, f"{package}=={version}"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
    return done.returncode == 0


def wait(
    version: str,
    *,
    package: str = "latris",
    tries: int = TRIES,
    interval: float = INTERVAL,
    probe: Callable[[str, str], bool] | None = None,
    sleep: Callable[[float], None] | None = None,
    say: Callable[[str], None] = print,
) -> bool:
    """Ask ``probe`` (pip, by default) up to ``tries`` times, ``interval`` seconds apart; True as
    soon as it finds the version."""
    probe = probe or pip_finds
    sleep = sleep or time.sleep
    for attempt in range(1, tries + 1):
        if probe(package, version):
            say(f"pip finds {package} {version} (try {attempt} of {tries}).")
            return True
        if attempt < tries:
            sleep(interval)
    minutes = (tries - 1) * interval / 60
    say(f"pip didn't find {package} {version} after {tries} tries over {minutes:g} minutes.")
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("version")
    parser.add_argument("--package", default="latris")
    parser.add_argument("--tries", type=int, default=TRIES)
    parser.add_argument("--interval", type=float, default=INTERVAL, help="seconds between tries")
    args = parser.parse_args(argv)
    if args.tries < 1:
        parser.error("--tries must be at least 1")
    return 0 if wait(args.version, package=args.package, tries=args.tries, interval=args.interval) else 1


if __name__ == "__main__":
    sys.exit(main())
