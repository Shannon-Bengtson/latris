"""The project whose report has something in every section, built once for the files that read it.

``test_pack_coverage.py`` and ``test_report_structure.py`` both start from ``latris.testing.build_full_report``,
which takes a few seconds. ``built_once`` keys a build by the function that makes it, so the two share this
one; both files are in the ``full-report`` group, so one worker runs them and the project is built once in
a run, not once per file on every worker (TESTING.md -> "Speed").
"""

from __future__ import annotations

from pathlib import Path

from latris.testing import build_full_report

GROUP = "full-report"


def build(base: Path) -> Path:
    return build_full_report(base / "full")
