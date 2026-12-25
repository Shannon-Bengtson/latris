"""A test run that goes quiet says where it is stuck, and stops.

A run can hang where no test is running: on 2026-12-24 a Windows run printed a result for every test and
then said nothing for 37 minutes, until the job's 90-minute limit stopped it, and its log could not say
where it was. With ``LATRIS_TEST_QUIET_LIMIT`` set to a number of seconds (CI sets it; nobody's own run
has it, so a breakpoint can wait as long as it likes), each pytest process watches itself:

- the process that reports the results (the whole run with ``-n0``, the controller with xdist) writes
  every thread's stack to the log and exits with code 1 once that long passes with no test reported;
- an xdist worker writes its stacks, and carries on, once three quarters of that passes with no test
  started: before the controller gives up, so the log holds the stuck worker's stack too. A worker that
  is only waiting for the others writes its stacks as well; they show it waiting.

The watch is ``faulthandler``'s: a thread of the interpreter's own that needs no lock of Python's, so it
still writes when every Python thread is stuck. In the log it reads ``Timeout (0:10:00)!`` followed by
the stacks. TESTING.md -> "Speed".
"""

from __future__ import annotations

import faulthandler
import os
import sys
import zlib
from typing import IO

LIMIT = "LATRIS_TEST_QUIET_LIMIT"
WORKER_SHARE = 0.75

_log: IO[str] | None = None


def limit(environ: dict[str, str] | None = None) -> float | None:
    """The quiet limit in seconds, or None when the watch is off (unset, empty, not a number, or zero)."""
    text = (os.environ if environ is None else environ).get(LIMIT, "").strip()
    try:
        seconds = float(text)
    except ValueError:
        return None
    return seconds if seconds > 0 else None


def start() -> None:
    """Keep a way to the real standard error, then start the watch. Call it while pytest configures: its
    capture of output isn't on then, and later ``sys.stderr`` is a file of pytest's."""
    global _log
    if limit() is None or _log is not None:
        return
    try:  # not always descriptor 2: on Windows an xdist worker's is set aside by execnet, which leaves
        real = sys.stderr.fileno()  # ``sys.stderr`` on the real one and points 2 at nothing
    except (AttributeError, OSError, ValueError):
        real = 2
    _log = os.fdopen(os.dup(real), "w", encoding="utf-8", errors="backslashreplace")
    heard()


def heard() -> None:
    """Something happened (a test started or was reported): the quiet time starts again."""
    seconds = limit()
    if seconds is None or _log is None:
        return
    if "PYTEST_XDIST_WORKER" in os.environ:
        faulthandler.dump_traceback_later(seconds * WORKER_SHARE, file=_log)
    else:
        faulthandler.dump_traceback_later(seconds, exit=True, file=_log)


def part(text: str) -> tuple[int, int] | None:
    """``"2/3"`` as (2, 3); None for no part. Anything else is a ValueError that says what is allowed."""
    if not text:
        return None
    try:
        index, _, of = text.partition("/")
        which, count = int(index), int(of)
    except ValueError:
        raise ValueError(f"--part takes I/N, such as 2/3; got {text!r}") from None
    if not 1 <= which <= count:
        raise ValueError(f"--part takes I/N with I from 1 to N; got {text!r}")
    return which, count


def in_part(nodeid: str, which: int, count: int) -> bool:
    """Whether the test is in part ``which`` of ``count``. Told from the test's ID alone (without the
    ``@group`` xdist adds), so every machine and every worker agrees, and each test is in exactly one part."""
    return zlib.crc32(nodeid.partition("@")[0].encode("utf-8")) % count == which - 1
