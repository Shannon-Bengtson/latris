"""Test commits are never signed, and git does no housekeeping behind them (tests/conftest.py ``_hermetic_git_config``)."""

from __future__ import annotations

import subprocess
from pathlib import Path


def test_commits_skip_signing_even_where_git_config_asks_for_it(tmp_path: Path, git_identity) -> None:
    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", *args], cwd=tmp_path, capture_output=True, text=True, check=False, encoding="utf-8")

    git("init", "-q")
    # As a machine's global config might: sign every commit, with a signer that always fails.
    git("config", "commit.gpgsign", "true")
    git("config", "gpg.format", "openpgp")
    git("config", "gpg.program", "false")
    result = git("commit", "--allow-empty", "-q", "-m", "x")
    assert result.returncode == 0, result.stderr


def test_git_does_no_background_housekeeping(tmp_path: Path) -> None:
    """No gc or maintenance after a commit: a detached one could still be writing while a test copies the repo."""
    def get(key: str) -> str:
        return subprocess.run(["git", "config", "--get", key], cwd=tmp_path, capture_output=True, text=True,
                              check=False, encoding="utf-8").stdout.strip()

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    assert (get("gc.auto"), get("maintenance.auto")) == ("0", "false")
