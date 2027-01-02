"""A runner the host supplies, and the routes that exist only when one is (docs/engineering/DATA.md →
"Where it runs").

No route of Latris's own runs a project's step code. A server plugin (``latris.server_plugins``) that has
somewhere isolated to run a recipe registers a runner (``operations/recipe_runner.Runner``)::

    from latris.server.recipe_runner import register_runner

    def register(app):
        register_runner(app, MyRunner())

Only then does the server have these routes. They hand the run to the runner and never run a step
themselves:

- ``POST /api/data/recipes/{recipe}/run``: run a recipe, as ``latris data run`` does;
- ``POST /api/data/recipes/{recipe}/steps/{name}/try``: try a draft step, as ``latris data step try`` does;
- ``POST /api/data/drafts/{draft}/try``: try a draft that is already there, in place, as ``latris data step
  try <draft>`` does: the draft an AI wrote (``POST /api/data/drafts``) gets its run and stays ``ai-proposed``;
- ``POST /api/data/recipes/{recipe}/steps/combine``: try one step in place of consecutive steps, as ``latris
  data step combine`` does: the runner runs both the draft and the steps as they are;
- ``GET /api/data/runs/{run_id}``: where the run stands and, once it has finished, what it made;
- ``POST /api/data/runs/{run_id}/cancel``: stop it;
- ``POST /api/data/drafts/{draft}/keep``: keep a tried draft step, as ``latris data step keep`` does. Keeping
  runs nothing: it is here because only a server with a runner can try a draft, so only it has one to keep.

The first four answer at once with the run's id. The fifth takes a finished run's results the first time it
is asked after the run ends: they are checked before anything is stored
(``operations/recipe_runner.accept``), under the project's write lock.
"""

from __future__ import annotations

import contextlib
from typing import Literal

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from latris.operations import pending_code, recipe_edit, recipe_runner, write_lock
from latris.operations.recipe_runner import Runner
from latris.operations.spec import OPERATIONS, OpContext, to_json, unpack
from latris.operations.specs.data.drafts import DraftTried, draft_shown
from latris.operations.specs.data.recipes import RecipeRun, StepShown
from latris.operations.step_view import LISTED, MOST, SAMPLE_ROWS, StepView
from latris.schema.hosted_runs import RunStateName, SubmittedRun
from latris.server.deps import Root
from latris.server.routes._envelope import Response, Result

PLACE = "data"

router = APIRouter(prefix="/api/data", tags=["data"])


class HostedRun(Response):
    """A run handed to the host's runner. ``kind`` is ``run`` (a run of the recipe), ``try`` (a draft step tried)
    or ``combine`` (a draft tried in place of consecutive steps: two runs in the runner, the draft's and the
    steps' as they are, shown as one). ``state`` is ``queued`` (``place`` is its place in the queue, when the
    runner says), ``running`` (``step`` is the step at work, when it says), ``finished``, ``failed`` (``error``
    says why: the run couldn't be carried out, or its results were refused) or ``cancelled``.

    Once a run of a recipe has finished, ``result`` is what `data run` answers; once a try has, ``tried`` is
    what `data step try` answers; once a combine has, ``tried`` is what `data step combine` answers, its draft
    saying whether its output is ``identical`` to the steps' it replaces. ``isolated`` is whether the runner ran
    it with nothing but the recipe's declared data present and no network: the whole run, not each step apart
    from the others."""

    run_id: str
    recipe: str
    kind: Literal["run", "try", "combine"]
    state: RunStateName
    place: int | None
    step: str | None
    error: str | None
    isolated: bool
    result: RecipeRun | None
    tried: DraftTried | None


class RunBody(BaseModel):
    output: str | None = Field(None, description="Run only what this output needs (default: every output).")


class StepCode(BaseModel):
    """A step's code sent with a try: ``file`` is the step's own file, as its path from ``data/``
    (``steps/clean.py``), and ``text`` what the file is to hold."""

    model_config = ConfigDict(extra="forbid")

    file: str
    text: str = Field(max_length=pending_code.MOST)


class TryBody(BaseModel):
    """The options of `data step try`, under the same names; and ``code``, which only a try through a
    host's runner takes: the text of the step's own file, new or edited. It is tried as sent and written
    to the project only when the draft is kept."""

    replace: str | None = None
    template: str | None = None
    run: str | None = None
    inputs: list[str] = Field(default_factory=list, description="ARG=NAME, one for each data argument.")
    settings: list[str] = Field(default_factory=list, description="KEY=VALUE, each read as YAML reads a value.")
    key: list[str] | None = None
    rationale: str | None = None
    code: StepCode | None = None
    sample: int = Field(SAMPLE_ROWS, ge=0, le=MOST)
    listed: int = Field(LISTED, ge=0, le=MOST)


class TryDraftBody(BaseModel):
    """How much of each table the view of a draft tried in place shows, as `data step try` takes them. The
    step is the draft's own: nothing else of it is sent."""

    model_config = ConfigDict(extra="forbid")

    sample: int = Field(SAMPLE_ROWS, ge=0, le=MOST)
    listed: int = Field(LISTED, ge=0, le=MOST)


class CombineBody(BaseModel):
    """What `data step combine` takes, under the same names: ``steps`` are the consecutive steps to replace
    with one, in order (names or IDs), and the rest its options."""

    model_config = ConfigDict(extra="forbid")

    steps: list[str]
    run: str | None = None
    inputs: list[str] = Field(default_factory=list, description="ARG=NAME, one for each data argument.")
    settings: list[str] = Field(default_factory=list, description="KEY=VALUE, each read as YAML reads a value.")
    key: list[str] | None = None
    rationale: str | None = None
    sample: int = Field(SAMPLE_ROWS, ge=0, le=MOST)
    listed: int = Field(LISTED, ge=0, le=MOST)


def _runner(request: Request) -> Runner:
    return request.app.state.recipe_runner  # type: ignore[no-any-return]


def _shown(run: SubmittedRun, root: Root) -> HostedRun:
    result = tried = None
    if run.state == "finished" and run.settled:
        if run.kind == "run":
            result = RecipeRun(recipe=run.request.recipe.name, succeeded=all(r.succeeded for r in run.steps),
                               steps=run.steps, outputs=run.outputs, reused=[], fetched=[], charts=run.charts)
        elif run.draft is not None:
            tried = DraftTried(draft=draft_shown(run.draft, OpContext(root=root, surface="server")),
                               view=None if run.view is None else StepView.model_validate(run.view),
                               reused=[], ran=run.ran)
    return HostedRun(run_id=run.run_id, recipe=run.request.recipe.name, kind=run.kind, state=run.state,
                     place=run.place, step=run.step, error=run.error, isolated=run.isolated, result=result,
                     tried=tried)


def _started(runner: Runner, run: SubmittedRun, root: Root) -> HostedRun:
    """A run just handed over, with what the runner says of it now when it will say (its place in the
    queue); ``queued`` when it won't."""
    with contextlib.suppress(recipe_runner.RunnerError):
        run = recipe_runner.follow(runner, run.run_id, root)
    return _shown(run, root)


@router.post("/recipes/{recipe}/run")
def run_recipe(recipe: str, root: Root, request: Request, body: RunBody | None = None) -> HostedRun:
    """Run a recipe where the host runs them, as `data run` does on a person's own machine: the answer is
    the run's id at once, and `GET /api/data/runs/{run_id}` then says where it stands. Every step runs (a
    stored result isn't reused). Refused before anything is handed over when the recipe's wiring doesn't
    fit its functions."""
    runner = _runner(request)
    run = recipe_runner.start_run(runner, recipe, output=body.output if body else None, root=root)
    return _started(runner, run, root)


@router.post("/recipes/{recipe}/steps/{name}/try")
def try_step(recipe: str, name: str, root: Root, request: Request, body: TryBody | None = None) -> HostedRun:
    """Try a draft step where the host runs them, as `data step try` does on a person's own machine: the
    answer is the run's id at once. The recipe isn't changed, and nothing of a try is recorded or
    committed. With ``code``, the step is tried with that text as its file: the project's file is left as
    it is until the draft is kept (`POST /api/data/drafts/{draft}/keep`), and discarding the draft leaves
    nothing of it."""
    runner = _runner(request)
    body = body or TryBody()
    run = recipe_runner.start_try(
        runner, recipe, name, replace=body.replace, template=body.template, run=body.run,
        inputs=recipe_edit.parse_pairs(body.inputs, "input"), params=recipe_edit.parse_settings(body.settings),
        key=body.key, rationale=body.rationale, sample=body.sample, listed=body.listed,
        code=None if body.code is None else {body.code.file: body.code.text}, root=root)
    return _started(runner, run, root)


@router.post("/drafts/{draft}/try")
def try_draft(draft: str, root: Root, request: Request, body: TryDraftBody | None = None) -> HostedRun:
    """Try a draft that is already there, in place, where the host runs steps, as `data step try <draft>`
    does on a person's own machine: the answer is the run's id at once. ``draft`` is its ID (or a prefix of
    it, as keep and discard take). This is how a draft an AI wrote (`POST /api/data/drafts`) is tried: once
    the run has finished the same draft has its run, its step still ``ai-proposed`` with the call's
    ``source_id``, and no second draft is made; a draft tried before is run again the same way, with the
    code that was sent with it when there was any. Refused as the command refuses: a draft written or tried
    against a recipe, code or data that has changed since (it is discarded), and a combined draft (`POST
    /api/data/recipes/{recipe}/steps/combine` tries one). The recipe isn't changed, and nothing of a try is
    recorded or committed."""
    runner = _runner(request)
    body = body or TryDraftBody()
    run = recipe_runner.start_try_draft(runner, draft, sample=body.sample, listed=body.listed, root=root)
    return _started(runner, run, root)


@router.post("/recipes/{recipe}/steps/combine")
def combine_steps(recipe: str, root: Root, request: Request, body: CombineBody) -> HostedRun:
    """Try one step in place of consecutive steps of a recipe where the host runs them, as `data step
    combine` does on a person's own machine: the answer is the run's id at once. The runner runs the draft
    and, beside it, the steps as they are, on the same inputs; once both have finished, ``tried`` is the
    draft, saying whether its output is ``identical`` to theirs and, when not, the first ``difference``.
    Refused as the command refuses (steps that aren't consecutive; no ``run`` for steps that aren't all
    `set_cells` on one key). The recipe isn't changed and nothing is recorded or committed: the draft is
    kept (`POST /api/data/drafts/{draft}/keep`) only when the outputs were identical."""
    runner = _runner(request)
    run = recipe_runner.start_combine(
        runner, recipe, body.steps, run=body.run, inputs=recipe_edit.parse_pairs(body.inputs, "input"),
        params=recipe_edit.parse_settings(body.settings), key=body.key, rationale=body.rationale,
        sample=body.sample, listed=body.listed, root=root)
    return _started(runner, run, root)


async def _settled(runner: Runner, run: SubmittedRun, root: Root) -> SubmittedRun:
    """*run*, its results taken when the runner has finished it and they haven't been: one writer at a time."""
    if run.state == "finished" and not run.settled:
        async with write_lock.hold(root):
            run = await run_in_threadpool(recipe_runner.settle, runner, run.run_id, root)
    return run


@router.get("/runs/{run_id}")
async def show_run(run_id: str, root: Root, request: Request) -> HostedRun:
    """Where a run handed to the host's runner stands, and what it made once it has finished. The first
    time it is asked after the run ends, the results are checked and stored: a recipe's run is recorded and
    committed as `data run` records one, a try leaves a draft. Results that don't hold to what was asked
    for are refused whole, and the run is then ``failed``. A run is forgotten a day after it ends."""
    runner = _runner(request)
    run = await run_in_threadpool(recipe_runner.follow, runner, run_id, root)
    return _shown(await _settled(runner, run, root), root)


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: str, root: Root, request: Request) -> HostedRun:
    """Stop a run that hasn't finished. One that had already ended stays as it ended."""
    runner = _runner(request)
    run = await run_in_threadpool(recipe_runner.cancel, runner, run_id, root)
    return _shown(await _settled(runner, run, root), root)


@router.post("/drafts/{draft}/keep", response_model=Result[StepShown])
def keep_draft(draft: str, root: Root) -> JSONResponse:
    """Add a draft step to its recipe as it was tried, and commit it, as `data step keep` does: the same
    answer, and the same refusals (the recipe, the code or the data it was tried against has changed since,
    so the draft is discarded; it failed; nobody has tried it; a combined draft's output wasn't identical
    to the steps' it replaces). Code sent with the try is written to the
    step's file and committed with it. Keeping runs no step."""
    kept = OPERATIONS["data.step.keep"].call({"draft": draft}, OpContext(root=root, surface="server"))
    result, sha, _ = unpack(kept)
    return JSONResponse({"result": to_json(result), "commit_sha": sha})


def register_runner(app: FastAPI, runner: Runner) -> None:
    """Give the server a runner for recipes, and with it the routes above. For a server plugin to call,
    once: a second runner is refused, since a run is followed through the runner it was handed to."""
    if getattr(app.state, "recipe_runner", None) is not None:
        raise RuntimeError("this server already has a runner for recipes: a plugin registers one, once")
    app.state.recipe_runner = runner
    app.include_router(router)
