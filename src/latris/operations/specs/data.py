"""Datasets, the data store, recipes and running one (``latris data …``, ``/api/datasets``, ``/api/data``).

Registering one is ``latris data add <file>`` on the command line and an upload in the app
(``server/routes/datasets.py``): a file on the caller's machine is not an input a route can take. A page of a
dataset's rows and a column's statistics are there too, read from the store.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, SerializerFunctionWrapHandler, model_serializer

from latris.operations.charts import ChartKind, StepChart
from latris.operations.grid_view import CELLS, MOST_CELLS, GridView
from latris.operations.shapes_view import DRAWN, MOST_DRAWN, ShapesView
from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.step_view import LISTED, MOST, SAMPLE_ROWS, StepView
from latris.schema import Dataset, StepRun
from latris.schema._base import SchemaModel
from latris.schema.grids import GridSummary
from latris.schema.recipes import CheckResult, DataType, Seen, Setting, ShapesSummary

if TYPE_CHECKING:
    from latris.operations import data_remote

BASE = "/api/datasets"
STEP = "data"


class _Shown(SchemaModel):
    """A response-only shape: strict, and its fields with a default are always sent."""


@operation("data.list", cli="data list", route=("GET", BASE), step=STEP, output=list[Dataset], examples=[{}])
def list_(inp: NoInput, ctx: OpContext) -> list[Dataset]:
    """List registered datasets."""
    from latris.operations import datasets

    return datasets.list_datasets(root=ctx.root)


class DatasetInput(BaseModel):
    dataset: str = Arg(help="Dataset name or ID.")


@operation("data.show", cli="data show", route=("GET", f"{BASE}/{{dataset}}"), step=STEP, output=Dataset,
           examples=[{"dataset": "roster"}])
def show(inp: DatasetInput, ctx: OpContext) -> Dataset:
    """Show a dataset's columns and types."""
    from latris.operations import datasets

    return datasets.get_dataset(inp.dataset, root=ctx.root)


@operation("data.remove", cli="data remove", route=("DELETE", f"{BASE}/{{dataset}}"), step=STEP, mutates=True,
           output=Dataset, examples=[{"dataset": "roster"}])
def remove(inp: DatasetInput, ctx: OpContext) -> Done[Dataset]:
    """Remove a dataset's registration, and the evidence that cites it or is about it. Its bytes stay in the store."""
    from latris.operations import datasets

    ds, sha = datasets.remove_dataset(inp.dataset, root=ctx.root)
    return Done(ds, sha)


# ── The store (docs/engineering/DATA.md → "No data in git") ────────────────────────────────────────────

STORE = "/api/data/store"


class StoreStatus(BaseModel):
    """The project's local store: how many objects it holds and their total size, the size it is kept
    under on this machine (``limit_bytes``; ``None`` when no limit is set), which objects the current commit
    refers to (``needed``, their fingerprints), and which of those aren't here (``missing``; `data pull`
    fetches them all, and `data run` the ones its steps read or reuse; a view fetches nothing)."""

    location: str  # the store's folder, from the project's root
    objects: int
    total_bytes: int
    limit_bytes: int | None  # LATRIS_STORE_LIMIT on this machine; never part of the project
    needed: list[str]
    missing: list[str]


class StoreProblem(BaseModel):
    """An object that failed verification. A stray file's path in the store stands in for its fingerprint."""

    fingerprint: str  # the object, as its place in the store names it
    kind: Literal["hash_mismatch", "stray_file"]
    message: str


class StoreVerification(BaseModel):
    """Every object re-hashed against its fingerprint, shaped as ``check integrity`` is: ``ok`` when every
    object is sound, how many were ``checked``, and the ``problems``, never an object's bytes."""

    ok: bool
    checked: int
    problems: list[StoreProblem]


@operation("data.store.status", cli="data store status", route=("GET", STORE), step=STEP, output=StoreStatus,
           examples=[{}])
def store_status(inp: NoInput, ctx: OpContext) -> StoreStatus:
    """How many objects the data store holds and their total size, against the limit set on this machine
    (``LATRIS_STORE_LIMIT``) when there is one; which objects the current commit refers to, and which of
    those are missing here."""
    from latris.operations import data_remote
    from latris.repo import store
    from latris.repo.project import require_project

    paths = require_project(ctx.root)
    st = store.status(paths.root)
    return StoreStatus(location=store.location(), objects=st.objects, total_bytes=st.total_bytes,
                       limit_bytes=data_remote.store_limit(), needed=data_remote.needed_objects(paths.root),
                       missing=data_remote.missing_objects(paths.root))


@operation("data.store.verify", cli="data store verify", route=("GET", f"{STORE}/verify"), step=STEP,
           output=StoreVerification, fails_when=lambda r: 0 if r.ok else 1, examples=[{}])
def store_verify(inp: NoInput, ctx: OpContext) -> StoreVerification:
    """Re-hash every object in the data store against its fingerprint; name each that doesn't match.

    Exits non-zero when any fails."""
    from latris.repo import store
    from latris.repo.project import require_project

    root = require_project(ctx.root).root
    v = store.verify_all(root)
    problems = [StoreProblem(fingerprint=p.fingerprint, kind=p.kind, message=p.message) for p in v.problems]
    return StoreVerification(ok=v.ok, checked=v.checked, problems=problems)


# ── The store's remote: push and pull (docs/engineering/DATA.md → "No data in git") ────────────────────

REMOTE = "/api/data/remote"


class StoreRemote(BaseModel):
    """Where the project's stored objects are pushed to and pulled from: a folder or a URL, never a
    credential. ``location`` and ``kind`` are ``None`` when no remote is set."""

    location: str | None
    kind: Literal["folder", "url"] | None


class StoreRemoteInput(BaseModel):
    location: str = Arg(help="A folder's path (read from the project's root when relative), or a URL a "
                             "filesystem library reaches, such as s3://bucket/project. Never a credential.",
                        metavar="URL-OR-PATH")


class TransferRefusal(BaseModel):
    """An object that wasn't copied because its bytes aren't the ones its fingerprint names."""

    fingerprint: str
    message: str


class Transfer(BaseModel):
    """What a push or a pull did: how many objects the current commit refers to (``needed``), the ones that
    arrived now (``copied``), how many the destination already held (``already_there``), the ones the side
    they were to come from doesn't hold (``missing``), and the ones that failed their check (``refused``).
    ``ok`` when nothing is missing or refused."""

    ok: bool
    remote: str
    needed: int
    copied: list[str]
    already_there: int
    missing: list[str]
    refused: list[TransferRefusal]


def _transfer(done: data_remote.Transfer) -> Transfer:
    return Transfer(ok=done.ok, remote=done.remote, needed=done.needed, copied=done.copied,
                    already_there=done.already_there, missing=done.missing,
                    refused=[TransferRefusal(fingerprint=r.fingerprint, message=r.message) for r in done.refused])


@operation("data.remote.show", cli="data remote show", route=("GET", REMOTE), step=STEP, output=StoreRemote,
           examples=[{}])
def remote_show(inp: NoInput, ctx: OpContext) -> StoreRemote:
    """Show the data store's remote: where `data push` sends objects and `data pull` fetches them from."""
    from latris.operations import data_remote

    remote = data_remote.get_remote(root=ctx.root)
    if remote is None:
        return StoreRemote(location=None, kind=None)
    return StoreRemote(location=remote.location, kind=data_remote.kind_of(remote.location))


# The three below are commands only (``route=None``): each makes the machine it runs on read or write a
# folder or a URL the caller names. On the command line that is the person's own machine. Whether a
# server should do it for whoever calls its API is a decision (#403); ``tests/test_operation_parity.py``
# lists them with that reason.
@operation("data.remote.set", cli="data remote set", route=None, step=STEP, mutates=True,
           output=StoreRemote, examples=[{"location": "../volunteers-data"}])
def remote_set(inp: StoreRemoteInput, ctx: OpContext) -> Done[StoreRemote]:
    """Name the data store's remote, in a committed file: a folder, or a URL a filesystem library reaches.

    A place, never a credential: a URL with a user name, password, query or fragment is refused. Keys come
    from the environment or the filesystem library's own configuration."""
    from latris.operations import data_remote

    remote, sha = data_remote.set_remote(inp.location, root=ctx.root)
    return Done(StoreRemote(location=remote.location, kind=data_remote.kind_of(remote.location)), sha)


@operation("data.push", cli="data push", route=None, step=STEP, output=Transfer,
           fails_when=lambda r: 0 if r.ok else 1, examples=[{}])
def push(inp: NoInput, ctx: OpContext) -> Transfer:
    """Copy to the remote every object the current commit refers to that the remote lacks.

    Each object is checked against its fingerprint on arrival, and one that fails isn't kept. Exits
    non-zero when an object is missing here too, or one was refused."""
    from latris.operations import data_remote

    return _transfer(data_remote.push(root=ctx.root))


@operation("data.pull", cli="data pull", route=None, step=STEP, output=Transfer,
           fails_when=lambda r: 0 if r.ok else 1, examples=[{}])
def pull(inp: NoInput, ctx: OpContext) -> Transfer:
    """Copy from the remote every object the current commit refers to that the local store lacks.

    Each object is checked against its fingerprint on arrival, and one that fails isn't kept. Exits
    non-zero when the remote lacks an object, or one was refused."""
    from latris.operations import data_remote

    return _transfer(data_remote.pull(root=ctx.root))


# ── Recipes (docs/engineering/DATA.md → "The recipe", "Running a recipe") ──────────────────────────────

RECIPES = "/api/data/recipes"
EXAMPLE_RECIPE = "tidy"  # the recipe the parity fixture writes


class RecipeInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")


class RecipeLine(_Shown):
    """A recipe in the list: its name, how many steps it has and what it keeps."""

    id: str
    name: str
    steps: int
    outputs: list[str]


class Reads(_Shown):
    """One data input of a step: the function's argument, and the dataset or step it comes from
    (``unknown`` when the name refers to neither)."""

    argument: str
    source: str
    kind: Literal["dataset", "step", "unknown"]


class CheckShown(_Shown):
    """A check a step lists: ``check`` is its built-in name, or its function as the recipe writes it
    (``steps/checks.py:name``) when ``built_in`` is False; ``params`` are its settings."""

    check: str
    built_in: bool
    params: dict[str, Setting]


class StepShown(_Shown):
    """A step as ``data recipe show`` gives it: the function it runs, what it reads and its settings."""

    id: str
    name: str
    run: str
    reads: list[Reads]
    params: dict[str, Setting]
    key: list[str]
    keep: bool
    checks: list[CheckShown]  # the conditions held on every run's output
    output: bool  # whether the recipe keeps its result


class RecipeDataset(_Shown):
    """A dataset a recipe reads: the name its steps use, and the registered dataset (``dataset`` is its
    registered name, None when it isn't registered here)."""

    name: str
    dataset_id: str
    dataset: str | None


class RecipeShown(_Shown):
    """A recipe with its steps in running order (each after everything it reads). ``in_order`` is False
    when the steps form a cycle; they are then listed as the file has them."""

    id: str
    name: str
    datasets: list[RecipeDataset]
    steps: list[StepShown]
    outputs: list[str]
    in_order: bool


class RecipeProblem(_Shown):
    """One reason a recipe is refused: the step it is about (None: the recipe itself), its kind, and what
    is wrong and what to change."""

    step: str | None
    kind: Literal["duplicate_step", "ambiguous_name", "unknown_name", "cycle", "no_outputs", "step_file",
                  "unknown_parameter", "wrong_kind", "missing_parameter", "check"]
    message: str


class RecipeCheck(_Shown):
    """Whether a recipe can run, shaped as ``check integrity`` is: ``ok`` when nothing refuses it, how many
    steps were ``checked``, and the ``problems``."""

    ok: bool
    recipe: str
    checked: int
    problems: list[RecipeProblem]


class RecipeRun(_Shown):
    """What ``data run`` did: the record of each step the outputs needed, in order, and the fingerprint of
    each output. When ``succeeded`` is False the last step failed, by raising or by its output failing a
    check, and its record says why. Each record has the result of each check its step lists (``checks``),
    what the runner saw the step read beyond what it was handed (``observed``), and the step's identity
    (``fingerprint``, over its ``inputs``, ``params``, ``code`` and ``environment``). ``reused`` names the
    steps whose stored output was reused, the fingerprint matching: their record is the earlier run's.
    ``fetched`` is the fingerprints of the stored objects (a dataset's bytes, a step's table, each file of a
    grid's folder) that weren't on this machine and were fetched from the project's remote, because a step
    read them or was reused."""

    recipe: str
    succeeded: bool
    steps: list[StepRun]
    outputs: dict[str, str]
    reused: list[str]
    fetched: list[str]


@operation("data.recipe.list", cli="data recipe list", route=("GET", RECIPES), step=STEP, output=list[RecipeLine],
           examples=[{}])
def recipe_list(inp: NoInput, ctx: OpContext) -> list[RecipeLine]:
    """List the project's recipes."""
    from latris.operations import recipes

    return [RecipeLine(id=r.id, name=r.name, steps=len(r.steps), outputs=r.outputs)
            for r in recipes.list_recipes(ctx.root)]


@operation("data.recipe.show", cli="data recipe show", route=("GET", f"{RECIPES}/{{recipe}}"), step=STEP,
           output=RecipeShown, examples=[{"recipe": EXAMPLE_RECIPE}])
def recipe_show(inp: RecipeInput, ctx: OpContext) -> RecipeShown:
    """Show a recipe: its steps in running order, with what each reads."""
    from latris.operations import recipes

    return _recipe_shown(recipes.get_recipe(inp.recipe, ctx.root), ctx)


def _kind(recipe: Any, source: str) -> Literal["dataset", "step", "unknown"]:
    return ("step" if source in {s.name for s in recipe.steps}
            else "dataset" if source in recipe.datasets else "unknown")


def _step_shown(recipe: Any, s: Any) -> StepShown:
    return StepShown(id=s.id, name=s.name, run=s.run, params=s.params, key=s.key, keep=s.keep,
                     output=s.name in recipe.outputs,
                     checks=[CheckShown(check=c.name, built_in=c.check is not None, params=c.params) for c in s.checks],
                     reads=[Reads(argument=a, source=src, kind=_kind(recipe, src)) for a, src in s.inputs.items()])


def _recipe_shown(recipe: Any, ctx: OpContext) -> RecipeShown:
    from latris.operations import datasets, recipes

    registered = {d.id: d.name for d in datasets.list_datasets(ctx.root)}
    order = recipes.ordered(recipe)
    return RecipeShown(
        id=recipe.id, name=recipe.name, outputs=recipe.outputs, in_order=order is not None,
        datasets=[RecipeDataset(name=n, dataset_id=i, dataset=registered.get(i)) for n, i in recipe.datasets.items()],
        steps=[_step_shown(recipe, s) for s in (order if order is not None else recipe.steps)],
    )


@operation("data.recipe.check", cli="data recipe check", route=("GET", f"{RECIPES}/{{recipe}}/check"), step=STEP,
           output=RecipeCheck, fails_when=lambda r: 0 if r.ok else 1, examples=[{"recipe": EXAMPLE_RECIPE}])
def recipe_check(inp: RecipeInput, ctx: OpContext) -> RecipeCheck:
    """Say whether a recipe can run, running nothing: each way its wiring doesn't fit its functions.

    A step's ordinary parameters are data inputs and its keyword-only parameters are settings. A check a
    step lists is held to its settings too (a function check takes the output as its one ordinary
    parameter). A recipe is
    refused when an input or a setting names no parameter, a required one is given nothing, a name refers to
    nothing, a step name is used twice, or the steps form a cycle. Step files are read, never imported.
    Exits non-zero when anything is wrong."""
    from latris.operations import recipes

    recipe, problems = recipes.check(inp.recipe, ctx.root)
    return RecipeCheck(ok=not problems, recipe=recipe.name, checked=len(recipe.steps),
                       problems=[RecipeProblem(step=p.step, kind=p.kind, message=p.message) for p in problems])  # type: ignore[arg-type]


class RunInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    output: str | None = Opt(None, "--output", help="Run only what this output needs (default: every output).")
    fresh: bool = Opt(False, "--fresh", help="Run every step, reusing no stored result.")


# No route: running a recipe runs the project's own code, which is the command line's. A server whose host
# supplies a runner has routes that hand the run to it (``server/recipe_runner.py``; docs/engineering/DATA.md →
# "Where it runs").
@operation("data.run", cli="data run", route=None, step=STEP, mutates=True, output=RecipeRun,
           fails_when=lambda r: 0 if r.succeeded else 1, examples=[{"recipe": EXAMPLE_RECIPE}])
def run(inp: RunInput, ctx: OpContext) -> Done[RecipeRun]:
    """Run a recipe: the steps its outputs need, in dependency order, recording each.

    Each step is handed its inputs as pandas tables. Its output is stored in the data store as Parquet, and
    a record of the run is appended to data/runs.jsonl and committed: the step, the fingerprint of each
    input and of the output, the settings, rows, each column's statistics, who ran it and how long it took.
    A recipe whose wiring doesn't fit its functions is refused before anything runs (see `data recipe
    check`). A step that raises stops the run and exits non-zero; the steps before it keep their records.

    A step whose fingerprint matches an earlier successful run is reused, not run: its data (each input's
    fingerprint), its settings and checks, its code (its file and every project file it imports) and its
    environment (Python, the platform, each installed package's version) are all unchanged, and its stored
    output is still in the store. So after a change only the changed step and those downstream of it run.
    The output says which steps ran and which were reused; --fresh runs every step.

    A step can list checks, conditions held on every run's output: no-new-missing, rows-unchanged,
    key-unique, columns-present, in-range, or a function under data/steps/ that takes the output and returns
    a list of problems. The record has each check's result. A check that fails marks the output as failed:
    the run stops there and exits non-zero, and the steps after it don't run.

    A step reads only what it is handed. While its function runs, a step that opens a file to read, connects
    to the network or starts a process (a process pool too) is stopped there: its run fails saying what it
    did and what to do instead (add the file under datasets: and pass it in as an input), and the run stops.

    Latris also notes the files it opens, the processes it starts and the network connections it makes
    beyond what it was handed, and the record lists them as observed. That is what was seen, not
    everything: reads through compiled libraries (Parquet through pyarrow, HDF5) and inside child processes
    aren't seen, so they aren't stopped."""
    from latris.operations import recipes

    outcome, sha = recipes.run(inp.recipe, output=inp.output, fresh=inp.fresh, root=ctx.root)
    return Done(RecipeRun(recipe=outcome.recipe.name, succeeded=outcome.succeeded, steps=outcome.runs,
                          outputs=outcome.outputs, reused=outcome.reused,
                          fetched=outcome.fetched), sha)


# ── Seeing a step (docs/engineering/DATA.md → "Seeing each step") ──────────────────────────────────────

EXAMPLE_STEP = "sorted"  # a step of the recipe the parity fixture writes and runs: no key, so side by side
EXAMPLE_KEYED_STEP = "capped"  # one with a key, which changes cells and drops a row: a change


class ViewInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    step: str = Arg(help="Step name or ID.")
    sample: int = Opt(SAMPLE_ROWS, "--sample", ge=0, le=MOST,
                      help="How many rows of each table to show. A sample: no count or statistic is worked "
                      "out from it.")
    listed: int = Opt(LISTED, "--listed", ge=0, le=MOST,
                      help="How many of the largest changes, and of the added and removed rows, to list.")
    html: str | None = Opt(None, "--html", help="Also write the view to this file as one self-contained "
                           "page (command line only).")


@operation("data.view", cli="data view", route=("GET", f"{RECIPES}/{{recipe}}/steps/{{step}}/view"), step=STEP,
           output=StepView, examples=[{"recipe": EXAMPLE_RECIPE, "step": EXAMPLE_STEP},
                                      {"recipe": EXAMPLE_RECIPE, "step": EXAMPLE_KEYED_STEP}])
def view(inp: ViewInput, ctx: OpContext) -> StepView:
    """Show what a step did in its newest successful run: its output, and what it changed.

    The output: its columns and types, how many rows, each column's statistics, and a sample of rows. When
    the step reads one table and has a key that identifies a row in both, the change: rows added and
    removed, cells changed per column, each column's statistics before and after, and the largest changes
    with their keys. Without a key, input and output are side by side and it is not called a change. Counts,
    statistics and the lists of changes are over the whole table; only the rows shown are a sample, and are
    labelled so. A key that names more than one row of the output is refused, naming the duplicates.
    When a newer run of the step failed, the view is of the run before it and says so. Reads the run's
    record and the stored tables; runs no step."""
    from pathlib import Path

    from latris.operations import step_view

    if inp.html is not None and ctx.surface == "server":
        raise ValueError("html is for the command line; the view is the response")
    shown = step_view.view_step(inp.recipe, inp.step, sample=inp.sample, listed=inp.listed, root=ctx.root)
    if inp.html is not None:
        from latris.exporters.step_view import to_html

        Path(inp.html).write_text(to_html(shown), encoding="utf-8", newline="\n")
    return shown


# ── Charting a step (docs/engineering/DATA.md → "Seeing each step") ─────────────────────────────────────

EXAMPLE_CHART_COLUMN = "hours"  # a numeric column of the parity fixture's roster: a histogram


class ChartInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    step: str = Arg(help="Step name or ID.")
    columns: list[str] = Arg(help="The columns to chart: one for a histogram or a bar; a time (or another "
                             "ordered column) and one or more numbers for a line; two numbers for a scatter.")
    kind: ChartKind | None = Opt(None, "--kind", help="histogram | bar | line | scatter (default: the one "
                                 "suggested for the columns' types).")
    input: bool = Opt(False, "--input", help="Draw the step's input beside its output, on the same bins, "
                      "categories or axes (a step that reads one table).")


@operation("data.chart", cli="data chart", route=("GET", f"{RECIPES}/{{recipe}}/steps/{{step}}/chart"), step=STEP,
           output=StepChart, examples=[{"recipe": EXAMPLE_RECIPE, "step": EXAMPLE_KEYED_STEP,
                                        "columns": [EXAMPLE_CHART_COLUMN], "input": True}])
def chart(inp: ChartInput, ctx: OpContext) -> StepChart:
    """Chart columns of what a step made in its newest successful run, as a Plotly figure with its numbers.

    One number gives a histogram, one category a bar, a time and numbers a line, two numbers a scatter;
    --kind asks for another where it fits. Histogram and bar counts are over every row (exact); a line of
    more than 2,000 points a series is thinned, keeping each stretch's lowest and highest points; a scatter
    of more than 5,000 rows is a reproducible sample. The figure says which. With --input, the step's input
    is drawn beside its output in grey, on the same bins, categories or axes. The figure is Plotly's JSON,
    with no colours of its own: an app shows it. Reads the run's record and the stored tables; runs no step."""
    from latris.operations import charts

    return charts.chart_step(inp.recipe, inp.step, inp.columns, kind=inp.kind, with_input=inp.input,
                             root=ctx.root)


# ── Seeing a step that made a grid (docs/engineering/DATA.md → "Seeing each step") ─────────────────────

EXAMPLE_GRID_RECIPE = "warming"  # a recipe of the parity fixture whose step makes a grid
EXAMPLE_GRID_STEP = "warmer"


class GridInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    step: str = Arg(help="Step name or ID.")
    variable: str | None = Opt(None, "--variable", help="The variable the slice and the series show (default: "
                               "the one with the largest change, else the first by name).")
    at: list[str] = Opt([], "--at", help="A place along a dimension, as name=value (repeatable): the slice is "
                        "taken there and the series at that cell, at the coordinate value nearest the one "
                        "given (time=2001-01-02, lat=-30). Default: where the largest change is, else the "
                        "first time and the middle cell.")
    cells: int = Opt(CELLS, "--cells", ge=1, le=MOST_CELLS,
                     help="The most values the slice has along a side; a larger grid is coarsened to fit, and "
                     "says so. No count or statistic is worked out from the slice.")
    listed: int = Opt(LISTED, "--listed", ge=0, le=MOST, help="How many of the largest changes to list.")


@operation("data.grid", cli="data grid", route=("GET", f"{RECIPES}/{{recipe}}/steps/{{step}}/grid"), step=STEP,
           output=GridView, examples=[{"recipe": EXAMPLE_GRID_RECIPE, "step": EXAMPLE_GRID_STEP}])
def grid(inp: GridInput, ctx: OpContext) -> GridView:
    """Show the grid a step made in its newest successful run: its statistics, a slice, a series, and what changed.

    The output: its dimensions, coordinates and variables, with each variable's statistics over every cell
    (the mean and spread weighted by cell area on a latitude-longitude grid). A slice of one variable across
    latitude and longitude at one time, coarsened to fit and labelled so, and the series at one cell. When
    the step reads one grid with the output's dimensions and coordinates, the change: whether the two are
    identical, equivalent (every value within the tolerance) or different, how many cells changed, and the
    largest changes with where they are; the slice and the series open there unless --at says where.
    Statistics, counts and the largest changes are over the whole grid; only the slice and the series are
    cut down. A step whose grid was lazy and never computed has nothing to show: mark it keep. Reads the
    run's record and the stored grids; runs no step. Needs latris[grid]."""
    from latris.operations import grid_view

    return grid_view.view_grid(inp.recipe, inp.step, variable=inp.variable, at=grid_view.parse_at(inp.at),
                               cells=inp.cells, listed=inp.listed, root=ctx.root)


# ── Seeing a step that made shapes (docs/engineering/DATA.md → "Seeing each step") ─────────────────────

EXAMPLE_SHAPES_RECIPE = "regions"  # a recipe of the parity fixture whose step makes shapes
EXAMPLE_SHAPES_STEP = "larger"


class ShapesInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    step: str = Arg(help="Step name or ID.")
    sample: int = Opt(SAMPLE_ROWS, "--sample", ge=0, le=MOST,
                      help="How many rows of the attributes to show. A sample: no count or statistic is worked "
                      "out from it.")
    listed: int = Opt(LISTED, "--listed", ge=0, le=MOST,
                      help="How many of the changes (geometries changed, largest attribute changes, features "
                      "added and removed) to list.")
    drawn: int = Opt(DRAWN, "--drawn", ge=0, le=MOST_DRAWN,
                     help="How many features' geometries to give for drawing: the first of the layer, simplified "
                     "to fit a screen and labelled so. Nothing is counted or measured from them.")


@operation("data.shapes", cli="data shapes", route=("GET", f"{RECIPES}/{{recipe}}/steps/{{step}}/shapes"), step=STEP,
           output=ShapesView, examples=[{"recipe": EXAMPLE_SHAPES_RECIPE, "step": EXAMPLE_SHAPES_STEP}])
def shapes(inp: ShapesInput, ctx: OpContext) -> ShapesView:
    """Show the shapes a step made in its newest successful run: the layer, its attributes, a drawing, and what changed.

    The layer: how many features, counted by their geometry's type, the coordinate system and the extent, in
    the layer's own coordinates. The attributes, as `data view` shows a table: each column's statistics and
    a sample of rows. A drawing: the geometries of the first features, simplified to fit a screen and
    labelled so (in --json). When the step reads one set of shapes and a key says which feature is which
    (the step's key, or a column named id that both have), the change: features added and removed, features
    whose geometry changed, and what changed in their attributes. Without one, what it read and its output
    are side by side and it is not called a change. Counts, statistics and the change are over every
    feature; only the rows shown and the drawing are a sample. Nothing is reprojected: a step that changed
    the coordinate system is said to have. Reads the run's record and the stored shapes; runs no step. Needs
    latris[geo]."""
    from latris.operations import shapes_view

    return shapes_view.view_shapes(inp.recipe, inp.step, sample=inp.sample, listed=inp.listed, drawn=inp.drawn,
                                   root=ctx.root)


# ── Building a recipe by command (docs/engineering/DATA.md → "The recipe", "Templates") ─────────────────

TEMPLATES = "/api/data/templates"
EXAMPLE_TEMPLATE = "sort_rows"  # a template the examples add as a step of the parity fixture's recipe
EXAMPLE_NEW_RECIPE = "weekly"  # a recipe the examples start


def _ai(ctx: OpContext) -> bool:
    """Whether an AI agent is making this change: what it adds is ``ai-proposed`` and unchecked."""
    return ctx.by(None) == "ai"


class TemplateSetting(_Shown):
    """A setting of a template, described precisely enough to draw a field for it: its ``type`` (one of
    ``operations/_template_settings.SETTING_TYPES``; ``value`` is anything YAML can write), whether it must
    be given, its ``default`` (left out when it must be given), its ``choices`` (for a ``choice``, left out
    otherwise) and a line of ``help``. All of it is read from the template's signature and docstring."""

    # ``default`` and ``choices`` are left out where they don't apply, so the API description mustn't call
    # them always sent.
    model_config = ConfigDict(json_schema_serialization_defaults_required=False)

    name: str
    type: Literal["column", "columns", "integer", "number", "text", "boolean", "choice", "value"]
    required: bool
    default: Setting = None
    choices: list[str | int] | None = None
    help: str

    @model_serializer(mode="wrap")
    def _without_what_does_not_apply(self, handler: SerializerFunctionWrapHandler):  # no return type: keeps the schema
        data = handler(self)
        if self.required:
            data.pop("default", None)
        if self.choices is None:
            data.pop("choices", None)
        return data


def _template_settings(template: Any) -> list[TemplateSetting]:
    return [TemplateSetting(name=s.name, type=s.type, required=s.required, default=s.default, choices=s.choices,
                            help=s.help) for s in template.settings]


class TemplateLine(_Shown):
    """A template in the list: its name, version and what it does, in a sentence, the tables it reads and
    its settings."""

    name: str
    version: int
    summary: str
    inputs: list[str]
    settings: list[TemplateSetting]


class TemplateShown(_Shown):
    """A template: its name and version, what it does in a sentence, the function a step runs, its data
    inputs (ordinary parameters), its settings (keyword-only) and its docstring, which says every choice it
    makes."""

    name: str
    version: int
    summary: str
    function: str
    inputs: list[str]
    settings: list[TemplateSetting]
    doc: str


class TemplateInput(BaseModel):
    template: str = Arg(help="Template name (see `latris data template list`).")


@operation("data.template.list", cli="data template list", route=("GET", TEMPLATES), step=STEP,
           output=list[TemplateLine], examples=[{}])
def template_list(inp: NoInput, ctx: OpContext) -> list[TemplateLine]:
    """List the step templates Latris ships: starter steps a recipe can use, each copied into the project.

    Each comes with the tables it reads and its settings, described precisely enough to draw a form."""
    from latris.operations import recipe_edit

    return [TemplateLine(name=t.name, version=t.version, summary=t.summary, inputs=t.inputs,
                         settings=_template_settings(t)) for t in recipe_edit.list_templates()]


@operation("data.template.show", cli="data template show", route=("GET", f"{TEMPLATES}/{{template}}"), step=STEP,
           output=TemplateShown, examples=[{"template": EXAMPLE_TEMPLATE}])
def template_show(inp: TemplateInput, ctx: OpContext) -> TemplateShown:
    """Show a template: its docstring, its data inputs and settings, and its version.

    Each setting has a type (column, columns, integer, number, text, boolean, choice, or value for anything
    YAML can write), whether it is required, its default, its choices and a line of help."""
    from latris.operations import recipe_edit

    t = recipe_edit.get_template(inp.template)
    return TemplateShown(name=t.name, version=t.version, summary=t.summary, function=t.function, inputs=t.inputs,
                         doc=t.doc, settings=_template_settings(t))


class NewRecipeInput(BaseModel):
    name: str = Arg(help="The recipe's name (its file is data/recipes/<name>.yaml).")


@operation("data.recipe.new", cli="data recipe new", route=("POST", RECIPES), step=STEP, mutates=True,
           output=RecipeShown, examples=[{"name": EXAMPLE_NEW_RECIPE}])
def recipe_new(inp: NewRecipeInput, ctx: OpContext) -> Done[RecipeShown]:
    """Start a recipe: no datasets, steps or outputs yet. Add them with `data recipe add-dataset`,
    `data step add` and `data recipe output`."""
    from latris.operations import recipe_edit

    recipe, sha = recipe_edit.new_recipe(inp.name, ai=_ai(ctx), root=ctx.root)
    return Done(_recipe_shown(recipe, ctx), sha)


class AddDatasetInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    dataset: str = Arg(help="A registered dataset's name or ID.")
    as_: str | None = Opt(None, "--as", help="The name the recipe's steps read it by (default: the dataset's name).")


@operation("data.recipe.add-dataset", cli="data recipe add-dataset", route=("POST", f"{RECIPES}/{{recipe}}/datasets"),
           step=STEP, mutates=True, output=RecipeShown,
           examples=[{"recipe": EXAMPLE_RECIPE, "dataset": "survey", "as_": "health"}])
def recipe_add_dataset(inp: AddDatasetInput, ctx: OpContext) -> Done[RecipeShown]:
    """Let a recipe read a registered dataset, under its own name or the one --as gives."""
    from latris.operations import recipe_edit

    recipe, sha = recipe_edit.add_dataset(inp.recipe, inp.dataset, as_=inp.as_, ai=_ai(ctx), root=ctx.root)
    return Done(_recipe_shown(recipe, ctx), sha)


class OutputInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    step: str = Arg(help="Step name or ID.")
    remove: bool = Opt(False, "--remove", help="No longer keep it.")


@operation("data.recipe.output", cli="data recipe output", route=("POST", f"{RECIPES}/{{recipe}}/outputs/{{step}}"),
           step=STEP, mutates=True, output=RecipeShown,
           examples=[{"recipe": EXAMPLE_RECIPE, "step": "numbered"},
                     {"recipe": EXAMPLE_RECIPE, "step": "sorted", "remove": True}])
def recipe_output(inp: OutputInput, ctx: OpContext) -> Done[RecipeShown]:
    """Make a step one of the recipe's outputs, the results a full run keeps; --remove makes it not."""
    from latris.operations import recipe_edit

    recipe, sha = recipe_edit.set_output(inp.recipe, inp.step, remove=inp.remove, ai=_ai(ctx), root=ctx.root)
    return Done(_recipe_shown(recipe, ctx), sha)


STEPS = f"{RECIPES}/{{recipe}}/steps"


class StepAddInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    name: str = Arg(help="The step's name, unique in the recipe.")
    template: str | None = Opt(None, "--template", help="A template Latris ships: its file is copied into "
                               "data/steps/ when it isn't there (see `latris data template list`).")
    run: str | None = Opt(None, "--run", help="A function already under data/steps/, as FILE:FUNCTION "
                          "(steps/clean.py:tidy).")
    inputs: list[str] = Opt([], "--input", help="ARG=NAME: the function's data argument ARG reads the dataset or "
                            "step NAME (repeatable).")
    settings: list[str] = Opt([], "--set", help="KEY=VALUE: a setting, read as YAML reads a value (3 is a number, "
                              "[a, b] a list; repeatable).")
    key: list[str] = Opt([], "--key", help="A column that identifies a row of its output (repeatable).")
    rationale: str = Opt("", "--rationale", help="Why the step is there.")
    keep: bool = Opt(False, "--keep", help="Store its result though it is no output of the recipe: a lazy grid "
                     "it returns is then computed, fingerprinted and summarised.")


@operation("data.step.add", cli="data step add", route=("POST", STEPS), step=STEP, mutates=True, output=StepShown,
           examples=[{"recipe": EXAMPLE_RECIPE, "name": "by_team", "template": EXAMPLE_TEMPLATE,
                      "inputs": ["table=roster"], "settings": ["by=[team]"]},
                     {"recipe": EXAMPLE_RECIPE, "name": "again", "run": "steps/tidy.py:numbered",
                      "inputs": ["table=sorted"]}])
def step_add(inp: StepAddInput, ctx: OpContext) -> Done[StepShown]:
    """Add a step to a recipe, from a template (--template) or a function under data/steps/ (--run).

    Using a template copies its file into data/steps/ when it isn't there, so the project holds every line it
    runs. The change is held to what `data recipe check` holds a recipe to and refused while anything is
    wrong (an input or setting that names no parameter, a required one given nothing, a name that refers to
    nothing or to both a step and a dataset), bar naming no outputs yet. A step an AI agent adds is
    ai-proposed and unchecked. Runs nothing."""
    from latris.operations import recipe_edit

    step, sha = recipe_edit.add_step(
        inp.recipe, inp.name, template=inp.template, run=inp.run,
        inputs=recipe_edit.parse_pairs(inp.inputs, "input"), params=recipe_edit.parse_settings(inp.settings),
        key=inp.key, rationale=inp.rationale, keep=inp.keep, ai=_ai(ctx), root=ctx.root)
    from latris.operations import recipes

    return Done(_step_shown(recipes.get_recipe(inp.recipe, ctx.root), step), sha)


class StepInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    step: str = Arg(help="Step name or ID.")


class StepSetInput(StepInput):
    inputs: list[str] = Opt([], "--input", help="ARG=NAME: set what a data argument reads (repeatable).")
    settings: list[str] = Opt([], "--set", help="KEY=VALUE: set a setting, read as YAML reads a value (repeatable).")
    unset: list[str] = Opt([], "--unset", help="KEY: take a setting out, so the function's default holds "
                           "(repeatable).")
    key: list[str] | None = Opt(None, "--key", help="The columns that identify a row of its output; replaces the "
                                "step's key (repeatable).")
    rationale: str | None = Opt(None, "--rationale", help="Why the step is as it is; replaces the step's.")
    keep: bool = Opt(False, "--keep", help="Store its result though it is no output of the recipe: a lazy grid "
                     "it returns is then computed, fingerprinted and summarised.")


@operation("data.step.set", cli="data step set", route=("PATCH", f"{STEPS}/{{step}}"), step=STEP, mutates=True,
           output=StepShown, examples=[{"recipe": EXAMPLE_RECIPE, "step": "capped", "settings": ["most=40"]}])
def step_set(inp: StepSetInput, ctx: OpContext) -> Done[StepShown]:
    """Change a step's inputs, settings, key or rationale, or mark it kept. Held to the recipe check like
    `data step add`.
    A change clears a person's check of the step; one an AI agent makes also leaves it ai-proposed."""
    from latris.operations import recipe_edit, recipes

    step, sha = recipe_edit.set_step(
        inp.recipe, inp.step, inputs=recipe_edit.parse_pairs(inp.inputs, "input"),
        params=recipe_edit.parse_settings(inp.settings), unset=inp.unset, key=inp.key, rationale=inp.rationale,
        keep=True if inp.keep else None, ai=_ai(ctx), root=ctx.root)
    return Done(_step_shown(recipes.get_recipe(inp.recipe, ctx.root), step), sha)


class StepRenameInput(StepInput):
    new_name: str = Arg(help="The step's new name.")


@operation("data.step.rename", cli="data step rename", route=("POST", f"{STEPS}/{{step}}/rename"), step=STEP,
           mutates=True, output=StepShown,
           examples=[{"recipe": EXAMPLE_RECIPE, "step": "sorted", "new_name": "by_hours"}])
def step_rename(inp: StepRenameInput, ctx: OpContext) -> Done[StepShown]:
    """Rename a step, and every input and output of the recipe that names it."""
    from latris.operations import recipe_edit, recipes

    step, sha = recipe_edit.rename_step(inp.recipe, inp.step, inp.new_name, ai=_ai(ctx), root=ctx.root)
    return Done(_step_shown(recipes.get_recipe(inp.recipe, ctx.root), step), sha)


@operation("data.step.remove", cli="data step remove", route=("DELETE", f"{STEPS}/{{step}}"), step=STEP,
           mutates=True, output=StepShown, examples=[{"recipe": EXAMPLE_RECIPE, "step": "sorted"}])
def step_remove(inp: StepInput, ctx: OpContext) -> Done[StepShown]:
    """Take a step out of a recipe (and its outputs). Refused, naming them, while other steps read it. Its
    file stays in data/steps/."""
    from latris.operations import recipe_edit, recipes

    recipe = recipes.get_recipe(inp.recipe, ctx.root)
    step, sha = recipe_edit.remove_step(inp.recipe, inp.step, ai=_ai(ctx), root=ctx.root)
    return Done(_step_shown(recipe, step), sha)


class CodeShown(_Shown):
    """Where a step's code came from. ``status``: ``unmodified`` (a template's file as Latris ships it),
    ``edited`` (``edit`` is the difference from the template), ``other-version`` (the file is of another
    version of the template than this Latris ships), ``own`` (no template) or ``missing`` (no file).
    ``sentence`` says it in words."""

    file: str
    template: str | None
    version: int | None
    status: Literal["unmodified", "edited", "other-version", "own", "missing"]
    sentence: str
    edit: str


class StepDetail(_Shown):
    """A step of a recipe, and where its code came from."""

    recipe: str
    step: StepShown
    code: CodeShown
    origin: str  # who or what wrote the step: human-direct, ai-proposed, …
    checked: bool  # whether a person has checked it
    rationale: str


@operation("data.step.show", cli="data step show", route=("GET", f"{STEPS}/{{step}}"), step=STEP,
           output=StepDetail, examples=[{"recipe": EXAMPLE_RECIPE, "step": "sorted"}])
def step_show(inp: StepInput, ctx: OpContext) -> StepDetail:
    """Show a step: what it reads, its settings, who wrote it, and where its code came from ("from template
    lag, version 1, unmodified", or "edited from", with the edit). Reads files; runs nothing."""
    from latris.operations import recipe_edit

    recipe, step, code = recipe_edit.show_step(inp.recipe, inp.step, root=ctx.root)
    return StepDetail(recipe=recipe.name, step=_step_shown(recipe, step), origin=step.origin,
                      checked=step.checked is not None, rationale=step.rationale, code=_code_shown(step, code))


def _code_shown(step: Any, code: Any) -> CodeShown:
    """Where *step*'s code came from (``recipe_edit.code_origin``), as the answer gives it."""
    return CodeShown(file=f"data/{step.file}", template=code.template, version=code.version,
                     status=code.status, sentence=code.sentence, edit=code.edit)  # type: ignore[arg-type]


# ── Draft steps (docs/engineering/DATA.md → "Seeing each step": "A draft step") ─────────────────────────

DRAFTS = "/api/data/drafts"
EXAMPLE_DRAFT = "draft_01J0000000000000000000DRAF"  # a draft of the parity fixture's recipe, by this ID


class DraftShown(_Shown):
    """A draft step: a step tried before it joins its recipe. ``step`` is the step as it was tried, and
    ``replaces`` the ID of the recipe's step it is a new version of (None: a new step). ``origin`` is who
    proposed it (``ai-proposed`` when an AI agent tried it, or an AI wrote it). ``tried`` is whether anything
    has run it: a draft an AI wrote from a description (`data step propose`) hasn't been, and its run's fields
    are empty until a person tries it. ``succeeded`` is whether its run made an output that every check held
    on; ``error`` says why not; ``checks`` is each check's result and ``observed`` what
    the runner saw it read beyond what it was handed (what was seen, not every read: `data run` says which
    reads aren't seen). ``output_type`` is the kind of data its run made, and what it made is said as a
    run's record says it: ``rows`` for a table, ``grid`` for a grid, ``shapes`` for shapes."""

    id: str
    recipe: str
    step: StepShown
    replaces: str | None
    origin: str
    tried_at: datetime
    tried: bool
    succeeded: bool
    error: str | None
    output: str | None  # the fingerprint of its output
    output_type: DataType | None = None
    rows: int | None
    grid: GridSummary | None = None
    shapes: ShapesSummary | None = None
    checks: list[CheckResult]
    observed: list[Seen]  # what the runner saw it read beyond what it was handed: evidence, not every read
    combines: list[str] = []  # the steps a combined draft replaces, in order (`data step combine`); else empty
    identical: bool | None = None  # a tried combined draft: whether its output is the last of those steps'
    difference: str | None = None  # where a combined draft's output first differs from theirs, in words


class DraftTried(_Shown):
    """What `data step try` did: the draft, its ``view`` (what it made and changed, as `data view` shows a
    step; None when it made no table: the draft then says what it made) and how it had the steps it reads:
    ``reused`` (an earlier run's stored output, the fingerprint matching) or ``ran`` (run for this try).
    Nothing of a try is recorded or committed."""

    draft: DraftShown
    view: StepView | None
    reused: list[str]
    ran: list[str]


def draft_shown(draft: Any, ctx: OpContext) -> DraftShown:
    """A draft as the answer gives it: its step shown as it would stand in its recipe."""
    from latris.operations import recipe_drafts, recipes
    from latris.schema.recipes import Recipe

    try:
        recipe = recipe_drafts.with_draft(recipes.get_recipe(draft.recipe_id, ctx.root), draft.step, draft.replaces)
    except LookupError:  # its recipe is gone (a discarded draft's may be): the step alone
        recipe = Recipe(id=draft.recipe_id, name=draft.recipe, steps=[draft.step])
    run = draft.run
    shown = DraftShown(id=draft.id, recipe=draft.recipe, replaces=draft.replaces, origin=draft.step.origin,
                       step=_step_shown(recipe, draft.step), tried_at=draft.tried_at, tried=run is not None,
                       succeeded=False, error=None, output=None, rows=None, checks=[], observed=[])
    if run is not None:
        shown = shown.model_copy(update=dict(
            succeeded=run.succeeded, error=run.error, output=run.output, output_type=run.output_type,
            rows=run.rows, grid=run.grid, shapes=run.shapes, checks=run.checks,
            observed=run.observed.seen if run.observed is not None else []))
    combined = draft.combines
    if combined is not None:
        shown = shown.model_copy(update=dict(
            combines=combined.names, difference=combined.difference,
            identical=None if run is None else combined.output is not None and run.output == combined.output))
    return shown


class StepTryInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    name: str = Arg(help="The step's name: a new one, or the name of the step --replace names.")
    replace: str | None = Opt(None, "--replace", help="Try a new version of this step of the recipe (name or ID): "
                              "its settings, inputs, key or code as given here, the rest as they are.")
    template: str | None = Opt(None, "--template", help="A template Latris ships: its file is copied into "
                               "data/steps/ when it isn't there, and taken out again if the draft is discarded.")
    run: str | None = Opt(None, "--run", help="A function under data/steps/, as FILE:FUNCTION (steps/clean.py:tidy).")
    inputs: list[str] = Opt([], "--input", help="ARG=NAME: the function's data argument ARG reads the dataset or "
                            "step NAME (repeatable).")
    settings: list[str] = Opt([], "--set", help="KEY=VALUE: a setting, read as YAML reads a value (repeatable).")
    key: list[str] | None = Opt(None, "--key", help="A column that identifies a row of its output (repeatable).")
    rationale: str | None = Opt(None, "--rationale", help="Why the step is there.")
    sample: int = Opt(SAMPLE_ROWS, "--sample", ge=0, le=MOST, help="How many rows of each table to show.")
    listed: int = Opt(LISTED, "--listed", ge=0, le=MOST, help="How many of the largest changes to list.")


# No route: trying a step runs the project's own code, as `data run` does (docs/engineering/DATA.md → "Where
# it runs").
@operation("data.step.try", cli="data step try", route=None, step=STEP, mutates=True, output=DraftTried,
           fails_when=lambda r: 0 if r.draft.succeeded else 1,
           examples=[{"recipe": EXAMPLE_RECIPE, "name": "by_team", "template": EXAMPLE_TEMPLATE,
                      "inputs": ["table=roster"], "settings": ["by=[team]"]},
                     {"recipe": EXAMPLE_RECIPE, "name": "capped", "replace": "capped", "settings": ["most=40"]}])
def step_try(inp: StepTryInput, ctx: OpContext) -> Done[DraftTried]:
    """Try a step and see what it does before it joins the recipe: a new one (the options of `data step add`),
    or a new version of one of the recipe's steps (--replace, with new settings, inputs, key or code).

    The step runs on its inputs and the answer is its view, as `data view` shows a step (its output and what
    it changed), and its checks. The recipe isn't changed. The steps it reads are reused when an earlier run
    still matches, and run for it otherwise. Nothing of a try is recorded in data/runs.jsonl or committed,
    and no report shows a draft: it stays on this machine until `data step keep` adds it to the recipe or
    `data step discard` removes it, and it is discarded when the recipe, the code or the data it was tried
    against changes. A step an AI agent tries is ai-proposed. Exits non-zero when the step raised or a check
    failed."""
    from latris.operations import recipe_drafts, recipe_edit

    tried = recipe_drafts.try_step(
        inp.recipe, inp.name, replace=inp.replace, template=inp.template, run=inp.run,
        inputs=recipe_edit.parse_pairs(inp.inputs, "input"), params=recipe_edit.parse_settings(inp.settings),
        key=inp.key, rationale=inp.rationale, ai=_ai(ctx), sample=inp.sample, listed=inp.listed, root=ctx.root)
    return Done(DraftTried(draft=draft_shown(tried.draft, ctx), view=tried.view, reused=tried.reused,
                           ran=tried.ran), None)


class StepProposeInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    name: str = Arg(help="The new step's name, unique in the recipe; with --combine, the last combined step's.")
    description: str | None = Opt(None, "--description", help="What the step should do, in your words. Needed "
                                  "unless --combine says it.")
    inputs: list[str] = Opt([], "--input", help="ARG=NAME: the function's data argument ARG reads the dataset or "
                            "step NAME (repeatable); the model chooses the rest.")
    combine: list[str] = Opt([], "--combine", help="A step the new one replaces (repeatable, in order): the model "
                             "writes one step making what these consecutive steps make; try it with `data step "
                             "combine`.")
    model: str | None = Opt(None, "--model", "-m", help="The AI model to use (default: the project's).")


class StepProposed(_Shown):
    """What `data step propose` made: the draft (not tried: ``draft.tried`` is false), where its code came
    from (``code``: a template's copy, or the file the model wrote), the model's ``rationale``, and the AI call
    that wrote it (``interaction_id``, in ai/interactions.jsonl, and the ``model``). The draft's step is
    ``ai-proposed`` and its ``source_id`` is the call."""

    draft: DraftShown
    code: CodeShown
    rationale: str
    interaction_id: str
    model: str


@operation("data.step.propose", cli="data step propose", route=("POST", DRAFTS), step=STEP, mutates=True,
           output=StepProposed,
           examples=[{"recipe": EXAMPLE_RECIPE, "name": "by_team", "description": "Sort the roster by team.",
                      "inputs": ["table=roster"]}])
def step_propose(inp: StepProposeInput, ctx: OpContext) -> Done[StepProposed]:
    """Ask the project's AI model to write a step from a description, as a draft step.

    The model uses a template Latris ships, with its settings, when one does the job, and otherwise writes a
    function under data/steps/ that follows the step contract (data inputs as ordinary parameters, settings
    keyword-only, a docstring a person can read). The answer is held to the recipe check, as `data step add`
    is, and kept as a draft that is ai-proposed and points at the AI call (recorded in ai/interactions.jsonl).
    Nothing runs: try it with `data step try`, then keep or discard it. With --combine (repeatable, in order),
    the step replaces those consecutive steps: it takes the last one's name, the model is shown each one's code
    and settings, and `data step combine` tries it and says whether its output is identical. An answer that
    can't be used leaves no draft and no file, and says why."""
    from latris.operations import recipe_edit, step_proposals

    proposed = step_proposals.propose_step(inp.recipe, inp.name, inp.description,
                                           inputs=recipe_edit.parse_pairs(inp.inputs, "input"), combine=inp.combine,
                                           model=inp.model, root=ctx.root)
    from latris.repo.project import require_project

    step = proposed.draft.step
    code = _code_shown(step, recipe_edit.code_origin(require_project(ctx.root), step))
    return Done(StepProposed(draft=draft_shown(proposed.draft, ctx), code=code, rationale=step.rationale,
                             interaction_id=proposed.interaction_id, model=proposed.model), None)


class DraftInput(BaseModel):
    draft: str = Arg(help="The draft's ID (or its start: draft_ and at least four more characters).")


# No route of its own: keeping a draft goes with trying one, which only a server whose host supplies a runner
# does. That server has the route (`server/recipe_runner.py`: POST /api/data/drafts/{draft}/keep), which calls this.
@operation("data.step.keep", cli="data step keep", route=None, step=STEP, mutates=True, output=StepShown,
           examples=[{"draft": EXAMPLE_DRAFT}])
def step_keep(inp: DraftInput, ctx: OpContext) -> Done[StepShown]:
    """Add a draft step to its recipe as it was tried, and commit it. Refused when the recipe, the code or
    the data it was tried against has changed since (the draft is then discarded: try it again), or when it
    failed. A step an AI agent tried stays ai-proposed whoever keeps it."""
    from latris.operations import recipe_drafts, recipes

    draft, step, sha = recipe_drafts.keep_step(inp.draft, ai=_ai(ctx), root=ctx.root)
    return Done(_step_shown(recipes.get_recipe(draft.recipe_id, ctx.root), step), sha)


@operation("data.step.discard", cli="data step discard", route=("DELETE", f"{DRAFTS}/{{draft}}"), step=STEP,
           mutates=True, output=DraftShown, examples=[{"draft": EXAMPLE_DRAFT}])
def step_discard(inp: DraftInput, ctx: OpContext) -> Done[DraftShown]:
    """Discard a draft step, and the template file copied in for it unless it was edited or something else
    uses it. Commits nothing: a draft was never committed."""
    from latris.operations import recipe_drafts

    return Done(draft_shown(recipe_drafts.discard_step(inp.draft, root=ctx.root), ctx), None)


class DraftsInput(BaseModel):
    recipe: str | None = Opt(None, "--recipe", help="Only this recipe's drafts (name or ID).")


@operation("data.step.drafts", cli="data step drafts", route=("GET", DRAFTS), step=STEP, output=list[DraftShown],
           examples=[{}, {"recipe": EXAMPLE_RECIPE}])
def step_drafts(inp: DraftsInput, ctx: OpContext) -> list[DraftShown]:
    """List the draft steps on this machine, oldest first: each tried, not yet kept or discarded. One whose
    recipe, code or data has changed since it was tried is discarded, and isn't listed."""
    from latris.operations import recipe_drafts

    return [draft_shown(d, ctx) for d in recipe_drafts.list_drafts(inp.recipe, root=ctx.root)]


class StepCombineInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    steps: list[str] = Arg(help="The consecutive steps to replace with one, in order (names or IDs): each but "
                           "the first reads only the one before it.")
    run: str | None = Opt(None, "--run", help="The combined step's function under data/steps/, as FILE:FUNCTION. "
                          "Leave it out when every step runs set_cells on the same key: Latris writes the "
                          "combined set_cells itself.")
    inputs: list[str] = Opt([], "--input", help="ARG=NAME: the function's data argument ARG reads the dataset or "
                            "step NAME (repeatable); by default it reads what the first step read.")
    settings: list[str] = Opt([], "--set", help="KEY=VALUE: a setting, read as YAML reads a value (repeatable).")
    key: list[str] | None = Opt(None, "--key", help="A column that identifies a row of its output (repeatable); "
                                "by default the last step's key.")
    rationale: str | None = Opt(None, "--rationale", help="Why the step is there.")
    sample: int = Opt(SAMPLE_ROWS, "--sample", ge=0, le=MOST, help="How many rows of each table to show.")
    listed: int = Opt(LISTED, "--listed", ge=0, le=MOST, help="How many of the largest changes to list.")


# No route: trying the combined step runs the project's own code, as `data step try` does (docs/engineering/DATA.md
# → "Where it runs").
@operation("data.step.combine", cli="data step combine", route=None, step=STEP, mutates=True, output=DraftTried,
           fails_when=lambda r: 0 if r.draft.succeeded and r.draft.identical else 1,
           examples=[{"recipe": EXAMPLE_RECIPE, "steps": ["numbered", "capped"],
                      "run": "steps/tidy.py:numbered_and_capped", "settings": ["most=45"]}])
def step_combine(inp: StepCombineInput, ctx: OpContext) -> Done[DraftTried]:
    """Try one step in place of several consecutive steps of a recipe, as a draft, and say whether its output is
    identical to theirs.

    The steps are named in order; each but the first reads only the one before it, and only the last may be
    read by other steps, be an output, be marked keep or have checks. The combined step takes the last one's
    name, place, key and checks, and reads what the first one read. Its code is --run; when every step runs
    the set_cells template on the same key, leave --run out and Latris writes one set_cells with all their
    edits (a later edit of a cell wins; each edit keeps its rationale). Both it and the steps it replaces run
    on the same inputs (an earlier run is reused when it still matches), and the answer says whether the
    fingerprints of their outputs are identical (draft.identical) and, when not, the first difference. `data
    step keep` keeps it only when they are identical, removing the steps it replaces. Nothing is recorded or
    committed. Exits non-zero when the step failed or its output isn't identical."""
    from latris.operations import recipe_edit, step_combine

    tried = step_combine.combine_step(
        inp.recipe, inp.steps, run=inp.run, inputs=recipe_edit.parse_pairs(inp.inputs, "input"),
        params=recipe_edit.parse_settings(inp.settings), key=inp.key, rationale=inp.rationale, ai=_ai(ctx),
        sample=inp.sample, listed=inp.listed, root=ctx.root)
    return Done(DraftTried(draft=draft_shown(tried.draft, ctx), view=tried.view, reused=tried.reused,
                           ran=tried.ran), None)


# Bindings of data to factors (`data bind`, `data binding …`) and the trace from a factor to its data (`data
# trace`) are declared in their own modules.
from latris.operations.specs import _data_bindings, _data_trace  # noqa: E402, F401
