"""System Dynamics analysis + simulation — pure functions, no file I/O, no commits.

:func:`analyse` is the single source of truth for whether an SD model is
well-formed. It returns typed problems; each readiness validator in
``operations/readiness.py`` reports one category of them, and
:func:`build_model` refuses to compile while any remain. Integration is
delegated to ``_sd_engine`` (the scipy chokepoint) and equation evaluation to
``_sd_eval`` (the simpleeval chokepoint).

Units flow through as pint quantities: every stock, constant and equation
result carries its declared unit, so ``stock units = flow units × time`` and
every other dimensional rule is enforced by ordinary arithmetic rather than by
special-case checks.
"""

from __future__ import annotations

import contextlib
import dataclasses
import logging
import math
from dataclasses import dataclass, field
from typing import Any

from pydantic import ConfigDict, with_config

from latris.operations import _sd_engine
from latris.operations._sd_eval import (
    TIME,
    EquationError,
    Evaluator,
    ParsedEquation,
    parse,
    slugify,
)
from latris.operations.checks.problem import Problem
from latris.operations.units import Quantity, UnitError, describe, is_compatible, parse_unit
from latris.schema import Substrate
from latris.schema.roles import RoleSet
from latris.schema.sd import (
    SDConstantSet,
    SDEquationEntry,
    SDEquationSet,
    SDStockSet,
    SDTableEntry,
    SDTableSet,
)
from latris.schema.settings import SDSettings
from latris.schema.substrate import MECHANISM_EDGE_KINDS

logger = logging.getLogger(__name__)

ROLES: tuple[str, ...] = ("stock", "flow", "auxiliary", "constant", "source_sink")
_COMPUTED = ("flow", "auxiliary")  # roles with an equation
_NAMED = ("stock", "flow", "auxiliary", "constant")  # roles an equation can reference
_MAX_LOOPS_REPORTED = 20

# Problem categories — one per readiness validator.
CLASSIFICATION_GAPS = frozenset({"unclassified", "no_stocks"})
FLOW_GAPS = frozenset({"flow_not_connected", "flow_edge_invalid", "flow_ambiguous", "stock_causal_input"})
LOOP_GAPS = frozenset({"algebraic_loop"})
EQUATION_GAPS = frozenset({
    "missing_equation", "equation_invalid", "unknown_reference", "reference_left_out", "self_reference",
    "name_collision", "missing_information_link", "unused_information_link",
})
VALUE_GAPS = frozenset({"missing_initial_value", "missing_constant_value"})
TABLE_GAPS = frozenset({"missing_table", "unused_table"})
# Diagram-only links that are advisories, not gaps, when the model shares its map with a loop map.
ADVISORY_WHEN_SHARED = frozenset({"stock_causal_input", "unused_information_link"})
UNIT_GAPS = frozenset({
    "units_invalid", "flow_units_incompatible", "units_mismatch", "evaluation_error", "settings_invalid",
})


@dataclass(frozen=True)
class _Link:
    id: str
    from_id: str
    to_id: str


class _UnitsMismatch(EquationError):
    pass


@dataclass
class SDModel:
    """A compiled, validated SD model ready to evaluate."""

    settings: SDSettings
    time_unit: Any
    labels: dict[str, str]
    roles: dict[str, str]
    slugs: dict[str, str]
    stocks: list[str]
    stock_units: dict[str, Any]
    initial: dict[str, float]
    non_negative: set[str]
    constants: dict[str, Any]
    order: list[str]
    equations: dict[str, ParsedEquation]
    eq_units: dict[str, Any]
    unit_text: dict[str, str]  # units as the modeller declared them, for display
    tables: dict[str, SDTableEntry]
    inflows: dict[str, list[str]]
    outflows: dict[str, list[str]]
    evaluator: Evaluator = field(default_factory=Evaluator)
    fast: Any = None  # compiled float functions (``_sd_fast``); shared across value-only copies
    notes: list[str] = field(default_factory=list)  # advisories (e.g. the clock disagrees with the flows)
    hidden: set[str] = field(default_factory=set)  # SMOOTH/DELAY structure: computed, not shown in results


@with_config(ConfigDict(json_schema_serialization_defaults_required=True))  # every field is sent
@dataclass(frozen=True)
class SDSimulationResult:
    times: list[float]
    series: dict[str, list[float]]  # variable id → magnitudes in its declared unit
    units: dict[str, str]
    roles: dict[str, str]
    labels: dict[str, str]
    time_units: str
    method: str
    algorithm: str
    library_version: str
    success: bool
    message: str
    settings: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


# ── analysis ─────────────────────────────────────────────────────────


def role_map(roles: RoleSet) -> dict[str, str]:
    return {e.target_id: e.value for e in roles.entries if e.value in ROLES}


def _settings_problems(settings: SDSettings) -> list[Problem]:
    out = []
    if settings.final_time <= settings.initial_time:
        out.append(Problem("", "settings_invalid", "final time must be after initial time"))
    if settings.dt <= 0:
        out.append(Problem("", "settings_invalid", "dt must be positive"))
    elif settings.dt > settings.final_time - settings.initial_time > 0:
        out.append(Problem("", "settings_invalid", "dt is longer than the whole simulation"))
    if settings.saveper is not None and settings.saveper <= 0:
        out.append(Problem("", "settings_invalid", "the reporting interval must be positive"))
    try:
        unit = parse_unit(settings.time_units)
        if not is_compatible(unit, parse_unit("second")):
            out.append(Problem("", "settings_invalid", f"time units {settings.time_units!r} are not a time"))
    except UnitError as exc:
        out.append(Problem("", "settings_invalid", f"time units: {exc}"))
    return out


def analyse(
    substrate: Substrate,
    roles: RoleSet,
    equations: SDEquationSet,
    stocks: SDStockSet,
    constants: SDConstantSet,
    tables: SDTableSet,
    settings: SDSettings | None = None,
    *,
    entity_ids: list[str] | None = None,
    edge_ids: list[str] | None = None,
    lenient: bool = False,
) -> tuple[SDModel | None, list[Problem]]:
    """Check an SD model end to end; return the compiled model (if sound) and every problem.

    SMOOTH / DELAY calls are expanded into hidden stocks and flows first (``_sd_delays``).

    ``lenient``: the model shares its map with a loop map, so a causal link into a stock or one an
    equation doesn't use is the loop map's, not a fault — reported as an advisory, never blocking.
    A sound model comes back with its advisories as the problem list.
    """
    from latris.operations import _sd_delays

    if _sd_delays.uses_delays([e.expression for e in equations.entries]):
        return _analyse_with_delays(substrate, roles, equations, stocks, constants, tables, settings,
                                    entity_ids=entity_ids, edge_ids=edge_ids, lenient=lenient)
    return _analyse_core(substrate, roles, equations, stocks, constants, tables, settings,
                         entity_ids=entity_ids, edge_ids=edge_ids, lenient=lenient)


def _analyse_with_delays(
    substrate: Substrate,
    roles: RoleSet,
    equations: SDEquationSet,
    stocks: SDStockSet,
    constants: SDConstantSet,
    tables: SDTableSet,
    settings: SDSettings | None,
    *,
    entity_ids: list[str] | None,
    edge_ids: list[str] | None,
    lenient: bool = False,
) -> tuple[SDModel | None, list[Problem]]:
    from latris.operations import _sd_delays

    settings = settings or SDSettings()

    def rewritten(mode: str, labels: dict[str, str] | None = None) -> tuple[SDEquationSet, list[_sd_delays.Call]]:
        entries: list[SDEquationEntry] = []
        calls: list[_sd_delays.Call] = []
        for e in equations.entries:
            if _sd_delays.uses_delays([e.expression]):
                text, found = _sd_delays.rewrite(e.expression, e.target_id, len(calls), mode,
                                                 (labels or {}).get(e.target_id, ""))
                calls.extend(found)
                entries.append(e.model_copy(update={"expression": text}))
            else:
                entries.append(e)
        return SDEquationSet(entries=entries), calls

    try:
        stand_in, calls = rewritten("stand-in")
    except (ValueError, SyntaxError) as exc:
        owner = next((e.target_id for e in equations.entries if _sd_delays.uses_delays([e.expression])), "")
        return None, [Problem(owner, "equation_invalid", str(exc))]

    first, problems = _analyse_core(substrate, roles, stand_in, stocks, constants, tables, settings,
                                    entity_ids=entity_ids, edge_ids=edge_ids, lenient=lenient)
    if first is None:
        return None, problems

    y0 = [first.initial[s] for s in first.stocks]
    names = _base_names(first, settings.initial_time, y0)
    for v, q in evaluate_step(first, settings.initial_time, y0).items():
        names[first.slugs[v]] = q
    by_slug = {slug: i for i, slug in first.slugs.items()}
    for call in calls:
        call.owner_label = first.labels.get(call.owner, call.owner)
        px, pt = parse(call.x), parse(call.t)
        call.x_reads = [by_slug[n] for n in sorted(px.names) if n in by_slug]
        call.t_reads = [by_slug[n] for n in sorted(pt.names) if n in by_slug]
        x = first.evaluator.evaluate(px, names)
        t = first.evaluator.evaluate(pt, names)
        if isinstance(x, Quantity):
            call.x_units, call.x0 = describe(x.units), float(x.magnitude)
        else:
            call.x_units, call.x0 = "dimensionless", float(x)
        if isinstance(t, Quantity):
            if not is_compatible(t.units, first.time_unit):
                return None, [Problem(call.owner, "units_mismatch",
                                        f"the delay time in {call.fname}({call.x}, {call.t}) is in "
                                        f"{describe(t.units)}; it must be a time")]
            call.t0 = float(t.to(first.time_unit).magnitude)
        else:
            call.t_bare, call.t0 = True, float(t)
        if call.t0 <= 0:
            return None, [Problem(call.owner, "evaluation_error",
                                    f"the delay time in {call.fname}({call.x}, {call.t}) must be positive")]

    expanded_eqs, _ = rewritten("expanded", first.labels)
    ex = _sd_delays.expand(calls, clock=settings.time_units)
    model, problems = _analyse_core(
        Substrate(entities=[*substrate.entities, *ex.entities], edges=[*substrate.edges, *ex.edges]),
        RoleSet(entries=[*roles.entries, *ex.roles]),
        SDEquationSet(entries=[*expanded_eqs.entries, *ex.equations]),
        SDStockSet(entries=[*stocks.entries, *ex.stocks]),
        SDConstantSet(entries=[*constants.entries, *ex.constants]),
        tables,
        settings,
        entity_ids=None if entity_ids is None else [*entity_ids, *(e.id for e in ex.entities)],
        edge_ids=None if edge_ids is None else [*edge_ids, *(e.id for e in ex.edges)],
        lenient=lenient,
    )
    if model is not None:
        model.hidden = set(ex.hidden)
    return model, problems


def _analyse_core(
    substrate: Substrate,
    roles: RoleSet,
    equations: SDEquationSet,
    stocks: SDStockSet,
    constants: SDConstantSet,
    tables: SDTableSet,
    settings: SDSettings | None = None,
    *,
    entity_ids: list[str] | None = None,
    edge_ids: list[str] | None = None,
    lenient: bool = False,
) -> tuple[SDModel | None, list[Problem]]:
    check = _Analysis(substrate, roles, settings or SDSettings(), entity_ids, edge_ids, lenient)
    check.classification()
    check.plumbing()
    check.names()
    check.equations(equations)
    check.tables(tables)
    check.values(stocks, constants)
    check.algebraic_loops()
    check.units()
    if check.problems:
        return None, check.problems + check.advisories
    return check.compile()


class _Analysis:
    """One analysis of an SD model: the phases in order, each adding the problems it finds.

    Each phase leaves what later ones read on the instance (the plumbing's inflows and outflows, the
    parsed equations, the units); ``compile`` builds the model once no phase has found a problem.
    """

    def __init__(
        self,
        substrate: Substrate,
        roles: RoleSet,
        settings: SDSettings,
        entity_ids: list[str] | None,
        edge_ids: list[str] | None,
        lenient: bool,
    ) -> None:
        self.settings = settings
        self.lenient = lenient
        labels = self.labels = {e.id: e.label for e in substrate.entities}
        in_view = self.in_view = set(entity_ids) if entity_ids is not None else set(labels)
        edge_view = set(edge_ids) if edge_ids is not None else {e.id for e in substrate.edges}
        edges = [e for e in substrate.edges if e.id in edge_view and e.from_id in in_view and e.to_id in in_view]
        self.flow_edges = [e for e in edges if e.kind == "flow"]
        self.edge_label = {
            e.id: f"{labels.get(e.from_id, e.from_id)} → {labels.get(e.to_id, e.to_id)}" for e in edges
        }

        # Model boundary. The SD model is whatever has an SD role, plus anything a
        # flow edge touches (flow edges are SD-only). Causal edges count only when
        # they point INTO the model — those are its information links. A causal
        # edge leaving the model, or one between two non-SD entities (say, the rest
        # of a CLD on the same substrate), is outside the SD view and ignored.
        roles_of = self.roles_of = {k: v for k, v in role_map(roles).items() if k in in_view}
        # A factor that holds an SD role and isn't among the factors given is one a person left out of the
        # simulation (``operations/membership.py``): its role and values are kept for when it is put back,
        # and an equation that still names it can't be worked out (``_references``).
        self.left_out = {slugify(labels[k]): k for k, v in role_map(roles).items()
                         if k not in in_view and k in labels and v in _NAMED}
        members = set(roles_of) | {n for e in self.flow_edges for n in (e.from_id, e.to_id)}
        causal = [e for e in edges if e.kind in MECHANISM_EDGE_KINDS and e.to_id in members]
        if lenient:  # links from loop-map factors aren't the simulation's (membership.outside_links reports them)
            causal = [e for e in causal if e.from_id in members]
        self.causal = causal
        self.nodes = members | {e.from_id for e in causal}
        self.problems: list[Problem] = []
        self.advisories: list[Problem] = []

    def name(self, i: str) -> str:
        return self.labels.get(i, i)

    def add(self, target: str, gap: str, msg: str) -> None:
        if self.lenient and gap in ADVISORY_WHEN_SHARED:
            self.advisories.append(Problem(target, gap, msg, "advisory"))
        else:
            self.problems.append(Problem(target, gap, msg))

    def classification(self) -> None:
        """1. Every node has an SD role, and there is a stock."""
        add, roles_of = self.add, self.roles_of
        for n in sorted(self.nodes, key=self.name):
            if n not in roles_of:
                add(n, "unclassified",
                    "Not classified for System Dynamics. "
                    "Set its role: stock, flow, auxiliary, constant, or source_sink.")
        if "stock" not in roles_of.values():
            add("", "no_stocks",
                "The SD model has no stocks yet. Classify at least one with `sd set-role <node> stock`.")

    def plumbing(self) -> None:
        """2. Stock-and-flow plumbing: which flows fill and drain which stocks."""
        add, roles_of, edge_label, name = self.add, self.roles_of, self.edge_label, self.name
        inflows: dict[str, list[str]] = {}
        outflows: dict[str, list[str]] = {}
        upstream: dict[str, list[str]] = {}
        downstream: dict[str, list[str]] = {}
        ends = ("stock", "source_sink")
        for e in self.flow_edges:
            ra, rb = roles_of.get(e.from_id), roles_of.get(e.to_id)
            if ra is None or rb is None:
                continue  # classification gap already reported
            if ra in ends and rb == "flow":
                upstream.setdefault(e.to_id, []).append(e.from_id)
                if ra == "stock":
                    outflows.setdefault(e.from_id, []).append(e.to_id)
            elif ra == "flow" and rb in ends:
                downstream.setdefault(e.from_id, []).append(e.to_id)
                if rb == "stock":
                    inflows.setdefault(e.to_id, []).append(e.from_id)
            else:
                add(e.id, "flow_edge_invalid",
                    f"Flow edge {edge_label[e.id]} must run between a stock (or source/sink cloud) and a flow "
                    f"({ra} → {rb}). Use a causal edge for information links.")
        for n in sorted((n for n, r in roles_of.items() if r == "flow"), key=name):
            ups, downs = upstream.get(n, []), downstream.get(n, [])
            if not any(roles_of.get(s) == "stock" for s in ups + downs):
                add(n, "flow_not_connected",
                    "Flow does not fill or drain any stock. Connect it with links of kind 'flow' "
                    "(`latris edge add --kind flow`): flow → stock fills the stock, stock → flow drains it."
                    + self._causal_to_stock(n))
            if len(ups) > 1 or len(downs) > 1:
                add(n, "flow_ambiguous",
                    "A flow moves material from at most one place to at most one place; split it into separate flows.")
        for e in self.causal:
            if roles_of.get(e.to_id) == "stock":
                is_flow = roles_of.get(e.from_id) == "flow"
                add(e.id, "stock_causal_input",
                    f"Stocks change only through flows; {edge_label[e.id]} points an information link at a stock. "
                    + ("It comes from a flow: if the flow fills or drains this stock, add a link of kind 'flow' "
                       "between them (flow → stock fills, stock → flow drains)." if is_flow else
                       "Route the influence through a flow's equation instead."))
        self.inflows, self.outflows = inflows, outflows

    def _causal_to_stock(self, flow: str) -> str:
        """For an unconnected flow: the information links (causal or general) that already join it to a stock,
        which usually mean the flow link was drawn as one (a loop map quantified in place)."""
        joined = [self.edge_label[e.id] for e in self.causal
                  if (e.from_id == flow and self.roles_of.get(e.to_id) == "stock")
                  or (e.to_id == flow and self.roles_of.get(e.from_id) == "stock")]
        if not joined:
            return ""
        return (f" {', '.join(joined)} {'is an information link' if len(joined) == 1 else 'are information links'}"
                ": it carries information for an equation, not material, so add the flow link beside it.")

    def names(self) -> None:
        """3. Names: the name each variable goes by in equations, and that no two share one."""
        name = self.name
        named = self.named = {n: r for n, r in self.roles_of.items() if r in _NAMED}
        slugs = self.slugs = {n: slugify(name(n)) for n in named}
        by_slug: dict[str, list[str]] = {}
        for n, s in slugs.items():
            by_slug.setdefault(s, []).append(n)
        for s, ids in by_slug.items():
            if len(ids) > 1:
                for i in ids:
                    self.add(i, "name_collision",
                             f"Equation name '{s}' is shared by {', '.join(name(x) for x in ids)}; rename one of them.")
        self.resolve = {s: ids[0] for s, ids in by_slug.items() if len(ids) == 1}

    def equations(self, equations: SDEquationSet) -> None:
        """4. Equations, what they refer to, and the information links that show it."""
        add, roles_of, name = self.add, self.roles_of, self.name
        computed = self.computed = sorted((n for n, r in roles_of.items() if r in _COMPUTED), key=name)
        eq_entries = self.eq_entries = {e.target_id: e for e in equations.entries}
        parsed: dict[str, ParsedEquation] = {}
        refs: dict[str, set[str]] = {}
        linked = {(e.from_id, e.to_id) for e in self.causal} | {
            pair for e in self.flow_edges for pair in ((e.from_id, e.to_id), (e.to_id, e.from_id))
        }
        for v in computed:
            entry = eq_entries.get(v)
            if entry is None:
                add(v, "missing_equation",
                    f"{roles_of[v].capitalize()} has no equation. Set one with `sd set-equation`.")
                continue
            try:
                p = parse(entry.expression)
            except EquationError as exc:
                add(v, "equation_invalid", str(exc))
                continue
            parsed[v] = p
            refs[v] = self._references(v, p, linked)
        for e in self.causal:
            v = e.to_id
            if v in parsed and roles_of.get(e.from_id) in _NAMED and e.from_id not in refs.get(v, set()):
                add(e.id, "unused_information_link",
                    f"The diagram claims {self.edge_label[e.id]}, but {name(v)}'s equation doesn't use "
                    f"{name(e.from_id)}.")
        self.parsed, self.refs = parsed, refs

    def _references(self, v: str, p: ParsedEquation, linked: set[tuple[str, str]]) -> set[str]:
        """The variables *v*'s equation reads; each must exist, not be *v*, and be linked to it."""
        add, name, resolve = self.add, self.name, self.resolve
        deps: set[str] = set()
        for ref in sorted(p.names):
            target = resolve.get(ref)
            if target is None and ref in self.left_out:
                gone = name(self.left_out[ref])
                add(v, "reference_left_out",
                    f"Equation refers to '{ref}', and {gone} is left out of the simulation: put {gone} back, or "
                    "change the equation so it doesn't need it.")
                continue
            if target is None:
                known = ", ".join(sorted(resolve)) or "(none)"
                add(v, "unknown_reference", f"Equation refers to '{ref}', which is not an SD variable. Known: {known}.")
                continue
            if target == v:
                add(v, "self_reference", "Equation refers to itself; only stocks may accumulate their own history.")
                continue
            deps.add(target)
            if (target, v) not in linked:
                add(v, "missing_information_link",
                    f"Equation uses {name(target)} but the diagram has no link {name(target)} → {name(v)}. "
                    f"Add a causal edge so the diagram shows the dependency.")
        return deps

    def tables(self, tables: SDTableSet) -> None:
        """5. Tables: one for each equation that calls TABLE(), and none unused."""
        parsed = self.parsed
        table_map = self.table_map = {t.target_id: t for t in tables.entries}
        for v, p in parsed.items():
            if p.uses_table and v not in table_map:
                self.add(v, "missing_table",
                         "Equation calls TABLE() but no table is defined. Add one with `sd set-table`.")
        for t in table_map:
            if t in self.in_view and (t not in parsed or not parsed[t].uses_table):
                self.add(t, "unused_table", "A table is defined but this variable's equation never calls TABLE().")

    def values(self, stocks: SDStockSet, constants: SDConstantSet) -> None:
        """6. Values: each stock's initial value and each constant's value."""
        named = self.named
        stock_entries = self.stock_entries = {s.target_id: s for s in stocks.entries}
        const_entries = self.const_entries = {c.target_id: c for c in constants.entries}
        for n in sorted(named, key=self.name):
            if named[n] == "stock" and n not in stock_entries:
                self.add(n, "missing_initial_value", "Stock has no initial value. Set one with `sd set-initial-value`.")
            if named[n] == "constant" and n not in const_entries:
                self.add(n, "missing_constant_value", "Constant has no value. Set one with `sd set-constant`.")

    def algebraic_loops(self) -> None:
        """7. Algebraic loops among instantaneous variables."""
        from latris.operations.graph_analysis import find_loops, topological_sort

        name = self.name
        computed_set = set(self.computed)
        dep_links = [_Link(f"{d}>{v}", d, v) for v, ds in self.refs.items() for d in ds if d in computed_set]
        dep_links += [
            _Link(e.id, e.from_id, e.to_id)
            for e in self.causal if e.from_id in computed_set and e.to_id in computed_set
        ]
        try:
            topological_sort(dep_links)
        except ValueError:
            for loop in find_loops(dep_links, cap=_MAX_LOOPS_REPORTED):  # stop there, not after listing all
                path = " → ".join(name(n) for n in (*loop.node_ids, loop.node_ids[0]))
                self.add(loop.node_ids[0], "algebraic_loop",
                         f"Algebraic loop among instantaneous variables: {path}. Break it with a stock "
                         f"(e.g. a perception or smoothing delay).")
        self.dep_links = dep_links

    def _unit_of(self, target: str, spec: str, what: str) -> Any:
        try:
            return parse_unit(spec)
        except UnitError as exc:
            self.add(target, "units_invalid", f"{what}: {exc}")
            return None

    def units(self) -> None:
        """8. Units and settings: every declared unit parses, and flows are in stock units per time."""
        named, unit_of = self.named, self._unit_of
        stock_entries, const_entries, eq_entries = self.stock_entries, self.const_entries, self.eq_entries
        self.problems.extend(_settings_problems(self.settings))
        time_unit = None
        with contextlib.suppress(UnitError):  # reported by _settings_problems above
            time_unit = parse_unit(self.settings.time_units)

        stock_units = {n: unit_of(n, stock_entries[n].units, "initial value units")
                       for n in named if named[n] == "stock" and n in stock_entries}
        const_q = {}
        for n in named:
            if named[n] == "constant" and n in const_entries:
                u = unit_of(n, const_entries[n].units, "constant units")
                if u is not None:
                    const_q[n] = Quantity(const_entries[n].value, u)
        eq_units = {v: unit_of(v, eq_entries[v].units, "equation units") for v in self.parsed}
        for t, entry in self.table_map.items():
            unit_of(t, entry.x_units, "table input units")
            unit_of(t, entry.y_units, "table output units")
        self.time_unit, self.stock_units, self.const_q, self.eq_units = time_unit, stock_units, const_q, eq_units
        if time_unit is not None:
            self._flow_units()

    def _flow_units(self) -> None:
        """A flow in or out of a stock is in the stock's units per time unit."""
        name, time_unit, eq_entries = self.name, self.time_unit, self.eq_entries
        if time_unit is None:
            return
        inflows, outflows = self.inflows, self.outflows
        for s in sorted(set(inflows) | set(outflows), key=name):
            su = self.stock_units.get(s)
            if su is None:
                continue
            needed = su / time_unit
            for f in inflows.get(s, []) + outflows.get(s, []):
                fu = self.eq_units.get(f)
                if fu is not None and not is_compatible(fu, needed):
                    stock_text = self.stock_entries[s].units
                    self.add(f, "flow_units_incompatible",
                             f"Flow {name(f)} is in {eq_entries[f].units}, but it moves material in or out of stock "
                             f"{name(s)} ({stock_text}), so it must be in stock units per time unit, "
                             f"e.g. ({stock_text})/{describe(time_unit)}.")

    def compile(self) -> tuple[SDModel | None, list[Problem]]:
        """9. Compile, and evaluate once at the initial time."""
        from latris.operations.graph_analysis import topological_sort

        name, named, parsed, dep_links = self.name, self.named, self.parsed, self.dep_links
        stock_entries, const_entries, eq_entries = self.stock_entries, self.const_entries, self.eq_entries
        problems, advisories = self.problems, self.advisories
        order = sorted((v for v in self.computed if not any(v in (lk.from_id, lk.to_id) for lk in dep_links)), key=name)
        order += [v for v in topological_sort(dep_links) if v not in order]
        stock_ids = sorted((n for n in named if named[n] == "stock"), key=name)
        model = SDModel(
            settings=self.settings,
            time_unit=self.time_unit,
            labels={n: name(n) for n in named},
            roles=named,
            slugs=self.slugs,
            stocks=stock_ids,
            stock_units=self.stock_units,
            initial={s: stock_entries[s].initial_value for s in stock_ids},
            non_negative={s for s in stock_ids if stock_entries[s].non_negative},
            constants=self.const_q,
            order=order,
            equations=parsed,
            eq_units=self.eq_units,
            unit_text={
                **{s: stock_entries[s].units for s in stock_ids},
                **{v: eq_entries[v].units for v in parsed},
                **{c: const_entries[c].units for c in self.const_q},
            },
            tables={t: e for t, e in self.table_map.items() if t in parsed},
            inflows=self.inflows,
            outflows=self.outflows,
        )
        problems.extend(_trial(model))
        if not problems:
            model.notes.extend(clock_notes(model))
        return (None, problems + advisories) if problems else (model, advisories)


_CLOCK_UNITS = ("second", "minute", "hour", "day", "week", "month", "year")


def clock_notes(model: SDModel) -> list[str]:
    """Warn when the flows' time unit isn't the clock's: '--final-time 36' would mean 36 of the wrong unit."""
    per: dict[str, list[str]] = {}
    for s in model.stocks:
        for f in model.inflows.get(s, []) + model.outflows.get(s, []):
            try:
                span = Quantity(1.0, model.stock_units[s] / model.eq_units[f]).to(model.time_unit).magnitude
            except Exception:  # noqa: BLE001 - units already checked; anything odd isn't a clock issue
                continue
            if abs(span - 1.0) <= 1e-9:
                continue
            name = next(
                (u for u in _CLOCK_UNITS
                 if abs(Quantity(1.0, model.stock_units[s] / model.eq_units[f]).to(u).magnitude - 1.0) < 1e-9),
                None,
            )
            per.setdefault(name or f"{span:g} {model.settings.time_units}", []).append(model.labels[f])
    out = []
    clock = model.settings.time_units
    for unit, flows in per.items():
        shown = ", ".join(flows[:3]) + (f" and {len(flows) - 3} more" if len(flows) > 3 else "")
        out.append(
            f"Flows are per {unit} ({shown}) but the clock runs in {clock}: times like --final-time are in {clock}. "
            f"If the model is in {unit}s, set the clock with `latris sd set-settings --time-units {unit}`."
        )
    return out


def _base_names(model: SDModel, t: float, y: list[float]) -> dict[str, Any]:
    names: dict[str, Any] = {TIME: Quantity(t, model.time_unit)}
    for i, s in enumerate(model.stocks):
        names[model.slugs[s]] = Quantity(y[i], model.stock_units[s])
    for c, q in model.constants.items():
        names[model.slugs[c]] = q
    return names


def _coerce(model: SDModel, v: str, value: Any) -> Any:
    unit = model.eq_units[v]
    if isinstance(value, bool):
        raise EquationError(
            f"equation for {model.labels[v]} yields true/false; wrap the condition in IF_THEN_ELSE", target_id=v
        )
    if isinstance(value, int | float):
        return Quantity(float(value), unit)  # a bare-number equation takes its declared units
    try:
        return value.to(unit)
    except Exception as exc:
        raise _UnitsMismatch(
            f"equation for {model.labels[v]} yields {describe(value.units)} but its declared units are "
            f"{model.unit_text[v]}",
            target_id=v,
        ) from exc


def _evaluate(model: SDModel, v: str, names: dict[str, Any]) -> Any:
    try:
        raw = model.evaluator.evaluate(model.equations[v], names, table=model.tables.get(v))
    except EquationError as exc:
        raise EquationError(f"{model.labels[v]}: {exc}", target_id=v) from exc
    return _coerce(model, v, raw)


def _trial(model: SDModel) -> list[Problem]:
    """Evaluate every equation once at the initial time, reporting each failure."""
    y0 = [model.initial[s] for s in model.stocks]
    names = _base_names(model, model.settings.initial_time, y0)
    failed: set[str] = set()
    out: list[Problem] = []
    for v in model.order:
        if any(d in failed for d in _deps(model, v)):
            failed.add(v)
            continue
        try:
            names[model.slugs[v]] = _evaluate(model, v, names)
        except _UnitsMismatch as exc:
            failed.add(v)
            out.append(Problem(v, "units_mismatch", str(exc)))
        except EquationError as exc:
            failed.add(v)
            out.append(Problem(v, "evaluation_error", str(exc)))
    return out


def _deps(model: SDModel, v: str) -> list[str]:
    by_slug = {s: i for i, s in model.slugs.items()}
    return [by_slug[n] for n in model.equations[v].names if n in by_slug and by_slug[n] in model.equations]


def build_model(*args: Any, **kwargs: Any) -> SDModel:
    """:func:`analyse`, raising if the model isn't ready to simulate."""
    model, problems = analyse(*args, **kwargs)
    if model is None:
        gaps = [p for p in problems if p.severity == "gap"]
        substrate = args[0] if args else kwargs["substrate"]
        labels = {e.id: e.label for e in substrate.entities}
        labels.update({e.id: f"{labels.get(e.from_id, e.from_id)} → {labels.get(e.to_id, e.to_id)}"
                       for e in substrate.edges})

        def text(p: Problem) -> str:
            who = labels.get(p.target_id)
            return f"{who}: {p.message.rstrip('.')}" if who and who not in p.message else p.message.rstrip(".")

        shown = "; ".join(text(p) for p in gaps[:3])
        more = f" (+{len(gaps) - 3} more)" if len(gaps) > 3 else ""
        raise EquationError(f"SD model is not ready to simulate: {shown}{more}. See `check structure --type sd`.")
    return model


# ── evaluation + simulation ──────────────────────────────────────────


def evaluate_step(model: SDModel, t: float, y: list[float]) -> dict[str, Any]:
    """One dependency-ordered pass: every flow and auxiliary at time ``t`` given stock values ``y``."""
    names = _base_names(model, t, y)
    out: dict[str, Any] = {}
    for v in model.order:
        value = _evaluate(model, v, names)
        names[model.slugs[v]] = value
        out[v] = value
    return out


def baseline_names(model: SDModel) -> dict[str, Any]:
    """Every name an equation can read at the initial time, stocks at their initial values: the clock,
    the stocks, the constants and each computed variable (by slug)."""
    names = _base_names(model, model.settings.initial_time, [model.initial[s] for s in model.stocks])
    for v in model.order:
        names[model.slugs[v]] = _evaluate(model, v, names)
    return names


def evaluate_variable(model: SDModel, v: str, names: dict[str, Any]) -> Any:
    """Variable ``v``'s equation over ``names`` (in its declared units); the others are left as given."""
    return _evaluate(model, v, names)


def derivatives(model: SDModel, t: float, y: list[float]) -> list[float]:
    """dS/dt for every stock, in each stock's units per time unit."""
    values = evaluate_step(model, t, y)
    out = []
    for s in model.stocks:
        rate_unit = model.stock_units[s] / model.time_unit
        net = Quantity(0.0, rate_unit)
        for f in model.inflows.get(s, []):
            net = net + values[f]
        for f in model.outflows.get(s, []):
            net = net - values[f]
        out.append(float(net.to(rate_unit).magnitude))
    return out


def with_values(
    model: SDModel,
    *,
    constants: dict[str, Any] | None = None,
    initial: dict[str, float] | None = None,
    settings: SDSettings | None = None,
) -> SDModel:
    """A copy of ``model`` with some constants (pint quantities) or initial stock values replaced.

    Structure, equations and the compiled fast path are shared, so sweeps over
    values skip re-analysis. Callers are responsible for unit-compatible values
    (see ``sd_scenarios.apply_overrides``).
    """
    return dataclasses.replace(
        model,
        constants={**model.constants, **(constants or {})},
        initial={**model.initial, **(initial or {})},
        settings=settings or model.settings,
    )


def fast_model(model: SDModel) -> Any:
    """The model's compiled float functions, or ``None`` if it must use the pint path."""
    from latris.operations import _sd_fast

    if model.fast is None:
        model.fast = _sd_fast.compile_model(model) or False
    return model.fast or None


def simulate(model: SDModel, *, fast: bool = True, include_hidden: bool = False) -> SDSimulationResult:
    """Integrate the model over its settings' horizon; report stocks, flows and auxiliaries.

    ``fast`` uses the compiled float path when the model allows it (identical
    results to solver precision); ``fast=False`` forces the pint reference path.
    """
    st = model.settings
    interval = st.saveper or st.dt
    compiled = fast_model(model) if fast else None
    consts = compiled.constants_vector(model) if compiled else []

    def rhs(t: float, y: list[float]) -> list[float]:
        try:
            if compiled is not None:
                try:
                    return compiled.deriv(t, y, consts)
                except Exception as fast_exc:
                    derivatives(model, t, y)  # the reference path names the failing equation
                    raise EquationError(f"cannot evaluate the model: {fast_exc}") from fast_exc
            return derivatives(model, t, y)
        except EquationError as exc:
            raise EquationError(f"at {TIME}={t:.6g} {st.time_units}: {exc}", target_id=exc.target_id) from exc

    y0 = [model.initial[s] for s in model.stocks]
    engine = _sd_engine.integrate(
        rhs, y0, st.initial_time, st.final_time, method=st.integration_method, dt=st.dt, interval=interval
    )

    series: dict[str, list[float]] = {s: [] for s in model.stocks}
    series.update({v: [] for v in model.order})
    for t, y in zip(engine.times, engine.states, strict=True):
        for s, val in zip(model.stocks, y, strict=True):
            series[s].append(val)
        if compiled is not None:
            try:
                vals = compiled.values(t, y, consts)
            except Exception as exc:  # noqa: BLE001 — the fast path's failure falls back to the evaluator, which reports it
                logger.debug("compiled step failed at t=%s, evaluating instead: %s", t, exc)
                vals = None
            if vals is not None:
                for v, x in zip(model.order, vals, strict=True):
                    series[v].append(x / compiled.out_factor[v])
                continue
        for v, q in evaluate_step(model, t, y).items():
            series[v].append(float(q.magnitude))

    success, message = engine.success, engine.message
    if any(not math.isfinite(x) for vals in series.values() for x in vals):
        success, message = False, "simulation produced non-finite values (overflow or instability); try a smaller dt"

    warnings = list(model.notes)
    for s in sorted(model.non_negative, key=lambda i: model.labels[i]):
        low = min(series[s]) if series[s] else 0.0
        if low < -1e-9:
            warnings.append(
                f"Stock {model.labels[s]} went negative (min {low:.6g} {model.unit_text[s]}) "
                f"although it is marked non-negative; limit its outflows."
            )

    if not include_hidden and model.hidden:
        series = {k: v for k, v in series.items() if k not in model.hidden}
    units = {i: model.unit_text[i] for i in series}
    return SDSimulationResult(
        times=engine.times,
        series=series,
        units=units,
        roles={i: model.roles[i] for i in series},
        labels={i: model.labels[i] for i in series},
        time_units=st.time_units,
        method=st.integration_method,
        algorithm=engine.algorithm,
        library_version=engine.library_version,
        success=success,
        message=message,
        settings=st.model_dump(mode="json"),
        warnings=warnings,
    )
