"""Comparison tests: the model's result against a result from somewhere else, within a stated tolerance.

``published-value`` holds an output to a value a source reports. The source is a reference in the project's
library, cited as evidence on the test's criterion (``operations/model_tests.add_test(source=…)``), so the
citation is shown, checked and carried like any other. Design: ``docs/engineering/MODEL_TESTING.md`` →
"Comparison tests".
"""

from __future__ import annotations

from latris.operations.test_kinds import Kind, Measured, register
from latris.operations.test_kinds import behaviour as b
from latris.repo.layout import ProjectPaths
from latris.schema.model_tests import ModelTest

STEP = "test.comparison"


def _prepare(test: ModelTest, paths: ProjectPaths) -> b._Reader:
    c = test.criterion
    if c.equals is None:
        raise ValueError("a published value test says the value the source reports")
    if c.tolerance is None:
        raise ValueError("a published value test says how close counts: a tolerance, as an amount (0.5) or a "
                         "share of the value (1%)")
    if c.tolerance_relative and c.equals == 0:
        raise ValueError("a tolerance that is a share of zero allows nothing: give it as an amount")
    return b._prepare(test, paths, uses=("equals", "tolerance"))


def _check(test: ModelTest, paths: ProjectPaths) -> None:
    _prepare(test, paths)


def _run(test: ModelTest, paths: ProjectPaths) -> Measured:
    try:
        reader = _prepare(test, paths)
        got = reader.read(changed=bool(test.setup.changes))
    except ValueError as exc:
        return b._could_not_run(exc)
    want = test.criterion.equals
    assert want is not None
    held = abs(got - want) <= b._allowed(test)
    detail = (f"It is {reader.shown(got)}; the source reports {reader.shown(want)}"
              f"{b._tolerance(test, reader.units)}.")
    return Measured("passed" if held else "failed", detail, got, None, reader.units)


def _words(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    c = test.criterion
    want = b.number(c.equals) if c.equals is not None else ""
    return b._changes(test, names), f"{b._observed(test, names)} is {want}, as the source reports{b._tolerance(test)}"


PUBLISHED_VALUE = register(Kind(
    name="published-value", step=STEP, title="Published value",
    holds="An output is within a stated tolerance of a value a source reports.",
    unable=b.unable, prepare=_check, run=_run, words=_words, cites=True,
))
