"""Combining consecutive steps into one, kept only when the output is identical (#382; docs/engineering/DATA.md →
"Combining steps").

``combine_step`` tries a step that replaces a run of the recipe's consecutive steps as a draft
(``operations/recipe_drafts.py``): the steps named, in order, each but the first reading only the one before it,
and none but the last read by anything else (another step, the recipe's outputs) or carrying anything a single
step would lose (``keep``, checks). The draft takes the last step's name, place, key, checks and ``keep``, so
what reads that step reads the draft; it reads what the first step read. Its code is ``--run`` (a function under
``data/steps/``), or, when
every named step runs the ``set_cells`` template on the same key, the steps' edits written as one ``set_cells``
(a later edit of a cell wins, each edit keeping its rationale).

The try runs both: the draft, and the named steps as they are, on the same inputs (an earlier run is reused when
its fingerprint still matches), and records which steps the draft replaces, the fingerprint of the last one's
output and, when the draft's differs, the first place it differs (``Combination``). ``keep_step`` keeps a combined
draft only when the two fingerprints are identical, and removes the steps it replaces. Nothing of the try is
recorded in the project, as with any draft.

A server runs none of this itself. Where its host supplies a runner, ``operations/recipe_runner.start_combine``
hands the same two runs to it, the draft's and the steps' as they are, and records the same ``Combination``
from what comes back (``combined`` and ``combination`` here are what the two share).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from latris.operations import _actor, data_kinds, recipe_drafts, recipe_edit, recipes, step_identity, step_view
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.schema import new_id
from latris.schema.recipes import Combination, Recipe, Step, StepRun

if TYPE_CHECKING:
    import pandas as pd

SET_CELLS = "set_cells"


# ── Which steps may be combined ────────────────────────────────────────────────────────────────────────


def consecutive(recipe: Recipe, queries: Sequence[str]) -> list[Step]:
    """The steps *queries* name (by name or ID), when they can be replaced by one: at least two, each once, each
    but the first reading only the one before it, and none but the last read by another step, named as one of
    the recipe's outputs, marked ``keep`` or carrying checks. ``ValueError`` saying which rule one breaks."""
    if len(queries) < 2:
        raise ValueError("name at least two steps to combine, in order")
    steps = [recipe_edit._step(recipe, q) for q in queries]
    names = [s.name for s in steps]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise ValueError(f"step {twice[0]!r} is named twice: name each step to combine once, in order")
    for before, step in zip(steps, steps[1:], strict=False):
        if list(step.inputs.values()) != [before.name]:
            reads = ", ".join(sorted(set(step.inputs.values()))) or "nothing"
            raise ValueError(f"steps {', '.join(names)} aren't consecutive: {step.name!r} reads {reads}, not only "
                             f"{before.name!r}, the step named before it. Only consecutive steps, each reading the "
                             "one before it, can be combined")
    for step in steps[:-1]:
        readers = sorted(s.name for s in recipe.steps if step.name in s.inputs.values() and s.name not in names)
        if readers:
            raise ValueError(f"step {step.name!r} is read by {readers[0]!r} too, so it can't be combined away: "
                             f"only the last step named ({names[-1]!r}) may be read by other steps")
        if step.name in recipe.outputs:
            raise ValueError(f"step {step.name!r} is one of the recipe's outputs, so it can't be combined away: "
                             f"only the last step named ({names[-1]!r}) may be one")
        if step.keep:
            raise ValueError(f"step {step.name!r} is marked keep, so a run stores its table; combined away, it "
                             "wouldn't be: only the last step named may be marked keep")
        if step.checks:
            raise ValueError(f"step {step.name!r} has checks, which would be lost with it: only the last step "
                             "named may have checks (they go with the combined step)")
    return steps


# ── set_cells, written once ────────────────────────────────────────────────────────────────────────────


def _cell(key_value: object, column: object) -> str:
    """One cell, as edits name it: its row's key (a value, or one per key column) and its column."""
    values = list(key_value) if isinstance(key_value, (list, tuple)) else [key_value]
    return json.dumps([values, column], sort_keys=True, default=str)


def combined_set_cells(paths: ProjectPaths, steps: Sequence[Step]) -> tuple[str, dict[str, Any]]:
    """The ``run`` and settings of one ``set_cells`` step doing what *steps* (each ``set_cells`` on the same
    key) do: every edit in order, a later edit of a cell taking the place of an earlier one, each edit
    carrying its rationale (its own, or its step's ``rationale`` setting). ``ValueError`` when the steps
    aren't all ``set_cells`` on one key, saying to give ``--run``."""
    for step in steps:
        if recipe_edit.code_origin(paths, step).template != SET_CELLS:
            raise ValueError(f"step {step.name!r} doesn't run the set_cells template ({step.run}), so Latris can't "
                             "write the combined step itself: give its code with --run FILE:FUNCTION")
    keys = [step.params.get("key") for step in steps]
    if any(k != keys[0] for k in keys):
        raise ValueError("the set_cells steps don't all edit by the same key ("
                         + "; ".join(f"{s.name}: {s.params.get('key')!r}" for s in steps)
                         + "), so Latris can't write one step for them: give its code with --run FILE:FUNCTION")
    edits: dict[str, dict[str, Any]] = {}  # cell → its last edit, in the order cells were first edited
    for step in steps:
        shared = step.params.get("rationale")
        given = step.params.get("edits") or []
        if not isinstance(given, list):
            raise ValueError(f"step {step.name!r}'s edits aren't a list of edits: {given!r}")
        for edit in given:
            if not isinstance(edit, Mapping) or "key" not in edit or "column" not in edit:
                raise ValueError(f"step {step.name!r} has an edit that isn't a key, a column and a value: "
                                 f"{edit!r}")
            kept = dict(edit)
            if not kept.get("rationale") and shared:
                kept["rationale"] = shared
            cell = _cell(edit["key"], edit["column"])
            edits.pop(cell, None)  # a later edit of the cell wins, in the place it was made
            edits[cell] = kept
    return steps[0].run, {"key": keys[0], "edits": list(edits.values())}


# ── The first difference ───────────────────────────────────────────────────────────────────────────────


def _shown(value: object) -> str:
    return "missing" if _is_missing(value) else repr(value.item() if hasattr(value, "item") else value)


def _is_missing(value: object) -> bool:
    import pandas as pd

    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _same(a: object, b: object) -> bool:
    if _is_missing(a) or _is_missing(b):
        return _is_missing(a) and _is_missing(b)
    if isinstance(a, str) != isinstance(b, str):
        return False
    try:
        return bool(a == b)
    except (TypeError, ValueError):
        return False


def first_difference(expected: pd.DataFrame, got: pd.DataFrame, key: Sequence[str], step: str) -> str:
    """Where *got* (the combined step's output) first differs from *expected* (step *step*'s), in words: a
    column one has and the other hasn't, a column's type, the rows, or a cell (named by its column and its
    row's *key*, or its position when there is no key)."""
    from latris.operations._table_identity import column_type

    mine, theirs = list(got.columns), list(expected.columns)
    for column in theirs:
        if column not in mine:
            return f"it has no column {column!r}, which {step!r} makes"
    for column in mine:
        if column not in theirs:
            return f"it makes a column {column!r}, which {step!r} doesn't"
    if mine != theirs:
        return f"its columns are in another order ({', '.join(map(str, mine))}) than {step!r}'s"
    for column in theirs:
        a, b = _type(column_type, got[column]), _type(column_type, expected[column])
        if a != b:
            return f"column {column!r} is {a} here and {b} in {step!r}'s output"
    if len(got) != len(expected):
        return f"it makes {len(got):,} rows, and {step!r} {len(expected):,}"
    usable = [k for k in key if k in theirs]
    for i in range(len(expected)):
        for column in theirs:
            a, b = got[column].iloc[i], expected[column].iloc[i]
            if not _same(a, b):
                row = (", ".join(f"{k}={_shown(expected[k].iloc[i])}" for k in usable) if usable
                       else f"row {i + 1}")
                return f"column {column!r}, {row}: {_shown(a)} here, {_shown(b)} in {step!r}'s output"
    return "its table's fingerprint differs, though no value differs as read (the order of a category's values?)"


def _type(column_type: Any, series: pd.Series) -> str:
    try:
        return str(column_type(series))
    except Exception:  # noqa: BLE001 - a column the fingerprint can't type: say what pandas holds
        return f"Python objects ({series.dtype})"


# ── Trying ─────────────────────────────────────────────────────────────────────────────────────────────


def _output_of(paths: ProjectPaths, recipe: Recipe, name: str) -> tuple[StepRun | None, str | None]:
    """The record of step *name*'s run as the recipe stands, its upstream steps reused when an earlier run
    still matches and run otherwise, recorded nowhere; or why there is none."""
    running = recipes._Running(paths=paths, recipe=recipe, commit=recipes._head(paths.root),
                               author=_actor.author(paths.root), environment=step_identity.environment(),
                               record=False, earlier=recipes._earlier_runs(paths))
    steps = recipes.needed(recipe, [name])
    with recipes._step_code(paths) as load:
        functions, check_functions = recipes._load_functions(recipe, steps, load, paths)
        for s in steps:
            try:
                identity: dict[str, Any] | None = recipes._identity(running, s)
            except Exception:  # noqa: BLE001 - an input that can't be read: the step's run says why
                identity = None
            earlier = recipes._reusable(running, s, identity["fingerprint"]) if identity else None
            record = earlier or recipes._run_step(running, s, functions[s.name], check_functions[s.name], identity)
            running.made[s.name] = record
            if not record.succeeded:
                return None, failed(record)
    return running.made[name], None


def failed(record: StepRun) -> str:
    """Why a run of the steps a draft replaces that stopped at *record* gives nothing to compare with."""
    return f"step {record.step!r} failed ({record.error})"


def combined(
    paths: ProjectPaths, recipe: Recipe, steps: Sequence[str], *, run: str | None = None,
    inputs: Mapping[str, str] | None = None, params: Mapping[str, Any] | None = None,
    key: Sequence[str] | None = None, rationale: str | None = None, ai: bool = False,
) -> tuple[list[Step], Step]:
    """The steps *steps* names, held to being consecutive, and the one step to try in their place: the last
    one's name, key, checks and ``keep``, reading what the first read, its code *run* or the ``set_cells``
    Latris writes for them. Nothing is run or written."""
    named = consecutive(recipe, steps)
    first, last = named[0], named[-1]
    if run is not None:
        code, settings = recipe_edit._run_of(paths, run), dict(params or {})
    else:
        code, settings = combined_set_cells(paths, named)
        settings.update(params or {})
    why = rationale if rationale is not None else f"Does what steps {', '.join(s.name for s in named)} did, in one."
    step = Step(id=new_id("step"), name=last.name, run=code, inputs={**first.inputs, **(inputs or {})},
                params=settings, key=list(key) if key is not None else list(last.key), checks=list(last.checks),
                keep=last.keep, **{**recipe_edit._origin(ai), "rationale": why})
    return named, step


def combination(
    paths: ProjectPaths, named: Sequence[Step], step: Step, theirs: StepRun | None, why_none: str | None,
    result: StepRun | None, basis: str,
) -> Combination:
    """What a draft of *step*, tried in place of *named*, is recorded as replacing. *theirs* is the record of
    the last of them run as it is on the same inputs (None, with *why_none*, when that run stopped before
    it), *result* the draft's own run, and *basis* what the steps were compared as. Both outputs are read from
    the store, and only when their fingerprints differ, to name the first difference."""
    last = named[-1]
    expected = None if theirs is None else theirs.output
    difference: str | None = None
    if theirs is None:
        difference = f"the steps it replaces made nothing to compare with: {why_none}"
    elif expected is None or theirs.stored_as is None:
        difference = f"the steps it replaces made nothing to compare with: step {last.name!r} made no table"
    elif result is None or result.output is None or result.stored_as is None:
        difference = f"it made no table ({result.error if result is not None else 'it did not run'})"
    elif result.output != expected and not (_a_table(theirs) and _a_table(result)):
        # Only two tables are read cell by cell: anything else is said to differ, and by what kind it is.
        difference = (f"it makes {_made(result)}, whose fingerprint isn't that of {_made(theirs)} "
                      f"{last.name!r} makes: the first difference is named only between two tables")
    elif result.output != expected:
        difference = first_difference(recipes._from_store(paths.root, theirs.stored_as),
                                      recipes._from_store(paths.root, result.stored_as), step.key, last.name)
    return Combination(steps=[s.id for s in named], names=[s.name for s in named], output=expected,
                       difference=difference, basis=basis)


def _a_table(record: StepRun) -> bool:
    return data_kinds.of(record.output_type).name == "table"


def _made(record: StepRun) -> str:
    return data_kinds.of(record.output_type).said


def combine_step(
    recipe_query: str, steps: Sequence[str], *, run: str | None = None, inputs: Mapping[str, str] | None = None,
    params: Mapping[str, Any] | None = None, key: Sequence[str] | None = None, rationale: str | None = None,
    ai: bool = False, sample: int = step_view.SAMPLE_ROWS, listed: int = step_view.LISTED, root: Path | None = None,
) -> recipe_drafts.Tried:
    """Try one step in place of the consecutive *steps* of a recipe, as a draft, and say whether its output is
    identical to the last one's. Its code is *run*; without it, when every step runs ``set_cells`` on one key,
    Latris writes the combined ``set_cells``. It takes the last step's name, key, checks and ``keep``, and reads
    what the first one read (*inputs*, *params* and *key* change those, as ``data step try``'s options do)."""
    for what, value in (("sample", sample), ("listed", listed)):
        if not 0 <= value <= step_view.MOST:
            raise ValueError(f"{what} is {value}: give a number from 0 to {step_view.MOST}")
    paths = require_project(root)
    recipe = recipes.get_recipe(recipe_query, paths.root)
    recipe_drafts._sweep(paths)
    named, step = combined(paths, recipe, steps, run=run, inputs=inputs, params=params, key=key,
                           rationale=rationale, ai=ai)
    last = named[-1]
    recipes._require_table_libraries()
    # What the steps replaced are compared as: the draft is discarded when it changes, as for its own basis.
    compared_as = recipe_drafts._basis(paths, recipe, last, last.id)
    theirs, why_none = _output_of(paths, recipe, last.name)
    tried = recipe_drafts._try(paths, recipe, step, last.id, [], sample=sample, listed=listed)
    draft = tried.draft.model_copy(update={
        "combines": combination(paths, named, step, theirs, why_none, tried.draft.run, compared_as)})
    recipe_drafts._write(paths, draft)
    return recipe_drafts.Tried(draft=draft, view=tried.view, reused=tried.reused, ran=tried.ran)
