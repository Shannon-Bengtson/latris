"""A whole model in one file, for ``latris build --spec``.

Agents otherwise build a model one command (and one commit) at a time —
about a hundred calls for a dozen factors. A spec carries the same content
in one YAML or JSON document; the field names match the remote MCP
server's ``apply_changes`` operations so one vocabulary serves both.

    outcome: Volunteer departures
    factors:
      - label: Volunteer burnout
        description: Emotional and physical exhaustion from volunteering.
    links:
      - from: Workload per volunteer
        to: Volunteer burnout
        polarity: "+"
        rationale: More hours per person, more exhaustion.
        confidence: high
        sources: [smith2024]
        contradicts: [tuohy2015]   # sources that argue against this link
    sources:
      - key: smith2024
        title: Burnout among community volunteers
        authors: ["Smith, Jane"]
        year: 2024
      - key: tuohy2015
        title: Workload and volunteer retention revisited
        year: 2015
    assumptions:
      - Volunteers' hours are roughly comparable across programs.
    questions:
      - Does recognition reduce departures independently of workload?
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal, get_args

from pydantic import ConfigDict, Field

from latris.schema._base import SchemaModel
from latris.schema.attributes import PARAMS_HELP, Confidence
from latris.schema.common import ProvenanceOrigin
from latris.schema.references import SourceSnapshotKind
from latris.schema.substrate import EdgeKind, EntityKind


class _Spec(SchemaModel):
    """Shared base for build-spec models (strict; see ``schema._base``)."""


class SpecChecked(_Spec):
    """A person's check of a thing, carried from the model the spec was written from: who checked it and
    when (and the model it was made in, when that model had it from another). ``latris export spec`` and a
    share link write it; a build keeps it as a check made there, never as one made by whoever builds
    (docs/engineering/PROVENANCE.md → "Taken from somewhere else")."""

    by: str
    at: datetime
    given_in: str | None = None


class SpecCheck(_Spec):
    """A check of a citation made in the model a share link was copied from (``latris link``).

    Building keeps it as it was made, never as checked by whoever builds: a ``supports`` verdict is kept
    only when its quote is found in the text the build holds for the source (the carried extract), and
    any check whose quote isn't found goes back to unchecked. ``checked`` is the person who made it, when
    one did (an AI's verdict has none): a build that keeps checks keeps theirs, as made in the original
    model, like the check of a factor or a link.
    """

    verdict: Literal["supports", "contradicts", "orthogonal", "insufficient_extract"]
    quote: str | None = None
    checked: SpecChecked | None = None  # the person's check behind the verdict, carried like any other


class SpecCitation(_Spec):
    """A source cited on a factor or link, by its reference key."""

    key: str
    notes: str | None = None
    check: SpecCheck | None = None  # carried from the original model by a share link
    origin: ProvenanceOrigin | None = None  # how it came to be attached, when not as the rest of the spec
    by: str | None = None  # who attached it, when not the person the spec names (``BuildSpec.by``)


class SpecFactor(_Spec):
    label: str
    kind: EntityKind = "variable"
    description: str | None = None
    sources: list[str | SpecCitation] = Field(default_factory=list)
    contradicts: list[str | SpecCitation] = Field(default_factory=list)
    origin: ProvenanceOrigin | None = None  # default: the build's (see ``_SpecParam.origin``)
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecLink(_Spec):
    from_: str = Field(alias="from")
    to: str
    kind: EdgeKind | None = None  # default: the model type's own (causal; dependency in an equation model…)
    polarity: Literal["+", "-"] | None = None
    rationale: str | None = None  # why the polarity holds (the story behind the sign)
    weight: float | None = Field(default=None, ge=-1, le=1)  # FCM edge weight
    description: str | None = None
    confidence: Confidence | None = None  # low | medium | high | quantitative-pending | by-definition
    sources: list[str | SpecCitation] = Field(default_factory=list)
    contradicts: list[str | SpecCitation] = Field(default_factory=list)  # sources against the link
    origin: ProvenanceOrigin | None = None
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecSource(_Spec):
    key: str
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    container: str | None = None
    doi: str | None = None
    url: str | None = None
    notes: str | None = None  # e.g. sample size, key result
    # What was actually read: an abstract or passage (≤ ~2000 chars), so a
    # check of the source is grounded in visible text.
    extract: str | None = Field(None, max_length=4000)
    extract_url: str | None = None  # where the extract came from; defaults to url
    extract_kind: SourceSnapshotKind = "abstract"
    cited_via: str | None = None  # key of the source this one was read in (e.g. a review)
    origin: ProvenanceOrigin | None = None
    checked: SpecChecked | None = None  # carried from the model the spec was written from


# A link is named by its two ends, "From -> To" (or "From → To").
LINK_ARROWS = ("->", "→")


class SpecClosed(_Spec):
    """How an entry stopped standing in the model the spec was written from: what happened to it, why,
    who said so and when. Kept by a person's build and by an import; an AI agent's own build leaves the
    entry out."""

    outcome: str
    rationale: str = ""
    by: str | None = None
    at: datetime | None = None


class SpecSignoff(_Spec):
    """A sign-off given in the model the spec was written from. ``stands`` says the thing was still as
    signed when the spec was written: it then covers the thing as built here. Kept by a person's build
    and by an import."""

    target: str | None = None  # as an assumption's; none for the model as a whole
    scope: str = "Model"
    role: str = "Reviewer"
    notes: str = ""
    by: str | None = None
    at: datetime | None = None
    stands: bool = False
    tests: str | None = None  # the state of the model's tests when it was given
    closed: SpecClosed | None = None


class SpecOrigin(_Spec):
    """The origin of one stored record (a role, a gate, a setting, a description, a polarity) when it
    isn't the spec's own: the file it is kept in, what it is about, which claim, and which of several."""

    where: str
    target: str | None = None
    attribute: str | None = None
    nth: int = 0
    origin: ProvenanceOrigin


class SpecAssumption(_Spec):
    text: str
    # A factor label, a link as "From -> To", a test, finding or decision threshold of this spec by its place
    # ("tests[2]", "findings[1]", "thresholds[1]"), or a saved scenario as "scenario: <name>".
    target: str | None = None
    rationale: str | None = None
    origin: ProvenanceOrigin | None = None
    by: str | None = None  # the person responsible for it, in the model the spec was written from
    closed: SpecClosed | None = None  # how it stopped standing, in the model the spec was written from


class SpecQuestion(_Spec):
    """An open question, when the spec says more than its text: where it came from and who asked it."""

    text: str
    origin: ProvenanceOrigin | None = None
    by: str | None = None  # the person responsible for it, in the model the spec was written from
    closed: SpecClosed | None = None  # how it stopped standing, in the model the spec was written from


class SpecFinding(_Spec):
    """A finding. Recorded as proposed unless it carries a check from the model the spec was written from:
    then it is kept as checked by that person, on that date, in that model, never as checked by whoever
    builds (docs/engineering/PROVENANCE.md → "Taken from somewhere else")."""

    statement: str
    category: Literal["structure", "dynamics", "sensitivity", "inference", "diagnostics", "recommendations"] = (
        "structure"
    )
    detail: str = ""
    targets: list[str] = Field(default_factory=list)  # factor labels or "From -> To"
    origin: ProvenanceOrigin | None = None  # default: the build's
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecTestOutput(_Spec):
    """An output a test reads: a factor by its label."""

    target: str
    cell: str | None = None
    metric: str | None = None
    state: str | None = None


class SpecTestChange(_Spec):
    """One input a test moves: set ``to`` a value or a state, or moved ``by`` an amount ("+20%")."""

    target: str
    cell: str | None = None
    to: float | str | None = None
    by: str | None = None
    mode: Literal["observe", "set"] | None = None


_SPEC_PLACE = re.compile(r"^(tests|findings|thresholds)\[(\d+)\]$")
SPEC_SCENARIO = "scenario: "  # how an entry names a saved scenario the spec carries: "scenario: Flood"


def spec_place(target: str | None) -> tuple[str, int] | None:
    """Which of the spec's tests, findings or decision thresholds an entry is about (``tests[2]``: the second
    test), or None if it names something else."""
    found = _SPEC_PLACE.match((target or "").strip())
    return (found.group(1), int(found.group(2))) if found else None


def spec_scenario(target: str | None) -> str | None:
    """The saved scenario an entry is about (``scenario: Flood``), or None if it names something else."""
    text = (target or "").strip()
    return text[len(SPEC_SCENARIO):].strip() or None if text.casefold().startswith(SPEC_SCENARIO) else None


class SpecTestSweep(_Spec):
    """One input a monotonic test takes across a range."""

    target: str
    cell: str | None = None
    low: float
    high: float
    points: int | None = None


class SpecTest(_Spec):
    """A test of the model (``latris test add``): what to change, what to read, what must be true of it and
    why. Built after the model; run with the spec's analyses. Runs are never carried: a run is of the model
    it ran on."""

    kind: str
    statement: str | None = None
    observe: SpecTestOutput
    scenario: str | None = None  # a saved scenario's name (in this spec): where the test starts from
    changes: list[SpecTestChange] = Field(default_factory=list)
    sweep: SpecTestSweep | None = None
    expect: str | None = None
    min: float | None = None
    max: float | None = None
    equals: float | None = None
    tolerance: float | str | None = None  # an amount, or a share of the value as "1%"
    rank: Literal["above", "below"] | None = None
    than: SpecTestOutput | None = None
    choice: str | None = None  # the option the model must choose (a ``choice`` test)
    source: str | None = None  # a reference's key (in ``references``): where the criterion comes from
    rationale: str
    origin: ProvenanceOrigin | None = None
    by: str | None = None  # the person responsible for it, in the model the spec was written from
    verified: bool = False  # a person has confirmed it
    checked: SpecChecked | None = None


class SpecThreshold(_Spec):
    """A decision threshold (``latris threshold add``): the number the decision turns on. Where the number
    comes from is said as for anything else: ``sources`` cite it, and an assumption or a decision names it
    by its place (``thresholds[1]``)."""

    factor: str  # the factor it is about, by its label
    direction: Literal["above", "below"]
    value: float
    units: str | None = None
    time: float | None = None  # when the value is read, on the model's clock
    description: str | None = None
    sources: list[str | SpecCitation] = Field(default_factory=list)
    contradicts: list[str | SpecCitation] = Field(default_factory=list)  # sources against the number
    origin: ProvenanceOrigin | None = None
    by: str | None = None  # the person responsible for it, in the model the spec was written from
    verified: bool = False  # a person has confirmed it
    checked: SpecChecked | None = None


class SpecDecision(_Spec):
    """A modelling choice and why it was made (e.g. leaving a factor out)."""

    statement: str
    rationale: str
    # A factor label, a link as "From -> To", a test, finding or decision threshold of this spec by its place
    # ("tests[2]", "findings[1]", "thresholds[1]"), or a saved scenario as "scenario: <name>".
    target: str | None = None
    origin: ProvenanceOrigin | None = None
    by: str | None = None  # the person responsible for it, in the model the spec was written from
    closed: SpecClosed | None = None  # how it stopped standing, in the model the spec was written from


class SpecChallenge(_Spec):
    """An open challenge: someone disputes a factor or link."""

    statement: str
    # A factor label, a link as "From -> To", a test, finding or decision threshold of this spec by its place
    # ("tests[2]", "findings[1]", "thresholds[1]"), or a saved scenario as "scenario: <name>".
    target: str | None = None
    origin: ProvenanceOrigin | None = None
    by: str | None = None  # the person responsible for it, in the model the spec was written from
    closed: SpecClosed | None = None  # how it stopped standing, in the model the spec was written from


class SpecInterpretation(_Spec):
    """Prose for one interpretation section (e.g. answer_to_question)."""

    section: str
    prose: str
    by: Literal["ai", "human"] = "ai"
    # The claims the prose was written against, in the model it came from (a share link carries them).
    # Building compares them with the claims of the model it builds: if they differ, the prose shows as
    # out of date, so a copy can't silently claim checks or approvals it doesn't hold.
    written_against: list[str] = Field(default_factory=list)


class SpecContext(_Spec):
    """The situation the model is built in. Shown at the top of the report."""

    background: str | None = None  # the situation behind the question
    audience: str | None = None  # who will read it ("Prepared for")
    boundary: str | None = None  # what's in and out of scope
    exclusions: str | None = None  # what was left out and why
    intuition: str | None = None  # what the person expects the answer to be, in their words
    # The scale of probability words the project uses (``ProjectFoundation.probability_scale``); written by an
    # export only when the project chose one other than the default.
    probability_scale: str | None = None


# ── quantitative parameters (System Dynamics, Bayesian networks) ─────────
# Field names match the MCP server's apply_changes operations (set_sd_role,
# set_equation, set_constant, set_initial_value, set_table, set_states,
# set_probability_table, set_noisy_or). Nodes are named by label.


class _SpecParam(_Spec):
    origin: ProvenanceOrigin | None = None  # default: ai-proposed when built --verified-by ai, else human-direct
    source: str | None = None  # a source key (or analysis run id) the value comes from


class SpecSDRole(_Spec):
    node: str
    role: Literal["stock", "flow", "auxiliary", "constant", "source_sink"]


class SpecSDEquation(_SpecParam):
    node: str
    expression: str
    units: str


class SpecSDValue(_SpecParam):
    node: str
    value: float
    units: str


class SpecSDStock(SpecSDValue):
    non_negative: bool = False


class SpecSDTable(_SpecParam):
    node: str
    points: list[tuple[float, float]] = Field(min_length=2)
    x_units: str
    y_units: str
    extrapolate: Literal["clamp", "linear"] = "clamp"


class SpecUncertainty(_SpecParam):
    """A distribution over a constant's or stock's value, in its own units."""

    node: str
    distribution: Literal["uniform", "triangular", "normal", "lognormal", "beta", "gamma"]
    params: dict[str, float] = Field(description=PARAMS_HELP)
    rationale: str = ""


class SpecScenario(_Spec):
    """A named what-if: ``set`` holds 'Variable=value [units]' assignments."""

    name: str
    set: list[str] = Field(min_length=1)
    extends: str | None = None  # another scenario this one builds on (its values apply first)
    description: str = ""
    rationale: str = ""
    origin: ProvenanceOrigin | None = None
    source: str | None = None
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecSD(_Spec):
    # The clock and run settings: time_units, initial_time, final_time, dt, saveper, integration_method.
    settings: dict[str, float | str] = Field(default_factory=dict)
    roles: list[SpecSDRole] = Field(default_factory=list)
    stocks: list[SpecSDStock] = Field(default_factory=list)  # initial values
    constants: list[SpecSDValue] = Field(default_factory=list)
    equations: list[SpecSDEquation] = Field(default_factory=list)
    tables: list[SpecSDTable] = Field(default_factory=list)
    uncertainty: list[SpecUncertainty] = Field(default_factory=list)
    scenarios: list[SpecScenario] = Field(default_factory=list)


class SpecToCLevel(_Spec):
    node: str
    level: Literal["input", "activity", "output", "short_term_outcome", "long_term_outcome", "impact"]


class SpecToCPrior(_Spec):
    """Process tracing: confidence that a link holds before the tests."""

    link: str  # "From -> To"
    prior: float = Field(gt=0.0, lt=1.0)
    notes: str | None = None
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecToCTest(_Spec):
    """Process tracing: one evidence test on a link — P(evidence | link holds), P(evidence | it doesn't), found?"""

    link: str  # "From -> To"
    name: str
    p_if_true: float = Field(gt=0.0, lt=1.0)
    p_if_false: float = Field(gt=0.0, lt=1.0)
    found: bool | None = None  # omit: not looked for yet
    description: str | None = None
    notes: str | None = None
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecToC(_Spec):
    """Theory-of-change levels, plus process-tracing priors and tests on its links.

    The spec's ``outcome`` (if any) becomes an impact.
    """

    levels: list[SpecToCLevel] = Field(default_factory=list)
    priors: list[SpecToCPrior] = Field(default_factory=list)
    tests: list[SpecToCTest] = Field(default_factory=list)


class SpecFTEvent(_Spec):
    node: str
    type: Literal["top_event", "intermediate_event", "basic_event", "undeveloped_event"]


class SpecFTGate(_Spec):
    node: str
    gate: Literal["and", "or", "vote"]
    k: int | None = Field(default=None, ge=1)


class SpecFTProbability(_Spec):
    node: str
    probability: float = Field(ge=0.0, le=1.0)
    source: str | None = None  # where it came from (a reference key, dataset, …)
    origin: ProvenanceOrigin | None = None
    verified: bool = False  # a person has checked it against its source
    checked: SpecChecked | None = None  # carried from the model the spec was written from
    notes: str | None = None


class SpecRiskUncertainty(_SpecParam):
    """How uncertain a risk model's number is, for Monte Carlo: a fault-tree event's probability, a bow-tie
    barrier's PFD or threat's frequency, an event-tree heading's P(yes) (``given`` its condition, as in the
    probability entry) or initiating frequency.

    ``params`` as for the distribution, or ``{median, error_factor}`` for a lognormal.
    """

    node: str
    distribution: Literal["uniform", "triangular", "normal", "lognormal", "beta", "gamma"]
    params: dict[str, float] = Field(description=PARAMS_HELP)
    given: dict[str, Literal["yes", "no"]] = Field(default_factory=dict)  # event trees only
    rationale: str = ""
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecFT(_Spec):
    """Fault tree: event types, gates on top/intermediate events, basic-event probabilities.

    The spec's ``outcome`` (if any) becomes the top event.
    """

    events: list[SpecFTEvent] = Field(default_factory=list)
    gates: list[SpecFTGate] = Field(default_factory=list)
    probabilities: list[SpecFTProbability] = Field(default_factory=list)
    uncertainty: list[SpecRiskUncertainty] = Field(default_factory=list)


class SpecBTElement(_Spec):
    node: str
    type: Literal["hazard", "top_event", "threat", "consequence", "barrier", "escalation_factor"]


class SpecBTBarrier(_Spec):
    node: str
    type: Literal["passive_hardware", "active_hardware", "active_hardware_human", "human"] | None = None
    status: Literal["in_place", "degraded", "not_in_place"] = "in_place"
    owner: str | None = None
    pfd: float | None = Field(default=None, ge=0.0, le=1.0)  # probability of failure on demand
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from
    notes: str | None = None


class SpecBTFrequency(_Spec):
    node: str
    frequency: float = Field(ge=0.0)  # per year
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from
    notes: str | None = None


class SpecBTTarget(_Spec):
    node: str  # a consequence
    frequency: float = Field(gt=0.0)  # per year: the frequency it must stay below
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from
    notes: str | None = None


class SpecBowTie(_Spec):
    """Bow-tie elements, barriers, threat frequencies and consequence targets. The spec's ``outcome`` becomes
    the top event."""

    elements: list[SpecBTElement] = Field(default_factory=list)
    barriers: list[SpecBTBarrier] = Field(default_factory=list)
    frequencies: list[SpecBTFrequency] = Field(default_factory=list)
    targets: list[SpecBTTarget] = Field(default_factory=list)
    uncertainty: list[SpecRiskUncertainty] = Field(default_factory=list)


class SpecETElement(_Spec):
    node: str
    type: Literal["initiating_event", "functional_event", "end_state"]


class SpecETSequence(_Spec):
    answers: dict[str, Literal["yes", "no"]] = Field(default_factory=dict)  # heading label → answer
    end_state: str


class SpecETProbability(_Spec):
    node: str  # a heading
    p_yes: float = Field(ge=0.0, le=1.0)
    given: dict[str, Literal["yes", "no"]] = Field(default_factory=dict)  # earlier answers it applies under
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from
    notes: str | None = None


class SpecETFrequency(_Spec):
    node: str  # the initiating event
    frequency: float = Field(ge=0.0)  # per year
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from
    notes: str | None = None


class SpecEventTree(_Spec):
    """Event tree: elements, heading order, sequences, branch probabilities, initiating frequency."""

    elements: list[SpecETElement] = Field(default_factory=list)
    order: list[str] = Field(default_factory=list)  # heading labels, left to right
    sequences: list[SpecETSequence] = Field(default_factory=list)
    probabilities: list[SpecETProbability] = Field(default_factory=list)
    frequency: SpecETFrequency | None = None
    uncertainty: list[SpecRiskUncertainty] = Field(default_factory=list)


class SpecMCDAElement(_Spec):
    node: str
    type: Literal["option", "criterion"]


class SpecMCDACriterion(_Spec):
    node: str
    weight: float | None = Field(default=None, gt=0)  # swing weight; normalised over the criteria
    direction: Literal["higher", "lower"] | None = None  # which way is better
    worst: float | None = None  # the scale; omit both to use the options' range
    best: float | None = None
    extend: bool = False  # worst and best are reference levels: a score beyond them goes below 0 or above 100
    units: str | None = None
    notes: str | None = None
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecMCDAScore(_Spec):
    option: str
    criterion: str
    value: float
    notes: str | None = None
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecMCDA(_Spec):
    """Multi-criteria decision analysis: options, criteria (weight, direction, scale) and scores."""

    elements: list[SpecMCDAElement] = Field(default_factory=list)
    criteria: list[SpecMCDACriterion] = Field(default_factory=list)
    scores: list[SpecMCDAScore] = Field(default_factory=list)


class SpecEquationValue(_SpecParam):
    """An input (something the model is given) or a parameter (a coefficient of the method), with its value."""

    node: str
    role: Literal["input", "parameter"]
    value: float
    units: str
    valid_min: float | None = None  # the range the value is valid over, usually what its source covered
    valid_max: float | None = None
    notes: str | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecEquationFormula(_SpecParam):
    """A computed quantity or an output: a formula over the other quantities' slugified labels."""

    node: str
    role: Literal["computed", "output"]
    expression: str
    units: str
    notes: str | None = None  # the conditions the formula holds under
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecEquationUncertainty(_SpecParam):
    """A distribution over an input's or parameter's value, in its own units."""

    node: str
    distribution: Literal["uniform", "triangular", "normal", "lognormal", "beta", "gamma"]
    params: dict[str, float] = Field(description=PARAMS_HELP)
    rationale: str = ""
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecEquationScenario(_SpecParam):
    """A named set of input values: ``set`` holds 'Quantity=value [units]' assignments."""

    name: str
    set: list[str] = Field(min_length=1)
    description: str = ""
    rationale: str = ""
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecEquationModel(_Spec):
    """Equation model: inputs and parameters (values), formulas, uncertainty ranges and scenarios."""

    values: list[SpecEquationValue] = Field(default_factory=list)
    formulas: list[SpecEquationFormula] = Field(default_factory=list)
    uncertainty: list[SpecEquationUncertainty] = Field(default_factory=list)
    scenarios: list[SpecEquationScenario] = Field(default_factory=list)


class SpecACHElement(_Spec):
    node: str
    type: Literal["hypothesis", "evidence_item"]


class SpecACHItem(_Spec):
    node: str
    credibility: Literal["high", "medium", "low"] = "medium"
    relevance: Literal["high", "medium", "low"] = "medium"
    notes: str | None = None
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecACHRating(_Spec):
    item: str
    hypothesis: str
    rating: Literal["CC", "C", "N", "I", "II"]
    rationale: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecACH(_Spec):
    """Analysis of competing hypotheses: hypotheses, evidence items (credibility, relevance) and ratings."""

    elements: list[SpecACHElement] = Field(default_factory=list)
    items: list[SpecACHItem] = Field(default_factory=list)
    ratings: list[SpecACHRating] = Field(default_factory=list)


class SpecArgumentElement(_Spec):
    node: str
    type: Literal["conclusion", "claim", "question"]


class SpecArgumentLink(_SpecParam):
    link: str  # "Premise -> Claim" (the link must exist under links)
    relation: Literal["supports", "attacks"] = "supports"
    reason: str | None = None  # premises sharing a reason name work only together
    warrant: str | None = None  # why the premise bears on the claim
    qualifier: Literal["certainly", "probably", "possibly"] | None = None
    notes: str | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecArgumentClaim(_SpecParam):
    node: str
    assessment: Literal["accepted", "rejected"] | None = None
    rationale: str | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecArgumentMap(_Spec):
    """Argument map: the conclusion and claims, how each premise bears on a claim (supports or attacks, its
    reason, warrant and qualifier), and a person's assessment of claims taken as given."""

    elements: list[SpecArgumentElement] = Field(default_factory=list)
    links: list[SpecArgumentLink] = Field(default_factory=list)
    claims: list[SpecArgumentClaim] = Field(default_factory=list)


class SpecPsaRange(_SpecParam):
    """How uncertain a decision tree's or Markov model's input is, for probabilistic sensitivity analysis.

    ``target`` names a factor or a link ('A -> B'); ``quantity`` says which of its numbers (decision tree:
    payoff, value, probability, probabilities; Markov: transition, cost, utility, leaving) where the target
    alone doesn't. ``params`` as for the distribution, ``{mean, sd}`` for a beta or gamma (method of
    moments), or ``{n}`` for a Dirichlet over a chance node's branches or a state's transitions out. A Markov
    value that holds for some cycles only is named by its cycles (``from_cycle``, ``to_cycle``, ``clock``, as on
    the transition or reward).
    """

    target: str
    quantity: str | None = None
    strategy: str | None = None  # Markov: the range is on this strategy's own value
    from_cycle: int | None = Field(default=None, ge=1)  # Markov: the value for cycles from_cycle–to_cycle only
    to_cycle: int | None = Field(default=None, ge=1)
    clock: Literal["model", "state"] = "model"  # the cycles count time since the start, or time in the state
    distribution: Literal["uniform", "triangular", "normal", "lognormal", "beta", "gamma", "dirichlet"]
    params: dict[str, float] = Field(description=PARAMS_HELP)
    rationale: str = ""
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecPsaCorrelation(_SpecParam):
    """Two ranged values that move together (``rho``, a rank correlation): each end named as in
    :class:`SpecPsaRange`, with its quantity and (Markov) strategy and cycles where needed."""

    target: str
    other: str
    rho: float = Field(ge=-0.99, le=0.99)
    quantity: str | None = None
    other_quantity: str | None = None
    strategy: str | None = None
    other_strategy: str | None = None
    from_cycle: int | None = Field(default=None, ge=1)
    to_cycle: int | None = Field(default=None, ge=1)
    clock: Literal["model", "state"] = "model"
    other_from_cycle: int | None = Field(default=None, ge=1)
    other_to_cycle: int | None = Field(default=None, ge=1)
    other_clock: Literal["model", "state"] = "model"
    rationale: str = ""
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecDTNode(_Spec):
    node: str
    type: Literal["decision", "chance", "terminal"]


class SpecDTBranch(_Spec):
    link: str  # "Parent -> Child" (the link must exist under links)
    label: str | None = None  # the option or the state; default: the child's label
    probability: float | None = Field(default=None, ge=0.0, le=1.0)  # branches from a chance node
    value: float | None = None  # incurred along the branch (e.g. a cost, negative)
    notes: str | None = None
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecDTPayoff(_Spec):
    node: str  # a terminal node
    value: float
    notes: str | None = None
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecDTUncertainty(_Spec):
    node: str  # a chance node
    name: str  # chance nodes with the same name are one uncertainty (priced together for EVPI)


class SpecDT(_Spec):
    """Decision tree: node types, branches (label, probability, value), payoffs, uncertainties, objective."""

    objective: Literal["maximise", "minimise"] | None = None
    units: str | None = None
    elements: list[SpecDTNode] = Field(default_factory=list)
    branches: list[SpecDTBranch] = Field(default_factory=list)
    payoffs: list[SpecDTPayoff] = Field(default_factory=list)
    uncertainties: list[SpecDTUncertainty] = Field(default_factory=list)
    ranges: list[SpecPsaRange] = Field(default_factory=list)  # for probabilistic sensitivity analysis
    correlations: list[SpecPsaCorrelation] = Field(default_factory=list)  # ranges that move together


class SpecMarkovElement(_Spec):
    node: str
    type: Literal["state", "strategy"]


class SpecMarkovTransition(_Spec):
    link: str  # "From state -> To state" (the link must exist under links)
    probability: float = Field(ge=0.0, le=1.0)  # per cycle
    strategy: str | None = None  # this strategy only; omit for every strategy
    from_cycle: int | None = Field(default=None, ge=1)  # only from this cycle (1 is the first) …
    to_cycle: int | None = Field(default=None, ge=1)  # … to this one; omit both for every cycle
    clock: Literal["model", "state"] = "model"  # the cycles count time since the start, or time in the from-state
    notes: str | None = None
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecMarkovReward(_Spec):
    state: str
    strategy: str | None = None
    from_cycle: int | None = Field(default=None, ge=1)  # only in cycles from_cycle–to_cycle; omit for every cycle
    to_cycle: int | None = Field(default=None, ge=1)
    clock: Literal["model", "state"] = "model"  # the cycles count time since the start, or time in the state
    cost: float | None = None  # per cycle
    utility: float | None = None  # per year (e.g. a quality-of-life weight)
    notes: str | None = None
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecMarkovHazard(_Spec):
    """A transition's probability from a survival distribution's cumulative hazard (see MarkovHazardEntry)."""

    link: str  # "From state -> To state"
    distribution: Literal["exponential", "weibull", "gompertz"] | None = None  # None: a ratio on the shared one
    rate: float | None = Field(default=None, gt=0)  # λ
    shape: float | None = None  # γ: Weibull, Gompertz
    hazard_ratio: float | None = Field(default=None, gt=0)  # a strategy's: times the shared hazard
    clock: Literal["model", "state"] = "model"  # time since the start, or time in the from-state (a tunnel)
    strategy: str | None = None
    notes: str | None = None
    source: str | None = None
    origin: ProvenanceOrigin | None = None
    verified: bool = False
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecMarkovStart(_Spec):
    state: str
    proportion: float = Field(ge=0.0, le=1.0)


class SpecFcmSettings(_Spec):
    transfer_function: Literal["sigmoid", "tanh", "step"] | None = None
    lambda_steepness: float | None = Field(default=None, gt=0)
    memory: bool | None = None  # add each factor's own previous activation (Stylios & Groumpos's rule)
    convergence_threshold: float | None = Field(default=None, gt=0)
    max_iterations: int | None = Field(default=None, ge=1)


class SpecFcm(_Spec):
    """Fuzzy cognitive map: the inference settings the map runs with. Its factors and links are the model
    map's, and a link's weight is on the link (``links[].weight``)."""

    settings: SpecFcmSettings | None = None


class SpecMarkovSettings(_Spec):
    cycle_length: float | None = Field(default=None, gt=0)
    num_cycles: int | None = Field(default=None, ge=1)
    time_units: Literal["days", "weeks", "months", "years"] | None = None
    discount_rate: float | None = Field(default=None, ge=0, le=1)
    outcome_discount_rate: float | None = Field(default=None, ge=0, le=1)
    half_cycle_correction: bool | None = None
    count_at: Literal["start", "end"] | None = None  # without half-cycle correction: each cycle's start or end
    state_time_limit: int | None = Field(default=None, ge=1)  # tunnel states: cycles in a state told apart
    wtp: float | None = Field(default=None, ge=0)
    cost_units: str | None = None
    outcome_units: str | None = None


class SpecMarkov(_Spec):
    """Markov cohort model: states and strategies, transitions, costs and utilities, the start, settings."""

    elements: list[SpecMarkovElement] = Field(default_factory=list)
    settings: SpecMarkovSettings | None = None
    transitions: list[SpecMarkovTransition] = Field(default_factory=list)
    hazards: list[SpecMarkovHazard] = Field(default_factory=list)  # probabilities from survival distributions
    rewards: list[SpecMarkovReward] = Field(default_factory=list)
    start: list[SpecMarkovStart] = Field(default_factory=list)
    ranges: list[SpecPsaRange] = Field(default_factory=list)  # for probabilistic sensitivity analysis
    correlations: list[SpecPsaCorrelation] = Field(default_factory=list)  # ranges that move together


class SpecBNStates(_Spec):
    node: str
    states: list[str] = Field(min_length=2)
    ordered: bool = False


class SpecBNTable(_SpecParam):
    """probabilities: one block per parent-state combination (first parent slowest), in state order."""

    node: str
    parents: list[str] = Field(default_factory=list)
    probabilities: list[float] = Field(min_length=1)


class SpecNoisyOrCause(_Spec):
    parent: str
    active_state: str
    probability: float = Field(ge=0, le=1)


class SpecNoisyOr(_SpecParam):
    node: str
    causes: list[SpecNoisyOrCause] = Field(min_length=1)
    leak: float = Field(0.0, ge=0, le=1)
    active: str | None = None  # the node's state the causes push toward (the effect happening)


class SpecBNUncertainty(_SpecParam):
    """How well a probability table is known: worth about ``n`` observations (``row``: one row only)."""

    node: str
    n: float = Field(gt=0)
    row: str | None = None  # "Parent=state,Other=state"
    rationale: str = ""


class SpecBNScenario(_Spec):
    """A named what-if over the network. ``observe``/``set``: {factor: state}; ``soft``/``likelihood``:
    {factor: {state: value}}; ``tables``: 'Factor[Parent=state,…]=p1,p2,…' or 'Factor=p1,p2,…'."""

    name: str
    extends: str | None = None
    observe: dict[str, str] = Field(default_factory=dict)
    soft: dict[str, dict[str, float]] = Field(default_factory=dict)
    likelihood: dict[str, dict[str, float]] = Field(default_factory=dict)
    set: dict[str, str] = Field(default_factory=dict)
    tables: list[str] = Field(default_factory=list)
    description: str = ""
    rationale: str = ""
    origin: ProvenanceOrigin | None = None
    source: str | None = None
    checked: SpecChecked | None = None  # carried from the model the spec was written from


class SpecBNLearn(_Spec):
    """Learn probability tables from a registered dataset (``latris bn learn``), after the given tables: every
    network factor needs a column named like it, holding its declared states. Rows a person elicited or verified
    are kept; data fills the rest, marked data-derived."""

    dataset: str  # a dataset registered in the project (``latris data add``), by name
    estimator: Literal["bayesian", "mle"] = "bayesian"  # mle: the observed frequencies
    prior: Literal["BDeu", "K2"] = "BDeu"  # bayesian: the Dirichlet prior
    equivalent_sample_size: int = Field(5, ge=1)  # bayesian with BDeu: the prior's weight, in observations
    nodes: list[str] = Field(default_factory=list)  # write only these tables (default: every one)


class SpecBN(_Spec):
    states: list[SpecBNStates] = Field(default_factory=list)
    tables: list[SpecBNTable] = Field(default_factory=list)
    noisy_or: list[SpecNoisyOr] = Field(default_factory=list)
    learn: list[SpecBNLearn] = Field(default_factory=list)  # after states, tables and noisy-or
    uncertainty: list[SpecBNUncertainty] = Field(default_factory=list)
    scenarios: list[SpecBNScenario] = Field(default_factory=list)


# ── analyses ─────────────────────────────────────────────────────────
#
# One model per analysis kind, so each takes only its own options (a wrong option is refused, not
# ignored) and its JSON schema says exactly what it needs. ``SpecAnalysis`` is their union,
# discriminated by ``kind``. Adding an analysis: a model here, added to the union.


# Each analysis option, wherever it appears, by name: how a person reads its name (the schema's ``title``),
# what it means (its ``description``; a kind's own field description wins), and what it *is* (``x-input``), so
# a surface can offer the right input without knowing the analysis. Options are named the same across
# analyses (a ``target`` is always a factor). The JSON schemas apps and chat tools read carry all three, so an
# option is described once, here.
#
# Inputs: clock {initial_time, final_time, dt, saveper, method, time_units}; assignments ['Factor=value
# [units]', ...]; scenarios / scenario (saved scenarios of this model type, by name); arm ('baseline' or a
# compared scenario); factors / factor; state (a state of ``target``); factor-states {factor: state};
# factor-weights {factor: {state: number}}; factor-values {factor: number}; dataset; column; values (values
# of a dataset column); column-map {factor label: dataset column}; metric (final | peak | peak-time | min |
# mean | total | at:T). Factors, states, scenarios, datasets and columns are given by label/name, as
# everywhere in a build spec.


@dataclass(frozen=True)
class AnalysisOption:
    """One analysis option, as every surface shows it."""

    title: str
    doc: str
    input: str | None = None  # the kind of value it takes (above); None: a plain number, string or flag


def _o(title: str, doc: str, input: str | None = None) -> AnalysisOption:  # noqa: A002 — the option's input kind
    return AnalysisOption(title, doc, input)


ANALYSIS_OPTIONS: dict[str, AnalysisOption] = {
    "settings": _o("Clock",
        "The clock: initial_time, final_time, dt, saveper, method (euler | rk2 | rk4 | adaptive), time_units (e.g. "
        "'month'). Missing keys come from the model's SD settings.", input="clock"),
    "apply_to_all": _o("In every run",
        "Values that hold in every run, the baseline included (a 'world'), as 'Factor=value [units]'.",
        input="assignments"),
    "scenarios": _o("Scenarios", "Saved scenarios (options) to run or compare, by name.", input="scenarios"),
    "set": _o("Try these values",
        "Unsaved changes to try as one more scenario, as 'Factor=value [units]'.", input="assignments"),
    "scenario": _o("Run on scenario", "A saved scenario to run on instead of the baseline.", input="scenario"),
    "runs": _o("Draws", "Number of sampled draws."),
    "seed": _o("Seed", "Random seed; the same seed gives the same draws."),
    "sampling": _o("Sampling", "lhs (Latin hypercube, default) or random."),
    "variables": _o("Report these factors", "Factors to report (default: the stocks).", input="factors"),
    "thresholds": _o("Chance of meeting a threshold", "Each 'Factor < value [units] [at T]' (or >, <=, >=): the "
                     "share of the runs that meet it (system dynamics: at time T, or at the end of the run; comparing "
                     "options, each option's share and its difference from its reference's; a decision tree: an "
                     "option's expected value; a Markov model: a strategy's cost or outcome; a Bayesian network: "
                     "the target state's probability, 'Target < 0.3')."),
    "variable": _o("Factor measured", "The factor whose result is measured.", input="factor"),
    "metric": _o("Measure",
        "final | peak | peak-time | min | mean | total | at:T (the value at time T).", input="metric"),
    "reference": _o("Measured against",
        "The arm every option is measured against: 'baseline' or one of the options.", input="arm"),
    "pct": _o("Swing (%) where no range is set",
        "Swing for values without an uncertainty range, in percent (default 10)."),
    "start": _o("Window from", "Start of the window to score (default: the whole run)."),
    "end": _o("Window to", "End of the window to score (default: the whole run)."),
    "evidence": _o("Observed", "Observed states, factor → state, e.g. {'Rain': 'yes'}.", input="factor-states"),
    "soft": _o("Uncertain evidence",
        "Uncertain observations, factor → {state: probability}: {'Wet': {'yes': 0.8}} makes P(Wet = yes) 80%.",
        input="factor-weights"),
    "likelihood": _o("Likelihood evidence",
        "Relative weights for an observation, factor → {state: weight}.", input="factor-weights"),
    "interventions": _o("Set (intervene)",
        "Factors SET to a state (an option or policy), factor → state: what if we make it so.", input="factor-states"),
    "query": _o("Factors to report", "Factors whose probabilities to report (default: all).", input="factors"),
    "over": _o("Explain over", "Factors the explanation covers (default: every unobserved factor).", input="factors"),
    "target": _o("Target", "The factor (or output) the result is about.", input="factor"),
    "state": _o("State", "The state of target whose probability is the result.", input="state"),
    "max_order": _o("Largest cut set", "List cut sets up to this order (default: all)."),
    "treatment": _o("Treatment", "The factor whose effect is estimated.", input="factor"),
    "outcome": _o("Outcome", "The factor the effect is on.", input="factor"),
    "dataset": _o("Dataset", "A dataset registered with `latris data add`, by name.", input="dataset"),
    "adjust": _o("Adjust for",
        "Factors to adjust for (default: the smallest valid set the model identifies).", input="factors"),
    "columns": _o("Dataset columns", "Factor label → dataset column, where names differ.", input="column-map"),
    "estimator": _o("Estimator",
        "Effect estimate: auto | linear | logistic. External estimate: the method used elsewhere, e.g. IPW, "
        "g-formula, g-estimation, AIPW."),
    "estimate": _o("Estimate", "External estimate: the effect estimated outside Latris."),
    "ci_low": _o("95% CI from", "External estimate: the lower end of its 95% interval."),
    "ci_high": _o("95% CI to", "External estimate: the upper end of its 95% interval."),
    "software": _o("Software", "External estimate: the software that made it, e.g. 'R 4.4, WeightIt 1.3'."),
    "measure": _o("Measure", "External estimate: what the number is, e.g. 'mean difference (kg)' or 'risk ratio'."),
    "sample_size": _o("Sample size", "External estimate: the number of units it was made from."),
    "data_source": _o("Data", "External estimate: the data it was made from (a name, file or citation)."),
    "code_ref": _o("Code or run record", "External estimate: where its code or run record is (a URL, commit or path)."),
    "notes": _o("Notes", "External estimate: anything a reader needs to know about how it was made."),
    "se": _o("Standard errors",
        "Effect estimate: a linear model's standard errors, hc3 (robust, default) or model (classical model-based, "
        "as most textbooks report)."),
    "time": _o("Time column", "The dataset's time column (numbers or dates).", input="column"),
    "at": _o("Intervention starts", "The first period the intervention could affect."),
    "group": _o("Group column",
        "The column saying which group a row is in (difference-in-differences; survival: each group gets a hazard "
        "ratio).", input="column"),
    "event": _o("Event column",
        "Survival: the column that is 1 if the event happened and 0 if the time is censored.", input="column"),
    "reference_group": _o("Reference group",
        "Survival: the group the others' hazard ratios are against (default: the first by name).", input="values"),
    "distributions": _o("Distributions to fit",
        "Survival: exponential, weibull and gompertz to fit (default: all three)."),
    "link": _o("Transition to write onto",
        "Survival: the Markov transition, 'From -> To', that takes the fitted hazard (none: fit only)."),
    "distribution": _o("Fit to write", "Survival: the fit to write onto the link (default: the best by AIC)."),
    "strategies": _o("Strategy for each group",
        "Survival: group → the Markov strategy that takes that group's hazard ratio."),
    "ranges": _o("Add PSA ranges", "Survival: also give the hazard PSA ranges from the fit's covariance."),
    "clock": _o("Hazard's clock",
        "Survival: the written hazard's time counts from the start of the run (model) or from entering the "
        "from-state (state)."),
    "treated": _o("Treated groups",
        "Difference-in-differences: the group value(s) that received the intervention.", input="values"),
    "family": _o("Model family",
        "Interrupted time series: linear (default; the effect is a difference), poisson or quasi_poisson for counts "
        "(the effect is a rate ratio; quasi_poisson when they vary more than Poisson allows)."),
    "impact_model": _o("Form of the effect",
        "Interrupted time series: the form of the effect, chosen in advance: level_and_slope (default), level (a "
        "step only) or slope (a change of trend only)."),
    "offset": _o("Population at risk",
        "Interrupted time series with a count model: the column of the population at risk, so the outcome is a "
        "rate.", input="column"),
    "seasons": _o("Seasonal terms",
        "Interrupted time series: pairs of sine and cosine terms for seasonality (default 0); needs period."),
    "period": _o("Seasonal period",
        "Interrupted time series: periods in one seasonal cycle, e.g. 12 for monthly data."),
    "fit": _o("Values to fit",
        "Calibration: the constants, or stocks whose starting values, to fit to the data (by label).", input="factors"),
    "scale": _o("Fitting scale",
        "Calibration: fit on the linear scale (absolute errors, default) or the log scale (relative errors, for "
        "positive counts such as populations)."),
    "clamp": _o("Hold at",
        "Factors held at an activation (0-1) throughout, factor → value, e.g. {'Price': 1.0}: a scenario.",
        input="factor-values"),
    "initial": _o("Start from",
        "Starting activations (0-1), factor → value; the rest start at 0.", input="factor-values"),
    "transfer_function": _o("Transfer function", "sigmoid (default), tanh or step."),
    "lambda_steepness": _o("Steepness", "Steepness of the transfer function (default 1)."),
    "max_iterations": _o("Most steps", "Stop after this many steps if it hasn't settled (default 100)."),
    "memory": _o("Factors remember their level",
        "Add each factor's own previous activation to what its links bring, A ← f(A + A·W) (Stylios & Groumpos's "
        "rule), so a factor keeps some of its level; default off (Kosko's A ← f(A·W))."),
    "convergence_threshold": _o("Settled within",
        "Settled when no activation moves by more than this in a step (default 0.001)."),
    "method": _o("Method",
        "Global sensitivity: sobol (each input's share of the variance, alone and in total) or morris (a cheaper "
        "screen of elementary effects)."),
    "n": _o("Samples",
        "Global sensitivity: Sobol base samples, a power of two (runs = n × (inputs + 2)), or Morris trajectories "
        "(runs = n × (inputs + 1))."),
    "output": _o("Headline result", "The result to headline, by name or its start (default: the model's main result)."),
    "power": _o("Chain length", "Count chains of this many links (1: the links themselves). Left out, the "
                "length is raised until the ranking is stable; a map without feedback counts every chain."),
    "input": _o("Input to vary", "The input or parameter to vary (default: the first input).", input="factor"),
    "low": _o("From",
        "Where the sweep starts, in the input's units (default: the bottom of its valid range, or half its value)."),
    "high": _o("To", "Where the sweep ends (default: the top of its valid range, or one and a half times its value)."),
    "steps": _o("Points", "Number of points across the sweep (default 25)."),
}


def _describe_options(schema: dict[str, Any], cls: Any = None) -> None:
    for name, prop in (schema.get("properties") or {}).items():
        option = ANALYSIS_OPTIONS.get(name)
        if option is None:
            continue
        if "description" not in prop:
            prop["description"] = option.doc
        if option.input:
            prop["x-input"] = option.input
        prop["title"] = option.title


class _Analysis(_Spec):
    """An analysis to run (and record, so the report shows it) once the model is built."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, json_schema_extra=_describe_options)


class _Settings(_Analysis):
    # initial_time, final_time, dt, saveper, method, time_units
    settings: dict[str, float | str] = Field(default_factory=dict)


class _World(_Settings):
    # values that hold in every run, the baseline included
    apply_to_all: list[str] = Field(default_factory=list)


class _Draws(_Analysis):
    runs: int | None = None
    seed: int | None = None
    sampling: Literal["lhs", "random"] | None = None


class _Evidence(_Analysis):
    evidence: dict[str, str] = Field(default_factory=dict)
    soft: dict[str, dict[str, float]] = Field(default_factory=dict)  # {node: {state: probability}} (certainty)
    likelihood: dict[str, dict[str, float]] = Field(default_factory=dict)  # {node: {state: weight}}


class _Target(_Analysis):
    target: str | None = None
    state: str | None = None


class SimulateAnalysis(_World):
    """System dynamics: simulate the baseline and saved scenarios; ``set`` is a what-if."""

    kind: Literal["simulate"]
    scenarios: list[str] = Field(default_factory=list)
    set: list[str] = Field(default_factory=list)


class MonteCarloAnalysis(_World, _Draws):
    """System dynamics: uncertainty bands from the ranges set on values."""

    kind: Literal["monte_carlo"]
    variables: list[str] = Field(default_factory=list)
    scenario: str | None = None
    # Each 'Variable < value [units] [at T]' (or >, <=, >=): the share of the runs that meet it.
    thresholds: list[str] = Field(default_factory=list)


class CompareAnalysis(_World, _Draws):
    """System dynamics: options under uncertainty, on the same draws."""

    kind: Literal["compare"]
    scenarios: list[str] = Field(default_factory=list)
    variable: str | None = None
    metric: str | None = None
    reference: str | None = None  # the arm every option is measured against: 'baseline' or a compared scenario
    # Each 'Variable < value [units] [at T]': each option's share of the draws that meet it.
    thresholds: list[str] = Field(default_factory=list)


class SensitivityAnalysis(_World):
    """System dynamics: which values move ``variable`` most."""

    kind: Literal["sensitivity"]
    variable: str | None = None
    metric: str | None = None
    pct: float | None = None
    scenario: str | None = None


class LoopsAnalysis(_Settings):
    """System dynamics: which feedback loop drives the behaviour (over ``start``–``end``)."""

    kind: Literal["loops"]
    scenario: str | None = None
    start: float | None = None
    end: float | None = None


class BnQueryAnalysis(_Evidence):
    """Bayesian network: the probability of each state of ``query`` (all factors if empty)."""

    kind: Literal["bn_query"]
    interventions: dict[str, str] = Field(default_factory=dict)  # factors SET to a state (do-operator)
    query: list[str] = Field(default_factory=list)
    scenario: str | None = None


class BnExplainAnalysis(_Evidence):
    """Bayesian network: the most likely combination of causes (over ``over``)."""

    kind: Literal["bn_explain"]
    interventions: dict[str, str] = Field(default_factory=dict)  # factors SET to a state (do-operator)
    over: list[str] = Field(default_factory=list)


class BnMonteCarloAnalysis(_Evidence, _Target):
    """Bayesian network: how sure P(target = state) is, given how well each table is known."""

    kind: Literal["bn_monte_carlo"]
    interventions: dict[str, str] = Field(default_factory=dict)  # factors SET to a state (do-operator)
    runs: int | None = None
    seed: int | None = None
    scenario: str | None = None
    # Each 'Target < value' (or >, <=, >=; a probability from 0 to 1): the share of the draws in which the
    # target state's probability meets it.
    thresholds: list[str] = Field(default_factory=list)


class BnCompareAnalysis(_Evidence, _Target):
    """Bayesian network: options (BN scenarios) on the same table draws."""

    kind: Literal["bn_compare"]
    scenarios: list[str] = Field(default_factory=list)
    reference: str | None = None
    runs: int | None = None
    seed: int | None = None


class BnSensitivityAnalysis(_Target):
    """Bayesian network: which table entries move P(target = state) most."""

    kind: Literal["bn_sensitivity"]
    evidence: dict[str, str] = Field(default_factory=dict)
    interventions: dict[str, str] = Field(default_factory=dict)  # factors SET to a state (the do-operator)


class TocCheckAnalysis(_Analysis):
    """Theory of change: pathways and their evidence."""

    kind: Literal["toc_check"]


class TocTraceAnalysis(_Analysis):
    """Theory of change: process tracing — each link's posterior from its tests, pathway confidence."""

    kind: Literal["toc_trace"]


class TocImpactAnalysis(_Analysis):
    """Theory of change: impact on ``outcome`` from a dataset — interrupted time series, or
    difference-in-differences with ``group`` and ``treated``."""

    kind: Literal["toc_impact"]
    outcome: str | None = None
    dataset: str | None = None
    time: str | None = None  # the dataset's time column (numbers or dates)
    at: str | float | None = None  # the first period the intervention could affect
    group: str | None = None  # difference-in-differences: the column saying which group a row is in
    treated: list[str] = Field(default_factory=list)  # … and the group value(s) that received it
    columns: dict[str, str] = Field(default_factory=dict)  # factor label → dataset column, where names differ
    # Interrupted time series only (Bernal, Cummins & Gasparrini 2017):
    family: Literal["linear", "poisson", "quasi_poisson"] | None = None  # quasi_poisson for overdispersed counts
    impact_model: Literal["level_and_slope", "level", "slope"] | None = None  # chosen before seeing the data
    offset: str | None = None  # a count model's population at risk (a column); its log is the offset
    seasons: int | None = Field(default=None, ge=0)  # sine-cosine pairs over ``period`` periods
    period: float | None = Field(default=None, ge=2)  # periods in one seasonal cycle, e.g. 12 for monthly data


class FtAnalyseAnalysis(_Analysis):
    """Fault tree: cut sets (up to ``max_order``), top-event probability and importance."""

    kind: Literal["ft_analyse"]
    max_order: int | None = Field(default=None, ge=1)


class BowtieAnalyseAnalysis(_Analysis):
    """Bow-tie: lines, barrier flags and frequencies."""

    kind: Literal["bowtie_analyse"]


class EtAnalyseAnalysis(_Analysis):
    """Event tree: sequences and end states."""

    kind: Literal["et_analyse"]


class RiskMonteCarloAnalysis(_Draws):
    """Fault tree, bow-tie or event tree: uncertainty in the top-event probability or the frequencies;
    ``target`` is the output to headline."""

    kind: Literal["ft_monte_carlo", "bowtie_monte_carlo", "et_monte_carlo"]
    target: str | None = None
    thresholds: list[str] = Field(default_factory=list)


class SdCalibrateAnalysis(_Analysis):
    """System dynamics: fit constants or stocks' starting values (``fit``) to a registered dataset by least
    squares, on the ``linear`` or ``log`` scale."""

    kind: Literal["sd_calibrate"]
    dataset: str | None = None
    time: str | None = None  # the dataset's time column, on the model's clock
    fit: list[str] = Field(default_factory=list)  # constants or stocks (their starting values) to fit
    columns: dict[str, str] = Field(default_factory=dict)  # model variable → dataset column, where names differ
    scale: Literal["linear", "log"] | None = None


class MarkovFitSurvivalAnalysis(_Analysis):
    """Markov: fit survival distributions to individual time-to-event data in a registered dataset (``time`` to
    the event or censoring, ``event`` 1 or 0; ``group`` gives each group a hazard ratio against ``reference``).
    With ``link``, the fit (``distribution``, default the best by AIC) becomes that transition's hazard, each
    group in ``strategies`` gives its strategy a hazard ratio, ``ranges`` adds PSA ranges from the fit, and
    ``clock`` "state" counts the hazard's time from entering the from-state."""

    kind: Literal["markov_fit_survival"]
    dataset: str | None = None
    time: str | None = None
    event: str | None = None
    group: str | None = None
    reference_group: str | None = None
    distributions: list[Literal["exponential", "weibull", "gompertz"]] = Field(default_factory=list)
    link: str | None = None  # "From -> To": the transition that takes the fitted hazard
    distribution: Literal["exponential", "weibull", "gompertz"] | None = None
    strategies: dict[str, str] = Field(default_factory=dict)  # group → strategy that takes its hazard ratio
    ranges: bool | None = None
    clock: Literal["model", "state"] | None = None  # the hazard's time: since the start, or in the from-state


class DagEstimateAnalysis(_Analysis):
    """DAG: the effect of ``treatment`` on ``outcome`` from a registered dataset."""

    kind: Literal["dag_estimate"]
    treatment: str | None = None
    outcome: str | None = None
    dataset: str | None = None
    adjust: list[str] = Field(default_factory=list)  # empty: the smallest valid set of measured factors
    columns: dict[str, str] = Field(default_factory=dict)  # factor label → dataset column, where names differ
    estimator: Literal["auto", "linear", "logistic"] | None = None
    se: Literal["hc3", "model"] | None = None  # a linear model's standard errors; None: hc3


class DagExternalEstimateAnalysis(_Analysis):
    """DAG: an effect estimate made outside Latris (IPW, g-formula, …), recorded beside Latris's own.

    Running it records the numbers given, as external and unverified; nothing is estimated.
    """

    kind: Literal["dag_external_estimate"]
    treatment: str | None = None
    outcome: str | None = None
    estimate: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    estimator: str | None = None  # e.g. "IPW", "g-formula", "AIPW"
    software: str | None = None
    measure: str | None = None
    sample_size: int | None = Field(default=None, ge=1)
    data_source: str | None = None
    adjust: list[str] = Field(default_factory=list)  # what the analyst adjusted for (checked, not trusted)
    code_ref: str | None = None
    notes: str | None = None


class FcmIndicesAnalysis(_Analysis):
    """Fuzzy cognitive map: the map's structural indices (density, hierarchy, complexity) and each factor's
    outdegree, indegree, centrality and role."""

    kind: Literal["fcm_indices"]


class FcmInferAnalysis(_Analysis):
    """Fuzzy cognitive map: each factor's activation at steady state, with ``clamp`` held (a scenario)."""

    kind: Literal["fcm_infer"]
    clamp: dict[str, float] = Field(default_factory=dict)
    initial: dict[str, float] = Field(default_factory=dict)
    transfer_function: Literal["sigmoid", "tanh", "step"] | None = None
    lambda_steepness: float | None = Field(default=None, gt=0)
    max_iterations: int | None = Field(default=None, ge=1)
    memory: bool | None = None  # add each factor's own previous activation (Stylios & Groumpos's rule)
    convergence_threshold: float | None = Field(default=None, gt=0)


class McdaAnalyseAnalysis(_Analysis):
    """MCDA: ranking and weight sensitivity."""

    kind: Literal["mcda_analyse"]


class AchAnalyseAnalysis(_Analysis):
    """ACH: competing hypotheses ranked, linchpins."""

    kind: Literal["ach_analyse"]


class DtAnalyseAnalysis(_Analysis):
    """Decision tree: best strategy, EVPI, probability thresholds."""

    kind: Literal["dt_analyse"]


class MarkovAnalyseAnalysis(_Analysis):
    """Markov cohort: costs, outcomes, incremental cost-effectiveness."""

    kind: Literal["markov_analyse"]


class GsaAnalysis(_Analysis):
    """Global sensitivity of a fault tree, bow-tie, event tree, decision tree, Markov, SD, Bayesian-network
    or equation model: Sobol indices or Morris screening over every input with a range. ``n``: Sobol base
    samples (a power of two) or Morris trajectories; ``output``: the result to headline; SD takes
    ``variable`` and ``metric``, a BN ``variable``, ``state`` and ``evidence``."""

    kind: Literal["ft_gsa", "bt_gsa", "et_gsa", "dt_gsa", "markov_gsa", "sd_gsa", "eq_gsa", "bn_gsa"]
    method: Literal["sobol", "morris"] | None = None
    n: int | None = Field(default=None, ge=4)
    seed: int | None = None
    output: str | None = None
    variable: str | None = None
    metric: str | None = None
    state: str | None = None  # BN: the state of variable whose probability is explained
    evidence: dict[str, str] = Field(default_factory=dict)  # BN: the question's observed states


class TornadoAnalysis(_Analysis):
    """One-at-a-time sensitivity (a tornado) of a fault tree, bow-tie, event tree, decision tree, Markov or
    equation model: each input with a range swung from its 5th to its 95th percentile, the rest at their points.
    ``output``: the result to headline."""

    kind: Literal["ft_tornado", "bt_tornado", "et_tornado", "dt_tornado", "eq_tornado", "markov_tornado"]
    output: str | None = None


class InfluenceAnalysis(_Analysis):
    """Influence and dependence of each factor of a causal loop diagram, causal DAG or fuzzy cognitive map,
    and its class (influential, relay, dependent, autonomous). ``power``: the power of the cross-impact
    matrix the indirect figures are read from; left out, it is raised until the ranking is stable."""

    kind: Literal["cld_influence", "dag_influence", "fcm_influence"]
    power: int | None = Field(default=None, ge=1, le=50)  # operations/influence.MAX_POWER


class NetworkAnalysis(_Analysis):
    """Network measures of a causal loop diagram, causal DAG or fuzzy cognitive map: each factor's degrees,
    betweenness, closeness, eigenvector centrality, reach and community."""

    kind: Literal["cld_network", "dag_network", "fcm_network"]


class ArgumentAnalyseAnalysis(_Analysis):
    """Argument map: whether the conclusion stands, its reasons, objections and linchpins."""

    kind: Literal["argument_analyse"]


class PsaAnalysis(_Draws):
    """Decision tree or Markov: probabilistic sensitivity analysis over every input with a range — how often
    each choice is best, the acceptability curve (Markov) and the expected value of perfect information."""

    kind: Literal["dt_psa", "markov_psa"]
    # Each 'Output < value [units]' (or >, <=, >=): the share of the runs that meet it (an option's expected
    # value; a strategy's cost or outcome; the net benefit of the best over the next).
    thresholds: list[str] = Field(default_factory=list)


class EqEvaluateAnalysis(_Analysis):
    """Equation model: every quantity at the reference values and under each scenario; ``set`` is a what-if."""

    kind: Literal["eq_evaluate"]
    scenarios: list[str] = Field(default_factory=list,
                                 description="Saved scenarios to evaluate, by name (default: all of them).")
    set: list[str] = Field(default_factory=list)


class EqSweepAnalysis(_Analysis):
    """Equation model: how ``target`` (an output) responds as ``input`` moves from ``low`` to ``high``."""

    kind: Literal["eq_sweep"]
    input: str | None = None
    target: str | None = Field(default=None, description="The output to follow (default: the first output).")
    low: float | None = None
    high: float | None = None
    steps: int | None = Field(default=None, ge=2, le=500)


class EqMonteCarloAnalysis(_Draws):
    """Equation model: the spread of the outputs given the ranges on inputs and parameters."""

    kind: Literal["eq_monte_carlo"]
    target: str | None = Field(default=None, description="The output to headline (default: the first output).")
    thresholds: list[str] = Field(default_factory=list)


SpecAnalysis = Annotated[
    SimulateAnalysis | MonteCarloAnalysis | CompareAnalysis | SensitivityAnalysis | LoopsAnalysis
    | BnQueryAnalysis | BnExplainAnalysis | BnMonteCarloAnalysis | BnCompareAnalysis | BnSensitivityAnalysis
    | TocCheckAnalysis | TocTraceAnalysis | TocImpactAnalysis | FtAnalyseAnalysis | BowtieAnalyseAnalysis
    | EtAnalyseAnalysis | RiskMonteCarloAnalysis | DagEstimateAnalysis | DagExternalEstimateAnalysis
    | FcmInferAnalysis | FcmIndicesAnalysis | McdaAnalyseAnalysis
    | SdCalibrateAnalysis | MarkovFitSurvivalAnalysis | AchAnalyseAnalysis | DtAnalyseAnalysis | MarkovAnalyseAnalysis
    | PsaAnalysis | GsaAnalysis | TornadoAnalysis | InfluenceAnalysis | NetworkAnalysis | ArgumentAnalyseAnalysis
    | EqEvaluateAnalysis | EqSweepAnalysis | EqMonteCarloAnalysis,
    Field(discriminator="kind"),
]

# Every analysis model, read from the union (the static contract) so they are listed once.
ANALYSIS_MODELS: tuple[type[_Analysis], ...] = get_args(get_args(SpecAnalysis)[0])


def analysis_model(kind: str) -> type[_Analysis]:
    """The model for one analysis kind (KeyError if there's none)."""
    for m in ANALYSIS_MODELS:
        if kind in get_args(m.model_fields["kind"].annotation):
            return m
    raise KeyError(kind)


def analysis_kinds() -> tuple[str, ...]:
    """Every analysis kind a spec can name.

    For tests (the guard that each type's kinds are entered).
    """
    return tuple(k for m in ANALYSIS_MODELS for k in get_args(m.model_fields["kind"].annotation))


def make_analysis(**fields: Any) -> SpecAnalysis:
    """An analysis of ``fields["kind"]``, validated against that kind's model."""
    return analysis_model(fields["kind"]).model_validate(fields)


class SpecCarriedResult(_Spec):
    """A recorded result a link carries as the sender's, because it can't be re-run where the link opens: it
    read a dataset, and links don't carry data. Written by ``latris link`` / ``export spec``, not by hand.

    The payload names factors and links by label (``{{node:Label}}``, ``{{link:From -> To}}``); the build maps
    them to this project's ids. The report shows it as computed by the sender, with the datasets it read.
    """

    kind: str  # the result kind, e.g. "dag-estimate"
    model_type: str
    key: str  # which runs count as the same analysis
    summary: str = ""
    purpose: str = "other"
    algorithm: str = ""
    library_version: str = ""
    datasets: list[dict[str, str]] = Field(default_factory=list)  # each dataset it read: name, fingerprint
    payload: dict[str, Any]


class BuildSpec(_Spec):
    """Everything ``latris build`` adds, applied as one commit."""

    # The type the spec's outcome, findings and interpretation are read by; default: the project's first
    # selected type. With neither, the spec builds a model map alone (factors, links, sources).
    model_type: str | None = None
    # The model the spec was written from, as a reader would name it ("Volunteer retention"): where the
    # checks it carries were made. Written by an export; a spec written by hand has none.
    made_in: str | None = None
    # The origin of whatever in the spec states none of its own; ``origins`` lists the roles, gates,
    # settings, descriptions and polarities that differ from it.
    # Written by an export; without it, the build's: a person's work, or an AI's proposal.
    origin: ProvenanceOrigin | None = None
    # The person who attached the citations that name nobody, in the model the spec was written from.
    by: str | None = None
    context: SpecContext | None = None
    outcome: str | None = None  # factor the model explains (gets the outcome role)
    factors: list[SpecFactor] = Field(default_factory=list)
    links: list[SpecLink] = Field(default_factory=list)
    sources: list[SpecSource] = Field(default_factory=list)
    assumptions: list[str | SpecAssumption] = Field(default_factory=list)
    questions: list[str | SpecQuestion] = Field(default_factory=list)
    findings: list[SpecFinding] = Field(default_factory=list)
    challenges: list[SpecChallenge] = Field(default_factory=list)
    decisions: list[SpecDecision] = Field(default_factory=list)
    signoffs: list[SpecSignoff] = Field(default_factory=list)
    origins: list[SpecOrigin] = Field(default_factory=list)
    interpretation: list[SpecInterpretation] = Field(default_factory=list)
    fcm: SpecFcm | None = None  # Fuzzy cognitive map: the inference settings it runs with
    sd: SpecSD | None = None  # System Dynamics roles, values, equations, tables, uncertainty, scenarios
    bn: SpecBN | None = None  # Bayesian network states and probability tables
    toc: SpecToC | None = None  # Theory of Change levels (input … impact)
    ft: SpecFT | None = None  # Fault tree events, gates and probabilities
    bowtie: SpecBowTie | None = None  # Bow-tie elements, barriers and threat frequencies
    event_tree: SpecEventTree | None = None  # Event tree elements, order, sequences, probabilities
    mcda: SpecMCDA | None = None  # MCDA options, criteria and scores
    ach: SpecACH | None = None  # ACH hypotheses, evidence items and ratings
    argument_map: SpecArgumentMap | None = None  # argument map: conclusion, claims, links, assessments
    decision_tree: SpecDT | None = None  # Decision tree nodes, branches, payoffs, uncertainties
    markov: SpecMarkov | None = None  # Markov states, strategies, transitions, rewards, start, settings
    equation_model: SpecEquationModel | None = None  # equation model: values, formulas, uncertainty, scenarios
    thresholds: list[SpecThreshold] = Field(default_factory=list)  # the numbers the decision turns on
    tests: list[SpecTest] = Field(default_factory=list)  # tests of the model: recorded, then run
    analyses: list[SpecAnalysis] = Field(default_factory=list)  # run and recorded after building
    # results that read a dataset: carried as the sender's, recorded after the analyses
    carried_results: list[SpecCarriedResult] = Field(default_factory=list)
