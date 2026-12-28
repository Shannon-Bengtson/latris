"""A test run's log names the machine it ran on (``tests/machine.py``; TESTING.md -> "Speed")."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from tests import machine

ROOT = Path(__file__).resolve().parents[1]
PROBE = "tests/machine_probe.py"

_LINUX = """\
processor\t: 0
vendor_id\t: AuthenticAMD
model name\t: AMD EPYC 7763   64-Core Processor
cpu MHz\t\t: 2445.426

processor\t: 1
model name\t: AMD EPYC 7763   64-Core Processor
"""


def test_the_processor_is_the_one_linux_names():
    assert machine.processor(_LINUX) == "AMD EPYC 7763 64-Core Processor"


def test_a_machine_that_names_no_processor_still_gets_a_line():
    assert machine.processor("")  # whatever Python knows of it, never an empty name
    assert machine.line(cpuinfo="").startswith("machine: ")


def test_the_line_gives_the_processor_the_cpus_and_the_workers():
    assert machine.line(4, _LINUX) == f"machine: AMD EPYC 7763 64-Core Processor, {os.cpu_count()} CPUs, 4 workers"
    assert "workers" not in machine.line(None, _LINUX)


def _run(workers: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items()
           if k != "PYTEST_ADDOPTS" and not k.startswith(("PYTEST_XDIST", "PYTEST_CURRENT", "COV_CORE_"))}
    env["PYTHONWARNDEFAULTENCODING"] = "1"
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-n", workers, PROBE],
                          cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)


def _machine_lines(run: subprocess.CompletedProcess[str]) -> list[str]:
    assert run.returncode == 0, run.stdout + run.stderr
    return [text for text in run.stdout.splitlines() if text.startswith("machine: ")]


def test_a_run_ends_its_log_with_the_line():
    """The whole way: a pytest of its own on ``machine_probe.py``, quiet as CI's is, with two workers."""
    run = _run("2")
    assert _machine_lines(run) == [machine.line(2)], run.stdout


def test_a_run_that_leaves_the_workers_to_xdist_names_how_many_it_got():
    """CI's command is ``-n auto``: the line gives the number xdist chose, not the word."""
    run = _run("auto")
    (line,) = _machine_lines(run)
    assert re.fullmatch(r"machine: .+, \d+ CPUs, [1-9]\d* workers", line), run.stdout


def test_a_run_with_no_workers_names_none():
    run = _run("0")
    assert _machine_lines(run) == [machine.line(None)], run.stdout
