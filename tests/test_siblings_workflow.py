"""The release's check of the app installs it with the versions the app's own CI pins (``siblings.yml``).

Before a release, ``siblings.yml`` runs the app's tests against this commit's wheel. It used to install
whatever versions of the app's dependencies were newest that minute, so the check could stop a release
over a dependency's release, with no change of ours. The app keeps a constraints file of its own
(``.github/ci-constraints.txt`` in its checkout, written by ``scripts/refresh_constraints.py`` here), and
the step that installs the app names it when the checkout has one.

Held here, on the workflow's text and by running the step's own script with a stand-in for ``python``
that writes down what it was asked: with the file, the app is installed with ``-c`` and pip's build is
given the file too; without it, as before; and either way this latris's wheel is installed with no
constraints, since what a new latris needs must be able to come in.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from ruamel.yaml import YAML

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "siblings.yml"
FILE = "app/.github/ci-constraints.txt"
PINNED = f'python -m pip install -c {FILE} -e "app[dev]"'
BARE = 'python -m pip install -e "app[dev]"'


def install_script(text: str | None = None) -> str:
    """The ``run`` of the one step of the ``app`` job that installs the app."""
    jobs = YAML(typ="safe").load(text if text is not None else WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    found = [str(step["run"]) for step in jobs["app"]["steps"] if '"app[dev]"' in str(step.get("run", ""))]
    assert len(found) == 1, "one step of the `app` job installs the app"
    return found[0]


def problems(script: str) -> list[str]:
    out = []
    lines = [line.strip() for line in script.splitlines()]
    if f"if [ -f {FILE} ]; then" not in lines:
        out.append(f"the step doesn't ask whether the app's checkout has `{FILE}`")
    pinned = [line for line in lines if line.endswith(PINNED)]
    if len(pinned) != 1:
        out.append(f"the app isn't installed with its constraints file (`{PINNED}`)")
    elif not pinned[0].startswith(f'PIP_BUILD_CONSTRAINT="$PWD/{FILE}" '):
        out.append("pip's build of the app isn't given the constraints file (PIP_BUILD_CONSTRAINT on that line)")
    if BARE not in lines:
        out.append("an app checkout with no constraints file is no longer installed at all")
    for line in lines:
        if "pip install" in line and "wheel/latris-" in line and ("-c " in line or "CONSTRAINT" in line):
            out.append(f"this latris's wheel is installed under constraints (`{line}`)")
    if "PIP_CONSTRAINT" in script or "export PIP_BUILD_CONSTRAINT" in script:
        out.append("the constraints are set for the whole step, so they reach the wheel's installs")
    return out


def test_the_app_is_installed_with_its_own_constraints_file_when_it_has_one() -> None:
    assert problems(install_script()) == []


def test_each_part_taken_away_is_caught() -> None:
    script = install_script()
    for change, word in (
        (script.replace(f"-c {FILE} ", ""), "isn't installed with its constraints file"),
        (script.replace(f'PIP_BUILD_CONSTRAINT="$PWD/{FILE}" ', ""), "pip's build"),
        (script.replace(f"if [ -f {FILE} ]; then", "if true; then"), "doesn't ask whether"),
        (script.replace(f"            {BARE}\n".lstrip(), ""), "no longer installed at all"),
        (script.replace("pip install --force-reinstall", f"pip install -c {FILE} --force-reinstall"),
         "wheel is installed under constraints"),
        (script.replace("if [ -f", f'export PIP_BUILD_CONSTRAINT="$PWD/{FILE}"\nif [ -f'), "for the whole step"),
    ):
        assert change != script, word
        assert any(word in p for p in problems(change)), word


def _run(tmp_path: Path, *, with_file: bool) -> list[tuple[str, str]]:
    """Run the step's script where ``python`` only writes down its build constraint and its arguments."""
    (tmp_path / "app" / ".github").mkdir(parents=True)
    (tmp_path / "app" / "backend-version.txt").write_text("1.2.3\n", encoding="utf-8")
    if with_file:
        (tmp_path / FILE).write_text("numpy==2.5.5\n", encoding="utf-8")
    (tmp_path / "wheel").mkdir()
    (tmp_path / "wheel" / "latris-1.2.3-py3-none-any.whl").write_bytes(b"")
    stand_in = tmp_path / "bin" / "python"
    stand_in.parent.mkdir()
    stand_in.write_text('#!/bin/sh\nprintf \'%s|%s\\n\' "${PIP_BUILD_CONSTRAINT-}" "$*" >> "$CALLS"\n', encoding="utf-8")
    stand_in.chmod(0o755)
    calls, summary = tmp_path / "calls.txt", tmp_path / "summary.md"
    env = {key: value for key, value in os.environ.items() if not key.startswith("PIP_")}
    env.update(PATH=f"{stand_in.parent}{os.pathsep}{env['PATH']}", CALLS=str(calls),
               GITHUB_STEP_SUMMARY=str(summary), GITHUB_SHA="0" * 40)
    # As Actions runs a step: bash, stopping at the first failure.
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", install_script()], cwd=tmp_path, env=env,
                          capture_output=True, text=True, encoding="utf-8", check=False)
    assert done.returncode == 0, done.stderr
    said = summary.read_text(encoding="utf-8")
    assert ("the versions its own CI pins" in said) is with_file
    assert ("no .github/ci-constraints.txt" in said) is not with_file
    return [tuple(line.split("|", 1)) for line in calls.read_text(encoding="utf-8").splitlines()]  # type: ignore[misc]


needs_bash = pytest.mark.skipif(sys.platform == "win32" or shutil.which("bash") is None,
                                reason="the step is a bash script, and the job runs on Linux")


@needs_bash
def test_with_the_file_the_app_and_its_build_are_held_to_it_and_the_wheel_is_not(tmp_path: Path) -> None:
    calls = _run(tmp_path, with_file=True)
    installs = [(build, args) for build, args in calls if args.startswith("-m pip install")]
    assert installs[0] == (str(tmp_path / FILE), f"-m pip install -c {FILE} -e app[dev]")
    assert [args for _, args in installs[1:]] == [
        "-m pip install wheel/latris-1.2.3-py3-none-any.whl[server,data]",
        "-m pip install --force-reinstall --no-deps wheel/latris-1.2.3-py3-none-any.whl",
    ]
    assert all(build == "" for build, _ in calls[1:])  # nothing after the app's install reads the file


@needs_bash
def test_without_the_file_everything_is_installed_as_it_was(tmp_path: Path) -> None:
    calls = _run(tmp_path, with_file=False)
    assert [args for _, args in calls if args.startswith("-m pip install")] == [
        "-m pip install -e app[dev]",
        "-m pip install wheel/latris-1.2.3-py3-none-any.whl[server,data]",
        "-m pip install --force-reinstall --no-deps wheel/latris-1.2.3-py3-none-any.whl",
    ]
    assert all(build == "" for build, _ in calls)
