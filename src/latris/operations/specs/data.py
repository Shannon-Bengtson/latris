"""Datasets, the data store, recipes and running one (``latris data …``, ``/api/datasets``, ``/api/data``).

Registering one is ``latris data add <file>`` on the command line and an upload in the app
(``server/routes/datasets.py``): a file on the caller's machine is not an input a route can take. The data
workspace's cleaning and reshaping routes are there too.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from latris.operations.charts import ChartKind, StepChart
from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.operations.step_view import LISTED, MOST, SAMPLE_ROWS, StepView
from latris.schema import Dataset, StepRun
from latris.schema._base import SchemaModel
from latris.schema.recipes import Setting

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
    """Remove a dataset, its action log and its versions, and the evidence that cites it or is about it."""
    from latris.operations import datasets

    ds, sha = datasets.remove_dataset(inp.dataset, root=ctx.root)
    return Done(ds, sha)


# ── The store (docs/engineering/DATA.md → "No data in git") ────────────────────────────────────────────

STORE = "/api/data/store"


class StoreStatus(BaseModel):
    """The project's local store: how many objects it holds and their total size."""

    location: str  # the store's folder, from the project's root
    objects: int
    total_bytes: int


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
    """How many objects the data store holds, and their total size."""
    from latris.repo import store
    from latris.repo.project import require_project

    paths = require_project(ctx.root)
    st = store.status(paths.root)
    return StoreStatus(location=store.location(), objects=st.objects, total_bytes=st.total_bytes)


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
    steps whose stored output was reused, the fingerprint matching: their record is the earlier run's."""

    recipe: str
    succeeded: bool
    steps: list[StepRun]
    outputs: dict[str, str]
    reused: list[str]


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
    from latris.operations import datasets, recipes

    recipe = recipes.get_recipe(inp.recipe, ctx.root)
    registered = {d.id: d.name for d in datasets.list_datasets(ctx.root)}
    step_names = {s.name for s in recipe.steps}
    order = recipes.ordered(recipe)

    def kind(source: str) -> Literal["dataset", "step", "unknown"]:
        return "step" if source in step_names else "dataset" if source in recipe.datasets else "unknown"

    return RecipeShown(
        id=recipe.id, name=recipe.name, outputs=recipe.outputs, in_order=order is not None,
        datasets=[RecipeDataset(name=n, dataset_id=i, dataset=registered.get(i)) for n, i in recipe.datasets.items()],
        steps=[StepShown(id=s.id, name=s.name, run=s.run, params=s.params, key=s.key, keep=s.keep,
                         output=s.name in recipe.outputs,
                         checks=[CheckShown(check=c.name, built_in=c.check is not None, params=c.params)
                                 for c in s.checks],
                         reads=[Reads(argument=a, source=src, kind=kind(src)) for a, src in s.inputs.items()])
               for s in (order if order is not None else recipe.steps)],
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


# No route: running a recipe runs the project's own code, which is the command line's until running it
# where Latris is hosted is decided (docs/engineering/DATA.md → "Where it runs").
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

    While a step's function runs, Latris notes the files it opens, the processes it starts and the network
    connections it makes beyond what it was handed, and the record lists them as observed. That is what was
    seen, not everything: reads through compiled libraries (Parquet through pyarrow, HDF5) and inside child
    processes aren't seen."""
    from latris.operations import recipes

    outcome, sha = recipes.run(inp.recipe, output=inp.output, fresh=inp.fresh, root=ctx.root)
    return Done(RecipeRun(recipe=outcome.recipe.name, succeeded=outcome.succeeded, steps=outcome.runs,
                          outputs=outcome.outputs, reused=outcome.reused), sha)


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
