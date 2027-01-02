"""Draft steps: try a step and see what it does before it joins the recipe (docs/engineering/DATA.md →
"Seeing each step": "A draft step").

``try_step`` runs a new step, or a new version of one of the recipe's steps (``replaces``), on its inputs
without changing the recipe, and answers with its view (``operations/step_view.py``) and its checks. What it
needs upstream is taken from earlier runs when their fingerprint still matches, and otherwise run for it.
Nothing of a try is recorded in the project: neither the draft's run nor an upstream step run for it is
appended to ``data/runs.jsonl``, and nothing is committed. The tables it makes go to the data store, which
is outside git. The draft itself is a file in ``.graph-tooling/drafts/``, a folder that ignores itself, so
it stays on this machine; no report reads it.

``keep_step`` adds a draft to its recipe as it was tried, held to the recipe check as every change is
(``operations/recipe_edit.py``), and commits it; ``discard_step`` removes it. A draft is discarded when what
it was tried against changes: the recipe, the code of the step or of any step it needs, or a dataset they
read (``DraftStep.basis``). A draft whose basis no longer matches isn't listed and can't be kept; the next
try, keep or discard removes it.

**Who proposed it.** A step tried while an AI agent drives is ``ai-proposed``, and stays so when a person
keeps it: the kept step carries the draft's origin, and the commit (the person's, as every commit is) says
``Provenance: ai-proposed``. A draft an AI wrote (``operations/step_proposals.py``) is tried in place
(``try_draft``, ``data step try <draft>``): it gets the run, and its step keeps its origin and the call's
``source_id``, so the step kept says which call wrote it.

Trying runs a project's own code, so it is the command line's, as ``data run`` is (DATA.md → "Where it
runs"); a server tries a draft only through a runner its host supplies (``operations/recipe_runner.py``), and
only then has a route that keeps one. Keeping, listing and discarding a draft run nothing.

**Code sent with a try.** A draft tried through a host's runner may carry the step's code as text
(``DraftStep.code``). The project's file is written from it only by ``keep_step``; until then every reader
of the step's code is given the text in place of the file (``operations/pending_code.py``), the draft's
basis covers both the text and what the project holds in its place, and discarding the draft leaves nothing.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from latris.operations import _actor, pending_code, recipe_edit, recipes, step_identity, step_view
from latris.operations._table_identity import table_fingerprint
from latris.operations.errors import NotFoundError
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import new_id
from latris.schema.common import now_utc
from latris.schema.recipes import DraftStep, Recipe, Step, valid_name

if TYPE_CHECKING:
    from latris.operations.step_view import StepView

# The drafts folder holds this, so git never sees what is in it.
_IGNORE_ALL = "# Draft steps stay on this machine (operations/recipe_drafts.py).\n*\n"


@dataclass(frozen=True)
class Tried:
    """What a try did: the draft, its view (None when it made no table to show) and the steps it needed
    upstream, by how each was had: ``reused`` (an earlier run's stored output, its fingerprint matching) or
    ``ran`` (run for this try, recorded nowhere)."""

    draft: DraftStep
    view: StepView | None
    reused: list[str] = field(default_factory=list)
    ran: list[str] = field(default_factory=list)


# ── Reading and writing drafts ─────────────────────────────────────────────────────────────────────────


def _write(paths: ProjectPaths, draft: DraftStep) -> None:
    folder = paths.data_drafts_dir
    folder.mkdir(parents=True, exist_ok=True)
    ignore = folder / ".gitignore"
    if not ignore.exists():
        ignore.write_text(_IGNORE_ALL, encoding="utf-8", newline="\n")
    dump_model(draft, paths.data_draft(draft.id))


def _all(paths: ProjectPaths) -> list[DraftStep]:
    folder = paths.data_drafts_dir
    if not folder.is_dir():
        return []
    drafts = [load_model(DraftStep, file) for file in sorted(folder.glob("draft_*.yaml"))]
    return sorted(drafts, key=lambda d: (d.tried_at, d.id))


def find_draft(paths: ProjectPaths, query: str) -> DraftStep:
    """A draft by its ID, or a prefix of it at least four characters after ``draft_``."""
    drafts = _all(paths)
    exact = [d for d in drafts if d.id == query]
    if exact:
        return exact[0]
    if query.startswith("draft_") and len(query) >= len("draft_") + 4:
        found = [d for d in drafts if d.id.startswith(query)]
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            raise ValueError(f"{query!r} begins {len(found)} drafts' IDs; give more of it")
    listed = ", ".join(f"{d.id} ({d.recipe}: {d.step.name})" for d in drafts) or "none"
    raise NotFoundError(f"no draft step {query!r} (drafts: {listed})")


def _remove(paths: ProjectPaths, draft: DraftStep) -> None:
    """Remove *draft* and any file copied in for it that nothing else uses (no recipe's step and no other
    draft runs it) and that is still the template's text: a copy someone has edited is their code, and stays."""
    paths.data_draft(draft.id).unlink(missing_ok=True)
    used = {step.file for recipe in recipes.list_recipes(paths.root) for step in recipe.steps}
    used |= {d.step.file for d in _all(paths) if d.id != draft.id}
    for file in draft.copied:
        mine = _unedited_copy(paths, file) if file not in draft.written else _unedited_written(paths, draft, file)
        if file not in used and mine:
            (paths.data_dir / file).unlink(missing_ok=True)


def _unedited_written(paths: ProjectPaths, draft: DraftStep, file: str) -> bool:
    """Whether ``data/<file>``, written for *draft* by a proposal (its code), is still as it was written."""
    try:
        text = (paths.data_dir / file).read_text(encoding="utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError):
        return False
    return draft.written[file] == "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _unedited_copy(paths: ProjectPaths, file: str) -> bool:
    """Whether ``data/<file>`` is a template's file exactly as Latris ships it (line endings aside)."""
    path = paths.data_dir / file
    if not path.is_file() or path.stem not in recipe_edit.template_names():
        return False
    try:
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError):
        return False
    return text == recipe_edit.get_template(path.stem).text


# ── What a draft was tried against ─────────────────────────────────────────────────────────────────────


def with_draft(recipe: Recipe, step: Step, replaces: str | None, drops: Sequence[str] = ()) -> Recipe:
    """*recipe* with *step* in it: in place of the step it replaces, or added at the end; without the steps
    *drops* names by ID (the others a combined draft replaces: ``operations/step_combine.py``)."""
    if replaces is None:
        steps = [*(s.model_dump() for s in recipe.steps if s.id not in drops), step.model_dump()]
    else:
        steps = [step.model_dump() if s.id == replaces else s.model_dump() for s in recipe.steps
                 if s.id not in drops]
    return Recipe.model_validate({**recipe.model_dump(), "steps": steps})


def _basis(paths: ProjectPaths, recipe: Recipe, step: Step, replaces: str | None,
           code: Mapping[str, str] | None = None) -> str:
    """The fingerprint of what a draft of *step* is tried against: the recipe as it is (without the draft),
    the code of the draft and of every step it needs (their files and what those import), and each dataset
    they read. Nothing is run to work it out.

    *code* is the step's code as it was sent with the try (``DraftStep.code``): it is read in place of the
    files it names, and the basis then also covers what the project holds at each of those files (nothing,
    for a new file), so a draft isn't kept over a file that changed after it was tried."""
    if code:
        with pending_code.holding(paths, code):
            tried = _basis(paths, recipe, step, replaces)
        held = {name: (step_identity._text_fingerprint(paths.data_dir / name)
                       if (paths.data_dir / name).is_file() else None) for name in sorted(code)}
        text = step_identity.canonical({"tried": tried, "in_place_of": held})
        return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
    after = with_draft(recipe, step, replaces)
    needed = recipes.needed(after, [step.name])
    entries: list[Path] = []
    for s in needed:
        entries.append(paths.data_dir / s.file)
        entries += [paths.data_dir / c.file for c in s.checks if c.file]
    code = step_identity.code_identity(paths, [e for e in entries if e.is_file()], "").files
    datasets: dict[str, str] = {}
    for s in needed:
        for source in s.inputs.values():
            if source in after.datasets and source not in datasets:
                try:
                    datasets[source] = table_fingerprint(recipes._dataset_table(paths, after.datasets[source]))
                except Exception as exc:  # noqa: BLE001 - a dataset that can't be read: that is its state
                    datasets[source] = f"unreadable: {type(exc).__name__}"
    text = step_identity.canonical({"recipe": recipe.model_dump(mode="json"), "code": code, "datasets": datasets,
                                    "rules": step_identity.RULES})
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _current(paths: ProjectPaths, draft: DraftStep) -> bool:
    """Whether what *draft* was tried against is as it was."""
    try:
        recipe = recipes.get_recipe(draft.recipe_id, paths.root)
    except NotFoundError:
        return False
    if draft.replaces is not None and draft.replaces not in {s.id for s in recipe.steps}:
        return False
    try:
        if _basis(paths, recipe, draft.step, draft.replaces, draft.code) != draft.basis:
            return False
        combined = draft.combines  # the steps it replaces, compared as they were (``operations/step_combine.py``)
        if combined is None:
            return True
        steps = {s.id: s for s in recipe.steps}
        if any(i not in steps for i in combined.steps) or combined.basis is None:
            return False
        last = steps[combined.steps[-1]]
        return _basis(paths, recipe, last, last.id) == combined.basis
    except (ValueError, OSError):
        return False


def _sweep(paths: ProjectPaths) -> None:
    """Discard every draft whose basis has changed."""
    for draft in _all(paths):
        if not _current(paths, draft):
            _remove(paths, draft)


# ── Try ────────────────────────────────────────────────────────────────────────────────────────────────


def _draft_step(
    paths: ProjectPaths, recipe: Recipe, name: str, *, replace: str | None, template: str | None,
    run: str | None, inputs: Mapping[str, str], params: Mapping[str, Any], key: Sequence[str] | None,
    rationale: str | None, ai: bool,
) -> Step:
    """The step a try runs. Nothing is written: a template's file is copied in only once the step is
    whole (``try_step``), so a refusal here leaves nothing behind."""
    valid_name(name, "step")
    if template is not None and run is not None:
        raise ValueError("give the step's code once: --template NAME or --run FILE:FUNCTION, not both")
    if template is not None:
        found = recipe_edit.get_template(template)
        new_run: str | None = f"steps/{found.name}.py:{found.function}"
    elif run is not None:
        new_run = recipe_edit._run_of(paths, run)
    else:
        new_run = None
    if replace is None:
        if new_run is None:
            raise ValueError("give the step's code: --template NAME (a template Latris ships) or --run "
                             "FILE:FUNCTION (a function under data/steps/); or --replace STEP to try a new "
                             "version of one of the recipe's steps")
        recipe_edit._name_free(recipe, name, what="step")
        step = Step(id=new_id("step"), name=name, run=new_run, inputs=dict(inputs), params=dict(params),
                    key=list(key or []), **{**recipe_edit._origin(ai), "rationale": rationale or ""})
        return step
    base = recipe_edit._step(recipe, replace)
    if name != base.name:
        raise ValueError(f"a new version of step {base.name!r} keeps its name: try it as {base.name!r}, and "
                         "rename it once it is kept (latris data step rename)")
    data = base.model_dump()
    data.update(run=new_run or base.run, inputs={**base.inputs, **inputs}, params={**base.params, **params},
                checked=None)  # a changed step is no longer a person's checked step (PROVENANCE.md → "One ladder")
    if key is not None:
        data["key"] = list(key)
    if rationale is not None:
        data["rationale"] = rationale
    if ai:
        data["origin"] = "ai-proposed"
    return Step.model_validate(data)


def try_step(
    recipe_query: str, name: str, *, replace: str | None = None, template: str | None = None,
    run: str | None = None, inputs: Mapping[str, str] | None = None, params: Mapping[str, Any] | None = None,
    key: Sequence[str] | None = None, rationale: str | None = None, ai: bool = False,
    sample: int = step_view.SAMPLE_ROWS, listed: int = step_view.LISTED, root: Path | None = None,
) -> Tried:
    """Run a draft of a step on its inputs without changing the recipe: a new step (``template`` or ``run``
    gives its code), or a new version of the step ``replace`` names (new settings, inputs, key or code).

    The recipe with the draft in it is held to the recipe check first, as a change is (bar naming no outputs
    yet), and refused while anything is wrong. The steps the draft needs are reused when an earlier run's
    stored output still matches their fingerprint, and run otherwise; none of it is recorded. The draft is
    kept on this machine until it is kept in the recipe or discarded."""
    for what, value in (("sample", sample), ("listed", listed)):
        if not 0 <= value <= step_view.MOST:
            raise ValueError(f"{what} is {value}: give a number from 0 to {step_view.MOST}")
    paths = require_project(root)
    recipe = recipes.get_recipe(recipe_query, paths.root)
    _sweep(paths)
    step = _draft_step(paths, recipe, name, replace=replace, template=template, run=run,
                       inputs=inputs or {}, params=params or {}, key=key, rationale=rationale, ai=ai)
    replaces = None if replace is None else step.id
    copied: list[Path] = []
    try:
        if template is not None:
            copied = recipe_edit._template_file(paths, recipe_edit.get_template(template))[1]
        tried = _try(paths, recipe, step, replaces, copied, sample=sample, listed=listed)
    except BaseException:
        for file in copied:  # nothing is kept of a try that couldn't run
            file.unlink(missing_ok=True)
        raise
    return tried


def draft_to_try(paths: ProjectPaths, query: str) -> DraftStep:
    """The draft *query* names, when it can be tried in place: here (``try_draft``) or through a host's runner
    (``recipe_runner.start_try_draft``). Refused, and the draft discarded, when what it was written or tried
    against has changed since; refused when it is a combined draft, which is tried with its steps beside it."""
    if not query.startswith("draft_"):
        raise ValueError(f"{query!r} isn't a draft's ID: give a draft's ID alone (draft_…, as `latris data step "
                         "drafts` lists them) to try that draft, or a recipe and a step's name to try a new one")
    draft = find_draft(paths, query)
    if not _current(paths, draft):
        _remove(paths, draft)
        raise ValueError(f"draft {draft.id} ({draft.step.name} in {draft.recipe}) was written against a recipe, "
                         "code or data that has changed since, so it is discarded: propose or try it again")
    combined = draft.combines
    if combined is not None:
        raise ValueError(f"draft {draft.id} replaces steps {', '.join(combined.names)}: try it with latris data "
                         f"step combine {draft.recipe} {' '.join(combined.names)} --run {draft.step.run}, which "
                         "also says whether its output is identical to theirs")
    return draft


def try_draft(
    query: str, *, ai: bool = False, sample: int = step_view.SAMPLE_ROWS, listed: int = step_view.LISTED,
    root: Path | None = None,
) -> Tried:
    """Run a draft that is already on this machine, in place: the same draft gets the run, and no second one
    is made. This is how a draft an AI wrote (``data step propose``), which nothing has run, is tried: its step
    stays ``ai-proposed`` with the call's ``source_id``, so the step that is kept still says who wrote it. A
    draft tried before is run again the same way.

    Refused, and the draft discarded, when what it was written or tried against has changed since, as
    ``keep_step`` refuses one. A combined draft is tried with ``data step combine``, which also says whether
    its output is identical to the steps' it replaces; a draft whose code was sent with a try through a
    host's runner is tried there again."""
    for what, value in (("sample", sample), ("listed", listed)):
        if not 0 <= value <= step_view.MOST:
            raise ValueError(f"{what} is {value}: give a number from 0 to {step_view.MOST}")
    paths = require_project(root)
    draft = draft_to_try(paths, query)
    if draft.code:
        raise ValueError(f"draft {draft.id} was tried with code sent to a host's runner, which this project "
                         "doesn't hold yet: try it there again, or keep or discard it")
    recipe = recipes.get_recipe(draft.recipe_id, paths.root)
    step = draft.step
    if ai and step.origin != "ai-proposed":  # an agent running a person's draft: as `try_step` marks it
        step = step.model_copy(update={"origin": "ai-proposed"})
    return _try(paths, recipe, step, draft.replaces, [], sample=sample, listed=listed, draft=draft)


def _try(
    paths: ProjectPaths, recipe: Recipe, step: Step, replaces: str | None, copied: list[Path], *,
    sample: int, listed: int, draft: DraftStep | None = None,
) -> Tried:
    """Run *step* as a draft. With *draft*, it is that draft's run: the draft keeps its ID, the files copied
    in for it and its step's provenance, and gets the run, its basis and the time of the try."""
    after = with_draft(recipe, step, replaces)
    wrong = [p for p in recipes.problems_of(after, paths) if p.kind != "no_outputs"]
    if wrong:
        raise recipes.RecipeError(after.name, wrong)
    recipes._require_table_libraries()
    steps = recipes.needed(after, [step.name])
    running = recipes._Running(paths=paths, recipe=after, commit=recipes._head(paths.root),
                               author=_actor.author(paths.root), environment=step_identity.environment(),
                               record=False, earlier=recipes._earlier_runs(paths), compute={step.name})
    ran: list[str] = []
    with recipes._step_code(paths) as load, running.opened:
        functions, check_functions = recipes._load_functions(after, steps, load, paths)
        running.again = recipes.calling_again(running, functions, check_functions)
        for s in steps:
            try:
                identity: dict[str, Any] | None = recipes._identity(running, s)
            except Exception:  # noqa: BLE001 - an input that can't be read: the step's run says why
                identity = None
            earlier = recipes._reusable(running, s, identity["fingerprint"]) if identity else None
            if s.name != step.name and earlier is not None:
                running.made[s.name] = earlier
                running.reused.append(s.name)
                continue
            record = recipes._run_step(running, s, functions[s.name], check_functions[s.name], identity)
            running.made[s.name] = record
            if s.name != step.name:
                ran.append(s.name)
                if not record.succeeded:
                    raise ValueError(f"step {s.name!r}, which the draft reads, failed: {record.error}. Run the "
                                     f"recipe to see it (latris data run {recipe.name})")
    result = running.made[step.name]
    # Worked out once the try has run: a dataset the run fetched from the remote is read as it now is here,
    # so the draft isn't taken for one tried against data that has since changed.
    basis = _basis(paths, recipe, step, replaces)
    if draft is not None:
        draft = draft.model_copy(update={"step": step, "recipe": recipe.name, "basis": basis, "run": result,
                                         "tried_at": now_utc()})
    else:
        draft = DraftStep(id=new_id("draft"), recipe_id=recipe.id, recipe=recipe.name, step=step,
                          replaces=replaces, basis=basis, run=result,
                          copied=[f.relative_to(paths.data_dir).as_posix() for f in copied])
    _write(paths, draft)
    view = None
    if result.stored_as is not None and result.output_type == "table":
        output = recipes._from_store(paths.root, result.stored_as)
        tables: dict[str, tuple[Any, str | None]] = {}
        for argument, source in step.inputs.items():
            try:
                kind = running.kind_of(source)
                tables[argument] = ((running.table(source)[0], None) if kind.name == "table"
                                    else (None, f"{source!r} is {kind.said}, which a table's view doesn't show"))
            except Exception as exc:  # noqa: BLE001 - an input that couldn't be read: the run says why
                tables[argument] = (None, f"{source!r} can't be read ({type(exc).__name__}: {exc})")
        view = step_view.view_of_run(after, step, result, output, tables, sample=sample, listed=listed)
    return Tried(draft=draft, view=view, reused=list(running.reused), ran=ran)


# ── Keep, discard, list ────────────────────────────────────────────────────────────────────────────────


def keep_step(query: str, *, ai: bool = False, root: Path | None = None) -> tuple[DraftStep, Step, str]:
    """Add a draft to its recipe as it was tried, and commit it with any file copied in for it. Refused when
    what it was tried against has changed since (the draft is then discarded) or its run failed."""
    paths = require_project(root)
    draft = find_draft(paths, query)
    if not _current(paths, draft):
        _remove(paths, draft)
        raise ValueError(f"draft {draft.id} ({draft.step.name} in {draft.recipe}) was tried against a recipe, "
                         "code or data that has changed since, so it is discarded: try it again")
    combined = draft.combines
    if draft.run is None:
        how = (f"latris data step combine {draft.recipe} {' '.join(combined.names)} --run {draft.step.run}"
               if combined is not None else
               f"latris data step try {draft.id}")
        raise ValueError(f"draft {draft.id} ({draft.step.name}) hasn't been tried: nothing has run it. Try it "
                         f"first ({how}), or discard it")
    if not draft.run.succeeded:
        raise ValueError(f"draft {draft.id} ({draft.step.name}) failed when it was tried ({draft.run.error}): "
                         "change it and try it again, or discard it")
    if combined is not None and (combined.output is None or draft.run.output != combined.output):
        raise ValueError(f"draft {draft.id} doesn't make what steps {', '.join(combined.names)} make, so it can't "
                         f"replace them: {combined.difference or 'its output differs'}. Change it and try it "
                         "again, or discard it")
    recipe = recipes.get_recipe(draft.recipe_id, paths.root)
    drops = [] if combined is None else [i for i in combined.steps if i != draft.replaces]
    after = with_draft(recipe, draft.step, draft.replaces, drops)
    proposed = ai or draft.step.origin == "ai-proposed"
    if combined is not None:
        subject = (f"Recipe {recipe.name}: combine steps {', '.join(combined.names)} into {draft.step.name} "
                   "(tried as a draft, output identical)")
        replaced = "".join(f"\nreplaces: {n} ({i})" for n, i in zip(combined.names, combined.steps, strict=True))
    else:
        what = "replace" if draft.replaces else "add"
        subject = f"Recipe {recipe.name}: {what} step {draft.step.name} (tried as a draft)"
        replaced = ""
    # Code sent with the try is written now, and not before: the project holds it from the commit that
    # keeps the step. Anything that stops the keep puts the files back as they were.
    written, before = pending_code.write(paths, draft.code)
    if written:  # the recipe's file goes back with them, so the draft still stands against what it was tried on
        before[paths.data_recipe(after.name)] = paths.data_recipe(after.name).read_bytes()
    try:
        sha = _commit_kept(paths, draft, recipe, after, proposed, subject, replaced, written)
    except BaseException:
        # Out of the index too: a commit that failed after staging must not leave the code for the next one.
        git.unstage(paths.root, list(before))
        pending_code.restore(before)
        raise
    paths.data_draft(draft.id).unlink(missing_ok=True)
    return draft, draft.step, sha


def _commit_kept(paths: ProjectPaths, draft: DraftStep, recipe: Recipe, after: Recipe, proposed: bool,
                 subject: str, replaced: str, written: Sequence[Path]) -> str:
    """Commit *after*, the recipe with *draft* kept in it, with the files that go with the step."""
    assert draft.run is not None
    files = sorted({*_template_files(paths, draft), *written})
    # The steps a combination takes out are removed as `data step remove` removes one: the evidence about each
    # goes with it, what was argued about it stays. An ordinary replacement keeps its step's ID, so nothing goes.
    removed = {s.id for s in recipe.steps} - {s.id for s in after.steps}
    if removed:
        from latris.operations.provenance import drop_evidence_about

        evidence_file, _ = drop_evidence_about(paths, removed)
        files += [evidence_file] if evidence_file is not None else []
    # A step kept from a template comes with the template's tests, as one added from it does; a combined step
    # is no different (its code is usually the project's own, and then nothing comes).
    template = recipe_edit.code_origin(paths, draft.step).template
    with recipe_edit.template_tests(paths, after, draft.step, template) as tests:
        sha = recipe_edit._save(paths, after, ai=proposed, subject=subject,
                                body=f"step: {draft.step.id}\nrun: {draft.step.run}\ndraft: {draft.id}\n"
                                     f"output: {draft.run.output}{replaced}",
                                files=[*files, *tests])
    return sha


def _template_files(paths: ProjectPaths, draft: DraftStep) -> list[Path]:
    """The template files a kept draft's step runs, committed with it: those copied in for this draft, and
    the step's own file when it is a template's, though another draft copied it in (it may be uncommitted)."""
    files = {paths.data_dir / f for f in draft.copied}
    if recipe_edit.code_origin(paths, draft.step).template is not None:
        files.add(paths.data_dir / draft.step.file)
    return sorted(f for f in files if f.is_file())


def discard_step(query: str, root: Path | None = None) -> DraftStep:
    """Remove a draft, and any file copied in for it that nothing else uses."""
    paths = require_project(root)
    draft = find_draft(paths, query)
    _remove(paths, draft)
    return draft


def list_drafts(recipe: str | None = None, root: Path | None = None) -> list[DraftStep]:
    """The drafts on this machine, oldest first; of one recipe (by name or ID) when given. A draft whose basis
    has changed is discarded, so it isn't listed (it is removed by the next try, keep or discard)."""
    paths = require_project(root)
    wanted = recipes.get_recipe(recipe, paths.root).id if recipe is not None else None
    return [d for d in _all(paths) if (wanted is None or d.recipe_id == wanted) and _current(paths, d)]
