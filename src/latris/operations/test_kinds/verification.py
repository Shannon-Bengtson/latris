"""Verification tests: does the model compute what was specified?

These need no criterion from a person, so Latris adds them itself, for every model type that declares the
check (``Formalism.verification``), the first time the tests are run (``model_tests.run_tests``). Most are
one computation with two readers: the type's own structure check refuses a run over a unit mismatch, and
the Test stage reports the same check as a test the model passed or failed.

- ``units``: every equation is dimensionally consistent.
- ``conservation``: what must be conserved is (probabilities sum to one, a stock declared non-negative
  stays so).
- ``step-size``: halving the time step leaves the result within a tolerance.
- ``reproduces``: re-running each recorded result gives the recorded numbers. Every model type with
  recorded results has it, so it is declared here and not by each type.
"""

from __future__ import annotations

from latris.operations import formalisms
from latris.operations.test_kinds import Kind, Measured, register
from latris.repo.layout import ProjectPaths
from latris.schema.model_tests import ModelTest

STEP = "test.verification"
_SHOWN = 3  # how many of a failed check's problems the outcome names; the type's own check lists them all


def declared(model_type: str, name: str) -> formalisms.Verification | None:
    """The check of this name a model type has: one it declares, or one every type has."""
    plugin = formalisms.get(model_type)
    if plugin is None:
        return None
    if name == REPRODUCES_NAME and formalisms.results_of(model_type):
        return formalisms.Verification(run=lambda paths: _reproduces(model_type, paths),
                                       applies=lambda paths: bool(_recorded(model_type, paths)))
    return plugin.verification.get(name)


_declared = declared
REPRODUCES_NAME = "reproduces"
_TIMINGS = ("seconds", "duration_seconds", "elapsed_seconds")  # how long a run took is not part of its result


def _recorded(model_type: str, paths: ProjectPaths) -> list:
    """The results of this model type the report shows that can be run again here: current, and computed
    in this project."""
    from latris.operations.analysis_results import report_results

    return sorted((r for r in report_results(root=paths.root)
                   if not r.stale and r.run.origin != "imported" and r.run.target_view == model_type
                   and formalisms.result_kind(r.run.result_kind or "") is not None), key=lambda r: r.run.id)


def _differences(was: object, now: object, where: str = "") -> list[str]:
    """Where two results differ, numbers compared to nine significant figures."""
    import math

    if isinstance(was, dict) and isinstance(now, dict):
        out: list[str] = []
        for k in sorted(set(was) | set(now)):
            if k in _TIMINGS:
                continue
            here = f"{where}.{k}" if where else str(k)
            out += [f"{here} is only in one of them"] if k not in was or k not in now else _differences(
                was[k], now[k], here)
        return out
    if isinstance(was, list) and isinstance(now, list):
        if len(was) != len(now):
            return [f"{where} has {len(now)} entries, not {len(was)}"]
        return [d for i, (a, b) in enumerate(zip(was, now, strict=True)) for d in _differences(a, b, f"{where}[{i}]")]
    if isinstance(was, int | float) and isinstance(now, int | float) and not isinstance(was, bool):
        same = math.isclose(was, now, rel_tol=1e-9, abs_tol=1e-12) or (math.isnan(was) and math.isnan(now))
        return [] if same else [f"{where} was {was:.9g} and is now {now:.9g}"]
    return [] if was == now else [f"{where} was {was!r} and is now {now!r}"]


def _reproduces(model_type: str, paths: ProjectPaths) -> tuple[str, str]:
    import json

    from latris.operations.analysis_replay import compute

    recorded = _recorded(model_type, paths)
    if not recorded:
        raise ValueError("no current result of this model is recorded to run again")
    differ, unable = [], []
    for r in recorded:
        _, kind = formalisms.result_kind(r.run.result_kind)  # type: ignore[misc]
        try:
            again = kind.definition(r.payload, r.run.hyperparameters) if kind.definition_reads_run \
                else kind.definition(r.payload)  # type: ignore[call-arg]
            _, payload = compute(again, root=paths.root)
        except (ValueError, RuntimeError, LookupError) as exc:
            unable.append(f"{kind.title} ({exc})")
            continue
        found = _differences(json.loads(json.dumps(r.payload, default=str)),
                             json.loads(json.dumps(payload, default=str)))
        if found:
            n = len(found)
            differ.append(f"{kind.title}: {n} value{'s' if n != 1 else ''} came out different ({found[0]})")
    n = len(recorded)
    if differ:
        return "failed", "; ".join(differ[:_SHOWN]) + (f" (and {len(differ) - _SHOWN} more)" if len(differ) > _SHOWN
                                                        else "") + "."
    if unable:
        raise ValueError("could not run again: " + "; ".join(unable[:_SHOWN]))
    return "passed", (f"The {n} recorded result{'s' if n != 1 else ''} came out the same when run again, "
                      "recording nothing.")


def _read(name: str):  # noqa: ANN202
    """What a ``reproduces`` test read besides the model: which results were on the record."""
    if name != REPRODUCES_NAME:
        return None
    return lambda test, paths: ",".join(r.run.id for r in _recorded(test.model_type, paths))


def _unable(name: str, title: str):  # noqa: ANN202
    def unable(model_type: str) -> str | None:
        if _declared(model_type, name) is not None:
            return None
        able = ", ".join(f.model_type for f in formalisms.all_formalisms() if _declared(f.model_type, name))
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
                         prepare=_prepare, run=_run(name), words=_words(holds), automatic=True,
                         also_reads=_read(name)))


UNITS = _kind("units", "Units", "Every equation is dimensionally consistent.")
CONSERVATION = _kind("conservation", "Conservation", "What must be conserved is conserved.")
STEP_SIZE = _kind("step-size", "Step size", "Halving the time step leaves the result within 1%.")
REPRODUCES = _kind(REPRODUCES_NAME, "Reproduces", "Each recorded result comes out the same when run again.")
