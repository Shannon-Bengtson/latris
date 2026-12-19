"""Checkpoints — where an AI building a model stops and asks the person.

Six checkpoints, one closing each stage from Frame to Interpret (``schema/workflow.py``):

- ``framing`` — the decision the model informs, who reads it, what the person expects the answer to be,
  and whether there is a number the decision turns on (a decision threshold);
- ``structure`` — once the map is connected: what's missing, which factors they can change, the
  least-supported link;
- ``values`` — once values are set: the few estimates the answer is most sensitive to;
- ``surprise`` — once a result is in: does it match what the person expected?
- ``testing`` — once the model has tests: what failed (fix it, or accept it and why), and whether the
  tests the AI wrote say what the model must do;
- ``audience`` — before the report is written: the right reader, and what they'll push on.

The stage gates (``operations/gates``) check structure; checkpoints check that the person has had a
say. They never refuse anything: an open checkpoint is advice an agent shows the person, closed by
recording their answers (``record_input``), an explicit skip (``skip_checkpoint``), or the person asking
the agent to just build (``set_pace``). Questions come from the model itself — named factors, links and
values — because an agent skips generic questions it thinks it can guess.

Checkpoints apply to AI-built models only: when most factors were added by a person, none opens.
Reads never write. See ``docs/engineering/AI_LAYER.md → "Checkpoints: asking the person"``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import ConfigDict, with_config

from latris.operations._actor import author as _author
from latris.operations.commit import RECORDED_BY_AGENT_ENV, auto_commit
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model, load_model_or_default
from latris.schema import (
    CHECKPOINT_ORDER,
    CheckpointId,
    PersonInput,
    PersonInputLog,
    ProjectFoundation,
    Substrate,
    new_id,
)
from latris.schema import workflow as wf
from latris.schema.person_input import Pace

MAX_QUESTIONS = 3
GSA_SHARE = 0.05  # a total Sobol index (or share of the top Morris μ*) under this isn't worth a question
DRIVER_RHO = 0.3  # nor a rank correlation with the result weaker than this
_MIN_AI_FACTORS = 3  # the structure checkpoint waits for a map worth showing
_STALE_GROWTH = 0.5  # a reviewed structure reopens when AI factors grow by half again (and by ≥3)

# The workflow stage each checkpoint closes (``schema/workflow.py``; checkpoints are in its AI assistance track).
CLOSES: dict[str, str] = {
    "framing": "frame",
    "structure": "build",
    "values": "formalise",
    "surprise": "analyse",
    "testing": "test",
    "audience": "interpret",
}


def _boundary(stage_id: str) -> str:
    """"Frame → Build": the stage a checkpoint closes and the one after it, named from the registry."""
    ids = wf.STAGE_IDS
    return f"{wf.stage(stage_id).name} → {wf.stage(ids[ids.index(stage_id) + 1]).name}"


PHASE: dict[str, str] = {cid: _boundary(stage_id) for cid, stage_id in CLOSES.items()}

WHY: dict[str, str] = {
    "framing": "Only the person knows the decision this informs and what they expect; the report opens with it "
               "and compares their expectation with the model's answer.",
    "structure": "A map built without the person is a literature summary. They know what's missing, and which "
                 "factors they can actually change.",
    "values": "These estimates drive the answer. A number the person has checked is worth more than one the AI "
              "chose.",
    "surprise": "Where the model and the person disagree is where one of them learns something; the answer "
                "feeds the interpretation's confidence and open questions.",
    "testing": "A test the AI wrote and ran by itself shows little: only the person can say what the model must "
               "do, and only they can accept a failure.",
    "audience": "The interpretation is written for one reader; getting them wrong wastes the writing.",
}

State = Literal["open", "answered", "skipped", "not_reached", "not_needed", "not_asked"]


@with_config(ConfigDict(json_schema_serialization_defaults_required=True))  # every field is sent
@dataclass(frozen=True)
class Checkpoint:
    """An open checkpoint: what to ask the person now."""

    id: CheckpointId
    phase: str
    why: str
    questions: list[str]
    before_asking: str | None = None  # a step to take first (e.g. run a sensitivity analysis)
    covers: list[str] = field(default_factory=list)
    then: str | None = None  # what to do with the answers, besides recording them
    how: str = (
        "Ask the person these in one message and end your turn. Record their answers, in their words, with "
        "`latris checkpoint record`. If they'd rather you carry on without them, skip it with "
        "`latris checkpoint skip` (say why), or `latris checkpoint pace just-build` for the rest of the model."
    )


@with_config(ConfigDict(json_schema_serialization_defaults_required=True))  # every field is sent
@dataclass(frozen=True)
class CheckpointStatus:
    """Where one checkpoint stands."""

    id: CheckpointId
    phase: str
    state: State
    entry: PersonInput | None = None  # the latest record, when answered or skipped


@dataclass(frozen=True)
class CheckpointReport:
    pace: Pace
    open: Checkpoint | None
    checkpoints: list[CheckpointStatus]


# ── Reading the model ─────────────────────────────────────────────────────


@dataclass
class _Model:
    paths: Any
    foundation: ProjectFoundation
    substrate: Substrate
    log: PersonInputLog
    labels: dict[str, str]
    ai_entities: list[str]
    ai_built: bool

    def latest(self, checkpoint: str) -> PersonInput | None:
        for e in reversed(self.log.entries):
            if e.checkpoint == checkpoint:
                return e
        return None


def _load(root: Path | None) -> _Model:
    paths = require_project(root)
    foundation = load_model(ProjectFoundation, paths.project_yaml)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    log = load_model_or_default(PersonInputLog, paths.person_input_yaml)
    ai = [e.id for e in substrate.entities if e.origin == "ai-proposed"]
    # Built by an AI: no factors yet (nothing a person did to respect), or most of them AI-proposed.
    ai_built = not substrate.entities or len(ai) * 2 >= len(substrate.entities)
    return _Model(
        paths=paths,
        foundation=foundation,
        substrate=substrate,
        log=log,
        labels={e.id: e.label for e in substrate.entities},
        ai_entities=ai,
        ai_built=ai_built,
    )


def _quoted(text: str, limit: int = 240) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _listing(labels: list[str]) -> str:
    quoted = [f"'{x}'" for x in labels]
    if len(quoted) <= 1:
        return "".join(quoted)
    return ", ".join(quoted[:-1]) + " and " + quoted[-1]


def _outcomes(m: _Model) -> list[str]:
    from latris.operations import formalisms

    ids: set[str] = set()
    for t in m.foundation.selected_model_types:  # no type chosen: a model map, with no outcome marked yet
        f = formalisms.get(t)
        if f is not None:
            try:
                ids |= f.outcome_ids(m.paths)
            except (OSError, ValueError):
                continue
    return [i for i in ids if i in m.labels]


def _results(m: _Model) -> list[Any]:
    """Recorded analysis runs the report shows, newest first."""
    from latris.operations.analysis_results import list_results

    return [run for run, hidden, _stale in list_results(root=m.paths.root) if not hidden]


def _findings(m: _Model) -> list[Any]:
    from latris.operations.findings import iter_findings

    return list(iter_findings(root=m.paths.root))


# ── The six checkpoints ───────────────────────────────────────────────────
# Each returns None when it isn't reached yet, else the Checkpoint to ask (its questions built from the model).


THRESHOLD_QUESTION = "Is there a number this decision turns on?"


def _framing(m: _Model) -> Checkpoint | None:
    f = m.foundation
    missing = []
    if not f.background.strip():
        missing.append("What's happening, and what decision will this model inform?")
    if not f.audience.strip():
        missing.append("Who will read the result — a board, a funder, your team?")
    if not f.predictions.strip():
        question = (f.statement or "the question").strip().rstrip("?")
        missing.append(f"Before I build: what do you expect the answer to '{_quoted(question, 120)}' to be?")
    if not f.decision_thresholds:
        missing.append(THRESHOLD_QUESTION)
    if not missing:
        return None  # all four on record: nothing left to frame
    # Every one of these is asked once, here: the cap that keeps a later checkpoint short would drop the last.
    return Checkpoint("framing", PHASE["framing"], WHY["framing"], missing,
                      then="Put the answers in the project too (`latris project set background|audience|predictions "
                           "\"...\"`) — the report opens with them. Once the model runs, what they expect can be "
                           "a test of it (`latris test add`). A number the decision turns on is recorded as a "
                           "threshold once the factor it is about is on the map (`latris threshold add <factor> "
                           "above|below <value>`), with where it comes from (a source, an assumption or a "
                           "decision about it).")


def _structure(m: _Model) -> Checkpoint | None:
    from latris.operations import gates

    if len(m.ai_entities) < _MIN_AI_FACTORS:
        return None
    if gates.gate("formalise", root=m.paths.root).light != "green":
        return None
    edges = [e for e in m.substrate.edges if e.from_id in m.labels and e.to_id in m.labels]
    degree: dict[str, int] = {i: 0 for i in m.labels}
    for e in edges:
        degree[e.from_id] += 1
        degree[e.to_id] += 1
    outcomes = _outcomes(m)
    top = sorted(m.labels, key=lambda i: (-degree[i], m.labels[i]))[:6]
    around = f" around {_listing([m.labels[o] for o in outcomes])}" if outcomes else ""
    questions = [
        f"I've mapped {len(m.labels)} factors and {len(edges)} links{around}, mainly "
        f"{_listing([m.labels[i] for i in top])}. Is anything important missing, or anything here that "
        "shouldn't be?"
    ]
    drivers = sorted({e.from_id for e in edges if e.to_id in outcomes and e.from_id not in outcomes},
                     key=lambda i: (-degree[i], m.labels[i]))[:5]
    if drivers:
        questions.append(f"Which of {_listing([m.labels[i] for i in drivers])} can you actually change or "
                         "influence?")
    elif not outcomes:
        questions.append("Which factor is the outcome you care about, and which can you change or influence?")
    weak = _weakest_link(m, edges)
    if weak:
        questions.append(weak)
    return Checkpoint("structure", PHASE["structure"], WHY["structure"], questions[:MAX_QUESTIONS],
                      covers=sorted(m.ai_entities),
                      then="Change the map as they say: add what's missing, remove what isn't so, and log a "
                           "decision (`latris decision add`) for anything you keep that they doubted.")


def _weakest_link(m: _Model, edges: list[Any]) -> str | None:
    from latris.schema import ConfidenceSet, EvidenceLog

    paths = m.paths
    evidence = load_model_or_default(EvidenceLog, paths.evidence_yaml).entries
    sourced = {e.target_id for e in evidence if e.stance == "for"}
    confidence = {c.target_id: c.value for c in load_model_or_default(ConfidenceSet, paths.confidence_yaml).entries}
    from latris.operations import formalisms

    polarity = {p.target_id: p.value for p in formalisms.link_values(paths, "polarity").entries}
    rank = {"low": 0, "medium": 1, "high": 2}
    causal = [e for e in edges if e.origin == "ai-proposed"]
    if not causal:
        return None
    weakest = min(causal, key=lambda e: (e.id in sourced, rank.get(confidence.get(e.id, ""), 1),
                                         m.labels[e.from_id], m.labels[e.to_id]))
    a, b = m.labels[weakest.from_id], m.labels[weakest.to_id]
    sign = polarity.get(weakest.id)
    reading = {"+": f" (more {a}, more {b})", "-": f" (more {a}, less {b})"}.get(str(sign), "")
    support = "it has no source yet" if weakest.id not in sourced else "it's the link I'm least sure of"
    return f"Is '{a} → {b}'{reading} right? {support[0].upper()}{support[1:]}."


def _quantified(m: _Model) -> list[Any]:
    """The model's types that aren't the causal map itself — the selected ones, or any registered one when
    nothing is selected (values can be set before a type is chosen)."""
    from latris.operations import formalisms

    chosen = [formalisms.get(t) for t in m.foundation.selected_model_types] or formalisms.all_formalisms()
    return [f for f in chosen if f is not None and not f.whole_map]


def _values_set(m: _Model) -> bool:
    """Some type has values set (rates, probabilities, scores)."""
    for f in _quantified(m):
        if f.spec_export is None:
            continue
        try:
            if f.spec_export(m.paths, m.labels):
                return True
        except (OSError, ValueError, KeyError):
            continue
    return False


def sensitivity_tools(model_type: str) -> list[str]:
    """The chat tools of a model type's sensitivity analyses: every result kind it records (its own and the
    layered ones, such as global sensitivity) in the Analyse stage's sensitivity step (``schema/workflow.py``)."""
    from latris.operations import formalisms

    return [rk.tool.name for rk in formalisms.results_of(model_type, "analyse.sensitivity") if rk.tool is not None]


def _sensitivity_tools(m: _Model) -> list[str]:
    tools = []
    for f in _quantified(m):
        try:
            if not (f.spec_export and f.spec_export(m.paths, m.labels)):
                continue
        except (OSError, ValueError, KeyError):
            continue
        tools.extend(sensitivity_tools(f.model_type))
    return tools


def _values(m: _Model) -> Checkpoint | None:
    if not _values_set(m):
        return None
    from latris.operations.analysis_results import load_payload

    # Every recorded sensitivity result, newest first, until there is enough to ask: the newest may be one
    # that ranks nothing a person could check (a comparison of options), with a tornado further back.
    asked: dict[str, str] = {}  # what each question is about → the question: one per value, however often ranked
    for run in _results(m):
        if run.purpose != "sensitivity-analysis":
            continue
        for subject, question in _value_rows(load_payload(run, root=m.paths.root) or {}):
            asked.setdefault(subject, question)
        if len(asked) >= MAX_QUESTIONS:
            break
    questions = list(asked.values())
    expectation = _expectation(m)
    then = _VALUES_THEN + (_EXPECTATION_THEN if expectation else "")
    if questions:
        if expectation:
            questions = [*questions[:MAX_QUESTIONS - 1], expectation]
        return Checkpoint("values", PHASE["values"], WHY["values"], questions[:MAX_QUESTIONS], then=then)
    tools = _sensitivity_tools(m)
    first = (
        f"Run its sensitivity analysis ({' or '.join(sorted(set(tools)))}) to find the values that move the "
        "answer most, then ask about the 2–3 of those you estimated yourself."
        if tools else
        "Pick the 2–3 values that most decide the answer and that you estimated yourself, and ask about those."
    )
    return Checkpoint(
        "values", PHASE["values"], WHY["values"],
        ["Which of the values I've set do you know better than my estimates — a rate, a probability, a cost or "
         "a weight? (I'll name the ones that matter most.)", *([expectation] if expectation else [])],
        before_asking=first,
        then=then,
    )


_VALUES_THEN = ("Set each value the person gives you, and add an assumption (`latris assumption add`) for any they "
                "couldn't — so the report shows which numbers are still estimates.")
_EXPECTATION_THEN = (" Record what they say the model must do as a test, with their reason (`latris test add`), "
                     "before you show them a result.")


def _can_be_tested(m: _Model) -> bool:
    """Some model type here can have behaviour tests (it computes outputs from inputs)."""
    return any(f.predictor for f in _quantified(m) if f.model_type in m.foundation.selected_model_types)


def _tests(m: _Model) -> list[Any]:
    from latris.operations import model_tests

    return model_tests.standings(root=m.paths.root)


def _expectation(m: _Model) -> str | None:
    """A question that asks for a test, when the model can have one and has none: what a person expects is
    worth most stated before they have seen a result."""
    if not _can_be_tested(m) or _tests(m):
        return None
    outcomes = sorted(m.labels[i] for i in _outcomes(m))
    what = f"'{outcomes[0]}'" if outcomes else "the result"
    return (f"If the model is right, what must {what} do? For example, rise or fall when something you know well "
            "changes, or stay within a range you'd believe.")


def _value_questions(payload: dict[str, Any]) -> list[str]:
    return [q for _, q in _value_rows(payload)]


def _value_rows(payload: dict[str, Any]) -> list[tuple[str, str]]:
    """(what it is about, the question) for each estimate a recorded sensitivity result ranks highest
    (unchecked ones only).

    Reads the payload shapes sensitivity results have: rows of values swung low/high (``parameters``),
    probability-table cells (``findings``), a global sensitivity analysis's ranked inputs (``outputs`` →
    ``indices``) and a probabilistic analysis's drivers (``drivers``). Rows that don't say whether the value
    has been checked (``weak``) can't form a question and are skipped.
    """
    out: list[tuple[str, str]] = []
    for row in payload.get("parameters") or []:
        if row.get("swing") in (None, 0) or not row.get("weak"):
            continue
        units = f" {row['units']}" if row.get("units") else ""
        out.append((_subject(row.get("label")),
                    f"'{row.get('label')}' is {row.get('baseline_value')}{units} — my estimate, and one of the "
                    "values the result moves with most. Is that right, or what would you put?"))
    labels = payload.get("labels") or {}
    for cell in payload.get("findings") or []:
        if not cell.get("weak") or not cell.get("influence"):
            continue
        node = labels.get(cell.get("node_id"), cell.get("node_id"))
        given = ", ".join(f"{labels.get(k, k)} = {v}" for k, v in (cell.get("parent_states") or {}).items())
        prob = cell.get("baseline_prob")
        pct = f"{prob:.0%}" if isinstance(prob, int | float) else str(prob)
        question = (f"The chance of '{node} = {cell.get('state')}'{' when ' + given if given else ''} is {pct} — "
                    "my estimate, and the answer is among the most sensitive to it. Does that sound right?")
        out.append((question, question))
    outputs = payload.get("outputs") or []
    main = next((o for o in outputs if isinstance(o, dict) and o.get("output") == payload.get("primary")), None)
    ranked = (main or {}).get("indices") or []
    top = max((r.get("mu_star") or 0 for r in ranked), default=0)  # Morris: μ* is in the result's units
    for row in ranked:
        share = row.get("ST") if "ST" in row else (row.get("mu_star") or 0) / top if top else None
        if not row.get("weak") or share is None or share < GSA_SHARE:
            continue
        out.append((_subject(row.get("input")),
                    _range_question(row, "one of the inputs most of the spread in the result comes from")))
    drivers = [d for d in payload.get("drivers") or [] if isinstance(d, dict) and d.get("weak")
               and abs(d.get("spearman") or 0) >= DRIVER_RHO]
    for row in sorted(drivers, key=lambda d: -abs(d["spearman"])):
        out.append((_subject(row.get("input")),
                    _range_question(row, "one of the inputs the result moves with most")))
    return out


def _subject(label: Any) -> str:
    return str(label).casefold()


def _range_question(row: dict[str, Any], why: str) -> str:
    """A question about an input a result ranks by the range it was given (its point value and 5th–95th)."""
    point, lo, hi = row.get("point"), row.get("p5"), row.get("p95")
    if point is None:  # a set of probabilities: no single number to quote
        return (f"'{row.get('input')}' is {why}, and how well I've said it is known is my estimate. Are those "
                "probabilities right, or what would you put?")
    spread = f" (I've let it range {lo:.3g} to {hi:.3g})" if lo is not None and hi is not None else ""
    return (f"'{row.get('input')}' is {point:.3g}{spread} — my estimate, and {why}. Is that right, or what "
            "would you put?")


def _surprise(m: _Model) -> Checkpoint | None:
    expected = m.foundation.predictions.strip()
    if not expected:
        return None
    headline = next((r.output_summary for r in _results(m) if r.output_summary.strip()), "")
    if not headline:
        headline = next((f.statement for f in _findings(m) if getattr(f, "statement", "").strip()), "")
    if not headline:
        return None
    return Checkpoint(
        "surprise", PHASE["surprise"], WHY["surprise"],
        [f"You expected: “{_quoted(expected)}”. So far the model says: {_quoted(headline)}. Does that match what "
         "you see? If not, what's different?"],
        then="Carry what they say into the interpretation — its confidence and open questions "
             "(`latris interpret set-prose`).",
    )


def _testing(m: _Model) -> Checkpoint | None:
    """Reached once the model has tests: what failed and nobody has accepted, and the tests an AI wrote that
    nobody has confirmed. With every test passing and confirmed there is nothing to ask."""
    found = _tests(m)
    failed = [s for s in found if s.state == "failed"]
    unconfirmed = [s for s in found if s.confirmed == "never"]
    questions = [
        f"The test “{_quoted(s.test.statement, 120)}” failed. {_quoted(s.run.detail if s.run else '', 160)} Is the "
        "model wrong, or do you accept this as it is? If you accept it, why?"
        for s in failed[:MAX_QUESTIONS - 1]
    ]
    if len(failed) > MAX_QUESTIONS - 1:
        questions[-1] += f" ({len(failed) - len(questions)} more failed: `latris test list`.)"
    if unconfirmed:
        named = _listing([_quoted(s.test.statement, 100) for s in unconfirmed[:3]])
        more = f" and {len(unconfirmed) - 3} more" if len(unconfirmed) > 3 else ""
        questions.append(f"I wrote {'these tests' if len(unconfirmed) > 1 else 'this test'} of the model, and nobody "
                         f"has confirmed {'them' if len(unconfirmed) > 1 else 'it'}: {named}{more}. Is each one "
                         "something the model must do? Which would you change or drop?")
    if not questions:
        return None
    return Checkpoint(
        "testing", PHASE["testing"], WHY["testing"], questions[:MAX_QUESTIONS],
        covers=[s.test.id for s in [*failed, *unconfirmed]],
        then="For a failure they don't accept, change the model and run the tests again (`latris test run`). For one "
             "they accept, record it with their reason (`latris test waive <id> --rationale \"...\" "
             "--confirmed-by-person`). Confirm the tests they agree with (`latris test confirm <id> "
             "--confirmed-by-person`); change (`latris test edit`) or retire the others.",
    )


def _audience(m: _Model) -> Checkpoint | None:
    if not (_results(m) or _findings(m)):
        return None
    reader = m.foundation.audience.strip()
    who = f"'{_quoted(reader, 120)}'" if reader else "a reader you haven't named yet"
    return Checkpoint(
        "audience", PHASE["audience"], WHY["audience"],
        [f"I'm about to write the report for {who}. Is that the right reader, and what will they push back on "
         "or need to see?"],
    )


_BUILDERS = {
    "framing": _framing,
    "structure": _structure,
    "values": _values,
    "surprise": _surprise,
    "testing": _testing,
    "audience": _audience,
}


def _stale(entry: PersonInput, m: _Model) -> bool:
    """An answered structure review covers the map it saw; it reopens once the AI has grown that map a lot.
    An answered testing review covers the failures and proposed tests it saw; it reopens for one it didn't."""
    if entry.checkpoint == "testing" and entry.outcome == "answered":
        now = _testing(m)
        return now is not None and bool(set(now.covers) - set(entry.covers))
    if entry.checkpoint != "structure" or entry.outcome != "answered" or not entry.covers:
        return False
    new = set(m.ai_entities) - set(entry.covers)
    return len(new) >= max(3, _STALE_GROWTH * len(entry.covers))


def _status(cid: CheckpointId, m: _Model) -> tuple[CheckpointStatus, Checkpoint | None]:
    entry = m.latest(cid)
    if entry is not None and not _stale(entry, m):
        return CheckpointStatus(cid, PHASE[cid], entry.outcome, entry), None
    if not m.ai_built:
        return CheckpointStatus(cid, PHASE[cid], "not_needed"), None
    checkpoint = _BUILDERS[cid](m)
    if checkpoint is None:
        return CheckpointStatus(cid, PHASE[cid], "not_reached" if cid != "framing" else "not_needed"), None
    if m.log.pace == "just_build":
        return CheckpointStatus(cid, PHASE[cid], "not_asked"), None
    return CheckpointStatus(cid, PHASE[cid], "open"), checkpoint


def checkpoint_report(*, root: Path | None = None) -> CheckpointReport:
    """Every checkpoint's state, and the one to ask now (the first open one in phase order)."""
    m = _load(root)
    statuses: list[CheckpointStatus] = []
    first: Checkpoint | None = None
    for cid in CHECKPOINT_ORDER:
        status, checkpoint = _status(cid, m)
        statuses.append(status)
        if first is None and checkpoint is not None:
            first = checkpoint
    return CheckpointReport(pace=m.log.pace, open=first, checkpoints=statuses)


def open_checkpoint(*, root: Path | None = None) -> Checkpoint | None:
    """The checkpoint to ask the person about now, or None."""
    return checkpoint_report(root=root).open


def open_for_agent(agent: str | None, *, root: Path | None = None) -> Checkpoint | None:
    """The open checkpoint, when an AI agent is acting (a person at a terminal, or in the app, isn't nagged);
    None when there's none, or it can't be worked out."""
    if agent is None:
        return None
    try:
        return open_checkpoint(root=root)
    except (OSError, ValueError, LookupError):
        return None


# ── Recording ─────────────────────────────────────────────────────────────


def _record(entry_kwargs: dict[str, Any], subject: str, m: _Model, via: str | None) -> tuple[PersonInput, str]:
    entry = PersonInput(
        id=new_id("person-input"),
        agent=(via or "").strip() or os.environ.get(RECORDED_BY_AGENT_ENV) or None,
        author=_author(m.paths.root),
        **entry_kwargs,
    )
    m.log.entries.append(entry)
    dump_model(m.log, m.paths.person_input_yaml)
    sha = auto_commit(m.paths.root, subject=subject, body=f"id: {entry.id}", paths=[m.paths.person_input_yaml])
    return entry, sha


def _current_questions(cid: CheckpointId, m: _Model) -> tuple[list[str], list[str]]:
    checkpoint = _BUILDERS[cid](m) if m.ai_built else None
    return (checkpoint.questions, checkpoint.covers) if checkpoint else ([], [])


def record_input(
    checkpoint: CheckpointId,
    answers: str,
    *,
    questions: list[str] | None = None,
    via: str | None = None,
    root: Path | None = None,
) -> tuple[PersonInput, str]:
    """Record the person's answers at a checkpoint, in their words. ``questions`` defaults to what the
    checkpoint asks now; ``via`` names how they were relayed (default: the agent driving the CLI, if any)."""
    if checkpoint not in CHECKPOINT_ORDER:
        raise ValueError(f"checkpoint must be one of {', '.join(CHECKPOINT_ORDER)}")
    if not answers.strip():
        raise ValueError("Give the person's answers, in their words.")
    m = _load(root)
    asked, covers = _current_questions(checkpoint, m)
    return _record(
        {"checkpoint": checkpoint, "outcome": "answered", "questions": questions or asked,
         "answers": answers.strip(), "covers": covers},
        f"Person input at {checkpoint}: {_quoted(answers, 60)}",
        m,
        via,
    )


def skip_checkpoint(
    checkpoint: CheckpointId, reason: str, *, via: str | None = None, root: Path | None = None
) -> tuple[PersonInput, str]:
    """Carry on past a checkpoint without the person; the report shows it was skipped, and why."""
    if checkpoint not in CHECKPOINT_ORDER:
        raise ValueError(f"checkpoint must be one of {', '.join(CHECKPOINT_ORDER)}")
    if not reason.strip():
        raise ValueError("Say why the checkpoint is skipped (e.g. 'the person asked me to just build').")
    m = _load(root)
    asked, covers = _current_questions(checkpoint, m)
    return _record(
        {"checkpoint": checkpoint, "outcome": "skipped", "questions": asked, "rationale": reason.strip(),
         "covers": covers},
        f"Skipped checkpoint {checkpoint}: {_quoted(reason, 60)}",
        m,
        via,
    )


def set_pace(pace: Pace, *, root: Path | None = None) -> tuple[PersonInputLog, str]:
    """``just_build``: the person asked the agent to carry on without them — no checkpoint opens again, and
    the report says which were never asked. ``ask``: checkpoints open again."""
    if pace not in ("ask", "just_build"):
        raise ValueError("pace must be 'ask' or 'just_build'")
    m = _load(root)
    m.log.pace = pace
    dump_model(m.log, m.paths.person_input_yaml)
    subject = ("Person asked to just build: checkpoints off" if pace == "just_build"
               else "Checkpoints back on: ask the person")
    sha = auto_commit(m.paths.root, subject=subject, paths=[m.paths.person_input_yaml])
    return m.log, sha
