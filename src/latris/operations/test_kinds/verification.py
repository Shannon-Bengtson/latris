"""Verification tests: does the model compute what was specified?

These need no criterion from a person, so Latris adds them itself, for every model type that declares the
check (``Formalism.verification``), the first time the tests are run (``model_tests.run_tests``). Most are
one computation with two readers: the type's own structure check refuses a run over a unit mismatch, and
the Test stage reports the same check as a test the model passed or failed.

- ``units``: every equation is dimensionally consistent.
- ``conservation``: what must be conserved is (probabilities sum to one, a stock declared non-negative
  stays so).
- ``step-size``: halving the time step leaves the result within a tolerance.
"""

from __future__ import annotations

from latris.operations import formalisms
from latris.operations.test_kinds import Kind, Measured, register
from latris.repo.layout import ProjectPaths
from latris.schema.model_tests import ModelTest

STEP = "test.verification"
_SHOWN = 3  # how many of a failed check's problems the outcome names; the type's own check lists them all


def _declared(model_type: str, name: str) -> formalisms.Verification | None:
    plugin = formalisms.get(model_type)
    return plugin.verification.get(name) if plugin is not None else None


def _unable(name: str, title: str):  # noqa: ANN202
    def unable(model_type: str) -> str | None:
        if _declared(model_type, name) is not None:
            return None
        able = ", ".join(f.model_type for f in formalisms.all_formalisms() if name in f.verification)
        return f"{model_type} has no {title.lower()} check. The model types that do: {able}"

    return unable


def _prepare(test: ModelTest, paths: ProjectPaths) -> None:
    """Nothing to refuse: the check takes no criterion."""


def _run(name: str):  # noqa: ANN202
    def run(test: ModelTest, paths: ProjectPaths) -> Measured:
        from latris.repo.yaml_io import load_model
        from latris.schema.substrate import Substrate

        check = _declared(test.model_type, name)
        plugin = formalisms.get(test.model_type)
        if check is None or plugin is None:
            return Measured("inconclusive", f"The test could not be run: {test.model_type} no longer has this check.")
        if check.run is not None:
            try:
                outcome, detail = check.run(paths)
            except ValueError as exc:
                return Measured("inconclusive", f"The test could not be run: {exc}")
            return Measured(outcome, detail)  # type: ignore[arg-type]
        assert plugin.structure_problems is not None
        problems = plugin.structure_problems(paths.root)
        found = [p for p in problems if p.gap_type in check.gap_types]
        if not found and problems:
            # Nothing of this kind is wrong, but what is missing hasn't been checked: not a pass.
            n = len(problems)
            return Measured("inconclusive", f"No such problem in what the model has so far, but it is not complete "
                                            f"({n} gap{'s' if n != 1 else ''} in its own check), so the rest is "
                                            "unchecked.")
        if not found:
            return Measured("passed", check.passed)
        labels = formalisms.problem_labels(load_model(Substrate, paths.conceptual_yaml))
        said = [f"{labels.get(p.target_id, plugin.whole_label) if p.target_id else plugin.whole_label}: {p.message}"
                for p in found[:_SHOWN]]
        more = f" (and {len(found) - _SHOWN} more)" if len(found) > _SHOWN else ""
        n = len(found)
        return Measured("failed", f"{n} problem{'s' if n != 1 else ''}: " + "; ".join(said) + more + ".")

    return run


def _words(holds: str):  # noqa: ANN202
    return lambda test, names: ("", holds)


def _kind(name: str, title: str, holds: str) -> Kind:
    return register(Kind(name=name, step=STEP, title=title, holds=holds, unable=_unable(name, title),
                         prepare=_prepare, run=_run(name), words=_words(holds), automatic=True))


UNITS = _kind("units", "Units", "Every equation is dimensionally consistent.")
CONSERVATION = _kind("conservation", "Conservation", "What must be conserved is conserved.")
STEP_SIZE = _kind("step-size", "Step size", "Halving the time step leaves the result within 1%.")
