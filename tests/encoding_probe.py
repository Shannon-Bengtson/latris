"""Run only by ``test_encoding_flag.py``, in a pytest of its own started with no encoding switch set.

Its name doesn't start with ``test_``, so the suite never collects it; named on the command line, pytest
runs it. One test reads text with no encoding named, which must fail as it does in CI; the other names
UTF-8, which must pass.
"""

from __future__ import annotations

from pathlib import Path


def test_reads_text_with_no_encoding_named(tmp_path: Path) -> None:
    path = tmp_path / "a.txt"
    path.write_bytes(b"a")
    assert path.read_text() == "a"  # the fault this probe is here to catch


def test_reads_text_with_utf8_named(tmp_path: Path) -> None:
    path = tmp_path / "a.txt"
    path.write_bytes(b"a")
    assert path.read_text(encoding="utf-8") == "a"
