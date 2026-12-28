"""The AI layer: its prompts, running one, adopting or rejecting what it proposes, the interaction log and the
project's AI settings (``latris ai …``, ``/api/ai``).

API keys (``latris ai key …``) are not operations: they live in the keyring of the machine that runs the
command, so they have no route.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator

from latris.operations.ai_chains import ChainStepRecord
from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, name_equals, operation
from latris.operations.specs.test import Skipped
from latris.schema.ai import AIInteraction

STEP = "ai"
INTERACTION_HELP = "Interaction ID or prefix."

# What the examples act on (tests/test_operation_parity.py makes them in each copy of its project): a pending
# proposal, and a chain whose first step waits.
EXAMPLE_PENDING = "interaction_" + "0" * 25 + "1"
EXAMPLE_CHAIN = "chain_" + "0" * 25 + "2"
_chain_examples = [{"session_id": EXAMPLE_CHAIN}]
_task_examples = [{
    "task": json.dumps({"task_version": 1, "prompt_name": "ExplainThisElement", "inputs": {"target_id": "Workload"}}),
    "response": json.dumps({"explanation": "Workload wears volunteers down."}),
    "actor": "an-agent",
}]


# ── prompts ────────────────────────────────────────────────────────────────────────────────────────────


class PromptSummary(BaseModel):
    name: str
    title: str
    description: str
    # The values of ai/prompts/_spec.py's PromptScope, PromptIntent and PromptMode (not imported: loading the
    # prompt library is slow, and this module loads with every `latris ai` command).
    scope: Literal["model", "element"]  # the whole model, or a selected element
    intent: Literal["insight", "action", "workflow"]
    mode: Literal["mutating", "read_only", "hybrid", "server_transformed"]
    wired: bool  # it has a response model, so it can be run


class Prompts(BaseModel):
    prompts: list[PromptSummary]
    count: int
    wired: int


def _summary(p: Any) -> PromptSummary:
    return PromptSummary(name=p.name, title=p.title, description=p.description, scope=p.scope.value,
                         intent=p.intent.value, mode=p.mode, wired=p.response_model is not None)


@operation("ai.prompts.list", cli="ai prompts list", route=("GET", "/api/ai/prompts"), step=STEP,
           needs_project=False, examples=[{}])
def prompts_list(inp: NoInput, ctx: OpContext) -> Prompts:
    """The canonical prompts the AI layer supports."""
    from latris.ai import prompts

    rows = [_summary(p) for p in prompts.list_all()]
    return Prompts(prompts=rows, count=len(rows), wired=sum(r.wired for r in rows))


class PromptInput(BaseModel):
    name: str = Arg(help="Prompt name, e.g. 'ChallengeThisConnection'.")


class PromptField(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    name: str
    type: str
    required: bool
    default: Any = None
    description: str | None = None


class PromptDetail(PromptSummary):
    inputs: list[PromptField]
    template: str
    output_hint: str


@operation("ai.prompts.show", cli="ai prompts show", route=("GET", "/api/ai/prompts/{name}"), step=STEP,
           needs_project=False, examples=[{"name": "ExplainThisElement"}])
def prompts_show(inp: PromptInput, ctx: OpContext) -> PromptDetail:
    """A prompt's template and input schema."""
    from latris.ai import prompts

    try:
        p = prompts.get(inp.name)
    except KeyError as exc:
        raise ValueError(str(exc).strip("'\"")) from exc
    fields = [PromptField(name=n, type=str(f.annotation).replace("typing.", ""), required=f.is_required(),
                          default=None if f.is_required() else json.loads(json.dumps(f.default, default=str)),
                          description=f.description)
              for n, f in p.inputs.model_fields.items()]
    return PromptDetail(**_summary(p).model_dump(), inputs=fields, template=p.template, output_hint=p.output_hint)


# ── a call, and adopting what it proposes ──────────────────────────────────────────────────────────────


def _prompt_inputs(value: Any) -> Any:
    """The CLI gives a JSON object (``-i '{"view": "cld"}'``) or ``name=value`` pairs."""
    if not isinstance(value, list):
        return value
    if len(value) == 1 and str(value[0]).lstrip()[:1] in ("{", "["):
        try:
            parsed = json.loads(value[0])
        except json.JSONDecodeError as exc:
            raise ValueError(f"--inputs must be valid JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError(f"--inputs must be a JSON object (got {type(parsed).__name__})")
        return parsed
    return name_equals(value, "--inputs")


def _known_prompt(name: str) -> str:
    from latris.ai import prompts

    if name not in prompts.PROMPT_LIBRARY:
        raise ValueError(f"unknown prompt {name!r}: `latris ai prompts list` lists them")
    return name


INPUTS_HELP = "The prompt's inputs: a JSON object, or 'name=value' (repeatable)."


class CallInput(BaseModel):
    prompt_name: str = Arg(help="Prompt name (`latris ai prompts list`), e.g. SuggestVariables.", metavar="PROMPT")
    inputs: dict[str, Any] = Opt({}, "--inputs", "-i", help=INPUTS_HELP)
    model: str | None = Opt(None, "--model", "-m", help="The AI model to use (default: the project's).")
    apply: bool = Opt(False, "--apply", "--yes", "-y", help="Apply a proposal at once (the first framing, every "
                                                            "item). Without it a proposal waits: `ai apply ID`.")
    dry_run: bool = Opt(False, "--dry-run", help="Assemble the prompt and show it; no call, nothing recorded.")

    _inputs = field_validator("inputs", mode="before")(_prompt_inputs)
    _prompt = field_validator("prompt_name")(_known_prompt)


class Call(BaseModel):
    """What a call gave. ``adoption`` is ``approved`` for an answer read and a proposal applied, ``pending`` for a
    proposal waiting on a person (apply or reject it by ``interaction_id``), ``dry-run`` for a prompt only
    assembled (``rendered`` is the prompt). A proposal applied at once that left something out says what and why
    at the end of ``rendered``; `ai apply` gives the same as a list (``Applied.skipped``)."""

    prompt_name: str
    model: str
    interaction_id: str
    adoption: str
    applied_ids: list[str]
    cost_usd: float | None
    token_usage: dict[str, Any]
    rendered: str
    proposal: dict[str, Any] | None


@operation("ai.call.run", cli="ai call run", route=("POST", "/api/ai/call"), step=STEP, mutates=True, output=Call,
           examples=[{"prompt_name": "ExplainThisElement", "inputs": ["target_id=Workload"]},
                     {"prompt_name": "SuggestVariables", "inputs": ["focus=volunteers"]}])
def call(inp: CallInput, ctx: OpContext) -> Done[Call]:
    """Run a prompt against the project.

    A prompt that answers (an explanation, a critique) is shown and recorded. A prompt that proposes a change
    records the proposal as pending: apply it with `latris ai apply ID` (choosing a framing or items), or reject
    it with `latris ai reject ID`; --apply applies it at once.
    """
    from latris.operations import ai_calls

    out = ai_calls.call(inp.prompt_name, inp.inputs, model=inp.model, apply=inp.apply, dry_run=inp.dry_run,
                        surface="server" if ctx.surface == "server" else None, root=ctx.root)
    return Done(_call(out), out.commit_sha)


def _call(out: Any) -> Call:
    return Call(prompt_name=out.prompt_name, model=out.model, interaction_id=out.interaction_id,
                adoption=out.adoption, applied_ids=out.applied_ids, cost_usd=out.cost_usd,
                token_usage=out.token_usage, rendered=out.rendered, proposal=out.proposal)


class ApplyInput(BaseModel):
    interaction_id: str = Arg(help=INTERACTION_HELP, metavar="INTERACTION")
    selected_index: int | None = Opt(None, "--select", help="Which framing to apply (0 is the first), where the "
                                                            "proposal offers several.")
    approved_indices: list[int] | None = Opt(None, "--item", help="An item to apply (0 is the first; repeatable). "
                                                                  "Default: every item.")


class Applied(BaseModel):
    interaction_id: str
    applied_ids: list[str]
    skipped: list[Skipped]  # what the proposal left out, and why (a proposed test Latris refused)


@operation("ai.apply", cli="ai apply", route=("POST", "/api/ai/apply/{interaction_id}"), step=STEP, mutates=True,
           output=Applied, examples=[{"interaction_id": EXAMPLE_PENDING}])
def apply(inp: ApplyInput, ctx: OpContext) -> Done[Applied]:
    """Apply a pending AI proposal, after reviewing it (`latris ai interactions show ID`).

    Everything it writes is marked AI-proposed, citing the call, until a person checks it.
    """
    from latris.ai.interactions import get_interaction
    from latris.operations import ai_calls

    record = get_interaction(inp.interaction_id, root=ctx.root)
    applied, skipped, sha = ai_calls.apply_reporting(record.id, selected_index=inp.selected_index,
                                                     approved_indices=inp.approved_indices, root=ctx.root)
    return Done(Applied(interaction_id=record.id, applied_ids=applied,
                        skipped=[Skipped.model_validate(x) for x in skipped]), sha)


class RejectInput(BaseModel):
    interaction_id: str = Arg(help=INTERACTION_HELP, metavar="INTERACTION")
    rationale: str | None = Opt(None, "--rationale", help="Why (e.g. wrong-fact, wrong-granularity, wrong-scope, "
                                                          "style): rejections are how the prompts get better.")


class Rejected(BaseModel):
    interaction_id: str


@operation("ai.reject", cli="ai reject", route=("POST", "/api/ai/reject/{interaction_id}"), step=STEP,
           mutates=True, output=Rejected, examples=[{"interaction_id": EXAMPLE_PENDING, "rationale": "wrong-scope"}])
def reject(inp: RejectInput, ctx: OpContext) -> Done[Rejected]:
    """Reject a pending AI proposal, with the reason."""
    from latris.operations import ai_calls

    interaction_id, sha = ai_calls.reject(inp.interaction_id, rationale=inp.rationale, root=ctx.root)
    return Done(Rejected(interaction_id=interaction_id), sha)


# ── a task for an external agent ───────────────────────────────────────────────────────────────────────


class TaskEmitInput(BaseModel):
    prompt_name: str = Arg(help="Prompt name (`latris ai prompts list`), e.g. ExplainThisElement.", metavar="PROMPT")
    inputs: dict[str, Any] = Opt({}, "--inputs", "-i", help=INPUTS_HELP)
    output: str | None = Opt(None, "--output", "-o", help="Also write the package to this file (command line only).")

    _inputs = field_validator("inputs", mode="before")(_prompt_inputs)
    _prompt = field_validator("prompt_name")(_known_prompt)


class TaskPackage(BaseModel):
    """A self-contained task for an external agent: the prompt, its inputs, the messages to answer, the JSON
    Schema the answer must meet, and how to bring the answer back."""

    task_version: int
    prompt_name: str
    title: str
    intent: Literal["insight", "action", "workflow"]
    scope: Literal["model", "element"]
    inputs: dict[str, Any]  # the prompt's inputs, as given
    system: str
    user: str
    response_schema: dict[str, Any]  # a JSON Schema
    instructions: str


@operation("ai.task.emit", cli="ai task emit", route=("POST", "/api/ai/task/emit"), step=STEP,
           output=TaskPackage, examples=[{"prompt_name": "ExplainThisElement", "inputs": ["target_id=Workload"]}])
def task_emit(inp: TaskEmitInput, ctx: OpContext) -> TaskPackage:
    """A self-contained task package, for an external agent to answer with no API key.

    Writes nothing to the project. Hand the package to your agent (--output saves it to a file), then bring
    its answer back with `latris ai task apply`.
    """
    from pathlib import Path

    from latris.operations import ai_calls

    if inp.output is not None and ctx.surface == "server":
        raise ValueError("output is for the command line; the package is the response")
    package = TaskPackage.model_validate(ai_calls.emit_task(inp.prompt_name, inp.inputs, root=ctx.root))
    if inp.output is not None:
        Path(inp.output).write_text(json.dumps(package.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n",
                                    encoding="utf-8")
    return package


def _json_or_file(value: Any) -> Any:
    """A JSON object, or its text; any other text is the file that holds one (on the command line only)."""
    if isinstance(value, str) and value.lstrip().startswith("{"):
        try:
            return json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"not valid JSON: {exc}") from exc
    return value


class TaskApplyInput(BaseModel):
    task: dict[str, Any] | str = Opt(..., "--task", "-t", help="The task package (`ai task emit`): its JSON, or "
                                                              "on the command line its file.")
    response: dict[str, Any] | str = Opt(..., "--from", help="The agent's answer: a JSON object, or on the command "
                                                             "line its file.")
    actor: str | None = Opt(None, "--actor", help="The agent's name, for the record (model: external-agent:NAME).")
    apply: bool = Opt(False, "--apply", "--yes", "-y", help="Apply a proposal at once (the first framing, every "
                                                            "item). Without it a proposal waits: `ai apply ID`.")

    _json = field_validator("task", "response", mode="before")(_json_or_file)


@operation("ai.task.apply", cli="ai task apply", route=("POST", "/api/ai/task/apply"), step=STEP, mutates=True,
           output=Call, examples=_task_examples)
def task_apply(inp: TaskApplyInput, ctx: OpContext) -> Done[Call]:
    """Bring an external agent's answer to a task package into the project.

    It is checked against the prompt's response schema, then recorded like a call: an answer as read, a
    proposal as pending (`latris ai apply ID` or `latris ai reject ID`) unless --apply.
    """
    from latris.operations import ai_calls

    if ctx.surface == "server" and (isinstance(inp.task, str) or isinstance(inp.response, str)):
        raise ValueError("give the task package and the answer as JSON objects")
    out = ai_calls.finish_task(inp.task, inp.response, actor=inp.actor, apply=inp.apply, root=ctx.root)
    return Done(_call(out), out.commit_sha)


# ── prompt chains ──────────────────────────────────────────────────────────────────────────────────────


class ChainSummary(BaseModel):
    name: str
    title: str
    description: str
    step_count: int
    steps: list[str]  # each step's prompt


class Chains(BaseModel):
    chains: list[ChainSummary]
    count: int


@operation("ai.chains.list", cli="ai chains list", route=("GET", "/api/ai/chains"), step=STEP, needs_project=False,
           examples=[{}])
def chains_list(inp: NoInput, ctx: OpContext) -> Chains:
    """The prompt chains: prompts run in order, each step's inputs from what the earlier ones applied."""
    from latris.ai.chains import list_chains

    rows = [ChainSummary(name=c.name, title=c.title, description=c.description, step_count=c.step_count,
                         steps=[s.prompt_name for s in c.steps]) for c in list_chains()]
    return Chains(chains=rows, count=len(rows))


class ChainState(BaseModel):
    """A chain in progress. ``call`` is the step just run (its proposal pending), or none when the chain
    has finished or stopped."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    session_id: str
    chain_name: str
    step_index: int
    total_steps: int
    status: Literal["active", "completed", "aborted"]
    steps: list[ChainStepRecord]  # each step run
    call: Call | None = None


def _state(session: Any, called: Any = None) -> ChainState:
    return ChainState(session_id=session.id, chain_name=session.chain_name, step_index=session.current_step,
                      total_steps=session.total_steps, status=session.status,
                      steps=list(session.steps), call=_call(called) if called else None)


class ChainStartInput(BaseModel):
    chain_name: str = Arg(help="The chain (`latris ai chains list`), e.g. find-connections.", metavar="CHAIN")
    inputs: dict[str, Any] = Opt({}, "--inputs", "-i", help="The chain's inputs: a JSON object, or 'name=value' "
                                                            "(repeatable).")

    _inputs = field_validator("inputs", mode="before")(_prompt_inputs)


CHAIN_HELP = "The chain in progress (`ai chain start` gave it)."


@operation("ai.chain.start", cli="ai chain start", route=("POST", "/api/ai/chain/start"), step=STEP, mutates=True,
           output=ChainState, examples=[{"chain_name": "find-connections"}])
def chain_start(inp: ChainStartInput, ctx: OpContext) -> Done[ChainState]:
    """Start a prompt chain: its first step runs, and its proposal waits for `ai chain advance` (apply it and
    run the next) or `ai chain reject-step`."""
    from latris.operations import ai_chains

    session, called = ai_chains.start(inp.chain_name, inp.inputs, root=ctx.root)
    return Done(_state(session, called), _head(ctx))


class ChainInput(BaseModel):
    session_id: str = Arg(help=CHAIN_HELP, metavar="CHAIN")


@operation("ai.chain.show", cli="ai chain show", route=("GET", "/api/ai/chain/{session_id}"), step=STEP,
           output=ChainState, examples=_chain_examples)
def chain_show(inp: ChainInput, ctx: OpContext) -> ChainState:
    """Where a chain is: its steps so far and what became of each."""
    from latris.operations import ai_chains

    return _state(ai_chains.get_session(inp.session_id, root=ctx.root))


class ChainAdvanceInput(BaseModel):
    session_id: str = Arg(help=CHAIN_HELP, metavar="CHAIN")
    selected_index: int | None = Opt(None, "--select", help="Which framing to apply (0 is the first).")
    approved_indices: list[int] | None = Opt(None, "--item", help="An item to apply (0 is the first; "
                                                                  "repeatable). Default: every item.")


def _head(ctx: OpContext) -> str | None:
    from latris.repo import git
    from latris.repo.project import require_project

    return git.head_sha(require_project(ctx.root).root)


@operation("ai.chain.advance", cli="ai chain advance", route=("POST", "/api/ai/chain/advance/{session_id}"),
           step=STEP, mutates=True, output=ChainState, examples=_chain_examples)
def chain_advance(inp: ChainAdvanceInput, ctx: OpContext) -> Done[ChainState]:
    """Apply the current step's proposal (with your choices), then run the next step."""
    from latris.operations import ai_chains

    session, called = ai_chains.advance(inp.session_id, selected_index=inp.selected_index,
                                        approved_indices=inp.approved_indices, root=ctx.root)
    return Done(_state(session, called), _head(ctx))


class ChainRejectInput(BaseModel):
    session_id: str = Arg(help=CHAIN_HELP, metavar="CHAIN")
    rationale: str | None = Opt(None, "--rationale", help="Why the step's proposal is rejected.")


@operation("ai.chain.reject-step", cli="ai chain reject-step", route=("POST", "/api/ai/chain/reject-step/{session_id}"),
           step=STEP, mutates=True, output=ChainState, examples=_chain_examples)
def chain_reject_step(inp: ChainRejectInput, ctx: OpContext) -> Done[ChainState]:
    """Reject the current step's proposal (with the reason), then run the next step."""
    from latris.operations import ai_chains

    session, called = ai_chains.reject_step(inp.session_id, rationale=inp.rationale, root=ctx.root)
    return Done(_state(session, called), _head(ctx))


@operation("ai.chain.abort", cli="ai chain abort", route=("POST", "/api/ai/chain/abort/{session_id}"), step=STEP,
           mutates=True, output=ChainState, examples=_chain_examples)
def chain_abort(inp: ChainInput, ctx: OpContext) -> Done[ChainState]:
    """Stop a chain. A step still pending stays pending, for `ai apply` or `ai reject`."""
    from latris.operations import ai_chains

    return Done(_state(ai_chains.abort(inp.session_id, root=ctx.root)), None)


# ── the interaction log ────────────────────────────────────────────────────────────────────────────────


class InteractionsInput(BaseModel):
    target: str | None = Opt(None, "--target", "-t", help="Only interactions touching this target ID.")
    prompt: str | None = Opt(None, "--prompt", "-p", help="Only this prompt's.")
    adoption: Literal["pending", "approved", "rejected", "failed"] | None = Opt(
        None, "--adoption", help="Only those in this state: pending | approved | rejected | failed.")
    limit: int = Opt(20, "--limit", "-n", help="Most records (newest first).")


class Interactions(BaseModel):
    interactions: list[AIInteraction]  # newest first
    count: int


@operation("ai.interactions.list", cli="ai interactions list", route=("GET", "/api/ai/interactions"), step=STEP,
           examples=[{}, {"adoption": "pending", "limit": 5}])
def interactions_list(inp: InteractionsInput, ctx: OpContext) -> Interactions:
    """The AI interactions recorded against this project (newest first)."""
    from latris.ai.interactions import list_interactions

    rows = list_interactions(target_id=inp.target, prompt_name=inp.prompt, adoption=inp.adoption, limit=inp.limit,
                             root=ctx.root)
    return Interactions(interactions=rows, count=len(rows))


class InteractionInput(BaseModel):
    interaction_id: str = Arg(help=INTERACTION_HELP, metavar="INTERACTION")


@operation("ai.interactions.show", cli="ai interactions show", route=("GET", "/api/ai/interactions/{interaction_id}"),
           step=STEP, output=AIInteraction, examples=[{"interaction_id": EXAMPLE_PENDING}])
def interactions_show(inp: InteractionInput, ctx: OpContext) -> AIInteraction:
    """One interaction in full: the prompt's inputs, the model's answer, and what became of it."""
    from latris.ai.interactions import get_interaction

    return get_interaction(inp.interaction_id, root=ctx.root)


# ── settings ───────────────────────────────────────────────────────────────────────────────────────────


class AiSettings(BaseModel):
    default_model: str
    temperature: float
    max_tokens: int
    completeness_gate_blocking: bool
    stored: bool  # the project has its own settings file (otherwise these are the defaults)


def _settings(ctx: OpContext) -> AiSettings:
    from latris.ai import config
    from latris.repo.project import require_project

    paths = require_project(ctx.root)
    return AiSettings(**config.load(paths).model_dump(), stored=config.config_path(paths).exists())


@operation("ai.config.show", cli="ai config show", route=("GET", "/api/ai/config"), step=STEP, examples=[{}])
def config_show(inp: NoInput, ctx: OpContext) -> AiSettings:
    """The project's AI settings (the defaults where it has none)."""
    return _settings(ctx)


class ConfigSetInput(BaseModel):
    key: Literal["default_model", "temperature", "max_tokens", "completeness_gate_blocking"] = Arg(
        help="default_model | temperature | max_tokens | completeness_gate_blocking")
    value: str = Arg(help="Its new value.")


@operation("ai.config.set", cli="ai config set", route=("PUT", "/api/ai/config"), step=STEP, mutates=True,
           output=AiSettings, examples=[{"key": "temperature", "value": "0.2"}])
def config_set(inp: ConfigSetInput, ctx: OpContext) -> Done[AiSettings]:
    """Change one of the project's AI settings (`.graph-tooling/ai_config.yaml`).

    API keys never go here: `latris ai key set PROVIDER` keeps them in the OS keyring.
    """
    from latris.ai import config
    from latris.operations.commit import auto_commit
    from latris.repo.project import require_project

    paths = require_project(ctx.root)
    updated = config.AIConfig.model_validate({**config.load(paths).model_dump(), inp.key: inp.value})
    path = config.save(paths, updated)
    sha = auto_commit(paths.root, subject=f"AI settings: {inp.key} = {getattr(updated, inp.key)}",
                      provenance="human-authored", paths=[path])
    return Done(_settings(ctx), sha)
