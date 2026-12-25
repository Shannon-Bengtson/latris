"""A library model's own checks, as tests of the project started from it.

A model in the library comes with the results its source reports and the model must reproduce
(``docs/engineering/REPLICATIONS.md``). A project started from one (``latris init --from``) gets each as a
``library-check`` test, so it keeps being held to its source as it is changed, or shows where it stopped.
Nobody writes one. The check is the library's: this test names it, and each run reads its expected value
and tolerance from the library of the Latris that runs it.

Most checks read the recorded result of an analysis. A test never runs an analysis: when the model has
changed since that result was recorded, the run is inconclusive and says which result to bring up to
date. Design: ``docs/engineering/MODEL_TESTING.md`` → "Comparison tests".
"""

from __future__ import annotations

from typing import Any

from latris.operations.test_kinds import Kind, Measured, register
from latris.operations.test_kinds.behaviour import number
from latris.repo.layout import ProjectPaths
from latris.schema.model_tests import ModelTest

STEP = "test.comparison"


def _check(test: ModelTest) -> Any:
    """The library's check this test is; ValueError when this Latris's library no longer has it."""
    from latris.operations import replications as reps

    ref = test.library
    if ref is None:
        raise ValueError("a library-check test names the library model and which of its checks it is")
    try:
        found = [c for c in reps.get_replication(ref.library_id).checks if c.id == ref.check_id]
    except (LookupError, ValueError):
        found = []
    if not found:
        raise ValueError(f"this Latris's library has no check {ref.check_id!r} of {ref.library_id!r}")
    return found[0]


def _shown(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return number(float(value))
    if isinstance(value, list):
        return "; ".join("{" + ", ".join(map(str, sorted(s))) + "}" if isinstance(s, list) else str(s)
                         for s in value) or "none"
    return str(value)


def _within(check: Any) -> str:
    if isinstance(check.expected, bool) or not isinstance(check.expected, (int, float)):
        return ""
    allowed = max(check.abs_tol, check.rel_tol * abs(check.expected))
    return f" (within {number(allowed)})" if allowed else ""


def _prepare(test: ModelTest, paths: ProjectPaths) -> None:
    _check(test)


def _result(test: ModelTest, paths: ProjectPaths, index: int) -> list[str]:
    """The run IDs a check's reader is given: the latest result of the analysis the check reads, at the
    place the check looks for it. ValueError when there is none, or it is of an earlier model."""
    from latris.operations.analysis_results import analysis_identity, list_results

    ref = test.library
    assert ref is not None
    wanted = (ref.result_kind or "", ref.analysis_key or "")
    for run, _, stale in list_results(root=paths.root):  # newest first
        if analysis_identity(run) != wanted:
            continue
        if stale:
            raise ValueError(f"the result this check reads ({run.output_summary or run.result_kind}) was "
                             "recorded for an earlier model. Run that analysis again, then this test")
        return [""] * index + [run.id]
    raise ValueError(f"the project has no {ref.result_kind} result of the analysis this check reads. Run that "
                     "analysis, then this test")


def _run(test: ModelTest, paths: ProjectPaths) -> Measured:
    from latris.operations import replications as reps

    try:
        check = _check(test)
        index = getattr(check.measure, "analysis", None)
        runs = _result(test, paths, index) if index is not None else []
        outcome = reps._outcome(check, reps._Reader(paths.root, runs, test.model_type))
    except (ValueError, LookupError) as exc:
        return Measured("inconclusive", f"The test could not be run: {exc}.")
    actual = outcome.actual
    if isinstance(check.expected, bool):
        detail = "It holds, as the source says." if outcome.passed else "It no longer holds in this model."
    else:
        detail = f"It is {_shown(actual)}; the source gives {_shown(check.expected)}{_within(check)}."
    numeric = isinstance(actual, (int, float)) and not isinstance(actual, bool)
    return Measured("passed" if outcome.passed else "failed", detail, float(actual) if numeric else None)


def _words(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    try:
        check = _check(test)
    except ValueError:
        return "", "the library model's check (no longer in this Latris's library)"
    if isinstance(check.expected, bool):
        return "", f"{check.claim} (as the library model's source gives)"
    return "", f"{check.claim}: {_shown(check.expected)}{_within(check)}, as the library model's source gives"


LIBRARY_CHECK = register(Kind(
    name="library-check", step=STEP, title="The library model's check",
    holds="A result the library model's source reports still comes out of the project started from it.",
    unable=lambda model_type: None, prepare=_prepare, run=_run, words=_words,
    comes_with="it comes with a project started from a library model (`latris init --from <id>`)",
))
