"""Run only by ``test_quiet_run.py``, in a pytest of its own with a short quiet limit.

Its name doesn't start with ``test_``, so the suite never collects it. One test passes; then the session's
fixture hangs as it is torn down, after the last test's result: where a run on Windows hung (2026-12-24).
"""

from __future__ import annotations

import threading
from collections.abc import Iterator

import pytest


def stuck_after_the_last_test() -> None:
    threading.Event().wait()


@pytest.fixture(scope="session")
def hangs_when_torn_down() -> Iterator[None]:
    yield
    stuck_after_the_last_test()


def test_passes(hangs_when_torn_down: None) -> None:
    assert True


def test_passes_too() -> None:
    assert True
