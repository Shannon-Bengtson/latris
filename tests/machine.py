"""The machine a test run ran on, in one line of the run's log.

CI's Linux job takes very different times for the same commit: the machines GitHub hands out are not all
as fast as each other (#533: over a week the step that only installs the package took 46 to 61 seconds
on the runs whose tests took 9 to 12 minutes, and 66 to 85 on the ones that took 13 to 20). A log that
names its processor says which kind of machine a slow run had, so a slow suite and a slow machine can be
told apart. ``tests/conftest.py`` writes the line at the end of every run. TESTING.md -> "Speed".
"""

from __future__ import annotations

import os
import platform
from pathlib import Path

_CPUINFO = Path("/proc/cpuinfo")


def processor(cpuinfo: str | None = None) -> str:
    """The processor's name: Linux's ``model name`` (from ``cpuinfo``, the text of ``/proc/cpuinfo``,
    read here when not given), elsewhere whatever Python knows of it."""
    if cpuinfo is None:
        try:
            cpuinfo = _CPUINFO.read_text(encoding="utf-8", errors="replace")
        except OSError:
            cpuinfo = ""
    for line in cpuinfo.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "model name" and value.strip():
            return " ".join(value.split())
    return platform.processor() or platform.machine() or "unknown processor"


def line(workers: int | None = None, cpuinfo: str | None = None) -> str:
    """``machine: <processor>, <n> CPUs, <m> workers``; no workers named for a run that has none."""
    parts = [processor(cpuinfo), f"{os.cpu_count() or '?'} CPUs"]
    if workers:
        parts.append(f"{workers} workers")
    return "machine: " + ", ".join(parts)
