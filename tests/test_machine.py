"""A test run's log names the machine it ran on (``tests/machine.py``; TESTING.md -> "Speed")."""

from __future__ import annotations

import os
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


def test_a_run_ends_its_log_with_the_line():
    """The whole way: a pytest of its own on ``machine_probe.py``, quiet as CI's is, with two workers."""
    env = {k: v for k, v in os.environ.items()
           if k != "PYTEST_ADDOPTS" and not k.startswith(("PYTEST_XDIST", "PYTEST_CURRENT", "COV_CORE_"))}
    env["PYTHONWARNDEFAULTENCODING"] = "1"
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-n", "2", PROBE],
                         cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert run.returncode == 0, run.stdout + run.stderr
    lines = [text for text in run.stdout.splitlines() if text.startswith("machine: ")]
    assert lines == [machine.line(2)], run.stdout
