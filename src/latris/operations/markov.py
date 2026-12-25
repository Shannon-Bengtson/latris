"""Markov cohort models — a cohort moving between states over time, and what each strategy costs and buys.

The discrete-time cohort Markov model of decision-analytic modelling
(Sonnenberg & Beck 1993; Briggs, Claxton & Sculpher 2006): a cohort starts
spread over **states**; each **cycle**, a share of each state moves along each
**transition** and the rest stays. Each state has a **cost** per cycle and a
**utility** weight (per year — e.g. quality of life), so a strategy's
discounted totals are its expected cost and outcome (e.g. QALYs) per person.

**Strategies** (standard care, a new drug) share the model and differ where
they override a transition probability or a state's cost or utility. With
two or more, the analysis is the standard **incremental cost-effectiveness
analysis** (Drummond et al. 2015): strategies ordered by cost; those both
dearer and no more effective than another are **dominated**; those whose
ICER exceeds the next one's are **extendedly dominated**; the rest form the
frontier, each with its **ICER** against the previous. With a willingness to
pay per unit of outcome, the **net monetary benefit** names the strategy to
choose — and each ICER is itself the threshold at which the choice changes.

Time-varying values: a transition probability, cost or utility can hold for
a range of cycles only (``from_cycle``–``to_cycle``): a treatment given, and
working, for the first two years; background mortality rising with age. In
cycle t the value used is, most specific first, the strategy's own for that
cycle, the strategy's own for every cycle, the shared one for that cycle, the
shared one for every cycle. Cycle t moves the cohort from time t − 1 to t.

Counting: with half-cycle correction, each cycle counts the average of the
cohort at its start and end (the trapezoid rule) and is discounted at its
midpoint; without, the cohort at the cycle's start, discounted at its start
(``count_at`` "start"), or at its end, discounted at its end ("end": cycles
1 to N, the convention of Briggs, Claxton & Sculpher's exercises). Outcomes
accrue utility × cycle length in years.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from latris.operations._actor import check, with_check
from latris.operations._resolve import resolve_target
from latris.operations._view_store import ViewStore, replace_entry, resolve_factor
from latris.operations.checks.problem import Problem
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model
from latris.schema import Substrate
from latris.schema.common import PROVENANCE_FIELDS, ProvenanceOrigin, default_origin, default_provenance
from latris.schema.markov import (
    MARKOV_ELEMENTS,
    MarkovHazardEntry,
    MarkovHazardSet,
    MarkovRewardEntry,
    MarkovRewardSet,
    MarkovStartEntry,
    MarkovStartSet,
    MarkovTransitionEntry,
    MarkovTransitionSet,
)
from latris.schema.settings import MarkovSettings

MODEL_TYPE = "markov"
BASE_CASE = "Base case"
YEARS = {"days": 1 / 365.25, "weeks": 7 / 365.25, "months": 1 / 12, "years": 1.0}
MAX_TRACE_ROWS = 201
_TOL = 1e-9
_UNSET = object()


_store = ViewStore(MODEL_TYPE, MARKOV_ELEMENTS)


def get_elements(*, root: Path | None = None) -> dict[str, str]:
    return _store.roles(root)


def get_transitions(*, root: Path | None = None) -> MarkovTransitionSet:
    return _store.load(root, "transition", MarkovTransitionSet)


def get_rewards(*, root: Path | None = None) -> MarkovRewardSet:
    return _store.load(root, "reward", MarkovRewardSet)


def get_hazards(*, root: Path | None = None) -> MarkovHazardSet:
    return _store.load(root, "hazard", MarkovHazardSet)


def get_start(*, root: Path | None = None) -> MarkovStartSet:
    return _store.load(root, "start", MarkovStartSet)


def get_settings(*, root: Path | None = None) -> MarkovSettings:
    return _store.load(root, "settings", MarkovSettings)


# ── writes ───────────────────────────────────────────────────────────


def _entity(paths, target: str, element: str) -> tuple[str, str]:
    tid, label = resolve_factor(paths, target, link_error=f"{target!r} is a link, not a {element}")
    if get_elements(root=paths.root).get(tid) != element:
        raise ValueError(f"{label} is not a {element} (`latris markov element <factor> {element}`)")
    return tid, label


def _strategy(paths, strategy: str | None) -> str | None:
    return _entity(paths, strategy, "strategy")[0] if strategy else None


def set_element(target: str, element: str, *, root: Path | None = None) -> tuple[str, str]:
    from latris.operations.view_roles import set_role

    if element not in MARKOV_ELEMENTS:
        raise ValueError(f"{element!r} is not a Markov element. Elements: {', '.join(MARKOV_ELEMENTS)}")
    return set_role(target, MODEL_TYPE, element, root=root)


def set_transition(
    link: str,
    probability: float,
    *,
    strategy: str | None = None,
    from_cycle: int | None = None,
    to_cycle: int | None = None,
    clock: str = "model",
    origin: ProvenanceOrigin = "human-direct",
    source_id: str | None = None,
    checked: bool = False,
    notes: str | None = None,
    root: Path | None = None,
) -> tuple[MarkovTransitionEntry, str]:
    """Set the per-cycle probability of moving along a link between two states (for every strategy, or one), in
    every cycle or only in cycles ``from_cycle``–``to_cycle``. A value for other cycles is kept; one for the same
    strategy and cycles is replaced."""
    paths = require_project(root)
    sub = load_model(Substrate, paths.conceptual_yaml)
    eid = resolve_target(link, sub)
    e = next((x for x in sub.edges if x.id == eid), None)
    if e is None:
        raise ValueError(f"{link!r} is a factor; a transition is a link, written 'From state -> To state'")
    el = get_elements(root=paths.root)
    if el.get(e.from_id) != "state" or el.get(e.to_id) != "state":
        raise ValueError("a transition runs between two states (`latris markov element <factor> state`)")
    sid = _strategy(paths, strategy)
    entry = MarkovTransitionEntry.model_validate({
        "target_id": eid, "strategy": sid, "probability": probability, "origin": origin, "source_id": source_id,
        "checked": check(paths.root, checked), "notes": notes, "from_cycle": from_cycle, "to_cycle": to_cycle,
        "clock": clock})
    store = get_transitions(root=paths.root)
    replace_entry(store, entry, "target_id", "strategy", "from_cycle", "to_cycle", "clock")
    labels = {x.id: x.label for x in sub.entities}
    when = f", {entry.cycles_text()}" if entry.timed else ""
    sha = _store.save(paths, "transition", store,
        subject=f"Set Markov transition {labels[e.from_id]} → {labels[e.to_id]} = "
            f"{probability:g}" + (f" ({strategy}{when})" if strategy else (f" ({when[2:]})" if when else "")),
        body=f"edge: {eid}\nstrategy: {sid}\nprobability: {probability}\ncycles: {entry.cycles_text() or 'all'}\n"
            f"origin: {origin}\nsource_id: {source_id}")
    return entry, sha


def remove_transition(link: str, *, strategy: str | None = None, from_cycle: int | None = None,
                      to_cycle: int | None = None, clock: str = "model", root: Path | None = None) -> str:
    """Take away a link's transition probability: the one for every cycle, or (with ``from_cycle`` / ``to_cycle``
    as they were given) the one for those cycles."""
    paths = require_project(root)
    eid, _, _ = _transition_edge(paths, link)
    sid = _strategy(paths, strategy)
    store = get_transitions(root=paths.root)
    return _remove(paths, "transition", store, (eid, sid, from_cycle, to_cycle, clock), strategy,
                   what=f"{link!r} has no transition probability", subject=f"Remove Markov transition {link}")


def remove_reward(state: str, *, strategy: str | None = None, from_cycle: int | None = None,
                  to_cycle: int | None = None, clock: str = "model", root: Path | None = None) -> str:
    """Take away a state's cost and utility: those for every cycle, or (with ``from_cycle`` / ``to_cycle`` as they
    were given) those for these cycles."""
    paths = require_project(root)
    tid, label = _entity(paths, state, "state")
    sid = _strategy(paths, strategy)
    store = get_rewards(root=paths.root)
    return _remove(paths, "reward", store, (tid, sid, from_cycle, to_cycle, clock), strategy,
                   what=f"{label} has no cost or utility", subject=f"Remove Markov state {label}'s cost and utility")


def _remove(paths, name: str, store: Any, key: tuple[Any, ...], strategy: str | None, *, what: str,  # noqa: ANN001
            subject: str) -> str:
    """Drop the entry for exactly this target, strategy, cycles and clock, or say which cycles do have one."""
    def of(x: Any) -> tuple[Any, ...]:
        return (x.target_id, x.strategy, x.from_cycle, x.to_cycle, x.clock)

    kept = [x for x in store.entries if of(x) != key]
    if len(kept) == len(store.entries):
        others = [x.cycles_text() or "every cycle" for x in store.entries if of(x)[:2] == key[:2]]
        cycles = MarkovTransitionEntry(target_id=key[0], probability=0, from_cycle=key[2], to_cycle=key[3],
                                       clock=key[4]).cycles_text() or "every cycle"
        raise ValueError(f"{what} for {cycles}" + (f" under {strategy}" if strategy else "")
                         + (f"; it has one for: {', '.join(others)}" if others else ""))
    gone = next(x for x in store.entries if of(x) == key)
    store.entries = kept
    when = ", ".join(x for x in (strategy, gone.cycles_text()) if x)
    return _store.save(paths, name, store, subject=subject + (f" ({when})" if when else ""),
                       body=f"target: {key[0]}\nstrategy: {key[1]}\ncycles: {gone.cycles_text() or 'all'}")


def set_hazard(
    link: str,
    distribution: str | None = None,
    rate: float | None = None,
    *,
    shape: float | None = None,
    hazard_ratio: float | None = None,
    clock: str = "model",
    strategy: str | None = None,
    origin: ProvenanceOrigin = "human-direct",
    source_id: str | None = None,
    checked: bool = False,
    notes: str | None = None,
    root: Path | None = None,
) -> tuple[MarkovHazardEntry, str]:
    """Give a link between two states a probability from a survival distribution, cycle by cycle, by time since the
    start or (``clock`` "state") time in the from-state. It takes the place of the link's value for every cycle;
    a value for some cycles only still holds in those cycles."""
    paths = require_project(root)
    eid, labels, (a, b) = _transition_edge(paths, link)
    sid = _strategy(paths, strategy)
    entry = MarkovHazardEntry.model_validate({
        "target_id": eid, "strategy": sid, "distribution": distribution, "rate": rate, "shape": shape,
        "hazard_ratio": hazard_ratio, "clock": clock, "origin": origin, "source_id": source_id,
        "checked": check(paths.root, checked), "notes": notes})
    store = get_hazards(root=paths.root)
    replace_entry(store, entry, "target_id", "strategy")
    sha = _store.save(paths, "hazard", store,
        subject=f"Set Markov hazard {labels[a]} → {labels[b]}: {entry.describe()}" + (f" ({strategy})" if strategy
                                                                                      else ""),
        body=f"edge: {eid}\nstrategy: {sid}\ndistribution: {distribution}\nrate: {rate}\nshape: {shape}\n"
             f"hazard_ratio: {hazard_ratio}\n"
             f"clock: {clock}\norigin: {origin}\nsource_id: {source_id}")
    return entry, sha


def remove_hazard(link: str, *, strategy: str | None = None, root: Path | None = None) -> str:
    """Take a link's hazard away (its value for every cycle holds again)."""
    paths = require_project(root)
    eid, _, _ = _transition_edge(paths, link)
    sid = _strategy(paths, strategy)
    store = get_hazards(root=paths.root)
    kept = [h for h in store.entries if (h.target_id, h.strategy) != (eid, sid)]
    if len(kept) == len(store.entries):
        raise ValueError(f"{link!r} has no hazard" + (f" under {strategy}" if strategy else ""))
    store.entries = kept
    return _store.save(paths, "hazard", store, subject=f"Remove Markov hazard on {link}", body=f"edge: {eid}")


def _transition_edge(paths, link: str) -> tuple[str, dict[str, str], tuple[str, str]]:  # noqa: ANN001
    sub = load_model(Substrate, paths.conceptual_yaml)
    eid = resolve_target(link, sub)
    e = next((x for x in sub.edges if x.id == eid), None)
    if e is None:
        raise ValueError(f"{link!r} is a factor; a transition is a link, written 'From state -> To state'")
    el = get_elements(root=paths.root)
    if el.get(e.from_id) != "state" or el.get(e.to_id) != "state":
        raise ValueError("a transition runs between two states (`latris markov element <factor> state`)")
    return eid, {x.id: x.label for x in sub.entities}, (e.from_id, e.to_id)


def set_reward(
    state: str,
    *,
    cost: float | None | object = _UNSET,
    utility: float | None | object = _UNSET,
    strategy: str | None = None,
    from_cycle: int | None = None,
    to_cycle: int | None = None,
    clock: str = "model",
    notes: str | None | object = _UNSET,
    origin: ProvenanceOrigin | object = _UNSET,
    source_id: str | None | object = _UNSET,
    checked: bool | object = _UNSET,
    root: Path | None = None,
) -> tuple[MarkovRewardEntry, str]:
    """Set a state's cost per cycle and/or utility per year (for every strategy, or one), in every cycle or only in
    cycles ``from_cycle``–``to_cycle``; only what's given changes. In other cycles the state's other values hold."""
    paths = require_project(root)
    tid, label = _entity(paths, state, "state")
    sid = _strategy(paths, strategy)
    store = get_rewards(root=paths.root)
    key = (tid, sid, from_cycle, to_cycle, clock)
    current = next((x for x in store.entries
                    if (x.target_id, x.strategy, x.from_cycle, x.to_cycle, x.clock) == key), None)
    given = {"cost": cost, "utility": utility, "notes": notes, "origin": origin, "source_id": source_id,
             "checked": checked}
    changed = {k: v for k, v in given.items() if v is not _UNSET}
    if not changed:
        raise ValueError("nothing to set: give a cost, utility, notes or source")
    entry = MarkovRewardEntry.model_validate(
        {**(current.model_dump() if current else {"target_id": tid, "strategy": sid, "from_cycle": from_cycle,
                                                   "to_cycle": to_cycle, "clock": clock}),
                                                           **with_check(paths.root, changed)})
    replace_entry(store, entry, "target_id", "strategy", "from_cycle", "to_cycle", "clock")
    when = ", ".join(x for x in (strategy, entry.cycles_text()) if x)
    sha = _store.save(paths, "reward", store, subject=f"Set Markov state {label}: {', '.join(changed)}"
            + (f" ({when})" if when else ""),
        body=f"state: {tid}\nstrategy: {sid}\ncycles: {entry.cycles_text() or 'all'}\n"
             + "\n".join(f"{k}: {v}" for k, v in changed.items()))
    return entry, sha


def set_start(state: str, proportion: float, *, root: Path | None = None) -> tuple[MarkovStartEntry, str]:
    """Set the share of the cohort that starts in a state."""
    paths = require_project(root)
    tid, label = _entity(paths, state, "state")
    entry = MarkovStartEntry(target_id=tid, proportion=proportion, **default_provenance())
    store = get_start(root=paths.root)
    store.entries = [x for x in store.entries if x.target_id != tid] + ([entry] if proportion > 0 else [])
    sha = _store.save(paths, "start", store, subject=f"Markov cohort starts {proportion:g} in {label}", body="")
    return entry, sha


def set_settings(*, root: Path | None = None, **fields: Any) -> tuple[MarkovSettings, str]:
    """Update the cycle length and count, time units, discount rates, half-cycle correction, WTP and units."""
    paths = require_project(root)
    s = MarkovSettings.model_validate({**get_settings(root=paths.root).model_dump(), "origin": default_origin(),
                                       "checked": None, **fields})  # changed, so no longer checked
    sha = _store.save(paths, "settings", s,
        subject="Markov settings: " + ", ".join(f"{k}={v}" for k, v in fields.items()),
        body="")
    return s, sha


# ── structure ────────────────────────────────────────────────────────


_Running = tuple[MarkovHazardEntry, float, int]  # a hazard in force, the ratio on it, the cycle of its clock


def _value_key(running: _Running) -> tuple[Any, ...]:
    h, ratio, k = running
    return (h.target_id, h.distribution, h.rate, h.shape, h.clock, ratio, k)


@dataclass
class Model:
    labels: dict[str, str]
    states: list[str]
    strategies: list[str]  # ids; empty: one implicit base case
    edges: dict[str, tuple[str, str]]  # transition edge → (from, to)
    transitions: dict[tuple[str, str | None], MarkovTransitionEntry]  # (edge, strategy): every cycle
    rewards: dict[tuple[str, str | None], MarkovRewardEntry]
    start: dict[str, float]
    settings: MarkovSettings
    problems: list[Problem] = field(default_factory=list)
    # Values for a range of cycles only, by the same keys; ranges for one key don't overlap.
    timed_transitions: dict[tuple[str, str | None], list[MarkovTransitionEntry]] = field(default_factory=dict)
    timed_rewards: dict[tuple[str, str | None], list[MarkovRewardEntry]] = field(default_factory=dict)
    hazards: dict[tuple[str, str | None], MarkovHazardEntry] = field(default_factory=dict)
    _from_hazard: dict[tuple[Any, ...], MarkovTransitionEntry] = field(default_factory=dict, repr=False)

    def strategy_names(self) -> list[str | None]:
        return list(self.strategies) or [None]

    @property
    def time_varying(self) -> bool:
        return bool(self.timed_transitions or self.timed_rewards or self.hazards)

    def hazard(self, edge: str, sid: str | None) -> tuple[MarkovHazardEntry, float] | None:
        """The hazard ``sid``'s own entry sets for ``edge``, as (the hazard, the ratio on it): a full hazard is its
        own, a ratio alone is on the shared hazard. None if ``sid`` has no entry, or a ratio has nothing under it."""
        h = self.hazards.get((edge, sid))
        if h is None:
            return None
        if not h.relative:
            return h, h.hazard_ratio or 1.0
        base = self.hazards.get((edge, None))
        if base is None or base.relative:
            return None
        return base, (base.hazard_ratio or 1.0) * float(h.hazard_ratio)  # type: ignore[arg-type]

    def _hazard_entry(self, own: _Running, rivals: list[_Running]) -> MarkovTransitionEntry:
        """The hazard's probability over cycle ``k`` of its clock, as an entry (one object per hazard, ratio, cycle
        and rivals, so the same probabilities build the same matrix once).

        ``rivals``: the other hazards running out of the same state in this cycle. They compete: the probability
        of leaving at all is 1 − exp(−the hazards added up), shared between the ways out in proportion to each
        one's hazard (exact while their ratio holds within the cycle). Converted one by one they would add up to
        more than that, and past 1 for large hazards."""
        import math

        key = (_value_key(own), tuple(sorted(_value_key(r) for r in rivals)))  # by value: draws replace hazards
        if key not in self._from_hazard:
            h = own[0]
            mine = self._added(own)
            total = mine + sum(self._added(r) for r in rivals)
            if math.isinf(total):  # certain to leave: shared between the hazards that are unbounded
                unbounded = sum(math.isinf(self._added(r)) for r in (own, *rivals))
                p = 1.0 / unbounded if math.isinf(mine) else 0.0
            else:
                p = -math.expm1(-total) * (mine / total) if total > 0 else 0.0
            self._from_hazard[key] = MarkovTransitionEntry(
                target_id=h.target_id, strategy=h.strategy, probability=min(max(p, 0.0), 1.0), origin=h.origin,
                source_id=h.source_id, checked=h.checked, notes=h.describe())
        return self._from_hazard[key]

    def _added(self, running: _Running) -> float:
        """The cumulative hazard a running hazard adds over its cycle."""
        h, ratio, k = running
        length = self.settings.cycle_length
        return h.increment((k - 1) * length, k * length, ratio)

    def _in_force(self, edge: str, strategy: str | None, cycle: int | None,
                  state_cycle: int | None) -> MarkovTransitionEntry | _Running | None:
        """What sets the edge's probability (see the module docstring): for each of the strategy's own values and
        then the shared ones, a value for this cycle (of its clock), a hazard (with its ratio and the cycle of its
        clock), the value for every cycle."""
        for sid in dict.fromkeys((strategy, None)):
            for t in self.timed_transitions.get((edge, sid), []):
                k = state_cycle if t.clock == "state" else cycle
                if k is not None and t.covers(k):
                    return t
            found = self.hazard(edge, sid)
            k = state_cycle if found is not None and found[0].clock == "state" else cycle
            if found is not None and k is not None:
                return found[0], found[1], k
            if (edge, sid) in self.transitions:
                return self.transitions[(edge, sid)]
        return None

    def prob(self, edge: str, strategy: str | None, cycle: int | None = None,
             state_cycle: int | None = None) -> MarkovTransitionEntry | None:
        """The probability entry in force: a value as given, or a hazard's probability for the cycle, competing
        with the other hazards out of the same state. Without a cycle, the value for every cycle."""
        got = self._in_force(edge, strategy, cycle, state_cycle)
        if not isinstance(got, tuple):
            return got
        state = self.edges[edge][0]
        rivals = [r for e, (a, _) in self.edges.items() if a == state and e != edge
                  if isinstance(r := self._in_force(e, strategy, cycle, state_cycle), tuple)]
        return self._hazard_entry(got, rivals)

    def reward(self, state: str, strategy: str | None, what: str, cycle: int | None = None,
               state_cycle: int | None = None) -> tuple[float | None, MarkovRewardEntry | None]:
        for sid in dict.fromkeys((strategy, None)):
            for timed in self.timed_rewards.get((state, sid), []):
                k = state_cycle if timed.clock == "state" else cycle
                if k is not None and timed.covers(k) and getattr(timed, what) is not None:
                    return getattr(timed, what), timed
            r = self.rewards.get((state, sid))
            if r is not None and getattr(r, what) is not None:
                return getattr(r, what), r
        return None, None

    def timed(self, what: str, target: str, strategy: str | None, span: tuple[int, int | None, str]
              ) -> MarkovTransitionEntry | MarkovRewardEntry | None:
        """The value ``strategy`` has itself for exactly the cycles ``span`` (first, last or None, clock): a
        transition (``what`` "transition", on an edge) or a reward (on a state); None if it has none."""
        store = self.timed_transitions if what == "transition" else self.timed_rewards
        return next((e for e in store.get((target, strategy), [])
                     if (e.from_cycle or 1, e.to_cycle, e.clock) == span), None)

    def tunnel(self, state: str) -> int:
        """How many cycles in ``state`` its values tell apart (1: none depend on time in the state). The last one
        stands for that many cycles or more."""
        n = self.settings.state_time_limit or self.settings.num_cycles
        k = 1
        for (edge, _), ts in self.timed_transitions.items():
            if self.edges[edge][0] == state:
                k = max([k, *(_last(t) for t in ts if t.clock == "state")])
        for (st, _), rs in self.timed_rewards.items():
            if st == state:
                k = max([k, *(_last(r) for r in rs if r.clock == "state")])
        if any(self.edges[edge][0] == state and h.clock == "state" and not h.relative
               for (edge, _), h in self.hazards.items()):
            k = max(k, n)
        return min(k, n) if any(self._uses_state_clock(state)) else 1

    def _uses_state_clock(self, state: str):  # noqa: ANN202
        yield from (t.clock == "state" for (e, _), ts in self.timed_transitions.items() for t in ts
                    if self.edges[e][0] == state)
        yield from (r.clock == "state" for (st, _), rs in self.timed_rewards.items() for r in rs if st == state)
        yield from (h.clock == "state" for (e, _), h in self.hazards.items()
                    if self.edges[e][0] == state and not h.relative)

    def breakpoints(self) -> list[int]:
        """The cycles where a value by time since the start may change (every cycle once a hazard runs on that
        clock), and cycle 1, within the horizon."""
        n = self.settings.num_cycles
        if any(h.clock == "model" and not h.relative for h in self.hazards.values()):
            return list(range(1, n + 1))
        cuts = {1}
        spans = [(e.from_cycle, e.to_cycle) for es in self.timed_transitions.values() for e in es
                 if e.clock == "model"]
        spans += [(e.from_cycle, e.to_cycle) for es in self.timed_rewards.values() for e in es if e.clock == "model"]
        for a, b in spans:
            cuts |= {c for c in ((a or 1), (b or n) + 1) if 1 <= c <= n}
        return sorted(cuts)


def _last(entry: Any) -> int:
    """The first time in the state after which the entry no longer changes what holds."""
    return (entry.to_cycle + 1) if entry.to_cycle is not None else (entry.from_cycle or 1)


def load(*, root: Path | None = None) -> Model:
    from latris.operations.membership import without_left_out

    paths = require_project(root)
    sub = load_model(Substrate, paths.conceptual_yaml)
    labels = {e.id: e.label for e in sub.entities}
    # What a person left out of the model is out of it: a state or strategy, and every transition on a link
    # left out or with an end left out (operations/membership.py). What is left is checked as it stands.
    kept = without_left_out(paths, MODEL_TYPE, sub)
    nodes = {e.id for e in kept.entities}
    el = {k: v for k, v in get_elements(root=paths.root).items() if k in nodes}
    states = sorted((k for k, v in el.items() if v == "state"), key=lambda k: labels[k])
    strategies = sorted((k for k, v in el.items() if v == "strategy"), key=lambda k: labels[k])
    edge_ends = {e.id: (e.from_id, e.to_id) for e in sub.edges}
    m = Model(labels=labels, states=states, strategies=strategies, edges={},
              transitions={}, rewards={}, start={}, settings=get_settings(root=paths.root))
    out = (frozenset(labels) - nodes) | (frozenset(edge_ends) - {e.id for e in kept.edges})
    _load_transitions(m, paths, edge_ends, el, out)
    for rw in get_rewards(root=paths.root).entries:
        if rw.target_id in states and (rw.strategy is None or rw.strategy in strategies):
            if rw.timed:
                m.timed_rewards.setdefault((rw.target_id, rw.strategy), []).append(rw)
            else:
                m.rewards[(rw.target_id, rw.strategy)] = rw
    _check_overlaps(m)
    _check_state_time_limit(m)
    m.start = {s.target_id: s.proportion for s in get_start(root=paths.root).entries if s.target_id in states}
    P = m.problems
    if len(states) < 2:
        P.append(Problem(None, "mk_too_few_states", "A Markov model needs at least two states."))
    if not m.start:
        P.append(Problem(None, "mk_no_start", "Say where the cohort starts (`latris markov start <state> 1`)."))
    elif abs(sum(m.start.values()) - 1) > 1e-6:
        P.append(Problem(None, "mk_start_sum", f"Starting shares sum to {sum(m.start.values()):.4g}, not 1."))
    if not m.edges and len(states) >= 2:
        P.append(Problem(None, "mk_no_transitions", "No transitions: nothing would ever change state."))
    _check_sums(m)
    return m


def _load_transitions(m: Model, paths, edge_ends: dict[str, tuple[str, str]], el: dict[str, str],  # noqa: ANN001
                      left_out: frozenset[str] = frozenset()) -> None:
    """Fixed, timed and hazard transitions, each on an edge between two different states.

    Those ``left_out`` of the model are not in it: one on a link left out or with an end left out, or under a
    strategy left out. One from a state still in the model is reported (``mk_transition_left_out``) and nothing
    is computed until it is removed or put back: the cohort it moved would otherwise stay where it is, quietly.
    One from a state left out goes with that state."""
    reported: set[str] = set()

    def ok(entry: Any) -> bool:
        if entry.strategy in left_out:
            return False
        ends = edge_ends.get(entry.target_id)
        if entry.target_id in left_out:
            if ends and el.get(ends[0]) == "state" and entry.target_id not in reported:
                reported.add(entry.target_id)
                m.problems.append(Problem(entry.target_id, "mk_transition_left_out", (
                    f"A transition from {m.labels.get(ends[0], ends[0])} along a link left out of the Markov model, "
                    "or to a state left out of it: remove it (`latris markov remove-transition`, or "
                    "`remove-hazard`) or put it back.")))
            return False
        if not ends or el.get(ends[0]) != "state" or el.get(ends[1]) != "state" or ends[0] == ends[1]:
            m.problems.append(Problem(entry.target_id, "mk_bad_transition",
                                        "A transition must join two different states."))
            return False
        if entry.strategy is not None and el.get(entry.strategy) != "strategy":
            m.problems.append(Problem(entry.target_id, "mk_bad_transition", "Its strategy is no longer a strategy."))
            return False
        m.edges[entry.target_id] = ends
        return True

    for t in get_transitions(root=paths.root).entries:
        if ok(t):
            if t.timed:
                m.timed_transitions.setdefault((t.target_id, t.strategy), []).append(t)
            else:
                m.transitions[(t.target_id, t.strategy)] = t
    for h in get_hazards(root=paths.root).entries:
        if ok(h):
            m.hazards[(h.target_id, h.strategy)] = h
    for (edge, _), h in m.hazards.items():
        if h.relative and (edge, None) not in m.hazards:
            m.problems.append(Problem(edge, "mk_bad_transition", "A hazard ratio needs a hazard every strategy "
                                        "shares, on the same link, to multiply (`latris markov hazard` without "
                                        "--strategy)."))


def _check_sums(m: Model) -> None:
    """Under each strategy, in every cycle where values change (and every time in a tunnel state), the
    probabilities of leaving a state sum to 1 or less (one problem per state and strategy)."""
    P, labels = m.problems, m.labels
    cycles: list[int | None] = list(m.breakpoints()) if m.time_varying else [None]
    for strat in m.strategy_names():
        flagged: set[str] = set()
        for a in sorted({a for a, _ in m.edges.values()}):
            times = [(c, k) for c in cycles for k in range(1, m.tunnel(a) + 1)]
            for cycle, k in times:
                total = sum(entry.probability for e, (x, _) in m.edges.items() if x == a
                            if (entry := m.prob(e, strat, cycle, k if m.tunnel(a) > 1 else None)))
                if total > 1 + 1e-9 and a not in flagged:
                    flagged.add(a)
                    who = f" under {labels[strat]}" if strat else ""
                    when = f" in cycle {cycle}" if cycle is not None and m.time_varying else ""
                    when += f", cycle {k} in the state" if m.tunnel(a) > 1 else ""
                    P.append(Problem(a, "mk_prob_sum",
                                       f"Probabilities of leaving sum to {total:.4g}{who}{when}; at most 1."))


def _check_overlaps(m: Model) -> None:
    """Two values for the same transition (or state's reward) and strategy can't both hold in one cycle, nor
    mix clocks."""
    groups: list[tuple[str, list[Any]]] = [(e, ts) for (e, _), ts in m.timed_transitions.items()]
    groups += [(st, rs) for (st, _), rs in m.timed_rewards.items()]
    for target, entries in groups:
        if len({x.clock for x in entries}) > 1:
            m.problems.append(Problem(target, "mk_overlap", "Some of its values count time since the start and "
                                        "some time in the state; give them one clock."))
            continue
        ordered = sorted(entries, key=lambda x: x.from_cycle or 1)
        for a, b in zip(ordered, ordered[1:], strict=False):
            if a.to_cycle is None or a.to_cycle >= (b.from_cycle or 1):
                m.problems.append(Problem(target, "mk_overlap",
                                            f"Two values hold in the same cycles ({a.cycles_text()} and "
                                            f"{b.cycles_text()}); give each cycle one value."))


def _check_state_time_limit(m: Model) -> None:
    """A value by time in the state that starts, or stops, after the last cycle in a state the model tells apart
    (``state_time_limit``) would be dropped, or held for ever; say so rather than run without it."""
    limit = m.settings.state_time_limit
    if limit is None:
        return
    groups: list[tuple[str, list[Any]]] = [(e, ts) for (e, _), ts in m.timed_transitions.items()]
    groups += [(st, rs) for (st, _), rs in m.timed_rewards.items()]
    for target, entries in groups:
        for x in entries:
            if x.clock == "state" and _last(x) > limit:
                never = (x.from_cycle or 1) > limit
                m.problems.append(Problem(target, "mk_state_time_limit",
                    f"Its value for {x.cycles_text()} " + ("would never be used" if never
                                                           else "would be held for ever after")
                    + f": only the first {limit} cycle{'' if limit == 1 else 's'} in a state are told apart. Raise "
                    f"the limit to {_last(x)} or more (`latris markov set-settings --state-time-limit {_last(x)}`)."))


def structure_problems(*, root: Path | None = None) -> list[Problem]:
    return load(root=root).problems


# ── the cohort ───────────────────────────────────────────────────────


def transition_matrix(m: Model, strategy: str | None, *, rescale: bool = False,
                      cycle: int | None = None) -> tuple[Any, bool]:
    """The per-cycle transition matrix for a strategy (rows: from, columns: to), and whether it was rescaled;
    with ``cycle``, the matrix for that cycle of a time-varying model (tunnel states take their first cycle).

    ``rescale``: where the probabilities of leaving a state sum to more than 1 (possible when they are sampled
    separately), scale them down to sum to 1 rather than fail; the second value says if any row was.
    """
    import numpy as np

    n = len(m.states)
    idx = {st: i for i, st in enumerate(m.states)}
    P = np.zeros((n, n))
    for e, (a, b) in m.edges.items():
        t = m.prob(e, strategy, cycle, 1 if cycle is not None else None)
        if t:
            P[idx[a], idx[b]] += t.probability
    return _close_rows(P, rescale)


def _close_rows(P, rescale: bool) -> tuple[Any, bool]:  # noqa: ANN001
    """Put what doesn't leave each row on its diagonal (rescaling rows that leave more than 1, if asked)."""
    import numpy as np

    n = len(P)
    np.fill_diagonal(P, 0.0)
    leave = P.sum(axis=1)
    over = leave > 1.0 + 1e-12
    if over.any():
        if not rescale:
            raise ValueError("probabilities of leaving a state sum to more than 1")
        P[over] /= leave[over, None]
        leave = P.sum(axis=1)
    P[np.arange(n), np.arange(n)] = 1.0 - leave
    return P, bool(over.any())


@dataclass
class Cohort:
    """A strategy's run: the cohort in each sub-state over time ((cycles + 1) × sub-states). A state is one
    sub-state, or one per cycle in it when values depend on time in the state (a tunnel); ``subs`` names them."""

    trace: Any
    subs: list[tuple[str, int]]  # (state, cycle in the state, or 0 where time in the state doesn't matter)
    rescaled: bool

    def by_state(self, states: list[str]) -> Any:
        """The cohort in each state over time ((cycles + 1) × states)."""
        import numpy as np

        out = np.zeros((self.trace.shape[0], len(states)))
        col = {st: i for i, st in enumerate(states)}
        for j, (st, _) in enumerate(self.subs):
            out[:, col[st]] += self.trace[:, j]
        return out


def _subs(m: Model) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for st in m.states:
        k = m.tunnel(st)
        out += [(st, i) for i in range(1, k + 1)] if k > 1 else [(st, 0)]
    return out


def _sub_matrix(m: Model, strategy: str | None, subs: list[tuple[str, int]], cycle: int, rescale: bool):  # noqa: ANN202
    """One cycle's matrix over sub-states: from (s, k), staying goes to (s, k + 1) (the last one keeps them), and
    entering another state goes to its first sub-state."""
    import numpy as np

    pos = {sk: j for j, sk in enumerate(subs)}
    first = {st: pos[(st, 1)] if (st, 1) in pos else pos[(st, 0)] for st in m.states}
    P = np.zeros((len(subs), len(subs)))
    for j, (st, k) in enumerate(subs):
        for e, (a, b) in m.edges.items():
            if a == st and (t := m.prob(e, strategy, cycle, k or None)):
                P[j, first[b]] += t.probability
    P, rescaled = _close_rows(P, rescale)
    for j, (st, k) in enumerate(subs):  # staying in a tunnel moves one sub-state on
        nxt = pos.get((st, k + 1))
        if k and nxt is not None:
            P[j, nxt], P[j, j] = P[j, j], 0.0
    return P, rescaled


def simulate_cohort(m: Model, strategy: str | None, *, rescale: bool = False) -> Cohort:
    """Run the strategy's cohort: one matrix for every cycle when nothing varies with time, else cycle by cycle
    over sub-states (each distinct matrix built once)."""
    import numpy as np

    if not m.time_varying:
        P, rescaled = transition_matrix(m, strategy, rescale=rescale)
        return Cohort(_trace(m, P), [(st, 0) for st in m.states], rescaled)
    subs = _subs(m)
    pos = {st: subs.index((st, 1) if (st, 1) in subs else (st, 0)) for st in m.states}
    p = np.zeros(len(subs))
    for st, share in m.start.items():
        p[pos[st]] = share
    cache: dict[tuple[int, ...], tuple[Any, bool]] = {}
    trace, rescaled = [p], False
    for cycle in range(1, m.settings.num_cycles + 1):
        key = tuple(id(m.prob(e, strategy, cycle, k or None)) for st, k in subs for e in m.edges
                    if m.edges[e][0] == st)
        if key not in cache:
            cache[key] = _sub_matrix(m, strategy, subs, cycle, rescale)
        P, r = cache[key]
        rescaled = rescaled or r
        p = p @ P
        trace.append(p)
    return Cohort(np.array(trace), subs, rescaled)


def _reward_rows(m: Model, strategy: str | None, what: str, subs: list[tuple[str, int]]) -> Any:
    """Each cycle's cost or utility in each sub-state (cycles × sub-states)."""
    import numpy as np

    def row(cycle: int | None) -> Any:
        return np.array([m.reward(st, strategy, what, cycle, k or None)[0] or 0.0 for st, k in subs])

    if not m.timed_rewards:
        return np.tile(row(None), (m.settings.num_cycles, 1))
    return np.array([row(c) for c in range(1, m.settings.num_cycles + 1)])


def _counting(m: Model, strategy: str | None, run: Cohort) -> dict[str, Any]:
    """Discounted and undiscounted totals from a cohort run; ``occ`` is each cycle's count by state."""
    import numpy as np

    s = m.settings
    tr = run.trace
    years = s.cycle_length * YEARS[s.time_units]
    rc = s.discount_rate
    ro = s.outcome_discount_rate if s.outcome_discount_rate is not None else rc
    cost = _reward_rows(m, strategy, "cost", run.subs)
    util = _reward_rows(m, strategy, "utility", run.subs)
    t = np.arange(1, s.num_cycles + 1)
    if s.half_cycle_correction:
        occ = (tr[:-1] + tr[1:]) / 2
        when = (t - 0.5) * years
    elif s.count_at == "end":
        occ = tr[1:]
        when = t * years
    else:
        occ = tr[:-1]
        when = (t - 1) * years
    dc, do = (1 + rc) ** -when, (1 + ro) ** -when
    per_cost = (occ * cost).sum(axis=1)
    per_out = (occ * util).sum(axis=1) * years
    return {"occ": Cohort(occ, run.subs, run.rescaled).by_state(m.states),
            "cost": float(per_cost @ dc), "outcome": float(per_out @ do),
            "cost_undiscounted": float(per_cost.sum()), "outcome_undiscounted": float(per_out.sum())}


def _trace(m: Model, P) -> Any:
    """The cohort over time with one matrix for every cycle ((cycles + 1) × states)."""
    import numpy as np

    p = np.array([m.start.get(st, 0.0) for st in m.states])
    trace = [p]
    for _ in range(m.settings.num_cycles):
        p = p @ P
        trace.append(p)
    return np.array(trace)


def cohort(m: Model, strategy: str | None, *, rescale: bool = False) -> tuple[Any, bool]:
    """The strategy's cohort over time by state ((cycles + 1) × states), and whether any probabilities had to be
    rescaled."""
    run = simulate_cohort(m, strategy, rescale=rescale)
    return run.by_state(m.states), run.rescaled


def totals(m: Model, strategy: str | None, *, rescale: bool = False) -> tuple[float, float, bool]:
    """A strategy's discounted (cost, outcome) per person, and whether its probabilities had to be rescaled."""
    run = simulate_cohort(m, strategy, rescale=rescale)
    c = _counting(m, strategy, run)
    return c["cost"], c["outcome"], run.rescaled


def run_strategy(m: Model, strategy: str | None) -> dict[str, Any]:
    s = m.settings
    run = simulate_cohort(m, strategy)
    tr = run.by_state(m.states)  # (cycles + 1) × states
    c = _counting(m, strategy, run)
    occ = c["occ"]
    step = max(1, (len(tr) - 1) // (MAX_TRACE_ROWS - 1))
    rows = list(range(0, len(tr), step))
    if rows[-1] != len(tr) - 1:
        rows.append(len(tr) - 1)
    return {
        "strategy": m.labels[strategy] if strategy else BASE_CASE,
        "cost": c["cost"], "outcome": c["outcome"],
        "cost_undiscounted": c["cost_undiscounted"], "outcome_undiscounted": c["outcome_undiscounted"],
        "time_in_state": {m.labels[st]: float(occ[:, i].sum() * s.cycle_length) for i, st in enumerate(m.states)},
        "final": {m.labels[st]: float(tr[-1, i]) for i, st in enumerate(m.states)},
        "trace": {"cycles": rows, "states": [m.labels[st] for st in m.states],
                  "rows": [[float(x) for x in tr[r]] for r in rows]},
    }


def incremental(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Incremental cost-effectiveness: dominance, extended dominance, ICERs along the frontier."""
    rows = sorted(({"strategy": r["strategy"], "cost": r["cost"], "outcome": r["outcome"], "status": "frontier",
                    "icer": None, "versus": None} for r in results), key=lambda r: (r["cost"], -r["outcome"]))
    for i, r in enumerate(rows):  # strictly dominated: dearer (or equal) and no more effective than something
        for o in rows[:i]:
            if o["outcome"] >= r["outcome"] - _TOL and o is not r:
                r["status"], r["versus"] = "dominated", o["strategy"]
                break
    while True:
        front = [r for r in rows if r["status"] == "frontier"]
        for a, b in zip(front, front[1:], strict=False):
            b["icer"] = (b["cost"] - a["cost"]) / (b["outcome"] - a["outcome"]) if b["outcome"] > a["outcome"] else None
            b["versus"] = a["strategy"]
        ext = None
        for a, b in zip(front[1:], front[2:], strict=False):
            if a["icer"] is not None and b["icer"] is not None and a["icer"] > b["icer"] + _TOL:
                ext = a
                break
        if ext is None:
            break
        ext["status"], ext["icer"] = "extendedly dominated", None
    for r in rows:
        if r["status"] != "frontier":
            r["icer"] = None
    return rows


def analyse(*, root: Path | None = None) -> dict[str, Any]:
    m = load(root=root)
    lab = m.labels
    s = m.settings
    payload: dict[str, Any] = {
        "states": [lab[x] for x in m.states], "strategies": [lab[x] for x in m.strategies] or [BASE_CASE],
        "settings": s.model_dump(exclude={"model_type", *PROVENANCE_FIELDS}),
        "problems": [{"label": lab.get(p.target_id or "", "(model)"), "kind": p.kind, "message": p.message}
                     for p in m.problems],
    }
    if m.problems:
        return payload
    results = [run_strategy(m, st) for st in m.strategy_names()]
    payload["results"] = results
    if len(results) > 1:
        rows = incremental(results)
        payload["incremental"] = rows
        if s.wtp is not None:
            nmb = {r["strategy"]: s.wtp * r["outcome"] - r["cost"] for r in results}
            payload["nmb"] = nmb
            payload["choice"] = max(nmb, key=lambda k: nmb[k])
    payload.update(_gaps(m))
    return payload


def _gaps(m: Model) -> dict[str, list[str]]:
    """What the results rest on that isn't backed yet: states with no cost or utility in any cycle, and transitions
    (a value for every cycle, for some cycles, or a hazard) that are unverified or cite no source."""
    lab = m.labels

    def has(state: str, what: str) -> bool:
        return any(getattr(r, what) is not None for (st, _), rs in
                   [*((k, [v]) for k, v in m.rewards.items()), *m.timed_rewards.items()] if st == state for r in rs)

    entries = [*m.transitions.values(), *(t for ts in m.timed_transitions.values() for t in ts), *m.hazards.values()]

    def links(weak) -> list[str]:  # noqa: ANN001
        return sorted({f"{lab[m.edges[t.target_id][0]]} → {lab[m.edges[t.target_id][1]]}" for t in entries
                       if weak(t)})

    return {"missing_cost": [lab[x] for x in m.states if not has(x, "cost")],
            "missing_utility": [lab[x] for x in m.states if not has(x, "utility")],
            "unverified_transitions": links(lambda t: t.checked is None),
            "unsourced_transitions": links(lambda t: not t.source_id)}


def money(x: float, units: str | None) -> str:
    return f"{units or ''}{x:,.0f}" if units and len(units) <= 2 else f"{x:,.0f}" + (f" {units}" if units else "")



def horizon(settings: dict[str, Any]) -> str:
    """The run's length in words: '30 cycles of 1 year', '12 cycles of 3 months'."""
    n, length, unit = settings["num_cycles"], settings["cycle_length"], str(settings["time_units"])
    if length == 1 and unit.endswith("s"):
        unit = unit[:-1]
    return f"{n} cycle{'' if n == 1 else 's'} of {length:g} {unit}"


def describe(p: dict[str, Any]) -> str:
    if p["problems"]:
        return f"The Markov model is incomplete ({len(p['problems'])} structure problem(s))"
    s = p["settings"]
    cu, ou = s["cost_units"], s["outcome_units"] or "outcome units"
    parts = [f"{len(p['states'])} states over {horizon(s)}"]
    for r in p["results"]:
        parts.append(f"{r['strategy']}: {money(r['cost'], cu)}, {r['outcome']:.3f} {ou}")
    for r in p.get("incremental", []):
        if r["icer"] is not None:
            parts.append(f"ICER of {r['strategy']} vs {r['versus']}: {money(r['icer'], cu)} per {ou}")
        elif r["status"] != "frontier":
            parts.append(f"{r['strategy']} {r['status']}")
    if p.get("choice"):
        parts.append(f"at {money(s['wtp'], cu)} per {ou}, choose {p['choice']}")
    return "; ".join(parts)


def record(payload: dict[str, Any], *, root: Path | None = None) -> tuple[str, str]:
    from latris.operations.analysis_results import record_result

    sha, run = record_result(
        kind="markov-analysis",
        key="markov-analysis",
        payload=payload,
        purpose="simulation",
        algorithm="discrete-time cohort Markov model"
                  + (" with half-cycle correction" if payload["settings"]["half_cycle_correction"] else "")
                  + "; incremental cost-effectiveness with dominance and extended dominance",
        library_version="latris (numpy)",
        summary=describe(payload),
        model_type=MODEL_TYPE,
        metrics={"strategies": len(payload["strategies"]), "choice": payload.get("choice")},
        commit_subject="Analysis: Markov cohort model",
        root=root,
    )
    return sha, run.id
