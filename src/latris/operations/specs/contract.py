"""A model's contract: the inputs a caller may give it and the outputs it returns (``latris contract …``,
``/api/contract``). Running it on values a caller gives is ``predict`` (``operations/specs/predict.py``)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, field_validator

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.schema.contract import ContractInput, ContractOutput, InputKind, OutputKind, StateMode
from latris.schema.maturity import Maturity

STEP = "use.contract"
MODEL_TYPES = ("A model type that computes outputs (`latris contract types` lists them): sd, bn, fault_tree, "
               "equation_model …")
TYPE_HELP = "Which model, when the project has contracts for several."
VERSION_HELP = "Pin exactly: the version's name (its latest save, or with --milestone a milestone on it)."
MILESTONE_HELP = "Pin exactly: the milestone's name (with --version, the one on that version)."


def example_type() -> str:
    """The model type the examples use (the parity fixture drafts its contract): the first that has a
    contract, from the registry, as no type is named in shared code."""
    from latris.operations import formalisms

    return next(f.model_type for f in formalisms.all_formalisms() if f.predictor)


class ContractTypes(BaseModel):
    available: list[str]
    declared: list[str]


@operation("contract.types", cli="contract types", route=("GET", "/api/contract/types"), step=STEP,
           output=ContractTypes, examples=[{}])
def types(inp: NoInput, ctx: OpContext) -> ContractTypes:
    """Which model types can have a contract, and which have one here."""
    from latris.operations import contract

    return ContractTypes(**contract.types(root=ctx.root))


class ContractInputView(BaseModel):
    """An input as a caller reads it: its name, the factor's label, kind, units or state mode, default, the range
    it accepts without a warning, its states, whether it is required, and what it sets."""

    name: str
    label: str | None
    kind: InputKind
    units: str | None
    mode: StateMode
    default: float | str | None
    valid_min: float | None
    valid_max: float | None
    states: list[str]
    required: bool
    description: str
    target_id: str
    cell: str | None


class ContractOutputView(BaseModel):
    """An output as a caller reads it: its name, the factor's label, kind, units, metric, states, and what it
    reports."""

    name: str
    label: str | None
    kind: OutputKind
    units: str | None
    metric: str | None
    states: list[str]
    description: str
    target_id: str
    cell: str | None


class ContractView(BaseModel):
    """A contract as a caller reads it: its inputs and outputs, its hash, the latris that wrote it, and what
    stops it fitting the model (``problems``)."""

    model_type: str
    description: str
    hash: str
    latris_version: str
    inputs: list[ContractInputView]
    outputs: list[ContractOutputView]
    problems: list[str]


class PinnedMilestone(BaseModel):
    """A milestone named to pin a version, and the rung it is on."""

    name: str
    maturity: Maturity


class VersionReview(BaseModel):
    """Who has stood behind a version: its name and rung, and the milestone's when one was named."""

    version: str | None
    maturity: Maturity | None
    milestone: PinnedMilestone | None


class RunProvenance(BaseModel):
    """Which model a result comes from: the project, the model type, the ref named, the commit (and whether the
    folder had unsaved changes), the contract's hash, the latris running it and the one it was written with,
    and its review."""

    project: str
    model_type: str
    ref: str | None
    commit: str | None
    uncommitted_changes: bool
    contract_hash: str
    latris_version: str
    written_with: str | None
    review: VersionReview


class TestingSummary(BaseModel):
    """The state of the model's tests at this version: a line, and how many tests are in each state."""

    summary: str
    counts: dict[str, int]


class ContractShown(ContractView):
    """A contract as a caller reads it, with this version's provenance and the state of its tests."""

    provenance: RunProvenance
    testing: TestingSummary


class ContractInitInput(BaseModel):
    model_type: str = Arg(help=MODEL_TYPES)
    replace: bool = Opt(False, "--replace", help="Draft it again over the contract that is there.")


@operation("contract.init", cli="contract init", route=("POST", "/api/contract/init"), step=STEP, mutates=True,
           output=ContractView, examples=lambda: [{"model_type": example_type(), "replace": True}])
def init(inp: ContractInitInput, ctx: OpContext) -> Done[dict[str, Any]]:
    """Draft a contract from the model: what it treats as given goes in, what it is for comes out.

    Then prune it. Every input is a promise to whoever calls the model, so expose only what a caller
    should set.
    """
    from latris.operations import contract

    _, sha = contract.init(inp.model_type, replace=inp.replace, root=ctx.root)
    return Done(contract.describe(inp.model_type, root=ctx.root), sha)


class ContractShowInput(BaseModel):
    model_type: str | None = Opt(None, "--model-type", "-m", help=TYPE_HELP)
    ref: str | None = Opt(None, "--ref", help="A commit, a milestone's name or a version's name (default: now).")
    version: str | None = Opt(None, "--version", help=VERSION_HELP)
    milestone: str | None = Opt(None, "--milestone", help=MILESTONE_HELP)


@operation("contract.show", cli="contract show", route=("GET", "/api/contract"), step=STEP,
           output=ContractShown, examples=[{}])
def show(inp: ContractShowInput, ctx: OpContext) -> dict[str, Any]:
    """The contract as a caller reads it: inputs, outputs, its hash, whether it fits the model, and what a
    pipeline pins to run exactly this (the commit and the latris it was written with)."""
    from latris.operations import predict

    return predict.load(model_type=inp.model_type, ref=inp.ref, version=inp.version, milestone=inp.milestone,
                        root=ctx.root).describe()


class ContractTypeInput(BaseModel):
    model_type: str = Arg(help=MODEL_TYPES)


class ContractCandidate(BaseModel):
    """Something the model could expose: what it is, the kinds it can be, its units, own value, valid range and
    states, whether an output needs a metric, and the contract's names for it already."""

    target_id: str
    cell: str | None
    label: str
    kinds: list[str]
    units: str | None
    value: float | str | None
    valid_min: float | None
    valid_max: float | None
    states: list[str]
    role: str
    needs_metric: bool
    in_contract: list[str]


class ContractCandidates(BaseModel):
    """Everything a model could expose as an input or an output, and what stops it running."""

    model_type: str
    problems: list[str]
    inputs: list[ContractCandidate]
    outputs: list[ContractCandidate]


@operation("contract.available", cli="contract available", route=("GET", "/api/contract/candidates"), step=STEP,
           output=ContractCandidates, examples=lambda: [{"model_type": example_type()}])
def available(inp: ContractTypeInput, ctx: OpContext) -> dict[str, Any]:
    """Everything this model could expose as an input or an output, and what the contract already has."""
    from latris.operations import contract

    return contract.candidates(inp.model_type, root=ctx.root)


class ContractInputInput(BaseModel):
    """Only what is given changes; over the API a field sent as null is cleared."""

    model_type: str = Arg(help=MODEL_TYPES)
    target: str = Arg(help="The factor a caller sets: node ID, ID prefix, or label; `model` for a model-wide "
                           "setting.")
    name: str | None = Opt(None, "--name", help="What callers call it (default: the label, as flow_depth).")
    units: str | None = Opt(None, "--units", help="The units a bare number is read in (default: the model's).")
    default: float | str | None = Opt(None, "--default", help="Used when the caller gives nothing (default: the "
                                                               "model's own value). 'none' clears it.")
    valid_min: float | None = Opt(None, "--min", help="Below this the result is flagged as an extrapolation.")
    valid_max: float | None = Opt(None, "--max", help="Above this the result is flagged as an extrapolation.")
    mode: Literal["observe", "set"] | None = Opt(None, "--mode", help="A state the caller sees (observe, evidence: "
                                                                     "the default) or makes so (set, an "
                                                                     "intervention).")
    required: bool | None = Opt(None, "--required/--optional", help="Must the caller always give it?")
    description: str | None = Opt(None, "--description", "-d")
    cell: str | None = Opt(None, "--cell", help="Which of the factor's parameters, when it has several (see "
                                                "`contract available`), e.g. markov:transition:<strategy>.")

    @field_validator("default", mode="before")
    @classmethod
    def _text(cls, value: Any) -> Any:
        """The CLI's text: 'none' clears the default, a number is a number, anything else a state."""
        if isinstance(value, str):
            if value.strip().lower() == "none":
                return None
            try:
                return float(value)
            except ValueError:
                return value
        return value


@operation("contract.input", cli="contract input", route=("POST", "/api/contract/input"), step=STEP,
           mutates=True, output=ContractInput,
           examples=lambda: [{"model_type": example_type(), "target": "Drain rate", "name": "drain_rate",
                              "valid_min": 0, "valid_max": 1, "description": "Share drained a year."}])
def input_(inp: ContractInputInput, ctx: OpContext) -> Done[ContractInput]:
    """Add a factor to the contract as an input, or change the input it already is (only what you give)."""
    from latris.operations import contract

    plain = {k: getattr(inp, k) for k in ("name", "units", "mode", "required", "description", "cell")}
    cleared = {k: getattr(inp, k) for k in ("default", "valid_min", "valid_max") if k in inp.model_fields_set}
    entry, sha = contract.set_input(inp.model_type, inp.target, **plain, **cleared, root=ctx.root)
    return Done(entry, sha)


class ContractOutputInput(BaseModel):
    model_type: str = Arg(help=MODEL_TYPES)
    target: str = Arg(help="The factor returned: node ID, ID prefix, or label.")
    name: str | None = Opt(None, "--name", help="What callers call it (default: the label, as peak_demand).")
    kind: Literal["value", "series", "distribution", "choice"] | None = Opt(
        None, "--kind", help="value | series | distribution | choice (default: what the factor gives).")
    metric: str | None = Opt(None, "--metric", help="System dynamics: which value of the run: final | peak | "
                                                    "peak-time | min | mean | total | at:T.")
    description: str | None = Opt(None, "--description", "-d")
    cell: str | None = Opt(None, "--cell", help="Which of the factor's results, when it has several (see "
                                                "`contract available`).")


@operation("contract.output", cli="contract output", route=("POST", "/api/contract/output"), step=STEP,
           mutates=True, output=ContractOutput,
           examples=lambda: [{"model_type": example_type(), "target": "Water", "name": "peak_water",
                              "metric": "peak"}])
def output(inp: ContractOutputInput, ctx: OpContext) -> Done[ContractOutput]:
    """Add an output to the contract, or change the one with that name.

    A factor can be several outputs under different names: a stock's whole run (--kind series) and its
    peak (--metric peak --name peak_stock).
    """
    from latris.operations import contract

    entry, sha = contract.set_output(inp.model_type, inp.target, name=inp.name, kind=inp.kind, metric=inp.metric,
                                     description=inp.description, cell=inp.cell, root=ctx.root)
    return Done(entry, sha)


class ContractRemoveInput(BaseModel):
    model_type: str = Arg(help=MODEL_TYPES)
    name: str = Arg(help="The input's or output's name in the contract.")


class ContractRemoved(BaseModel):
    removed: str


@operation("contract.remove", cli="contract remove", route=("DELETE", "/api/contract/{model_type}/{name}"),
           step=STEP, mutates=True, output=ContractRemoved,
           examples=lambda: [{"model_type": example_type(), "name": "drain_rate"}])
def remove(inp: ContractRemoveInput, ctx: OpContext) -> Done[ContractRemoved]:
    """Take an input or an output out of the contract. Callers that use it will break: see `contract diff`."""
    from latris.operations import contract

    return Done(ContractRemoved(removed=inp.name), contract.remove(inp.model_type, inp.name, root=ctx.root))


class ContractCheckInput(BaseModel):
    model_type: str | None = Opt(None, "--model-type", "-m", help=TYPE_HELP)


class ContractCheck(BaseModel):
    ready: bool
    problems: list[str]


@operation("contract.check", cli="contract check", route=("GET", "/api/contract/check"), step="checks",
           output=ContractCheck, fails_when=lambda r: 0 if r.ready else 1, examples=[{}])
def check(inp: ContractCheckInput, ctx: OpContext) -> ContractCheck:
    """Check the contract still fits the model (every input settable, every output computed). Exits 1 if not."""
    from latris.operations import contract

    problems = contract.check(inp.model_type, root=ctx.root)
    return ContractCheck(ready=not problems, problems=problems)


class ContractDiffInput(BaseModel):
    base: str = Arg(help="The version a caller was written against: a commit, milestone or version.")
    head: str | None = Arg(None, help="The version to move to (default: the latest save).")
    model_type: str | None = Opt(None, "--model-type", "-m", help=TYPE_HELP)


class ContractComparison(BaseModel):
    """What changed for a caller between two commits: the verdict, the breaking and compatible changes, whether
    the model behind the contract changed, and each side's contract hash (none where it has no contract)."""

    model_type: str
    base: str
    head: str
    verdict: Literal["breaking", "compatible", "internal", "same"]
    breaking: list[str]
    compatible: list[str]
    model_changed: bool
    base_hash: str | None
    head_hash: str | None


@operation("contract.diff", cli="contract diff", route=("GET", "/api/contract/compare"), step="versions",
           output=ContractComparison, fails_when=lambda r: 1 if r["verdict"] == "breaking" else 0,
           examples=[{"base": "HEAD"}])
def diff(inp: ContractDiffInput, ctx: OpContext) -> dict[str, Any]:
    """What changed for a caller between two versions: breaking, compatible, or internal only.

    Exits 1 when the change is breaking, so a pipeline can refuse to upgrade.
    """
    from latris.operations import contract

    return contract.compare(inp.base, inp.head, model_type=inp.model_type, root=ctx.root)
