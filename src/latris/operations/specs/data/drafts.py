"""Draft steps: trying, proposing, keeping, discarding, listing and combining them (``latris data step
try|propose|keep|discard|drafts|combine``, ``/api/data/drafts``).
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, OpContext, Opt, operation
from latris.operations.step_view import LISTED, MOST, SAMPLE_ROWS, StepView
from latris.schema.grids import GridSummary
from latris.schema.recipes import CheckResult, DataType, Seen, ShapesSummary

if TYPE_CHECKING:
    pass

from latris.operations.specs.data import EXAMPLE_DRAFT, EXAMPLE_RECIPE, EXAMPLE_TEMPLATE, STEP, _ai, _Shown
from latris.operations.specs.data.building import CodeShown, _code_shown
from latris.operations.specs.data.recipes import StepShown, _step_shown

# ── Draft steps (docs/engineering/DATA.md → "Seeing each step": "A draft step") ─────────────────────────

DRAFTS = "/api/data/drafts"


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
    recipe: str = Arg(help="Recipe name or ID; or a draft's ID alone, to try that draft as it is (one `data step "
                      "propose` wrote, say).")
    name: str | None = Arg(None, help="The step's name: a new one, or the name of the step --replace names. "
                           "Left out when a draft's ID is given.")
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
                     {"recipe": EXAMPLE_RECIPE, "name": "capped", "replace": "capped", "settings": ["most=40"]},
                     {"recipe": EXAMPLE_DRAFT}])
def step_try(inp: StepTryInput, ctx: OpContext) -> Done[DraftTried]:
    """Try a step and see what it does before it joins the recipe: a new one (the options of `data step add`),
    or a new version of one of the recipe's steps (--replace, with new settings, inputs, key or code).

    The step runs on its inputs and the answer is its view, as `data view` shows a step (its output and what
    it changed), and its checks. The recipe isn't changed. The steps it reads are reused when an earlier run
    still matches, and run for it otherwise. Nothing of a try is recorded in data/runs.jsonl or committed,
    and no report shows a draft: it stays on this machine until `data step keep` adds it to the recipe or
    `data step discard` removes it, and it is discarded when the recipe, the code or the data it was tried
    against changes. A step an AI agent tries is ai-proposed.

    Given a draft's ID alone, it tries that draft as it is, in place: the draft gets the run and no second
    one is made. A draft an AI wrote (`data step propose`) is tried this way, so its step stays ai-proposed
    and keeps the AI call it came from when it is kept. The other options are then refused, bar --sample and
    --listed: to change the draft, try a new one. Exits non-zero when the step raised or a check failed."""
    from latris.operations import recipe_drafts, recipe_edit

    if inp.name is None:
        given = [f"--{flag}" for flag, value in (("replace", inp.replace), ("template", inp.template),
                                                 ("run", inp.run), ("input", inp.inputs), ("set", inp.settings),
                                                 ("key", inp.key), ("rationale", inp.rationale))
                 if value not in (None, [])]
        if given:
            raise ValueError(f"a draft is tried as it is, so {', '.join(given)} can't be given with its ID: to "
                             "change it, try a new step (latris data step try RECIPE NAME …) and discard this one")
        tried = recipe_drafts.try_draft(inp.recipe, ai=_ai(ctx), sample=inp.sample, listed=inp.listed,
                                        root=ctx.root)
        return Done(DraftTried(draft=draft_shown(tried.draft, ctx), view=tried.view, reused=tried.reused,
                               ran=tried.ran), None)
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
    Nothing runs: try it with `data step try <draft>`, then keep or discard it. With --combine (repeatable, in order),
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
