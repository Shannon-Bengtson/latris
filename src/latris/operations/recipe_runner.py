"""A recipe run handed to a runner a host supplies (docs/engineering/DATA.md → "Where it runs").

A server that hosts Latris for other people runs no step code in its own process. Whoever hosts it can
supply a ``Runner``: something that runs a whole recipe run in a sandbox of its own. This module is the
library's side of that, and sets nothing about how the isolation is done:

- ``request_for_run`` and ``start_try`` make the ``RunRequest`` (``schema/hosted_runs.py``): the recipe, the
  code its steps use, its datasets by the fingerprint of their bytes (and a table that a step asks for
  lazily, with the copy of its table that step scans), and the steps whose tables are asked for. A run of a
  recipe also asks for each step's own chart (``Step.chart``), and carries the chart's code beside the
  step's; a try asks for none. Nothing is run or imported to make one: step files are read as text.
- ``start_run`` and ``start_try`` hand it to the runner, which answers at once with a run id, and note the
  run under ``.graph-tooling/runs/`` (on this machine only, never committed). ``start_try_draft`` hands over
  a try of a draft that is already there, in place: once settled, that draft has the run, and its step is as
  it was (a draft an AI wrote stays ``ai-proposed``, with the call's ``source_id``).
- ``follow`` asks the runner where the run stands, ``cancel`` asks it to stop, and ``settle`` takes a
  finished run's results. **Nothing a runner returns is stored unchecked** (``accept``): every record must
  read as the one a run of Latris's own would have written for the request (of a step the run needed, wired
  and set as the request says, with inputs that are the request's data or an earlier record's output, the
  request's code, its own fingerprint, and one whole output or none); every output asked for must have
  come back, its bytes matching their fingerprint and reading as what its record describes; and only the
  outputs asked for are stored. The drawings of the steps' own charts a runner returns have checks of their
  own (``_charts_checked``), one drawing at a time: one that fails them is refused alone, with why, and the
  step's record stands.
- ``run_request`` carries a request out in an empty folder with Latris's own runner. It is what a host's
  sandbox calls: a request and the bytes of its inputs are all it is given.

``start_combine`` hands over the two runs of ``data step combine`` (DATA.md → "Combining steps"): the draft
tried in place of consecutive steps, and those steps as they are, each a request of its own and each checked
as any run's results are. The note is one, under the draft's run id, and its state is of the two together.

A run of a recipe that is accepted is recorded as ``data run`` records one: its records appended to
``data/runs.jsonl``, the drawings taken appended to ``data/charts.jsonl``, and both committed. A try is
recorded as ``data step try`` records one: a draft on this machine, and nothing else.

Every step of a handed-over run runs: a stored result isn't reused, since a step's fingerprint covers the
environment it runs in, which only the runner knows.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import tempfile
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, TypeVar

from latris.operations import (
    _actor,
    data_access,
    data_kinds,
    pending_code,
    recipe_drafts,
    recipe_edit,
    recipes,
    step_charts,
    step_combine,
    step_identity,
)
from latris.operations import datasets as dataset_ops
from latris.operations.commit import auto_commit
from latris.operations.errors import NotFoundError
from latris.repo import git, store
from latris.repo.layout import ProjectPaths, contained_path
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_jsonl_append, dump_model, load_model
from latris.schema import Dataset, new_id
from latris.schema.common import now_utc
from latris.schema.fingerprint import fingerprint_from_hex
from latris.schema.hosted_runs import (
    ComparedRun,
    RefusedChart,
    RunInput,
    RunRequest,
    RunResults,
    RunState,
    SubmittedRun,
    valid_run_id,
)
from latris.schema.recipes import (
    ChartRun,
    CodeIdentity,
    Combination,
    DraftStep,
    Environment,
    Recipe,
    Step,
    StepRun,
    valid_name,
)

if TYPE_CHECKING:

    from latris.operations.step_view import StepView

T = TypeVar("T")

# Gives an object's bytes by its fingerprint, in pieces; ``LookupError`` when it has no such object.
ReadObject = Callable[[str], Iterator[bytes]]

_BLOCK = 1024 * 1024  # bytes hashed or copied at a time
_KEPT = timedelta(days=1)  # how long the note of a run that has ended is kept
# The notes folder holds this, so git never sees what is in it.
_IGNORE_ALL = "# Runs handed to a host's runner are noted on this machine only (operations/recipe_runner.py).\n*\n"


class Runner(Protocol):
    """What a host supplies to run recipes (``server/recipe_runner.register_runner``).

    ``submit`` is handed one self-contained request, and ``read``, which gives the bytes of each of the
    request's inputs by its fingerprint for as long as the call lasts; it answers at once with an id of
    its own for the run, and runs it when and where it likes. ``state`` says where a run stands.
    ``results`` gives a finished run's records, names its outputs and gives the drawings of the charts asked
    for; ``output`` gives the bytes of one object of those: an output's, or a drawing's figure.
    ``cancel`` stops a run that hasn't finished and says where it then stands. Each may raise: whatever it
    raises reaches the caller as a ``RunnerError``."""

    def submit(self, request: RunRequest, read: ReadObject) -> str: ...

    def state(self, run_id: str) -> RunState: ...

    def results(self, run_id: str) -> RunResults: ...

    def output(self, run_id: str, fingerprint: str) -> Iterator[bytes]: ...

    def cancel(self, run_id: str) -> RunState: ...


class RunnerError(Exception):
    """The host's runner failed, or answered with something that isn't an answer."""


class ResultsRefused(ValueError):
    """A finished run's results didn't hold to the request, so none of them was stored."""


class _NoDraft(ResultsRefused):
    """A try's results are left where they are for a reason that isn't a fault in them: its message is the
    whole reason."""


def _ask(what: str, call: Callable[[], Any], model: type[T] | None = None) -> T:
    """What the runner answers to *call*, read as *model*; ``RunnerError`` when it raises or the answer
    isn't one."""
    try:
        answer = call()
        return answer if model is None else model.model_validate(answer)  # type: ignore[attr-defined,no-any-return]
    except RunnerError:
        raise
    except Exception as exc:  # noqa: BLE001 - whatever a host's runner raises
        raise RunnerError(f"the runner couldn't {what} ({type(exc).__name__}: {exc})") from exc


# ── Making a request ───────────────────────────────────────────────────────────────────────────────────


def _request(
    paths: ProjectPaths, recipe: Recipe, outputs: Sequence[str], *, draft: Step | None = None,
    replaces: str | None = None, sent: Mapping[str, str] | None = None, charts: bool = False,
) -> tuple[RunRequest, dict[str, Path]]:
    """The request to run *outputs* of *recipe* (with *draft* in it, when given), and the file that holds
    each input's bytes, by fingerprint. Reads files; runs and imports nothing. *sent* is the code sent with
    a try (each file's path from ``data/``): the caller holds it (``pending_code.holding``), so it is read
    here in place of the project's file, and it is always uncommitted. With *charts*, the request asks for
    the own chart of each of its steps that names one, and holds the chart's code with the step's."""
    after = recipe if draft is None else recipe_drafts.with_draft(recipe, draft, replaces)
    steps = recipes.needed(after, outputs)
    asked = [step.name for step in steps if charts and step.chart is not None]
    entries: list[Path] = []
    for step in steps:
        entries.append(paths.data_dir / step.file)
        entries += [paths.data_dir / check.file for check in step.checks if check.file]
        if step.name in asked:
            entries.append(paths.data_dir / step_charts.code_of(step).file)
    data_dir = paths.data_dir.resolve()
    code: dict[str, str] = {}
    for file in step_identity.code_files(paths, entries):
        name = file.relative_to(data_dir).as_posix()
        try:
            code[name] = pending_code.read_bytes(file).replace(b"\r\n", b"\n").decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError(f"data/{name} isn't written in UTF-8, so it can't be handed to the runner") from None
    commit = recipes._head(paths.root)
    root = paths.root.resolve()
    uncommitted = [name for name in code if not commit or name in (sent or {}) or git.paths_uncommitted(
        paths.root, [(data_dir / name).relative_to(root).as_posix()])]
    inputs: dict[str, RunInput] = {}
    files: dict[str, Path] = {}
    scanned = _scanned(paths, steps)
    for step in steps:
        for source in step.inputs.values():
            if source in after.datasets and source not in inputs:
                dataset = dataset_ops.get_dataset(after.datasets[source], root=paths.root)
                # The dataset's objects in the store (its kind says which), each checked against its
                # fingerprint first.
                data_access.dataset_bytes(dataset, paths)
                objects = data_kinds.of(dataset.kind).objects(paths.root, dataset.fingerprint)
                for fingerprint in objects:
                    files[fingerprint] = _checked_object(paths, dataset, fingerprint)
                copy = _copy_for(paths, dataset) if source in scanned else {}
                if copy and copy["table_stored_as"] not in objects:
                    files[copy["table_stored_as"]] = _checked_object(paths, dataset, copy["table_stored_as"])
                    objects = [*objects, copy["table_stored_as"]]
                inputs[source] = RunInput(dataset_id=dataset.id, fingerprint=dataset.fingerprint,
                                          format=dataset.format, kind=dataset.kind, objects=objects[1:], **copy)
    request = RunRequest(recipe=recipe, draft=draft, replaces=replaces, code=code, uncommitted=uncommitted,
                         inputs=inputs, outputs=list(outputs), charts=asked, recipe_commit=commit,
                         author=_actor.author(paths.root))
    return request, files


def _scanned(paths: ProjectPaths, steps: Iterable[Step]) -> set[str]:
    """The sources some of *steps* asks for lazily, as a pyarrow dataset, read from each step file's text
    (``data_kinds.scans_asked_in_text``): nothing is imported or run. A file that can't be read asks for
    nothing here; the run says what is wrong with it."""
    out: set[str] = set()
    for step in steps:
        try:
            text = pending_code.read_text(recipes._step_file(paths, step))
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        asked = data_kinds.scans_asked_in_text(text, step.function)
        out |= {source for argument, source in step.inputs.items() if argument in asked}
    return out


def _copy_for(paths: ProjectPaths, dataset: Dataset) -> dict[str, str]:
    """What a run's input says of the copy of *dataset*'s table a lazy step scans (``RunInput``): the copy its
    registration names and the table's fingerprint, when it is a table that has one here. Nothing when it
    hasn't: the runner then reads the table whole to scan it, as a run here does without a copy. A copy only
    the project's remote holds isn't fetched for it: a request is made by a route, and nothing a route
    reaches makes the server reach a remote (#403; ``data_remote.ensure`` is a run's alone)."""
    if dataset.kind != "table" or dataset.table_stored_as is None or dataset.table_fingerprint is None:
        return {}
    if not store.has(paths.root, dataset.table_stored_as):
        return {}
    return {"table_stored_as": dataset.table_stored_as, "table_fingerprint": dataset.table_fingerprint}


def _checked_object(paths: ProjectPaths, dataset: Any, fingerprint: str) -> Path:
    """The object *fingerprint* of *dataset*'s bytes, checked against its fingerprint."""
    try:
        store.verify(paths.root, fingerprint)
    except store.MissingObjectError:
        raise data_access.MissingDataError(f"dataset {dataset.name!r}", fingerprint, dataset.location) from None
    except store.CorruptObjectError:
        raise data_access.CorruptDataError(f"dataset {dataset.name!r}", fingerprint) from None
    return store.path(paths.root, fingerprint)


def _reader(files: Mapping[str, Path]) -> ReadObject:
    def read(fingerprint: str) -> Iterator[bytes]:
        if fingerprint not in files:
            raise LookupError(f"{fingerprint} is no input of this run")
        with open(files[fingerprint], "rb") as fh:
            while chunk := fh.read(_BLOCK):
                yield chunk

    return read


def request_for_run(
    query: str, *, output: str | None = None, root: Path | None = None,
) -> tuple[RunRequest, dict[str, Path]]:
    """The request for a run of a recipe: its outputs (or the one *output*) and the steps marked ``keep``
    that they need, and the own chart of each step of the run that names one. Refused, as ``data run``
    refuses, while the recipe's wiring doesn't fit its functions."""
    paths = require_project(root)
    recipe = recipes.get_recipe(query, paths.root)
    problems = recipes.problems_of(recipe, paths)
    if problems:
        raise recipes.RecipeError(recipe.name, problems)
    if output is not None and output not in recipe.outputs:
        raise ValueError(f"{output!r} isn't an output of recipe {recipe.name!r} "
                         f"(outputs: {recipes._listed(recipe.outputs)})")
    wanted = [output] if output is not None else list(recipe.outputs)
    kept = [step.name for step in recipes.needed(recipe, wanted) if step.keep and step.name not in wanted]
    return _request(paths, recipe, [*wanted, *kept], charts=True)


# ── The server's notes ─────────────────────────────────────────────────────────────────────────────────


def _write(paths: ProjectPaths, run: SubmittedRun) -> None:
    folder = paths.data_submitted_runs_dir
    folder.mkdir(parents=True, exist_ok=True)
    ignore = folder / ".gitignore"
    if not ignore.exists():
        ignore.write_text(_IGNORE_ALL, encoding="utf-8", newline="\n")
    dump_model(run, paths.data_submitted_run(run.run_id))


def get_run(run_id: str, root: Path | None = None) -> SubmittedRun:
    """The note of a run handed to the runner; ``NotFoundError`` when there is none by that id."""
    paths = require_project(root)
    try:
        file = paths.data_submitted_run(valid_run_id(run_id))
    except ValueError:
        raise NotFoundError(f"no run {run_id!r} was handed to the runner from this project") from None
    if not file.is_file():
        raise NotFoundError(f"no run {run_id!r} was handed to the runner from this project (the note of a "
                            "run is kept for a day after it ends)")
    return load_model(SubmittedRun, file)


def _sweep(paths: ProjectPaths) -> None:
    """Forget the runs that ended more than a day ago."""
    folder = paths.data_submitted_runs_dir
    if not folder.is_dir():
        return
    for file in sorted(folder.glob("*.yaml")):
        try:
            run = load_model(SubmittedRun, file)
        except Exception:  # noqa: BLE001 - a note that can't be read is no run's any more
            file.unlink(missing_ok=True)
            continue
        if run.settled_at is not None and now_utc() - run.settled_at > _KEPT:
            file.unlink(missing_ok=True)


def _uncopy(paths: ProjectPaths, run: SubmittedRun) -> None:
    """Take out the template files copied in for a try that made no draft, as a failed ``data step try``
    does: unless a step or a draft uses one, or someone has edited it."""
    used = {step.file for recipe in recipes.list_recipes(paths.root) for step in recipe.steps}
    used |= {draft.step.file for draft in recipe_drafts._all(paths)}
    for file in run.copied:
        if file not in used and recipe_drafts._unedited_copy(paths, file):
            (paths.data_dir / file).unlink(missing_ok=True)


def _end(paths: ProjectPaths, run: SubmittedRun, state: str, error: str | None) -> SubmittedRun:
    """Settle *run* as one that made nothing: ``failed`` or ``cancelled``."""
    ended = run.model_copy(update={"state": state, "error": error, "place": None, "step": None,
                                   "settled_at": now_utc()})
    if run.kind != "run":
        _uncopy(paths, run)
    _write(paths, ended)
    return ended


# ── Handing a run over ─────────────────────────────────────────────────────────────────────────────────


def _hand_over(runner: Runner, paths: ProjectPaths, request: RunRequest, files: Mapping[str, Path],
               taken: Sequence[str] = ()) -> str:
    """Hand *request* to the runner; the id it gives the run, held to being one no other run has (the notes',
    and *taken*)."""
    run_id: str = _ask("take the run", lambda: runner.submit(request, _reader(files)))
    try:
        valid_run_id(run_id)
    except ValueError as exc:
        raise RunnerError(f"the runner answered with a run id that can't be used: {exc}") from None
    if paths.data_submitted_run(run_id).exists() or run_id in taken:
        raise RunnerError(f"the runner answered with run id {run_id!r}, which it gave an earlier run")
    return run_id


def _submit(runner: Runner, paths: ProjectPaths, request: RunRequest, files: Mapping[str, Path],
            **noted: Any) -> SubmittedRun:
    _sweep(paths)
    compared: ComparedRun | None = noted.get("compared")
    run_id = _hand_over(runner, paths, request, files, [compared.run_id] if compared is not None else [])
    run = SubmittedRun(run_id=run_id, request=request, **noted)
    _write(paths, run)
    return run


def start_run(runner: Runner, query: str, *, output: str | None = None, root: Path | None = None) -> SubmittedRun:
    """Hand a run of a recipe to *runner*, and note it. Nothing runs here."""
    paths = require_project(root)
    request, files = request_for_run(query, output=output, root=paths.root)
    return _submit(runner, paths, request, files, kind="run")


def start_try(
    runner: Runner, recipe_query: str, name: str, *, replace: str | None = None, template: str | None = None,
    run: str | None = None, inputs: Mapping[str, str] | None = None, params: Mapping[str, Any] | None = None,
    key: Sequence[str] | None = None, rationale: str | None = None, ai: bool = False,
    sample: int | None = None, listed: int | None = None, code: Mapping[str, str] | None = None,
    root: Path | None = None,
) -> SubmittedRun:
    """Hand a try of a draft step to *runner*, and note it: the step ``data step try`` would run, held to
    the same checks first. The tables asked for are the draft's and those of the steps it reads, which its
    view shows. A template's file is copied in as a try copies it, and taken out again if no draft comes of
    it. Nothing runs here.

    *code* is the step's code sent with the try: the path of the step's own file from ``data/`` and its
    text. It is checked and handed to the runner as the file's text, and kept with the note and the draft;
    the project's file is written only when the draft is kept (``recipe_drafts.keep_step``)."""
    from latris.operations import step_view

    sample = step_view.SAMPLE_ROWS if sample is None else sample
    listed = step_view.LISTED if listed is None else listed
    for what, value in (("sample", sample), ("listed", listed)):
        if not 0 <= value <= step_view.MOST:
            raise ValueError(f"{what} is {value}: give a number from 0 to {step_view.MOST}")
    paths = require_project(root)
    recipe = recipes.get_recipe(recipe_query, paths.root)
    recipe_drafts._sweep(paths)
    sent = pending_code.checked(paths, code or {})
    if sent and template is not None:
        raise ValueError("give the step's code once: a template Latris ships, or code of your own, not both")
    with pending_code.holding(paths, sent):
        step = recipe_drafts._draft_step(paths, recipe, name, replace=replace, template=template, run=run,
                                         inputs=inputs or {}, params=params or {}, key=key, rationale=rationale,
                                         ai=ai)
    stray = [file for file in sent if file != step.file]
    if stray:
        raise ValueError(f"the code sent is for {stray[0]!r}, and the step runs {step.file!r}: send the text of "
                         "the step's own file")
    replaces = None if replace is None else step.id
    copied: list[Path] = []
    try:
        if template is not None:
            copied = recipe_edit._template_file(paths, recipe_edit.get_template(template))[1]
        after = recipe_drafts.with_draft(recipe, step, replaces)
        with pending_code.holding(paths, sent):
            wrong = [p for p in recipes.problems_of(after, paths) if p.kind != "no_outputs"]
            if wrong:
                raise recipes.RecipeError(after.name, wrong)
            steps = {s.name for s in after.steps}
            reads = [source for source in dict.fromkeys(step.inputs.values()) if source in steps]
            request, files = _request(paths, recipe, [step.name, *reads], draft=step, replaces=replaces,
                                      sent=sent)
        basis = recipe_drafts._basis(paths, recipe, step, replaces, sent)
        return _submit(runner, paths, request, files, kind="try", basis=basis, sample=sample, listed=listed,
                       copied=[f.relative_to(paths.data_dir).as_posix() for f in copied], code=sent)
    except BaseException:
        for file in copied:  # nothing is kept of a try that couldn't be handed over
            file.unlink(missing_ok=True)
        raise


def start_try_draft(
    runner: Runner, query: str, *, sample: int | None = None, listed: int | None = None,
    root: Path | None = None,
) -> SubmittedRun:
    """Hand a try of a draft that is already there to *runner*, in place, and note it: what ``data step try
    <draft>`` does on a person's own machine (``recipe_drafts.try_draft``), with its refusals (a draft whose
    basis changed is discarded; a combined draft is tried with its steps beside it). The step is the draft's
    as it stands, so a draft an AI wrote stays ``ai-proposed`` with the call's ``source_id``. Once the run is
    settled the same draft has the run: no second draft is made, and the files copied in for it stay its own.
    A draft whose code was sent with an earlier try is tried with that code again. Nothing runs here."""
    from latris.operations import step_view

    sample = step_view.SAMPLE_ROWS if sample is None else sample
    listed = step_view.LISTED if listed is None else listed
    for what, value in (("sample", sample), ("listed", listed)):
        if not 0 <= value <= step_view.MOST:
            raise ValueError(f"{what} is {value}: give a number from 0 to {step_view.MOST}")
    paths = require_project(root)
    draft = recipe_drafts.draft_to_try(paths, query)
    recipe = recipes.get_recipe(draft.recipe_id, paths.root)
    step, replaces, sent = draft.step, draft.replaces, dict(draft.code)
    after = recipe_drafts.with_draft(recipe, step, replaces)
    with pending_code.holding(paths, sent):
        wrong = [p for p in recipes.problems_of(after, paths) if p.kind != "no_outputs"]
        if wrong:
            raise recipes.RecipeError(after.name, wrong)
        steps = {s.name for s in after.steps}
        reads = [source for source in dict.fromkeys(step.inputs.values()) if source in steps and source != step.name]
        request, files = _request(paths, recipe, [step.name, *reads], draft=step, replaces=replaces, sent=sent)
    basis = recipe_drafts._basis(paths, recipe, step, replaces, sent)
    # The note carries the draft from the start: that is what says the try is of it, in place. Nothing is
    # copied in for the try, so nothing is taken out if it fails: the draft's files are the draft's.
    return _submit(runner, paths, request, files, kind="try", basis=basis, sample=sample, listed=listed,
                   code=sent, draft=draft)


def start_combine(
    runner: Runner, recipe_query: str, steps: Sequence[str], *, run: str | None = None,
    inputs: Mapping[str, str] | None = None, params: Mapping[str, Any] | None = None,
    key: Sequence[str] | None = None, rationale: str | None = None, ai: bool = False,
    sample: int | None = None, listed: int | None = None, root: Path | None = None,
) -> SubmittedRun:
    """Hand the two runs of a combine to *runner*, and note them as one: the step ``data step combine`` would
    try in place of the consecutive *steps* (``step_combine.combined``, with the same refusals), as a try is
    handed over, and the recipe as it stands, asked for the last of those steps' output. Both are whole
    requests, and every step of each runs in the runner: nothing is reused from an earlier run, as nothing is
    for any handed-over run. Nothing runs here. If the second can't be handed over, the first is cancelled."""
    from latris.operations import step_view

    sample = step_view.SAMPLE_ROWS if sample is None else sample
    listed = step_view.LISTED if listed is None else listed
    for what, value in (("sample", sample), ("listed", listed)):
        if not 0 <= value <= step_view.MOST:
            raise ValueError(f"{what} is {value}: give a number from 0 to {step_view.MOST}")
    paths = require_project(root)
    recipe = recipes.get_recipe(recipe_query, paths.root)
    recipe_drafts._sweep(paths)
    named, step = step_combine.combined(paths, recipe, steps, run=run, inputs=inputs, params=params, key=key,
                                        rationale=rationale, ai=ai)
    last = named[-1]
    after = recipe_drafts.with_draft(recipe, step, last.id)
    wrong = [p for p in recipes.problems_of(after, paths) if p.kind != "no_outputs"]
    if wrong:
        raise recipes.RecipeError(after.name, wrong)
    names = {s.name for s in after.steps}
    reads = [source for source in dict.fromkeys(step.inputs.values()) if source in names and source != step.name]
    request, files = _request(paths, recipe, [step.name, *reads], draft=step, replaces=last.id)
    theirs, their_files = _request(paths, recipe, [last.name])
    basis = recipe_drafts._basis(paths, recipe, step, last.id)
    compared_as = recipe_drafts._basis(paths, recipe, last, last.id)
    _sweep(paths)
    their_id = _hand_over(runner, paths, theirs, their_files)
    try:
        return _submit(runner, paths, request, files, kind="combine", basis=basis, sample=sample, listed=listed,
                       compared=ComparedRun(run_id=their_id, request=theirs, steps=[s.id for s in named],
                                            names=[s.name for s in named], basis=compared_as))
    except BaseException:
        with contextlib.suppress(Exception):  # the run it was to be compared with has nothing to wait for
            runner.cancel(their_id)
        raise


# ── Following a run ────────────────────────────────────────────────────────────────────────────────────


def _asked(runner: Runner, run: SubmittedRun, cancelling: bool = False) -> RunState:
    """Where *run* stands as the runner says now (or, *cancelling*, once it was asked to stop it). A combine
    is two runs there, and stands as the two together: ``failed`` or ``cancelled`` as soon as either is,
    ``finished`` only once both are, ``running`` once either has started (``step`` is the step at work), and
    otherwise ``queued`` at the place of whichever is nearer the front."""
    def ask(run_id: str) -> RunState:
        if cancelling:
            return _state_of(run_id, _ask("cancel the run", lambda: runner.cancel(run_id), RunState))
        return _state_of(run_id, _ask("say where the run stands", lambda: runner.state(run_id), RunState))

    mine = ask(run.run_id)
    if run.compared is None:
        return mine
    theirs = ask(run.compared.run_id)
    for name in ("failed", "cancelled"):
        if mine.state == name:
            return mine
        if theirs.state == name:
            error = theirs.error if name == "cancelled" else (
                f"the steps it replaces ({recipes._listed(run.compared.names)}) couldn't be run to compare "
                f"with: {theirs.error or 'the runner gave no reason'}")
            return RunState(run_id=run.run_id, state=name, error=error)
    if mine.state == theirs.state == "finished":
        return mine
    if "queued" == mine.state == theirs.state:
        places = [s.place for s in (mine, theirs) if s.place is not None]
        return RunState(run_id=run.run_id, state="queued", place=min(places) if places else None)
    at_work = mine if mine.state == "running" else theirs
    return RunState(run_id=run.run_id, state="running", step=at_work.step if at_work.state == "running" else None)


def _stop_both(runner: Runner, run: SubmittedRun) -> None:
    """A combine that ended without both its runs finishing has nothing to wait for: ask the runner to stop
    whichever is still going. Asked once, and what the runner answers changes nothing."""
    if run.compared is not None:
        for run_id in (run.run_id, run.compared.run_id):
            with contextlib.suppress(Exception):
                runner.cancel(run_id)


def follow(runner: Runner, run_id: str, root: Path | None = None) -> SubmittedRun:
    """Where a run stands: the note as it is when the run has been settled, and otherwise what the runner
    says now. A run the runner says failed or was cancelled is settled here. One it says has finished comes
    back ``finished`` and not settled: ``settle`` then takes its results, under the project's write lock."""
    paths = require_project(root)
    run = get_run(run_id, paths.root)
    if run.settled:
        return run
    state = _asked(runner, run)
    if state.state in ("failed", "cancelled"):
        _stop_both(runner, run)
        return _end(paths, run, state.state, state.error or ("the runner gave no reason" if state.state == "failed"
                                                              else None))
    return run.model_copy(update={"state": state.state, "place": state.place, "step": state.step})


def _state_of(run_id: str, state: RunState) -> RunState:
    """*state*, when it is of run *run_id*; ``RunnerError`` when the runner answered about another run, which
    leaves this one as it was."""
    if state.run_id != run_id:
        raise RunnerError(f"the runner was asked about run {run_id!r} and answered about run {state.run_id!r}")
    return state


def cancel(runner: Runner, run_id: str, root: Path | None = None) -> SubmittedRun:
    """Ask the runner to stop a run. A run that had already ended stays as it ended; one the runner
    finished before it could stop it comes back ``finished`` and not settled, as from ``follow``."""
    paths = require_project(root)
    run = get_run(run_id, paths.root)
    if run.settled:
        return run
    state = _asked(runner, run, cancelling=True)
    if state.state in ("failed", "cancelled"):
        return _end(paths, run, state.state, state.error)
    return run.model_copy(update={"state": state.state, "place": state.place, "step": state.step})


def settle(runner: Runner, run_id: str, root: Path | None = None) -> SubmittedRun:
    """Take a finished run's results: check them (``accept``), store the tables asked for, and record the
    run as the command would have (a recipe's run: its records appended and committed; a try: a draft).
    Results that don't hold to the request are refused whole: the run is settled ``failed``, saying what
    was wrong, and nothing of it is stored. The drawings of the steps' own charts that came back are checked
    apart (``_charts_checked``): those that pass are stored and recorded with the run, and each that doesn't
    is refused alone and noted with why (``charts_refused``), the records standing. Call it holding the
    project's write lock; a run already settled comes back as it is."""
    paths = require_project(root)
    run = get_run(run_id, paths.root)
    if run.settled:
        return run
    results = _ask("give the run's results", lambda: runner.results(run_id), RunResults)
    try:
        if results.run_id != run_id:
            raise ResultsRefused(f"they are of run {results.run_id!r}")
        if run.kind != "run":
            _try_stands(paths, run, results)
        if run.compared is not None:
            done = _settle_combine(runner, paths, run, results)
            refused = done.charts_refused
        else:
            taken = _accept(paths, run.request, results, _output_reader(runner, run_id))
            refused = taken.refused
            done = (_settle_try(paths, run, taken.records) if run.kind == "try"
                    else _settle_run(paths, run, taken.records, taken.charts))
    except _NoDraft as exc:
        return _end(paths, run, "failed", str(exc))
    except ResultsRefused as exc:
        return _end(paths, run, "failed", f"the runner's results were refused: {exc}")
    done = done.model_copy(update={"state": "finished", "place": None, "step": None, "settled_at": now_utc(),
                                   "isolated": results.isolated, "charts_refused": refused})
    _write(paths, done)
    return done


def _output_reader(runner: Runner, run_id: str) -> ReadObject:
    return lambda fingerprint: _ask("give an output", lambda: runner.output(run_id, fingerprint))


def _settle_combine(runner: Runner, paths: ProjectPaths, run: SubmittedRun, results: RunResults) -> SubmittedRun:
    """Take both runs of a combine, or neither: the draft's *results* and those of the steps it replaces are
    each held to their own request (``accept``'s checks), and only when both hold is any output stored. The
    draft then says what it replaces and whether its output is theirs (``step_combine.combination``), as
    ``data step combine`` records it. A combine asks for no chart, of either run: a drawing that came back
    with either is refused and noted."""
    compared, step = run.compared, run.request.draft
    assert compared is not None and step is not None
    theirs = _ask("give the run's results", lambda: runner.results(compared.run_id), RunResults)
    if theirs.run_id != compared.run_id:
        raise ResultsRefused(f"they are of run {theirs.run_id!r}")
    recipe = run.request.recipe
    named = [s for i in compared.steps for s in recipe.steps if s.id == i]
    last = named[-1]
    try:
        current = recipe_drafts._basis(paths, recipes.get_recipe(recipe.id, paths.root), last,
                                       last.id) == compared.basis
    except (LookupError, ValueError, OSError):
        current = False
    if not current:
        raise _NoDraft("a step the draft replaces, its code or the data it reads changed while it ran: combine "
                       "them again")
    with tempfile.TemporaryDirectory(prefix="latris-run-") as scratch:
        received = Path(scratch)
        records, objects = _checked(paths, run.request, results, _output_reader(runner, run.run_id), received)
        try:
            # The same checks, of the steps as they are; an output both runs made alike is read once.
            their_records, their_objects = _checked(paths, compared.request, theirs,
                                                    _output_reader(runner, compared.run_id), received)
        except ResultsRefused as exc:
            raise ResultsRefused(f"of the steps it replaces, run to compare with: {exc}") from None
        _store(paths, received, [*objects, *their_objects])
    final = their_records[-1]
    # As ``data step combine`` has it: the steps' run gives something to compare with only when it reached the
    # last of them and that step succeeded; otherwise why not is the step it stopped at, failed.
    made = final.step == last.name and final.succeeded
    combines = step_combine.combination(
        paths, named, step, final if made else None, None if made else step_combine.failed(final),
        records[-1] if records[-1].step == step.name else None, compared.basis)
    refused = [*_unasked(run.request, results), *_unasked(compared.request, theirs)]
    return _settle_try(paths, run, records, combines).model_copy(update={"charts_refused": refused})


def _settle_run(paths: ProjectPaths, run: SubmittedRun, records: list[StepRun],
                charts: Sequence[ChartRun] = ()) -> SubmittedRun:
    """Record an accepted run as ``data run`` records one (``recipes._commit_run``): its records and the
    drawings of its steps' own charts, each appended to its log, in one commit."""
    recipe = run.request.recipe
    for record in records:
        dump_jsonl_append(record, paths.data_runs_jsonl)
    for drawing in charts:
        dump_jsonl_append(drawing, paths.data_charts_jsonl)
    failed = "" if records[-1].succeeded else f", stopped at {records[-1].step}"
    charted = f", {len(charts)} chart{'' if len(charts) == 1 else 's'} drawn" if charts else ""
    sha = auto_commit(
        paths.root,
        subject=(f"Data run: {recipe.name} ({len(records)} step{'' if len(records) == 1 else 's'} "
                 f"ran{charted}{failed})"),
        body="\n".join([*(f"{r.step}: {r.output if r.succeeded else r.error}" for r in records),
                        *(f"{d.step} (its chart): {d.figure if d.succeeded else d.error}" for d in charts)]),
        paths=[paths.data_runs_jsonl, *([paths.data_charts_jsonl] if charts else [])],
    )
    outputs = {r.step: r.output for r in records if r.succeeded and r.step in recipe.outputs and r.output}
    return run.model_copy(update={"steps": records, "outputs": outputs, "charts": list(charts),
                                  "commit_sha": sha or None})


def _try_stands(paths: ProjectPaths, run: SubmittedRun, results: RunResults) -> None:
    """Refuse a try that leaves no draft, before anything of it is stored: a step the draft reads failed,
    what it was tried against changed while it ran, or the draft it was a try of, in place, is gone."""
    request = run.request
    step = request.draft
    assert step is not None and run.basis is not None
    if results.steps and results.steps[-1].step != step.name and not results.steps[-1].succeeded:
        last = results.steps[-1]
        raise _NoDraft(f"step {last.step!r}, which the draft reads, failed: {last.error}. Run the recipe to see it")
    if run.draft is not None and not paths.data_draft(run.draft.id).is_file():  # tried in place, and gone since
        raise _NoDraft(f"draft {run.draft.id} was kept or discarded while it ran, so the run has no draft to "
                       "go to")
    try:
        current = recipe_drafts._basis(paths, recipes.get_recipe(request.recipe.id, paths.root), step,
                                       request.replaces, run.code) == run.basis
    except (LookupError, ValueError, OSError):
        current = False
    if not current:
        raise _NoDraft("the recipe, the code or the data the step was tried against changed while it ran: "
                       "try it again")


def _settle_try(paths: ProjectPaths, run: SubmittedRun, records: list[StepRun],
                combines: Combination | None = None) -> SubmittedRun:
    from latris.operations import step_view

    request = run.request
    step = request.draft
    assert step is not None and run.basis is not None
    by_step = {record.step: record for record in records}
    last = records[-1]
    if run.draft is not None:  # a draft tried in place (``start_try_draft``): it keeps its ID, its files and its step
        draft = run.draft.model_copy(update={"recipe": request.recipe.name, "basis": run.basis, "run": last,
                                             "tried_at": now_utc()})
    else:
        draft = DraftStep(id=new_id("draft"), recipe_id=request.recipe.id, recipe=request.recipe.name, step=step,
                          replaces=request.replaces, basis=run.basis, run=last, copied=list(run.copied),
                          code=dict(run.code), combines=combines)
    recipe_drafts._write(paths, draft)
    view: StepView | None = None
    if last.stored_as is not None and last.output_type == "table":  # a grid's try has no table view
        output = recipes._from_store(paths.root, last.stored_as)
        project = recipes._Running(paths=paths, recipe=request.to_run, commit="", author=request.author,
                                   environment=step_identity.environment(), record=False, made=dict(by_step))
        tables: dict[str, tuple[Any, str | None]] = {}
        with project.opened:
            for argument, source in step.inputs.items():
                try:
                    if project.kind_of(source).name != "table":
                        tables[argument] = (None, f"{source!r} is {project.kind_of(source).said}, which a "
                                                  "table's view doesn't show")
                    else:
                        tables[argument] = (project.table(source)[0], None)
                except Exception as exc:  # noqa: BLE001 - an input that can't be read here: the view says so
                    tables[argument] = (None, f"{source!r} can't be read ({type(exc).__name__}: {exc})")
        view = step_view.view_of_run(request.to_run, step, last, output, tables, sample=run.sample,
                                     listed=run.listed)
    return run.model_copy(update={
        "draft": draft, "view": None if view is None else view.model_dump(mode="json"),
        "ran": [record.step for record in records if record.step != step.name]})


# ── Checking what a runner returns ─────────────────────────────────────────────────────────────────────


def accept(paths: ProjectPaths, request: RunRequest, results: RunResults, read: ReadObject) -> list[StepRun]:
    """The records of *results* as they may be stored, having stored the outputs the request asked for.

    Refused (``ResultsRefused``, and nothing stored) unless every record reads as the one a run of
    Latris's own would have written for the request (``recipes._run_step``), and every output the request
    asked for came back with it:

    - each record is of a step the request's run needed, once, under the step's and the recipe's own ids
      and names, with the step's settings; only the last failed, and every step a record's step reads has
      an earlier record that succeeded; all say the run was isolated exactly when the results do;
    - each names the code its step runs, all of it and nothing else, as the request has it; each of its
      inputs is the request's dataset (by the fingerprint its kind gives what a step is handed of it) or
      the output of an earlier record; and its fingerprint is the one its step, inputs, code and
      environment give under this Latris's rules (``step_identity.fingerprint``);
    - a record that succeeded has no error and describes, whole, one output of one kind
      (``data_kinds.described``), with the step's checks, each of them passed; one that failed says why
      and describes either no output at all (the step raised) or a whole one that a check then failed on;
    - an output left uncomputed (a lazy grid) is one the run was not to compute: not an output of the
      recipe, not marked ``keep``, not held to checks, and not asked for;
    - every step the request asked for that made an output has it in the results, under the fingerprint
      its record stores it as: each of its objects (a table's one, a grid's manifest and every file it
      lists) matching its fingerprint, and the whole holding what its record says, as its kind checks it
      (``Kind.accept``: the record's fingerprint, the step's key, and a description that is the one worked
      out here from what came back).

    So a run can't be recorded as having made an output that didn't come back. An output the request
    didn't ask for is never read, and its record is stored without it (``stored_as`` is None: the store
    doesn't hold it). Of an output that was read, the description stored is the one worked out here. Who
    asked, the commit, which code was uncommitted and each record's id are given here, whatever the
    records say. What stays the runner's word: the environment it ran in, what each step was seen to read,
    when and how long, a failed step's error, each check's finding, whether the run was isolated, and the
    description of an output nobody asked for. ``tests/operations/test_recipe_runner.py::HELD`` says which
    of these each field of a record is: a new field is placed there, and held here.

    The drawings of the steps' own charts the results hold are not taken here: ``settle`` takes them with
    the records (``_accept``), each held to checks of its own (``_charts_checked``)."""
    with tempfile.TemporaryDirectory(prefix="latris-run-") as scratch:
        records, objects = _checked(paths, request, results, read, Path(scratch))
        _store(paths, Path(scratch), objects)
    return records


@dataclass(frozen=True)
class _Accepted:
    """What was taken of a run's results: the records as stored, the drawings of the steps' own charts as
    stored, and the drawings that were refused, each with why."""

    records: list[StepRun]
    charts: list[ChartRun]
    refused: list[RefusedChart]


def _accept(paths: ProjectPaths, request: RunRequest, results: RunResults, read: ReadObject) -> _Accepted:
    """``accept``, and the drawings of the steps' own charts with it: the records are checked first and
    refused whole as ever; each drawing is then held to its own checks (``_charts_checked``) against the
    records that held. The outputs asked for and the figures of the drawings taken are stored together,
    once all of that is done."""
    with tempfile.TemporaryDirectory(prefix="latris-run-") as scratch:
        records, objects = _checked(paths, request, results, read, Path(scratch))
        charts, figures, refused = _charts_checked(request, results, records, read, Path(scratch))
        _store(paths, Path(scratch), [*objects, *figures])
    return _Accepted(records=records, charts=charts, refused=refused)


def _checked(paths: ProjectPaths, request: RunRequest, results: RunResults, read: ReadObject,
             received: Path) -> tuple[list[StepRun], list[str]]:
    """``accept``'s checks, storing nothing in the project: the records as they may be stored, and the
    objects of the outputs asked for, read into the store under *received*, a scratch folder. The caller
    stores them (``_store``) once everything it takes together has held."""
    recipe = request.to_run
    needed = {step.name: step for step in recipes.needed(recipe, request.outputs)}
    if not results.steps:
        raise ResultsRefused("they hold no step's record")
    _held_together(paths, request, recipe, needed, results)
    found = _outputs_asked_for(request, needed, results, received, read)
    stored: list[StepRun] = []
    for record in results.steps:
        described, _ = found.get(record.step, ({"stored_as": None}, []))
        # The record's id is given here, as a run here gives one: a runner can't name a record that exists.
        stored.append(_as_requested(request, record, results.isolated).model_copy(
            update={"id": new_id("data-run"), "author": request.author, **described}))
    return stored, [fingerprint for _, objects in found.values() for fingerprint in objects]


def _store(paths: ProjectPaths, received: Path, objects: Iterable[str]) -> None:
    """Put the checked *objects* under *received* in the project's store: only once every one of them holds."""
    for fingerprint in dict.fromkeys(objects):
        store.put_file(paths.root, store.path(received, fingerprint))


def _outputs_asked_for(
    request: RunRequest, needed: Mapping[str, Step], results: RunResults, received: Path, read: ReadObject,
) -> dict[str, tuple[dict[str, Any], list[str]]]:
    """Each output the request asked for, read from *read* into the store under *received* and checked: by
    step, what its record is stored saying of it (where it is stored, and its description as worked out
    here) and the objects that hold it.

    Refused unless every record of a step the request asked for either failed before it made anything, or
    has its output in the results under the fingerprint it stores it as. A record that says it succeeded
    and stores nothing (a grid handed on uncomputed, say) is refused here whatever else let it by: the run
    was asked for that output."""
    asked = set(request.outputs)
    found: dict[str, tuple[dict[str, Any], list[str]]] = {}
    for record in results.steps:
        if record.step not in asked or (record.output is None and not record.succeeded):
            continue
        offered = results.outputs.get(record.step)
        if record.stored_as is None or offered != record.stored_as:
            raise ResultsRefused(f"step {record.step!r}: the results don't hold its output as its record "
                                 "names it")
        described, objects = _checked_output(received, needed[record.step], record, read)
        found[record.step] = ({"stored_as": record.stored_as, **described}, objects)
    return found


def _held_together(paths: ProjectPaths, request: RunRequest, recipe: Recipe, needed: Mapping[str, Step],
                   results: RunResults) -> None:
    """Hold each record to the request and to the records before it: of a step the run needed,
    once; handed the request's data or an earlier record's output; none after a failed one; none missing."""
    records = results.steps
    datasets: dict[str, str] = {}
    made: dict[str, StepRun] = {}
    code = _code_of_steps(request, needed.values())
    # The run as the runner was to carry it out (``run_request``): which lazy outputs it computes.
    project = recipes._Running(paths=paths, recipe=recipe, commit="", author=request.author,
                               environment=step_identity.environment(), record=False,
                               compute=set(request.outputs))
    with project.opened:
        _hold_each(request, recipe, needed, results, project, datasets, made, code)
    if all(record.succeeded for record in records) and set(made) != set(needed):
        missing = [name for name in needed if name not in made]
        raise ResultsRefused(f"no record of {recipes._listed(missing)}, which the run needed")


def _hold_each(request: RunRequest, recipe: Recipe, needed: Mapping[str, Step], results: RunResults,
               project: Any, datasets: dict[str, str], made: dict[str, StepRun],
               code: Mapping[str, Mapping[str, str]]) -> None:
    records = results.steps
    for position, record in enumerate(records):
        step = needed.get(record.step)
        if step is None:
            raise ResultsRefused(f"a record is of step {record.step!r}, which the run didn't need")
        if record.step in made:
            raise ResultsRefused(f"step {record.step!r} has two records")
        if not record.succeeded and position != len(records) - 1:
            raise ResultsRefused(f"step {record.step!r} failed, and records follow it: a run stops at a failed step")
        code_ran, environment = _held_to_request(request, recipe, step, record, results.isolated, code[step.name])
        # Whatever it was handed, a step runs only once each step it reads has run and made its table.
        before = [source for source in step.inputs.values() if source not in recipe.datasets]
        unrun = [source for source in before if source not in made or not made[source].succeeded]
        if unrun:
            raise ResultsRefused(f"step {record.step!r} reads {recipes._listed(unrun)}, and no record before it "
                                 "says that ran and made its table")
        # A step that failed because an input couldn't be read names none of them, and has no fingerprint.
        if record.succeeded or record.inputs or not step.inputs:
            if set(record.inputs) != set(step.inputs):
                raise ResultsRefused(f"step {record.step!r}: its record's inputs aren't the step's "
                                     f"({recipes._listed(step.inputs)})")
            for argument, source in step.inputs.items():
                if source in recipe.datasets:
                    if source not in datasets:  # as its kind fingerprints what a step is handed of it
                        datasets[source] = recipes._fingerprint_of(project, source)
                    expected: str | None = datasets[source]
                else:
                    earlier = made[source]  # a lazy output: the fingerprint of the run that made it
                    expected = earlier.fingerprint if earlier.lazy else earlier.output
                if record.inputs[argument] != expected:
                    raise ResultsRefused(f"step {record.step!r}: what it was handed as {argument!r} isn't "
                                         f"{source!r} as this run has it")
            if record.fingerprint != step_identity.fingerprint(step, record.inputs, code_ran, environment):
                raise ResultsRefused(f"step {record.step!r}: its record's fingerprint isn't the one its data, "
                                     "settings, code and environment give")
        elif record.fingerprint is not None:
            raise ResultsRefused(f"step {record.step!r}: its record gives a fingerprint and not what the step "
                                 "was handed")
        _reads_as_a_run(step, record, project.computes(step))
        made[record.step] = record


def _code_of_steps(request: RunRequest, steps: Iterable[Step]) -> dict[str, dict[str, str]]:
    """For each of *steps*, by name, the code files a run of it runs (its file, its checks' and every file of
    the request they import) with each one's fingerprint, worked out from the request's code alone, as a
    runner given the request works it out. Reads the code; imports and runs none of it."""
    return _code_of(request, {step.name: [step.file, *(c.file for c in step.checks if c.file)] for step in steps})


def _code_of_charts(request: RunRequest, steps: Iterable[Step]) -> dict[str, dict[str, str]]:
    """For each of *steps*, by name, the code files drawing its own chart runs (the chart's file and every
    file of the request it imports) with each one's fingerprint, worked out as ``_code_of_steps`` works out
    a step's."""
    return _code_of(request, {step.name: [step_charts.code_of(step).file] for step in steps})


def _code_of(request: RunRequest, entries: Mapping[str, Sequence[str]]) -> dict[str, dict[str, str]]:
    """For each name of *entries*, the files of the request's code its entry files (by their paths from
    ``data/``) are and import, each with its fingerprint. Reads the code; imports and runs none of it."""
    with tempfile.TemporaryDirectory(prefix="latris-code-") as scratch:
        paths = ProjectPaths(Path(scratch))
        for name, text in request.code.items():
            target = contained_path(paths.data_dir, paths.data_dir / name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
        data_dir = paths.data_dir.resolve()
        out: dict[str, dict[str, str]] = {}
        for key, files in entries.items():
            out[key] = {name: _code_fingerprint(request.code[name])
                        for name in (f.relative_to(data_dir).as_posix()
                                     for f in step_identity.code_files(paths, [paths.data_dir / f for f in files]))
                        if name in request.code}
        return out


def _code_fingerprint(text: str) -> str:
    return fingerprint_from_hex(hashlib.sha256(text.encode("utf-8")).hexdigest())


def _held_to_request(
    request: RunRequest, recipe: Recipe, step: Step, record: StepRun, isolated: bool, code: Mapping[str, str],
) -> tuple[CodeIdentity, Environment]:
    """Hold *record* to its *step* and the request; *code* is the step's code files, as the request has them.
    Gives the code and the environment the record says it ran, which every record names."""
    if (record.step_id, record.recipe_id, record.recipe) != (step.id, recipe.id, recipe.name):
        raise ResultsRefused(f"step {record.step!r}: its record names another step or recipe by id")
    if record.params != step.params:
        raise ResultsRefused(f"step {record.step!r}: its record's settings aren't the step's")
    if record.isolated != isolated:
        raise ResultsRefused(f"step {record.step!r}: its record says the run was "
                             f"{'isolated' if record.isolated else 'not isolated'}, and the runner says otherwise")
    # Every record says what code its step runs, whole and nothing more: a run works that out before the
    # step is called, so a failed step's record names it too.
    if record.code is None:
        raise ResultsRefused(f"step {record.step!r}: its record doesn't say what code ran")
    for name, fingerprint in record.code.files.items():
        text = request.code.get(name)
        if text is None or _code_fingerprint(text) != fingerprint:
            raise ResultsRefused(f"step {record.step!r}: data/{name}, which its record says it ran, isn't "
                                 "the code that was handed over")
    missing = sorted(set(code) - set(record.code.files))
    if missing:
        raise ResultsRefused(f"step {record.step!r}: its record doesn't name data/{missing[0]}, which the step "
                             "runs, among the code it ran")
    more = sorted(set(record.code.files) - set(code))
    if more:
        raise ResultsRefused(f"step {record.step!r}: its record names data/{more[0]} among the code it ran, "
                             "which the step doesn't run")
    if record.environment is None:
        raise ResultsRefused(f"step {record.step!r}: its record doesn't say what environment it ran in")
    if record.rules != step_identity.RULES:
        raise ResultsRefused(f"step {record.step!r}: its record was made under the runner's rules "
                             f"{record.rules!r}, and this Latris's are {step_identity.RULES}: the runner has to "
                             "run the same Latris")
    return record.code, record.environment


def _reads_as_a_run(step: Step, record: StepRun, computed: bool) -> None:
    """Hold what *record* says came of running *step* to what a run of Latris's own says
    (``recipes._run_step``); *computed* is whether the run computes a lazy output of the step
    (``Running.computes``).

    A step either raised before it made anything (its record says why, and nothing else), made an output
    that every check it lists held on (its record describes the output, and each check as passed), or made
    one that a check failed on (the output described all the same, and the failure). A record that is none
    of the three is refused: half an output, an error beside a success, a check left out."""
    def refused(why: str) -> ResultsRefused:
        return ResultsRefused(f"step {record.step!r}: its record {why}")

    said = "says it succeeded and" if record.succeeded else "says it failed and"
    try:
        kind = data_kinds.described(record)
    except ValueError as exc:
        raise refused(f"{said} {exc}") from None
    if record.succeeded and (kind is None or record.error is not None):
        raise refused(f"{said} {'describes no output' if kind is None else 'gives an error'}")
    if not record.succeeded and not record.error:
        raise refused(f"{said} doesn't say why")
    if record.lazy and not record.succeeded:
        raise refused(f"{said} leaves its output uncomputed")
    if record.lazy and computed:
        raise refused("leaves its output uncomputed, and the run was to compute and store it (it is an output, "
                      "marked keep, held to checks, or asked for)")
    if any(result.passed != (not result.problems) for result in record.checks):
        raise refused("gives a check that passed with problems, or failed with none")
    held = [(result.check, result.params) for result in record.checks]
    failed = [result.check for result in record.checks if not result.passed]
    if kind is None:
        if held:
            raise refused("gives checks' results for an output it doesn't describe")
        return
    # The checks ran on the output it made: each one the step lists, in order. (A failed record may give
    # none of them: the checks themselves couldn't be run.)
    listed = [(check.name, check.params) for check in step.checks]
    if held != listed and (record.succeeded or held):
        raise refused("doesn't give the result of each check the step lists, in order")
    if record.succeeded and failed:
        raise refused(f"{said} that a check failed ({failed[0]})")
    if not record.succeeded and not failed and (held or not step.checks):
        raise refused(f"{said} describes an output no check failed on: a step that fails makes none, or one "
                      "its checks then fail")


def _checked_output(
    received: Path, step: Step, record: StepRun, read: ReadObject,
) -> tuple[dict[str, Any], list[str]]:
    """*record*'s output, received into the store under *received* from *read*: each of its objects held to
    its fingerprint, and the whole held to what the record says by its kind (``Kind.accept``). Gives the
    output's description as the kind worked it out from what came back, and its objects."""
    assert record.stored_as is not None
    kind = data_kinds.of_record(record)
    _receive(received, step, record.stored_as, read)
    try:
        objects = kind.objects(received, record.stored_as)
    except store.StoreError as exc:
        raise ResultsRefused(f"step {record.step!r}: its output can't be read ({exc})") from None
    for fingerprint in objects[1:]:
        _receive(received, step, fingerprint, read)
    try:
        described = kind.accept(received, step, record)
    except ValueError as exc:
        raise ResultsRefused(f"step {record.step!r}: {exc}") from None
    return described, objects


def _receive(received: Path, step: Step, fingerprint: str, read: ReadObject) -> None:
    """The object *fingerprint*, from *read*, into the store under *received*: refused unless its bytes are
    that fingerprint's."""
    if store.has(received, fingerprint):
        return
    try:
        store.receive(received, fingerprint, read(fingerprint))
    except store.CorruptObjectError:
        raise ResultsRefused(f"step {step.name!r}: its output's bytes don't match their fingerprint "
                             f"({fingerprint})") from None
    except RunnerError:
        raise
    except Exception as exc:  # noqa: BLE001 - whatever a host's runner raises while giving the bytes
        raise RunnerError(f"the runner couldn't give an output ({type(exc).__name__}: {exc})") from exc


# ── Checking the charts a runner returns ───────────────────────────────────────────────────────────────


class _ChartRefused(Exception):
    """A drawing a runner returned isn't taken: its message is why."""


def _unasked(request: RunRequest, results: RunResults) -> list[RefusedChart]:
    """The drawings of *results*, all refused, for a request that asked for none (a try, a combine)."""
    assert not request.charts
    return _charts_checked(request, results, [], lambda fingerprint: iter(()), Path())[2]


def _charts_checked(request: RunRequest, results: RunResults, stored: Sequence[StepRun], read: ReadObject,
                    received: Path) -> tuple[list[ChartRun], list[str], list[RefusedChart]]:
    """The drawings of the steps' own charts in *results* (``RunResults.charts``), each held to the request
    and to the run's records, which have already held (*stored* is those records as they will be stored):
    the drawings as they may be stored, the figures they name, read from *read* into the store under
    *received*, and the drawings refused, each with why.

    **A drawing is taken or refused alone**: refusing one refuses no record and no other drawing, since a
    chart is a way of looking at a step and never part of its result. Nothing is raised for one, whatever
    the runner does while its figure is read. A drawing is taken only when:

    - it is of a step whose chart the request asked for (``RunRequest.charts``), once, under the step's and
      the recipe's ids and names, naming the chart function the step names;
    - it names the record of that step in these results (``run_id``), which succeeded, and says the output
      and the inputs that record says; its environment is that record's;
    - the code it names is the chart's, all of it and nothing else, as the request has it, and its
      fingerprint is the one its chart, output, inputs and code give under this Latris's rules
      (``step_charts.drawing_fingerprint``);
    - one that succeeded names a figure and its size and gives no error, the size no more than a chart may
      be (``step_charts.MOST_BYTES``), and the figure's bytes came back, are that fingerprint's, are that
      many, and read as a JSON object, which Plotly's JSON for a figure is (more than the cap is never
      read); one that failed says why and names no figure.

    Who asked, the commit, which code was uncommitted, each drawing's id and the id of its step's record
    are given here, whatever the drawing says. What stays the runner's word: what the chart was seen to
    read, when and how long, a failed drawing's error, and what the figure shows.
    ``tests/operations/test_recipe_runner_charts.py::HELD`` says which of these each field of a drawing is: a
    new field is placed there, and held here."""
    recipe = request.to_run
    by_name = {step.name: step for step in recipe.steps}
    asked = {name: by_name[name] for name in request.charts}
    code = _code_of_charts(request, asked.values()) if results.charts else {}
    theirs = {record.step: record for record in results.steps}
    mine = {record.step: record for record in stored}
    taken: list[ChartRun] = []
    figures: list[str] = []
    refused: list[RefusedChart] = []
    seen: set[str] = set()
    for line in results.charts:
        try:
            step = asked.get(line.step)
            if step is None:
                raise _ChartRefused(f"the run wasn't asked for a chart of step {line.step!r}")
            if line.step in seen:
                raise _ChartRefused(f"step {line.step!r} has two drawings of its chart")
            seen.add(line.step)
            _chart_held(recipe, step, line, theirs.get(line.step), code[step.name])
            if line.figure is not None:
                _receive_figure(received, line, read)
                figures.append(line.figure)
        except _ChartRefused as exc:
            refused.append(RefusedChart(step=line.step, error=str(exc)))
            continue
        taken.append(line.model_copy(update={
            "id": new_id("chart-run"), "run_id": mine[line.step].id, "author": request.author,
            "recipe_commit": request.recipe_commit, "code": _code_as_requested(request, line.code)}))
    return taken, figures, refused


def _chart_held(recipe: Recipe, step: Step, line: ChartRun, record: StepRun | None,
                code: Mapping[str, str]) -> None:
    """Hold the drawing *line* to its *step*, to *record* (the step's record as the runner gave it) and to
    *code*, the chart's code files as the request has them; ``_ChartRefused`` says what doesn't hold."""
    if (line.step_id, line.recipe_id, line.recipe) != (step.id, recipe.id, recipe.name):
        raise _ChartRefused("it names another step or recipe by id")
    if line.chart != step.chart:
        raise _ChartRefused(f"it is of chart {line.chart!r}, and the step names {step.chart!r}")
    if record is None or line.run_id != record.id:
        raise _ChartRefused(f"it names no run of step {step.name!r} among this run's records")
    if not record.succeeded or record.output is None:
        raise _ChartRefused(f"step {step.name!r} made no output in this run, so there was nothing to draw")
    if line.output != record.output or line.inputs != record.inputs:
        raise _ChartRefused("the output or the inputs it says it drew aren't the ones its step's record gives")
    if line.environment != record.environment:
        raise _ChartRefused("it says it was drawn in another environment than its step ran in")
    if dict(line.code.files) != dict(code):
        raise _ChartRefused("the code it says it ran isn't the chart's code as it was handed over")
    if line.rules != step_charts.RULES:
        raise _ChartRefused(f"it was drawn under the runner's rules {line.rules!r}, and this Latris's are "
                            f"{step_charts.RULES}: the runner has to run the same Latris")
    if line.fingerprint != step_charts.drawing_fingerprint(line.chart, line.output, line.inputs, line.code.files):
        raise _ChartRefused("its fingerprint isn't the one its chart, output, inputs and code give")
    if not line.succeeded:
        if not line.error or line.figure is not None or line.size is not None:
            raise _ChartRefused("it says it failed and doesn't say why, or names a figure")
        return
    if line.error is not None or line.figure is None or line.size is None:
        raise _ChartRefused("it says it succeeded and gives an error, or names no figure and its size")
    if line.size > step_charts.MOST_BYTES:
        raise _ChartRefused(f"the figure is {line.size:,} bytes of JSON, over the {step_charts.MOST_BYTES:,} a "
                            "chart may be")


def _receive_figure(received: Path, line: ChartRun, read: ReadObject) -> None:
    """The figure *line* names, from *read*, into the store under *received*: refused unless its bytes are
    that fingerprint's, as many as the drawing says, no more than a chart may be, and a JSON object. No more
    than the cap is read, and whatever the runner raises while giving them refuses the drawing alone."""
    fingerprint, most = line.figure, step_charts.MOST_BYTES
    assert fingerprint is not None

    def capped() -> Iterator[bytes]:
        so_far = 0
        for chunk in read(fingerprint):
            so_far += len(chunk)
            if so_far > most:
                raise _ChartRefused(f"the figure's bytes are more than the {most:,} a chart may be")
            yield chunk

    try:
        if not store.has(received, fingerprint):
            store.receive(received, fingerprint, capped())
        data = store.path(received, fingerprint).read_bytes() if store.size(received, fingerprint) <= most else b""
    except _ChartRefused:
        raise
    except store.CorruptObjectError:
        raise _ChartRefused(f"the figure's bytes don't match their fingerprint ({fingerprint})") from None
    except RunnerError as exc:
        raise _ChartRefused(f"its figure didn't come back: {exc}") from None
    except Exception as exc:  # noqa: BLE001 - whatever a host's runner raises while giving the bytes
        raise _ChartRefused(f"the runner couldn't give the figure ({type(exc).__name__}: {exc})") from None
    if len(data) != line.size:
        raise _ChartRefused(f"the figure isn't the {line.size:,} bytes its drawing says")
    try:
        figure = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):  # not JSON, or nested past what the decoder reads
        figure = None
    if not isinstance(figure, dict):
        raise _ChartRefused("the figure isn't a JSON object, which Plotly's JSON for a figure is")


# ── Carrying a request out ─────────────────────────────────────────────────────────────────────────────


def run_request(request: RunRequest, read: ReadObject, workdir: Path, *, isolated: bool = False,
                on_step: Callable[[str], object] | None = None) -> RunResults:
    """Carry *request* out in *workdir*, an empty folder, with Latris's own runner, and give its results.

    For a host's sandbox: it needs the request, *read* (the bytes of each of the request's inputs, by
    fingerprint) and nothing else, no project and no git. The code is written under the folder, each input
    is held to its fingerprint, and the steps the outputs need run in order, each held to the rule that a
    step reads only what it is handed; a step that raises or fails a check stops the run, and its record
    says why. Every step runs: nothing is reused. Each table asked for is then at ``output_file``.

    The own chart of each step the request asks one of (``RunRequest.charts``) is drawn after its step, as a
    run in a project draws it (``step_charts.Charting``): under the same read rule, recorded as failed when
    it fails, and the step's record untouched either way. The drawings are the results' ``charts``, and each
    figure is at ``output_file`` too. A chart the request doesn't ask for isn't drawn, and its code needn't
    be in the request.

    *isolated* is the caller's word that this happens with nothing but the request's data present and no
    network: every record says so. The run id of the results is the caller's to set (``run_id`` is "run"
    here). Raises when the request can't be carried out at all: an input that isn't its fingerprint's
    bytes, or wiring that doesn't fit the functions (``RecipeError``).

    *on_step*, when given, is called with a step's name just before that step runs: once for each step the
    run reaches, in order, so a sandbox can say which step is at work (``RunState.step``). It is told
    nothing else and what it returns is ignored; if it raises, the run goes on and its records are the
    same."""
    workdir.mkdir(parents=True, exist_ok=True)
    if any(workdir.iterdir()):
        raise ValueError(f"{workdir} isn't empty: a request is carried out in a folder of its own")
    recipes._require_table_libraries()
    paths = ProjectPaths(workdir.resolve())
    for name, text in request.code.items():
        target = contained_path(paths.data_dir, paths.data_dir / name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
    registered: dict[str, Dataset] = {}
    for name, item in request.inputs.items():
        valid_name(name, "dataset name")
        for fingerprint in [item.fingerprint, *item.objects]:
            try:
                store.receive(paths.root, fingerprint, read(fingerprint))
            except store.CorruptObjectError:
                raise ValueError(f"input {name!r}: the bytes given aren't its fingerprint's ({fingerprint})") from None
        # The dataset as the run knows it: its bytes in this folder's store, read as its kind reads them.
        # A table's copy, when the request carries one, is in the store with the rest, so a step that asks
        # for the table lazily scans it here as a run in the project would.
        registered[name] = Dataset(id=item.dataset_id, name=name, description="", kind=item.kind,
                                   format=item.format, source_type="file", location=f"input {name!r} of the run",
                                   fingerprint=item.fingerprint, size=store.size(paths.root, item.fingerprint),
                                   table_stored_as=item.table_stored_as, table_fingerprint=item.table_fingerprint)

    recipe = request.to_run
    steps = recipes.needed(recipe, request.outputs)
    charted = set(request.charts)
    problems = [*recipes._shadowing(paths)]
    for step in steps:
        # A chart nobody asked for isn't drawn, and its code isn't here: it is no problem of this run.
        seen = step if step.name in charted else step.model_copy(update={"chart": None})
        problems += recipes._step_problems(recipe, seen, paths, None)
    if problems:
        raise recipes.RecipeError(recipe.name, problems)
    running = recipes._Running(paths=paths, recipe=recipe, commit="", author=request.author,
                               environment=step_identity.environment(), fresh=True, record=False,
                               registered=registered, compute=set(request.outputs))
    with recipes._step_code(paths) as load, running.opened:
        functions, check_functions = recipes._load_functions(recipe, steps, load, paths)
        running.again = recipes.calling_again(running, functions, check_functions)
        charting = step_charts.Charting(running, load, clock=recipes._clock, have=recipes._have)
        for step in steps:
            if on_step is not None:
                # Telling the caller is a courtesy: the run doesn't depend on it.
                with contextlib.suppress(Exception):
                    on_step(step.name)
            try:
                # Which inputs the step scans first, as a run in a project does: a table it asks for lazily is
                # then fingerprinted from its copy's registration, and not read whole to find it.
                recipes._asks(running, step, functions[step.name])
                identity: dict[str, Any] | None = recipes._identity(running, step)
            except Exception:  # noqa: BLE001 - an input that can't be read: the step's run says why
                identity = None
            record = recipes._run_step(running, step, functions[step.name], check_functions[step.name], identity)
            running.made[step.name] = record
            if not record.succeeded:
                break
            if step.name in charted:
                charting.after(step, record, functools.partial(recipes._own_objects, running, step))
    records = [_as_requested(request, record, isolated) for record in running.made.values()]
    asked = set(request.outputs)
    charts = [drawing.model_copy(update={"recipe_commit": request.recipe_commit,
                                         "code": _code_as_requested(request, drawing.code)})
              for drawing in charting.done.drawings]
    return RunResults(run_id="run", isolated=isolated, steps=records, charts=charts,
                      outputs={r.step: r.stored_as for r in records if r.step in asked and r.stored_as is not None})


def _as_requested(request: RunRequest, record: StepRun, isolated: bool) -> StepRun:
    """*record* saying what only the request knows: the commit, and which of its code was uncommitted. The
    runner says so of the records it gives, and the server says it again of the records it takes: of a
    record's code, only which files ran and their fingerprints are ever the record's own."""
    code = None if record.code is None else _code_as_requested(request, record.code)
    return record.model_copy(update={"recipe_commit": request.recipe_commit, "code": code, "isolated": isolated})


def _code_as_requested(request: RunRequest, code: CodeIdentity) -> CodeIdentity:
    """*code* (a record's, or a drawing's) saying the commit and whether any of it was uncommitted as the
    request knows them."""
    return CodeIdentity(
        files=code.files, commit=request.recipe_commit,
        uncommitted=not request.recipe_commit or any(name in request.uncommitted for name in code.files))


def output_file(workdir: Path, fingerprint: str) -> Path:
    """Where ``run_request`` left the object *fingerprint* (an entry of its results' ``outputs``, or the
    ``figure`` of one of its ``charts``)."""
    return store.path(workdir.resolve(), fingerprint)
