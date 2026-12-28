"""A step of a recipe as a prompt's target: what the model is told about it (#488).

A step is a provenance target (PROVENANCE.md → "Targets"), so the prompts that fill a provenance field or
propose assumptions, decisions and questions can be pointed at one. They are given what a reader of the
step knows, read through what shows it to a person:

- from ``data step show`` (``operations/specs/data/building.py::step_show``): its name, the function it runs, where
  its code came from, who wrote it and whether a person has checked it, what it reads, its settings, its
  key and its checks;
- its function's docstring, read from the file's text;
- from the step's view (``operations/step_view.py::view_step``), when it has a run that can be shown: the
  shape of its output and the counts of what the run changed.

No value of the data goes into a prompt: a table's column names and types and the counts of rows and cells,
never a row, a cell or a column's statistics. The step's code isn't sent either, and the prompts say so,
so the model doesn't claim what the code does beyond what is shown.

Read-only, like the step's own view: files, run records and stored tables are read; no step is imported
or run.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Any

from latris.repo.layout import ProjectPaths

# Said under every step block, so a suggestion stays within what the model was shown.
SHOWN_ONLY = (
    "The step's code and the values of its data are not shown. Go only by what is shown above (its "
    "docstring, what it reads, its settings and checks, and what its newest run changed); don't state "
    "what the code does beyond that."
)


@dataclass(frozen=True)
class StepTarget:
    """A step found for a prompt: its ID, its name for a reader (``<recipe>/<step>``), and its block."""

    step_id: str
    name: str
    block: str


def find_step(paths: ProjectPaths, query: str) -> StepTarget | None:
    """The step *query* names (its ID, a prefix of it, or ``<recipe>/<step>``), with its block; None when
    *query* names something else, nothing, or more than one thing."""
    from latris.operations import recipes
    from latris.operations.targets import resolve, step_name

    if not query or not query.strip():
        return None
    try:
        address = resolve(query, paths)
    except ValueError:
        return None
    if address.kind != "step" or address.target_id is None:
        return None
    for recipe in recipes.list_recipes(paths.root):
        for step in recipe.steps:
            if step.id == address.target_id:
                name = step_name(recipe.name, step.name)
                return StepTarget(step.id, name, _block(paths, recipe.id, step.id, name))
    return None


def _docstring(paths: ProjectPaths, file: str, function: str) -> str:
    """The docstring of *function* in *file* (as ``data step show`` names it, from the project's root), read
    from the file's text; "" when the file or the function isn't there, or it has none."""
    try:
        tree = ast.parse((paths.root / file).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return ""
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == function:
            return (ast.get_docstring(node) or "").strip()
    return ""


def _settings(params: dict[str, Any]) -> list[str]:
    return [f"{name} = {value!r}" for name, value in params.items()]


def _definition(paths: ProjectPaths, recipe_id: str, step_id: str, name: str) -> str:
    """What ``data step show`` says of the step, and its function's docstring."""
    from latris.operations.spec import OpContext
    from latris.operations.specs.data.building import StepInput, step_show

    shown = step_show(StepInput(recipe=recipe_id, step=step_id), OpContext(root=paths.root))
    step = shown.step
    function = step.run.rpartition(":")[2]
    lines = [
        "# Target step (a step of a data recipe)",
        f"- id: {step.id}",
        f"- name: {name}",
        f"- function: {step.run}",
        f"- where its code came from: {shown.code.sentence}",
        f"- written by: {shown.origin}",
        f"- a person has checked it: {'yes' if shown.checked else 'no'}",
        f"- the recipe keeps its result as an output: {'yes' if step.output else 'no'}",
    ]
    if step.key:
        lines.append(f"- key (the columns that identify a row of its output): {', '.join(step.key)}")
    if shown.rationale:
        lines.append(f"- rationale recorded for it: {shown.rationale}")
    doc = _docstring(paths, shown.code.file, function)
    reads = [f"{r.argument}: {r.source} ({'another step' if r.kind == 'step' else r.kind})" for r in step.reads]
    checks = [
        f"{c.check}{'' if c.built_in else ' (a function of the project)'}"
        + (f": {', '.join(_settings(c.params))}" if c.params else "")
        for c in step.checks
    ]
    return (
        "\n".join(lines)
        + "\n\n## Its function's docstring\n"
        + (doc or "_(none)_")
        + "\n\n"
        + _list("What it reads (argument: where it comes from)", reads)
        + _list("Settings", _settings(step.params))
        + _list("Checks held on every run's output", checks)
    )


def _list(title: str, lines: list[str]) -> str:
    body = "\n".join(f"- {line}" for line in lines) if lines else "_(none)_"
    return f"## {title}\n{body}\n\n"


def _run(paths: ProjectPaths, recipe_id: str, step_id: str) -> str:
    """What the step's newest successful run changed, as counts; or that there is nothing to show, and why."""
    from latris.operations import step_view

    title = "## What its newest run changed\n"
    try:
        view = step_view.view_step(recipe_id, step_id, sample=0, listed=0, root=paths.root)
    except (ValueError, LookupError, ImportError, OSError) as exc:
        return f"{title}_(nothing to show: {exc})_\n\n"
    lines = [
        f"run: {view.run_id}",
        f"output: {view.output.rows} rows; columns: "
        + (", ".join(f"{c.name} ({c.type})" for c in view.output.columns) or "(none)"),
    ]
    if view.failed_since:
        lines.append(f"a newer run of the step failed; this is the run before it (failing since {view.failed_since})")
    change = view.change
    if change is None:
        lines.append(f"not compared with what it reads: {view.explanation}")
        for read in view.inputs:
            if read.table is not None:
                lines.append(
                    f"it read {read.argument} ({read.source}): {read.table.rows} rows; columns: "
                    + ", ".join(f"{c.name} ({c.type})" for c in read.table.columns)
                )
    else:
        added = [c.name for c in change.columns if c.status == "added"]
        removed = [c.name for c in change.columns if c.status == "removed"]
        retyped = [f"{c.name} ({c.type_before} to {c.type_after})" for c in change.columns
                   if c.status == "in_both" and c.type_before != c.type_after]
        per_column = [f"{c.name}: {c.cells_changed}" for c in change.columns if c.cells_changed]
        lines += [
            f"compared with {change.input}, rows matched by {', '.join(change.key)}",
            f"rows: {change.rows_before} before, {change.rows_after} after; {change.rows_matched} matched, "
            f"{change.rows_added} added, {change.rows_removed} removed"
            + ("; the matched rows are in a different order" if change.row_order_changed else ""),
            f"cells changed: {change.cells_changed} of {change.cells_compared} compared"
            + (f" ({'; '.join(per_column)})" if per_column else ""),
        ]
        for words, columns in (("columns added", added), ("columns removed", removed),
                               ("columns whose type changed", retyped)):
            if columns:
                lines.append(f"{words}: {', '.join(columns)}")
    return title + "\n".join(f"- {line}" for line in lines) + "\n\n"


def _block(paths: ProjectPaths, recipe_id: str, step_id: str, name: str) -> str:
    return _definition(paths, recipe_id, step_id, name) + _run(paths, recipe_id, step_id) + SHOWN_ONLY + "\n\n"
