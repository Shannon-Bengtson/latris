"""Building a recipe by command: starting one, its datasets and outputs, and its steps (``latris data recipe
new|add-dataset|output``, ``latris data step add|set|rename|remove|show``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, OpContext, Opt, operation
from latris.schema.recipes import DataType

if TYPE_CHECKING:
    pass

from latris.operations.specs.data import EXAMPLE_NEW_RECIPE, EXAMPLE_RECIPE, EXAMPLE_TEMPLATE, STEP, _ai, _Shown
from latris.operations.specs.data.recipes import RECIPES, RecipeShown, StepShown, _recipe_shown, _step_shown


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
    chart: str | None = Opt(None, "--chart", help="FILE:FUNCTION: the step's own chart, a function under "
                            "data/steps/ (as 'steps/charts.py:levels') that takes the step's output, and any of its "
                            "inputs by name, and returns a Plotly figure; drawn after the step each run.")
    clear_chart: bool = Opt(False, "--clear-chart", help="Take the step's own chart off.")


@operation("data.step.set", cli="data step set", route=("PATCH", f"{STEPS}/{{step}}"), step=STEP, mutates=True,
           output=StepShown, examples=[{"recipe": EXAMPLE_RECIPE, "step": "capped", "settings": ["most=40"]}])
def step_set(inp: StepSetInput, ctx: OpContext) -> Done[StepShown]:
    """Change a step's inputs, settings, key or rationale, mark it kept, or name its own chart. Held to the
    recipe check like `data step add`.
    A change clears a person's check of the step; one an AI agent makes also leaves it ai-proposed.
    Naming, changing or taking off the chart alone does neither: a chart is a way of looking at the step, not
    part of what a review of it covers."""
    from latris.operations import recipe_edit, recipes

    step, sha = recipe_edit.set_step(
        inp.recipe, inp.step, inputs=recipe_edit.parse_pairs(inp.inputs, "input"),
        params=recipe_edit.parse_settings(inp.settings), unset=inp.unset, key=inp.key, rationale=inp.rationale,
        keep=True if inp.keep else None, chart=inp.chart, clear_chart=inp.clear_chart, ai=_ai(ctx), root=ctx.root)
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
    ``sentence`` says it in words. ``text`` is the file's text as it is now, empty when the file is
    missing: read, never imported or run."""

    file: str
    template: str | None
    version: int | None
    status: Literal["unmodified", "edited", "other-version", "own", "missing"]
    sentence: str
    edit: str
    text: str


class StepDetail(_Shown):
    """A step of a recipe, and where its code came from. ``output_type`` is the kind of data the step's
    newest successful run made (``table``, ``grid`` or ``shapes``), so an app knows which view shows it:
    None when no run of it has succeeded."""

    recipe: str
    step: StepShown
    code: CodeShown
    origin: str  # who or what wrote the step: human-direct, ai-proposed, …
    checked: bool  # whether a person has checked it
    rationale: str
    output_type: DataType | None = None


@operation("data.step.show", cli="data step show", route=("GET", f"{STEPS}/{{step}}"), step=STEP,
           output=StepDetail, examples=[{"recipe": EXAMPLE_RECIPE, "step": "sorted"}])
def step_show(inp: StepInput, ctx: OpContext) -> StepDetail:
    """Show a step: what it reads, its settings, who wrote it, where its code came from ("from template
    lag, version 1, unmodified", or "edited from", with the edit), and the code itself: the text of its
    file, and the kind of data its newest successful run made. Reads files; runs nothing."""
    from latris.operations import recipe_edit, recipes

    recipe, step, code = recipe_edit.show_step(inp.recipe, inp.step, root=ctx.root)
    made = [r for r in recipes.list_runs(recipe=recipe.id, root=ctx.root) if r.step_id == step.id and r.succeeded]
    return StepDetail(recipe=recipe.name, step=_step_shown(recipe, step), origin=step.origin,
                      checked=step.checked is not None, rationale=step.rationale, code=_code_shown(step, code),
                      output_type=(made[-1].output_type or "table") if made else None)


def _code_shown(step: Any, code: Any) -> CodeShown:
    """Where *step*'s code came from (``recipe_edit.code_origin``), as the answer gives it."""
    return CodeShown(file=f"data/{step.file}", template=code.template, version=code.version,
                     status=code.status, sentence=code.sentence, edit=code.edit,  # type: ignore[arg-type]
                     text=code.text)
