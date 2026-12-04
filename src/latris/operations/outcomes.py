"""Tests against outcomes: claims about the world written down before the outcome is known, the outcome
recorded when it arrives, and the score.

The register is the prediction log (``provenance/predictions.yaml``; ``operations/provenance.add_prediction``
writes an entry). This module says what a claim holds in numbers, records an outcome and scores the
register: a claimed interval either held the observed value or did not, a claimed value missed by so
much, and the probability claims that have resolved give a Brier score. Latris computes the score and
never says whether it is good enough. Design: ``docs/engineering/MODEL_TESTING.md`` → "Tests against
outcomes".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from latris.operations import _actor
from latris.operations._units import with_units
from latris.operations.commit import auto_commit
from latris.operations.errors import NotFoundError
from latris.operations.test_kinds.behaviour import number
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model_or_default
from latris.schema.common import now_utc
from latris.schema.ids import id_timestamp
from latris.schema.model_tests import Observation
from latris.schema.provenance import Prediction, PredictionLog

RESOLUTIONS = ("confirmed", "refuted", "superseded")
_MIN_PREFIX = 4


def load(paths: ProjectPaths) -> list[Prediction]:
    return load_model_or_default(PredictionLog, paths.predictions_yaml).entries


def _find(ref: str, entries: list[Prediction]) -> Prediction:
    ref = (ref or "").strip()
    found = [p for p in entries if p.id == ref] or [
        p for p in entries
        if ("_" in ref or len(ref) >= _MIN_PREFIX) and (p.id.startswith(ref) or p.id.partition("_")[2].startswith(ref))
    ]
    if len(found) == 1:
        return found[0]
    if found:
        raise ValueError(f"{ref!r} could be any of: {', '.join(p.id for p in found)}")
    raise NotFoundError(f"no claim's ID starts with {ref!r} (`latris prediction list` shows them)")


# ── writing a claim down ─────────────────────────────────────────────


def _day(given: date | str | None) -> date | None:
    if given is None or isinstance(given, date):
        return given
    try:
        return date.fromisoformat(str(given).strip())
    except ValueError as exc:
        raise ValueError(f"a due date is written YYYY-MM-DD, got {given!r}") from exc


def add_prediction(
    statement: str,
    horizon: str,
    *,
    observe: dict[str, Any] | None = None,
    value: float | None = None,
    low: float | None = None,
    high: float | None = None,
    units: str | None = None,
    probability: float | None = None,
    due: date | str | None = None,
    model_type: str | None = None,
    root: Path | None = None,
) -> tuple[Prediction, str]:
    """Write a claim down. ``observe`` names the model output it concerns as a test's ``observe`` does
    (``{target, cell, metric, state}``); the claim itself is a ``value``, an interval (``low``, ``high``;
    one end is enough) or the ``probability`` that the statement comes true. All of that is optional: a
    statement and a horizon are a claim, resolved by hand and not scored."""
    from latris.operations import provenance

    paths = require_project(root)
    claim: dict[str, Any] = {"value": value, "low": low, "high": high, "probability": probability, "due": _day(due),
                             "units": (units or "").strip() or None}
    if observe:
        from latris.operations import model_tests
        from latris.operations.project import active_model_type

        model_type = active_model_type(model_type, root=paths.root)
        out = model_tests._candidate(paths, model_type, observe, output=True)
        if probability is not None:
            raise ValueError("a claim about an output says its value or an interval; a probability is for a "
                             "statement that comes true or does not")
        claim["observe"] = Observation(target_id=out.target_id, cell=out.cell,
                                     metric=observe.get("metric") or ("final" if out.needs_metric else None),
                                     state=observe.get("state") or None)
        claim["units"] = claim["units"] or out.units or None
        said = _model_says(paths, model_type, claim["observe"])
        if said is not None:
            claim["model_said"], claim["model_said_units"] = said
    return provenance.add_prediction(statement, horizon, claim={k: v for k, v in claim.items() if v is not None},
                                     root=paths.root)


def _model_says(paths: ProjectPaths, model_type: str, observe: Observation) -> tuple[float, str | None] | None:
    """What the model gives for an output now, in its own units. None when it can't be read: the model
    doesn't run, or the output is not one number."""
    from latris.operations._actor import author
    from latris.operations.test_kinds.behaviour import _Reader
    from latris.schema.model_tests import Criterion, ModelTest

    try:
        asked = ModelTest(id="unsaved", model_type=model_type, kind="magnitude", statement="-", observe=observe,
                          criterion=Criterion(), author=author(paths.root))
        reader = _Reader(asked, paths)
        value = reader.read(changed=False)
    except Exception:  # noqa: BLE001 - best effort: a claim is still a claim when the model can't be read
        return None
    return (value, reader.units) if isinstance(value, int | float) else None


def _said_then(p: Prediction) -> str:
    if p.model_said is None:
        return ""
    return f"the model said {with_units(number(p.model_said), p.model_said_units or '')} when this was written"


# ── recording the outcome ────────────────────────────────────────────


def _held(p: Prediction, observed: float) -> bool | None:
    """Whether the observed value is inside the claimed interval; None when no interval was claimed."""
    if p.low is None and p.high is None:
        return None
    return (p.low is None or observed >= p.low) and (p.high is None or observed <= p.high)


def resolve_prediction(
    ref: str,
    *,
    resolution: str | None = None,
    observed: float | None = None,
    notes: str | None = None,
    again: bool = False,
    root: Path | None = None,
) -> tuple[Prediction, str]:
    """Record what happened. A claimed interval is resolved by the ``observed`` value: inside it the claim
    is confirmed, outside it refuted. Any other claim is resolved by hand (``resolution``: confirmed,
    refuted, or superseded when the claim no longer applies); a probability claim is confirmed when the
    statement came true. ``again``: replace an outcome already recorded."""
    paths = require_project(root)
    log = load_model_or_default(PredictionLog, paths.predictions_yaml)
    p = _find(ref, log.entries)
    if p.resolution != "pending" and not again:
        raise ValueError(f"this claim was already resolved as {p.resolution}; to replace that, say so "
                         "(`--again`)")
    resolution = (resolution or "").strip().lower() or None
    if resolution is not None and resolution not in RESOLUTIONS:
        raise ValueError(f"an outcome is one of: {', '.join(RESOLUTIONS)}")
    if observed is not None and p.probability is not None:
        raise ValueError("this claim is a probability that the statement comes true: say whether it did "
                         "(confirmed or refuted), not a value")
    if resolution != "superseded" and observed is not None:
        held = _held(p, observed)
        if held is not None:
            computed = "confirmed" if held else "refuted"
            if resolution not in (None, computed):
                raise ValueError(f"{number(observed)} is {'inside' if held else 'outside'} the interval "
                                 f"claimed, so the claim is {computed}")
            resolution = computed
    if resolution is None:
        raise ValueError("say what happened: the observed value (for a claimed interval), or confirmed, "
                         "refuted or superseded")
    notes = (notes or "").strip() or None
    if resolution == "superseded" and notes is None:
        raise ValueError("a superseded claim says why it no longer applies (notes)")
    p.resolution, p.observed, p.resolution_notes = resolution, observed, notes  # type: ignore[assignment]
    p.resolved_at, p.resolved_by, p.resolved_agent = now_utc(), _actor.author(paths.root), _actor.agent()
    dump_model(log, paths.predictions_yaml)
    sha = auto_commit(paths.root, subject=f"Outcome recorded ({resolution}): {' '.join(p.statement.split())[:60]}",
                      body=f"id: {p.id}", paths=[paths.predictions_yaml])
    return p, sha


# ── reading and scoring ──────────────────────────────────────────────


@dataclass(frozen=True)
class Scored:
    """One claim as a reader is shown it."""

    prediction: Prediction
    claim: str  # what it says in numbers: "Peak demand between 120 and 150 MW"; "" when it says none
    found: str  # what happened against the claim: "observed 161 MW, outside the interval"; "" while pending
    overdue: bool  # past its due date with no outcome recorded
    error: float | None = None  # observed minus the claimed value
    brier: float | None = None  # (probability − outcome)², for a resolved probability claim


def _claim(p: Prediction, names: dict[str, str]) -> str:
    def n(x: float) -> str:
        return with_units(number(x), p.units or "")

    if p.probability is not None:
        return f"{number(p.probability * 100)}% likely"
    what = ""
    if p.observe is not None:
        what = names.get(p.observe.target_id, "the model's result")
        extra = ", ".join(x for x in (p.observe.cell, p.observe.metric, p.observe.state) if x)
        what += f" ({extra})" if extra else ""
    said = []
    if p.value is not None:
        said.append(n(p.value))
    if p.low is not None and p.high is not None:
        said.append(f"between {number(p.low)} and {n(p.high)}")
    elif p.low is not None:
        said.append(f"at least {n(p.low)}")
    elif p.high is not None:
        said.append(f"at most {n(p.high)}")
    then = _said_then(p)
    if not said:
        return f"{what}; {then}" if what and then else what
    words = said[0] if len(said) == 1 else f"{said[0]} ({said[1]})"
    return (f"{what}: {words}" if what else words) + (f"; {then}" if then else "")


def _found(p: Prediction) -> tuple[str, float | None, float | None]:
    if p.resolution in ("pending", "superseded"):
        return "", None, None
    if p.probability is not None:
        came_true = 1.0 if p.resolution == "confirmed" else 0.0
        return ("it came true" if came_true else "it did not come true"), None, (p.probability - came_true) ** 2
    if p.observed is None:
        return "", None, None
    said = f"observed {with_units(number(p.observed), p.units or '')}"
    held = _held(p, p.observed)
    if held is not None:
        said += ", inside the interval" if held else ", outside the interval"
    error = p.observed - p.value if p.value is not None else None
    if error is not None:
        said += f"; {number(abs(error))} {'above' if error > 0 else 'below'} the value claimed" if error \
            else "; the value claimed"
    return said, error, None


def scored(*, today: date | None = None, root: Path | None = None) -> list[Scored]:
    """Every claim in the register, with what it says and how it stands."""
    from latris.operations.targets import names as target_names

    paths = require_project(root)
    entries = load(paths)
    names = target_names(paths) if any(p.observe for p in entries) else {}
    today = today or now_utc().date()
    out = []
    for p in entries:
        found, error, brier = _found(p)
        out.append(Scored(p, _claim(p, names), found,
                          overdue=p.resolution == "pending" and p.due is not None and p.due < today,
                          error=error, brier=brier))
    return out


def brier_score(found: list[Scored]) -> tuple[float, int] | None:
    """The mean Brier score of the probability claims that have resolved, and how many: 0 is every claim
    certain and right; 0.25 is what saying 50% every time scores."""
    terms = [s.brier for s in found if s.brier is not None]
    return (sum(terms) / len(terms), len(terms)) if terms else None


def summary(found: list[Scored]) -> str:
    """The register in a line: "4 claims: 1 confirmed, 1 refuted, 2 pending (1 past its due date)."."""
    if not found:
        return "No claims recorded."
    n = len(found)
    parts = []
    for state in ("confirmed", "refuted", "superseded", "pending"):
        count = sum(1 for s in found if s.prediction.resolution == state)
        if count:
            parts.append(f"{count} {state}")
    late = sum(1 for s in found if s.overdue)
    if late:
        parts[-1] += f" ({late} past {'its' if late == 1 else 'their'} due date)"
    line = f"{n} claim{'s' if n != 1 else ''}: {', '.join(parts)}."
    score = brier_score(found)
    if score is not None:
        value, k = score
        line += (f" Brier score across {k} resolved probability claim{'s' if k != 1 else ''}: {value:.3f} "
                 "(0 is certain and right every time; 0.25 is what saying 50% every time scores).")
    return line


def describe(s: Scored) -> dict[str, Any]:
    """A claim for a surface that shows one: its record, what it says, and how it stands."""
    p = s.prediction
    return {**p.model_dump(mode="json"), "written": id_timestamp(p.id).date().isoformat(), "claim": s.claim,
            "found": s.found, "overdue": s.overdue, "error": s.error, "brier": s.brier,
            "said_then": _said_then(p)}
