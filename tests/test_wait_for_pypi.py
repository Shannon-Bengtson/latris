"""Waiting until pip can install a release (``scripts/wait_for_pypi.py``), before Publish asks the
sibling repos for their follow-ups: it goes on as soon as pip finds the version, and gives up after
its tries when pip never does. Hermetic: pip and the clock are stand-ins."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "wait_for_pypi", Path(__file__).resolve().parents[1] / "scripts" / "wait_for_pypi.py")
assert _spec and _spec.loader
wfp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wfp)


class _Index:
    """pip's answers, one per try: the version appears on try ``appears_on`` (never, if None)."""

    def __init__(self, appears_on: int | None):
        self.appears_on = appears_on
        self.asked: list[tuple[str, str]] = []

    def __call__(self, package: str, version: str) -> bool:
        self.asked.append((package, version))
        return self.appears_on is not None and len(self.asked) >= self.appears_on


def test_a_version_pip_finds_goes_on_at_once():
    index, slept, said = _Index(1), [], []
    assert wfp.wait("0.31.0", probe=index, sleep=slept.append, say=said.append)
    assert index.asked == [("latris", "0.31.0")]
    assert slept == []
    assert said == ["pip finds latris 0.31.0 (try 1 of 80)."]


def test_a_version_the_index_shows_late_is_waited_for():
    """The lag seen on 0.30.0 and 0.31.0: the JSON page answered, pip's index not yet."""
    index, slept = _Index(5), []
    assert wfp.wait("0.31.0", probe=index, sleep=slept.append, say=lambda _: None, interval=15)
    assert len(index.asked) == 5
    assert slept == [15] * 4


def test_a_version_that_never_appears_gives_up_after_its_tries():
    index, slept, said = _Index(None), [], []
    assert not wfp.wait("9.9.9", probe=index, sleep=slept.append, say=said.append, tries=3, interval=30)
    assert len(index.asked) == 3
    assert slept == [30, 30]  # no pause after the last try
    assert said == ["pip didn't find latris 9.9.9 after 3 tries over 1 minutes."]


def test_the_default_limit_outlasts_the_lag_seen():
    """latris-site's six tries 30 seconds apart (about three minutes) weren't enough for 0.31.0."""
    assert (wfp.TRIES - 1) * wfp.INTERVAL >= 15 * 60


def test_pip_is_asked_with_no_cache_no_dependencies_and_utf8(monkeypatch: pytest.MonkeyPatch):
    seen: list[list[str]] = []

    def run(cmd, **kwargs):
        seen.append(cmd)
        assert kwargs.get("encoding") == "utf-8"  # TESTING.md → "Every machine"
        return subprocess.CompletedProcess(cmd, 0 if "latris==0.31.0" in cmd else 1, "", "")

    monkeypatch.setattr(wfp.subprocess, "run", run)
    assert wfp.pip_finds("latris", "0.31.0")
    assert not wfp.pip_finds("latris", "9.9.9")
    cmd = seen[0]
    assert cmd[1:4] == ["-m", "pip", "download"]
    for flag in ("--no-deps", "--no-cache-dir", "--only-binary=:all:"):
        assert flag in cmd


def test_the_command_line_exit_status(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(wfp, "pip_finds", lambda package, version: version == "0.31.0")
    monkeypatch.setattr(wfp.time, "sleep", lambda _: None)  # restored after the test
    assert wfp.main(["0.31.0"]) == 0
    assert wfp.main(["9.9.9", "--tries", "2", "--interval", "0"]) == 1
    with pytest.raises(SystemExit):
        wfp.main(["0.31.0", "--tries", "0"])
