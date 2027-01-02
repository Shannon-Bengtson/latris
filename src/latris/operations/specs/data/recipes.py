"""Recipes: listing, showing and checking one, and running it (``latris data recipe …``, ``data run``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.schema import StepRun
from latris.schema.recipes import ChartRun, Setting

if TYPE_CHECKING:
    pass

from latris.operations.specs.data import EXAMPLE_RECIPE, STEP, _Shown

# ── Recipes (docs/engineering/DATA.md → "The recipe", "Running a recipe") ──────────────────────────────

RECIPES = "/api/data/recipes"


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
    read them or was reused. ``charts`` are the drawings of the steps' own charts this run recorded (in
    ``data/charts.jsonl``), and ``charts_reused`` names the steps whose stored figure was reused, their step's
    output and their chart's code unchanged. Of a run a host's runner did, ``charts`` are the drawings it
    returned that passed their checks (every chart is drawn there, as every step runs), and ``charts_reused``
    is empty."""

    recipe: str
    succeeded: bool
    steps: list[StepRun]
    outputs: dict[str, str]
    reused: list[str]
    fetched: list[str]
    charts: list[ChartRun] = []
    charts_reused: list[str] = []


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

    A step can name its own chart (data step set --chart): a function under data/steps/ that takes the
    step's output and returns a Plotly figure. It is drawn after the step, held to the same rule on what it
    reads, and its figure kept in the data store with a record of its own in data/charts.jsonl. It is drawn
    again only when the step's output or the chart's code changed, so changing only the chart draws it
    without running the step. A chart that fails is recorded as failed; the step's output still stands.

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
                          fetched=outcome.fetched, charts=outcome.charts,
                          charts_reused=outcome.charts_reused), sha)
