"""A step written by AI from a description, as a draft (#383; docs/engineering/DATA.md → "A draft step";
AI_LAYER.md → "Writing a data step").

``propose_step`` asks the configured model (the ``ProposeStep`` prompt) to write one step of a recipe: the use
of a template Latris ships, with its settings, when one does the job, or else a function of the project's own,
following the step contract (data inputs as ordinary parameters, settings keyword-only, a docstring a person
can read). The answer is checked as a change to a recipe is (``recipes.problems_of``), then kept as a draft
step (``operations/recipe_drafts.py``) that is ``ai-proposed`` and whose ``source_id`` is the AI call. Nothing
runs: the code is read, never imported, and the draft has no run until a person tries it.

An answer that can't be used (no code and no template, a template Latris doesn't ship, a file that isn't
Python, a function the file doesn't define, wiring the recipe check refuses) leaves no draft and no file, and
the error says why; the call stays in ``ai/interactions.jsonl``, marked rejected with that reason.

The function's file is ``data/steps/<name>.py`` (``<name>_2.py`` and on when that is taken): a proposal never
writes over a file. Like a template copied in for a draft, it is listed in the draft's ``copied`` and taken out
again when the draft is discarded, unless it has been edited since (``DraftStep.written``). The draft is kept
with ``data step keep`` only once it has been tried: ``keep_step`` refuses one with no run, saying how to try it.
"""

from __future__ import annotations

import ast
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from latris.operations import recipe_drafts, recipe_edit, recipes, step_combine
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.schema import new_id
from latris.schema.recipes import Combination, DraftStep, Recipe, Step, valid_name

if TYPE_CHECKING:
    from latris.ai.proposals.data import ProposedStep

PROMPT = "ProposeStep"


@dataclass(frozen=True)
class Proposed:
    """What a proposal made: the draft, and the AI call that wrote it (its interaction's ID and model)."""

    draft: DraftStep
    interaction_id: str
    model: str


# ── What the model is shown ────────────────────────────────────────────────────────────────────────────


def sources(paths: ProjectPaths, recipe: Recipe) -> list[str]:
    """One line for each thing the recipe's steps can read: each dataset and each step, with its columns and
    their types where they are known (a dataset's from its table, a step's from its newest successful run),
    or what its grid or its shapes hold, as its kind of data says it (``data_kinds.Kind.registered``,
    ``recorded``). Runs nothing; a table that can't be read is said to be so."""
    from latris.operations import data_kinds, datasets

    lines: list[str] = []
    for local, dataset_id in recipe.datasets.items():
        try:
            dataset = datasets.get_dataset(dataset_id, root=paths.root)
            known = data_kinds.of(dataset.kind).registered(dataset)
            if known is None:  # a table: its columns as a step is handed them, read from its bytes
                table = recipes._dataset_table(paths, dataset_id)
                columns = ", ".join(f"{c.name} ({c.type})" for c in recipes.summarise(table))
                known = f"{len(table)} rows; columns: {columns or 'none'}"
            lines.append(f"- dataset {local}: {known}")
        except Exception as exc:  # noqa: BLE001 - a dataset that can't be read: the model is told so
            lines.append(f"- dataset {local}: its table can't be read here ({type(exc).__name__})")
    newest = {r.step_id: r for r in recipes.list_runs(recipe=recipe.id, root=paths.root) if r.succeeded}
    for step in recipe.steps:
        run = newest.get(step.id)
        reads = ", ".join(f"{a}={s}" for a, s in step.inputs.items()) or "nothing"
        known = (data_kinds.of_record(run).recorded(run) if run is not None
                 else "not run yet, so its columns aren't known")
        lines.append(f"- step {step.name} ({step.run}, reads {reads}): {known}")
    return lines


def templates() -> list[str]:
    """One line for each template Latris ships: its name, what it does, its data inputs and settings."""
    out = []
    for t in recipe_edit.list_templates():
        settings = ", ".join(s.name + ("" if s.required else f"={s.default}") for s in t.settings) or "none"
        out.append(f"- {t.name}: {t.summary} Data inputs: {', '.join(t.inputs) or 'none'}. Settings: {settings}.")
    return out


# ── Asking ─────────────────────────────────────────────────────────────────────────────────────────────


def propose_step(
    recipe_query: str, name: str, description: str | None, *, inputs: Mapping[str, str] | None = None,
    combine: Sequence[str] = (), model: str | None = None, root: Path | None = None,
) -> Proposed:
    """Ask the configured model to write step *name* of a recipe from *description*, and keep its answer as a
    draft step, ``ai-proposed``, that nothing has run. *inputs* fixes what some of its data arguments read.
    With *combine*, the step replaces those consecutive steps (``operations/step_combine.py``): it takes the
    last one's name, reads what the first one read, and the model is shown each one's code and settings, to
    write one step that makes the same table; trying it (``data step combine … --run``) says whether it does.
    Refused (``ValueError``) before any call when the name is taken or not a step's name, and after it when the
    answer can't be used, leaving no draft and no file."""
    from latris.ai.call import run_call
    from latris.ai.render import render
    from latris.operations.ai_calls import approver

    paths = require_project(root)
    recipe = recipes.get_recipe(recipe_query, paths.root)
    valid_name(name, "step")
    combination: Combination | None = None
    replaces: str | None = None
    if combine:
        named = step_combine.consecutive(recipe, combine)
        if name != named[-1].name:
            raise ValueError(f"a step that replaces steps {', '.join(s.name for s in named)} takes the name of the "
                             f"last of them, so what reads it reads the new one: propose it as {named[-1].name!r}")
        combination = Combination(steps=[s.id for s in named], names=[s.name for s in named],
                                  basis=recipe_drafts._basis(paths, recipe, named[-1], named[-1].id))
        replaces = named[-1].id
        inputs = {**named[0].inputs, **(inputs or {})}
        description = _combining(paths, named, description)
    else:
        recipe_edit._name_free(recipe, name, what="step")
    if not (description or "").strip():
        raise ValueError("say what the step should do: --description TEXT")
    assert description is not None
    fixed = dict(inputs or {})
    known = set(recipe.datasets) | {s.name for s in recipe.steps}
    unknown = sorted(v for v in fixed.values() if v not in known)
    if unknown:
        raise ValueError(f"recipe {recipe.name!r} has no dataset or step {unknown[0]!r} to read "
                         f"(it has: {', '.join(sorted(known)) or 'nothing yet'})")
    outcome = run_call(prompt_name=PROMPT, model_override=model, approver=approver(paths.root),
                       inputs={"recipe": recipe.id, "name": name, "description": description, "inputs": fixed},
                       confirm=lambda _r, _p: True, render=lambda parsed: render(PROMPT, parsed), root=paths.root)
    from latris.ai.proposals.data import ProposedStep

    answer = ProposedStep.model_validate(outcome.proposal_json or {})
    try:
        draft = _draft(paths, recipe, name, answer, fixed, interaction_id=outcome.interaction_id,
                       replaces=replaces, combines=combination)
    except ValueError as exc:
        _rejected(paths, outcome.interaction_id, str(exc))
        raise ValueError(f"the model's answer can't be used, so there is no draft: {exc}") from exc
    return Proposed(draft=draft, interaction_id=outcome.interaction_id, model=outcome.model)


def _rejected(paths: ProjectPaths, interaction_id: str, why: str) -> None:
    """Mark the call's answer as not taken, saying why."""
    from latris.ai.interactions import set_adoption
    from latris.operations.ai_calls import approver

    set_adoption(interaction_id, adoption="rejected", approved_by=approver(paths.root),
                 rejection_reason=f"not usable as a step: {why}", root=paths.root)


# ── Making the answer a draft ──────────────────────────────────────────────────────────────────────────


def _combining(paths: ProjectPaths, steps: Sequence[Step], description: str | None) -> str:
    """What the model is asked when a step is to replace *steps*: the person's words, if any, then each step's
    function, settings and code, in order."""
    lines = [description.strip()] if description and description.strip() else []
    lines.append(f"This step replaces the recipe's consecutive steps {', '.join(s.name for s in steps)}: it must make "
                 f"exactly the table the last of them makes (the same columns, types, rows and values), from what "
                 f"the first reads. They run in this order:")
    shown: set[str] = set()
    for step in steps:
        reads = ", ".join(f"{a}={s}" for a, s in step.inputs.items())
        lines.append(f"- step {step.name}: runs {step.run}, reads {reads}, settings "
                     f"{json.dumps(step.params, sort_keys=True, default=str)}")
        if step.file not in shown:
            shown.add(step.file)
            try:
                text = (paths.data_dir / step.file).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                text = "(its file can't be read)"
            lines.append(f"  The code of data/{step.file}:\n```python\n{text.rstrip()}\n```")
    return "\n".join(lines)


def _draft(
    paths: ProjectPaths, recipe: Recipe, name: str, answer: ProposedStep, fixed: Mapping[str, str], *,
    interaction_id: str, replaces: str | None = None, combines: Combination | None = None,
) -> DraftStep:
    """Check *answer* and keep it as a draft step. Writes the step's file (a template's copy, or the code) only
    once everything else about it holds, and takes it out again when the recipe check refuses it."""
    proposed_inputs = recipe_edit.parse_pairs(answer.inputs, "input")
    clash = sorted(a for a, v in fixed.items() if proposed_inputs.get(a, v) != v)
    if clash:
        raise ValueError(f"it changed input {clash[0]!r}, which was given as {fixed[clash[0]]!r}")
    wiring = {**proposed_inputs, **fixed}
    if combines is not None:
        first = recipe_edit._step(recipe, combines.steps[0])
        other = sorted(set(wiring.values()) - set(first.inputs.values()))
        if other:
            raise ValueError(f"it reads {other[0]!r}, which step {first.name!r}, the first it replaces, doesn't")
    params = recipe_edit.parse_settings(answer.settings)
    template: recipe_edit.Template | None = None
    text: str | None = None
    if answer.template:
        if answer.code or answer.function:
            raise ValueError(f"it gave both a template ({answer.template!r}) and code of its own")
        template = recipe_edit.get_template(answer.template) if answer.template in recipe_edit.template_names() \
            else None
        if template is None:
            raise ValueError(f"Latris ships no template {answer.template!r}")
        run = f"steps/{template.name}.py:{template.function}"
    else:
        if not (answer.code and answer.code.strip()) or not answer.function:
            raise ValueError("it gave neither a template nor a function and its code")
        text = _checked_code(answer.code, answer.function)
        file = _free_file(paths, name)
        run = f"steps/{file.name}:{answer.function}"
    step = Step(id=new_id("step"), name=name, run=run, inputs=wiring, params=params, key=list(answer.key),
                origin="ai-proposed", source_id=interaction_id, rationale=answer.rationale)
    if combines is not None:  # it stands where the last step it replaces stood, so it has that one's key (the model's
        # own isn't taken: the output's fingerprint wouldn't show it changed), checks and keep
        last = recipe_edit._step(recipe, combines.steps[-1])
        step = step.model_copy(update={"key": list(last.key), "keep": last.keep, "checks": list(last.checks)})
    after = recipe_drafts.with_draft(recipe, step, replaces)
    written: dict[str, str] = {}
    copied: list[Path] = []
    try:
        if template is not None:
            copied = recipe_edit._template_file(paths, template)[1]
        elif text is not None:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8", newline="\n")
            copied = [file]
            written[file.relative_to(paths.data_dir).as_posix()] = _sha(text)
        wrong = [p for p in recipes.problems_of(after, paths) if p.kind != "no_outputs"]
        if wrong:
            raise ValueError("; ".join(p.message for p in wrong))
        draft = DraftStep(id=new_id("draft"), recipe_id=recipe.id, recipe=recipe.name, step=step, replaces=replaces,
                          basis=recipe_drafts._basis(paths, recipe, step, replaces), run=None, written=written,
                          copied=[f.relative_to(paths.data_dir).as_posix() for f in copied], combines=combines)
        recipe_drafts._write(paths, draft)
    except BaseException:
        for f in copied:  # nothing is kept of an answer that couldn't be used
            f.unlink(missing_ok=True)
        raise
    return draft


def _checked_code(code: str, function: str) -> str:
    """*code* as a step's file: Python that defines *function* at its top level. Read, never run."""
    text = code.replace("\r\n", "\n")
    if not text.endswith("\n"):
        text += "\n"
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        raise ValueError(f"its code isn't Python ({exc.msg}, line {exc.lineno})") from exc
    defined = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
    if function not in defined:
        raise ValueError(f"its code defines no function {function!r} (it defines: {', '.join(defined) or 'none'})")
    return text


def _free_file(paths: ProjectPaths, name: str) -> Path:
    """``data/steps/<name>.py``, or the first of ``<name>_2.py``, ``<name>_3.py``… that no file has and that is
    no template's name: a proposal never writes over a file."""
    taken = set(recipe_edit.template_names())
    stem, n = name, 1
    while (paths.data_steps_dir / f"{stem}.py").exists() or stem in taken:
        n += 1
        stem = f"{name}_{n}"
    return paths.data_steps_dir / f"{stem}.py"


def _sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()

