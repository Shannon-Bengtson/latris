"""The "Model testing" report section: what was tested, by whom, against what, and what happened.

Always present, and never quiet: a model with no tests says "No tests recorded." Latris never calls a
model valid or validated; the section reports the tests and their outcomes, the failures and who accepted
them, and what was not tested. Design: ``docs/engineering/MODEL_TESTING.md`` → "What every surface shows".
"""

from __future__ import annotations

from typing import Any

from latris.exporters import md
from latris.repo.layout import ProjectPaths

_esc, _table = md.esc, md.table


def _set_by(s: Any) -> str:
    """Who set the test, and whether a person stood behind it before it first ran."""
    test = s.test
    if test.origin == "computed":
        return "Latris"
    if test.library is not None:
        return f"the library ({test.author.name} loaded the model)"
    if test.origin != "ai-proposed":
        return test.author.name
    who = f"AI ({test.agent})" if test.agent else "AI"
    if test.checked is None:
        return f"{who}, not confirmed by a person"
    when = "before its first run" if s.confirmed == "before" else "after it had run"
    return f"{who}, confirmed by {test.checked.author.name} {when}"


def _written(test: Any, result_times: dict[str, list[Any]]) -> str:
    """Whether a result of the test's model type had been recorded when the test was written: the order
    things were written down, which is all the record can show."""
    earlier = any(at < test.at for at in result_times.get(test.model_type, []))
    return "after results were recorded" if earlier else "before any result"


def _ran(s: Any, show_ids: bool) -> str:
    if s.run is None:
        return ""
    at = s.run.at.date().isoformat()
    return f"{at} (`{s.run.commit[:10]}`)" if show_ids and s.run.commit else at


def _can_have(kind: Any, model_type: str, paths: ProjectPaths) -> bool:
    """Whether this model can have a test of this kind as its ``model_type``: the type can, and for a check
    Latris adds itself, the model has something for it to hold (a run adds none otherwise)."""
    from latris.operations.test_kinds import verification

    if kind.unable(model_type) is not None or kind.comes_with:
        return False  # one that comes with a library model is already recorded when the model has it
    if not kind.automatic:
        return True
    check = verification.declared(model_type, kind.name)
    return check is not None and (check.applies is None or bool(check.applies(paths)))


def _not_tested(by_step: dict[str, list[Any]], outcomes: int, model_types: list[str], paths: ProjectPaths,
                reader: bool) -> list[str]:
    """A line for each step of the Test stage with no test that this model could have had, and one line
    naming the steps it can't have any test of: a check that can't apply isn't one left undone."""
    from latris.exporters.report.context import model_type_name
    from latris.operations import test_kinds
    from latris.schema.workflow import stage

    kinds = test_kinds.kinds()
    lines: list[str] = []
    cannot: list[str] = []
    for step in stage("test").steps:
        if by_step.get(step.id) or (step.id == "test.outcomes" and outcomes):
            continue
        mine = [k for k in kinds if k.step == step.id]
        able = [k for k in mine if any(_can_have(k, mt, paths) for mt in model_types)] if model_types else mine
        if mine and not able:
            cannot.append(step.name)
            continue
        what = step.description[0].lower() + step.description[1:].rstrip(".")
        # Checks Latris makes are named, only those this model has; with no model type, there are none to name
        # (a run adds none), so the step reads as before.
        if model_types and able and all(k.automatic for k in able):
            what = "; ".join(k.holds[0].lower() + k.holds[1:].rstrip(".") for k in able)
        why = ""
        if step.id == "test.outcomes":
            pass  # a claim about the world, recorded with `latris prediction add`: any model can have one
        elif not mine:
            why = " Latris has no tests of this kind yet."
        elif model_types and any(k.automatic for k in able):
            why = " Latris makes these checks itself when the tests are run; they have not been run."
        lines.append(f"- **{step.name}** ({what}): none." + why)
    if cannot:
        types = ", ".join(model_type_name(mt) for mt in model_types)
        lines.append(f"- {', '.join(cannot)}: none can apply to this model ({types})."
                     + ("" if reader else " `latris test kinds` says why."))
    return lines


def _tables(by_step: dict[str, list[Any]], result_times: dict[str, list[Any]], show_ids: bool) -> list[str]:
    """One table per step of the stage that has tests."""
    from latris.operations import model_tests
    from latris.schema.workflow import stage

    out: list[str] = []
    for step in stage("test").steps:
        mine = by_step.get(step.id)
        if not mine:
            continue
        rows = [
            ([f"`{s.test.id}`"] if show_ids else [])
            + [s.test.statement, s.criterion + (f" (with {s.setup})" if s.setup else ""),
               _set_by(s), _written(s.test, result_times) + ("; edited after it had run" if s.edited_after_run
                                                             else ""),
               f"**{model_tests.state_words(s)}**",
               s.run.detail if s.run and not s.stale else "", _ran(s, show_ids)]
            for s in mine
        ]
        out += [f"### {step.name}", ""]
        out += _table((["ID"] if show_ids else [])
                      + ["Test", "Criterion", "Set by", "Written", "Outcome", "What was found", "Last run"], rows)
    return out


def _failures(active: list[Any]) -> list[str]:
    """Each failure in full, with who accepted it and why, or that nobody has."""
    from latris.operations import model_tests
    from latris.schema.ids import id_timestamp

    unresolved = [s for s in active if s.state in ("failed", "waived", "inconclusive")]
    if not unresolved:
        return []
    out = ["### Failures and what was done about them", ""]
    for s in unresolved:
        found_out = s.run.detail if s.run is not None else ""
        line = f"- **{_esc(s.test.statement)}**: {model_tests.state_words(s)}. {_esc(found_out)}"
        if s.waiver is not None:
            line += (f" Accepted by {_esc(s.waiver.author.name)} on "
                     f"{id_timestamp(s.waiver.id).date().isoformat()}: {_esc(s.waiver.rationale)}")
        elif s.state == "failed":
            line += " Nobody has accepted this failure."
        out.append(line)
    return [*out, ""]


def _rests_on(active: list[Any], paths: ProjectPaths) -> list[str]:
    """Beside each test, what it leans on that isn't settled: read through to the factors it changes and reads."""
    from latris.operations import test_state

    found = test_state.rests_on(active, paths)
    if not found:
        return []
    out = ["### What the tests rest on", "",
           "_The open questions and the values nobody has checked on the factors each test changes and reads. "
           "A test that passes on an input nobody has checked has tested less than it seems._", ""]
    for s, lines in found:
        out.append(f"- **{_esc(s.test.statement)}**")
        out += [f"  - {_esc(line)}" for line in lines]
    return [*out, ""]


def _tested_range(active: list[Any], paths: ProjectPaths) -> list[str]:
    """For each input a test changed, the range the tests that ran took it over."""
    from latris.operations import test_state
    from latris.operations.units import with_units

    ranges = test_state.tested_ranges(active, paths)
    if not ranges:
        return []
    rows = [[r.label, with_units(f"{r.low:g}", r.units or ""), with_units(f"{r.high:g}", r.units or ""),
             str(r.tests)] for r in ranges]
    return ["### Tested range", "",
            "_The values the tests that ran gave each input. Outside them, no test says how the model behaves._",
            "", *_table(["Input", "From", "To", "Tests"], rows)]


def _fit_to_fitting_data(paths: ProjectPaths, model_types: list[str]) -> list[str]:
    from latris.operations import test_state

    lines = test_state.fits_to_fitting_data(paths, model_types)
    if not lines:
        return []
    return ["### Fit to the data used for fitting", "",
            "_How closely the model matches the rows it was fitted to. This is not a test: a model can match the "
            "data it was fitted to and still predict badly._", "", *[f"- {_esc(line)}" for line in lines], ""]


def _retired(found: list[Any]) -> list[str]:
    retired = [s for s in found if s.retired]
    if not retired:
        return []
    out = ["### Retired tests", ""]
    for s in retired:
        gone = s.test.retired
        out.append(f"- {_esc(s.test.statement)} (retired {gone.at.date().isoformat()} by "
                   f"{_esc(gone.author.name)}: {_esc(gone.rationale)}; {s.runs} run"
                   f"{'s' if s.runs != 1 else ''} kept)")
    return [*out, ""]


def render_testing(
    paths: ProjectPaths,
    *,
    model_type: str | None,
    model_types: list[str],
    analysis_runs: list[Any],
    outcomes: int,
    reviews: str,
    reader: bool,
    show_ids: bool,
) -> tuple[list[str], list[Any]]:
    """The section's lines, and the tests it showed (so the caller can put what is recorded about each
    beside them). ``outcomes`` is how many tests against outcomes the prediction register holds."""
    from latris.operations import model_tests, test_kinds
    from latris.schema.ids import id_timestamp

    # A test of a step is of no model type: the data a model rests on is tested whichever type is reported.
    found = [s for s in model_tests.standings(include_retired=True, root=paths.root)
             if model_type in (None, s.test.model_type) or s.test.subject is not None]
    active = [s for s in found if not s.retired]
    out = ["## Model testing", "", model_tests.summary(active), ""]
    from latris.operations import step_tests

    steps = step_tests.coverage(paths, [s.test for s in active])
    if steps.line:
        out += [steps.line, ""]
    if not reader:
        out += ["_What was tested, by whom, against what, and what happened. A test passed is one expectation "
                "that held, not a statement that the model is right._", ""]
    result_times: dict[str, list[Any]] = {}
    for run in analysis_runs:
        if getattr(run, "target_view", None):
            result_times.setdefault(run.target_view, []).append(id_timestamp(run.id))
    by_step: dict[str, list[Any]] = {}
    for s in active:
        by_step.setdefault(test_kinds.kind(s.test.kind).step, []).append(s)
    out += _tables(by_step, result_times, show_ids) + _failures(active) + _rests_on(active, paths)
    from latris.operations import test_state

    missing = _not_tested(by_step, outcomes, model_types, paths, reader)
    missing += [f"- {_esc(line)}" for line in test_state.untested_outputs(active, paths, model_types)]
    missing += [f"- {_esc(line)}" for line in test_state.evaluated_again(active)]
    missing += [f"- {_esc(line)}" for line in steps.lines]
    if missing:
        out += ["### What was not tested", "", *missing, ""]
    out += _tested_range(active, paths) + _fit_to_fitting_data(paths, model_types)
    if not reader:
        out += _retired(found)
    if reviews:
        out += [reviews, ""]
    return out, [s.test for s in active]
