"""A plain ``python -m pytest`` catches text read or written with no encoding named, as CI does.

CI sets ``PYTHONWARNDEFAULTENCODING=1``; ``tests/conftest.py`` starts a run without it again with it on
(TESTING.md -> "Every machine"). Each test here starts a pytest of its own with the switch taken out of
its environment, on ``encoding_probe.py``: one probe reads text with no encoding named, one names UTF-8.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import started_from_the_command_line

ROOT = Path(__file__).resolve().parents[1]
PROBE = "tests/encoding_probe.py"


def _environment_without_the_switch() -> dict[str, str]:
    """This run's environment, as a fresh shell would have it: no encoding switch, and nothing this run's
    pytest, xdist or coverage left for its own workers."""
    return {k: v for k, v in os.environ.items()
            if k not in ("PYTHONWARNDEFAULTENCODING", "_LATRIS_ENCODING_RESTART", "PYTEST_ADDOPTS")
            and not k.startswith(("PYTEST_XDIST", "PYTEST_CURRENT", "COV_CORE_"))}


def _run(*command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=ROOT, env=_environment_without_the_switch(), capture_output=True,
                          text=True, encoding="utf-8", timeout=300)


@pytest.mark.parametrize("workers", ["0", "2"])
def test_a_plain_run_fails_on_text_read_with_no_encoding_named(workers: str) -> None:
    done = _run(sys.executable, "-m", "pytest", "-n", workers, "-q", "-p", "no:cacheprovider", PROBE)
    out = done.stdout + done.stderr
    assert done.returncode == 1, out
    assert "EncodingWarning" in out, out
    assert "1 failed, 1 passed" in out, out


def test_a_run_inside_another_program_stops_and_says_what_to_set() -> None:
    script = f"import sys, pytest; sys.exit(pytest.main(['-n', '0', '-q', '-p', 'no:cacheprovider', {PROBE!r}]))"
    done = _run(sys.executable, "-c", script)
    out = done.stdout + done.stderr
    assert done.returncode == pytest.ExitCode.USAGE_ERROR, out
    assert "PYTHONWARNDEFAULTENCODING=1" in out, out
    assert "passed" not in out, out


def test_the_switch_set_by_hand_runs_as_it_is() -> None:
    script = f"import sys, pytest; sys.exit(pytest.main(['-n', '0', '-q', '-p', 'no:cacheprovider', {PROBE!r}]))"
    done = _run(sys.executable, "-X", "warn_default_encoding", "-c", script)
    out = done.stdout + done.stderr
    assert done.returncode == 1, out
    assert "1 failed, 1 passed" in out, out


@pytest.mark.parametrize(("argv0", "expected"), [
    ("/venv/bin/pytest", True),
    ("/venv/Scripts/pytest.exe", True),
    ("/venv/bin/py.test", True),
    ("/venv/lib/python3.13/site-packages/pytest/__main__.py", True),
    ("-c", False),
    ("/home/me/.pycharm/helpers/pycharm/_jb_pytest_runner.py", False),
    ("/venv/lib/python3.13/site-packages/xdist/__main__.py", False),
])
def test_only_a_command_line_run_is_started_again(argv0: str, expected: bool) -> None:
    assert started_from_the_command_line(argv0) is expected
