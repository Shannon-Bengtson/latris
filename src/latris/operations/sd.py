"""System Dynamics operations — roles, equations, values, tables, check, simulate.

Each mutation upserts one parameter Set, dumps it, and auto-commits, returning
``(model, commit_sha)`` per the operations convention. Classification is a view
role (``views/roles/sd-roles.yaml``) written through ``operations/view_roles``.

Storage:
- ``views/parameters/sd-equations.yaml``     — :class:`SDEquationSet`
- ``views/parameters/sd-initial_value.yaml`` — :class:`SDStockSet`
- ``views/parameters/sd-constant.yaml``      — :class:`SDConstantSet`
- ``views/parameters/sd-table.yaml``         — :class:`SDTableSet`

Simulation settings are per-run (built from overrides), not persisted — the
same as BN and FCM settings today.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from latris.operations import ranges, sd_inference, sd_scenarios
from latris.operations._resolve import resolve_entity
from latris.operations._sd_eval import parse, slugify
from latris.operations.checks.problem import Problem
from latris.operations.commit import auto_commit
from latris.operations.sd_inference import SDSimulationResult
from latris.operations.units import parse_unit
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model, load_model_or_default
from latris.schema import Substrate
from latris.schema.common import PROVENANCE_FIELDS, ProvenanceOrigin, default_origin
from latris.schema.model_types import get_model_type
from latris.schema.roles import RoleSet
from latris.schema.sd import (
    SDConstantEntry,
    SDConstantSet,
    SDEquationEntry,
    SDEquationSet,
    SDStockEntry,
    SDStockSet,
    SDStoredSettings,
    SDTableEntry,
    SDTableSet,
    TablePoint,
)
from latris.schema.settings import SDSettings

if TYPE_CHECKING:
    from latris.operations.checks.structure import ValidationContext

_MODEL_TYPE = "sd"


# ── storage helpers ──────────────────────────────────────────────────


def _path(paths, attribute: str) -> Path:
    return paths.view_attribute_path(_MODEL_TYPE, attribute)


def _load(paths, cls, attribute: str):
    p = _path(paths, attribute)
    return load_model_or_default(cls, p)



def _load_roles(paths) -> RoleSet:
    p = paths.role_path(_MODEL_TYPE)
    return load_model_or_default(RoleSet, p)


def _resolve(paths, target: str) -> tuple[Substrate, str, str]:
    substrate = load_model(Substrate, paths.conceptual_yaml)
    entity = resolve_entity(target, substrate.entities)
    return substrate, entity.id, entity.label


def _require_role(paths, entity_id: str, label: str, allowed: tuple[str, ...], action: str) -> str:
    role = sd_inference.role_map(_load_roles(paths)).get(entity_id)
    if role not in allowed:
        need = " or ".join(allowed)
        have = f"is classified as {role}" if role else "has no SD role yet"
        raise ValueError(
            f"{label!r} {have}; {action} needs a {need}. Classify it first: `sd set-role {label!r} {allowed[0]}`"
        )
    return role


def _upsert(store, entry) -> None:
    store.entries = [e for e in store.entries if e.target_id != entry.target_id]
    store.entries.append(entry)


# ── classification ───────────────────────────────────────────────────


def set_role(target: str, role: str, *, root: Path | None = None) -> tuple[str, str]:
    """Classify an entity as stock, flow, auxiliary, constant, or source_sink."""
    from latris.operations import view_roles

    paths = require_project(root)
    _, entity_id, _ = _resolve(paths, target)
    return view_roles.set_role(entity_id, _MODEL_TYPE, role, root=paths.root)


def unset_role(target: str, *, root: Path | None = None) -> tuple[str, int, str]:
    """Take a factor out of the simulation: drop its SD role and its SD values (equation, constant,
    initial value, table, uncertainty range). The factor, its links and citations stay — it remains in
    the loop map. Returns ``(entity_id, rows_removed, commit_sha)``.
    """
    from latris.operations._cascade import cascade_model_type

    paths = require_project(root)
    _, entity_id, label = _resolve(paths, target)
    if entity_id not in {e.target_id for e in _load_roles(paths).entries}:
        raise ValueError(f"{label!r} has no SD role")
    changed, removed = cascade_model_type(paths, _MODEL_TYPE, [entity_id])
    sha = auto_commit(
        paths.root,
        subject=f"SD: take {label} out of the simulation",
        body=f"target: {entity_id}\nrows removed: {removed}",
        paths=changed,
    )
    return entity_id, removed, sha


def get_roles(*, root: Path | None = None) -> RoleSet:
    return _load_roles(require_project(root))


# ── parameters ───────────────────────────────────────────────────────


def set_equation(
    target: str,
    expression: str,
    units: str,
    *,
    origin: ProvenanceOrigin = "human-direct",
    source_id: str | None = None,
    root: Path | None = None,
) -> tuple[SDEquationEntry, str]:
    """Set (or replace) a flow's or auxiliary's equation.

    Variables are referenced by slugified label (``Birth Rate`` → ``birth_rate``)
    and must already be classified. Syntax, names and units are checked now;
    dimensional consistency across the model is checked by ``latris check structure --type sd``.
    """
    paths = require_project(root)
    substrate, vid, label = _resolve(paths, target)
    _require_role(paths, vid, label, ("flow", "auxiliary"), "an equation")
    parsed = parse(expression)
    parse_unit(units)

    roles = sd_inference.role_map(_load_roles(paths))
    labels = {e.id: e.label for e in substrate.entities}
    known = {slugify(labels[i]): i for i, r in roles.items() if r in ("stock", "flow", "auxiliary", "constant")
             and i in labels}
    unknown = sorted(n for n in parsed.names if n not in known)
    if unknown:
        raise ValueError(
            f"equation refers to {', '.join(repr(n) for n in unknown)}, which "
            f"{'is' if len(unknown) == 1 else 'are'} not a classified SD variable. "
            f"Known: {', '.join(sorted(known)) or '(none — classify variables with `sd set-role` first)'}"
        )
    if slugify(label) in parsed.names:
        raise ValueError(f"the equation for {label!r} refers to itself; only stocks accumulate their own history")

    entry = SDEquationEntry(
        target_id=vid, expression=parsed.expression, units=units.strip(), origin=origin, source_id=source_id
    )
    store = _load(paths, SDEquationSet, "equations")
    _upsert(store, entry)
    path = _path(paths, "equations")
    dump_model(store, path)
    sha = auto_commit(
        paths.root,
        subject=f"Set SD equation on {label}: {parsed.expression} [{entry.units}]",
        body=f"target: {vid}\nexpression: {parsed.expression}\nunits: {entry.units}\norigin: {origin}\n"
             f"source_id: {source_id}",
        paths=[path],
    )
    return entry, sha


def set_initial_value(
    stock: str,
    value: float,
    units: str,
    *,
    non_negative: bool = False,
    origin: ProvenanceOrigin = "human-direct",
    source_id: str | None = None,
    root: Path | None = None,
) -> tuple[SDStockEntry, str]:
    """Set (or replace) a stock's value at the initial time."""
    paths = require_project(root)
    _, sid, label = _resolve(paths, stock)
    _require_role(paths, sid, label, ("stock",), "an initial value")
    parse_unit(units)

    entry = SDStockEntry(
        target_id=sid, initial_value=value, units=units.strip(), non_negative=non_negative,
        origin=origin, source_id=source_id,
    )
    store = _load(paths, SDStockSet, "initial_value")
    _upsert(store, entry)
    path = _path(paths, "initial_value")
    dump_model(store, path)
    sha = auto_commit(
        paths.root,
        subject=f"Set SD initial value on {label}: {value} {entry.units}",
        body=f"target: {sid}\ninitial_value: {value}\nunits: {entry.units}\nnon_negative: {non_negative}\n"
             f"origin: {origin}\nsource_id: {source_id}",
        paths=[path],
    )
    return entry, sha


def set_constant(
    target: str,
    value: float,
    units: str,
    *,
    origin: ProvenanceOrigin = "human-direct",
    source_id: str | None = None,
    root: Path | None = None,
) -> tuple[SDConstantEntry, str]:
    """Set (or replace) a constant's value."""
    paths = require_project(root)
    _, cid, label = _resolve(paths, target)
    _require_role(paths, cid, label, ("constant",), "a constant value")
    parse_unit(units)

    entry = SDConstantEntry(target_id=cid, value=value, units=units.strip(), origin=origin, source_id=source_id)
    store = _load(paths, SDConstantSet, "constant")
    _upsert(store, entry)
    path = _path(paths, "constant")
    dump_model(store, path)
    sha = auto_commit(
        paths.root,
        subject=f"Set SD constant {label} = {value} {entry.units}",
        body=f"target: {cid}\nvalue: {value}\nunits: {entry.units}\norigin: {origin}\nsource_id: {source_id}",
        paths=[path],
    )
    return entry, sha


def set_table(
    target: str,
    points: list[tuple[float, float]],
    x_units: str,
    y_units: str,
    *,
    extrapolate: str = "clamp",
    origin: ProvenanceOrigin = "human-elicited",
    source_id: str | None = None,
    root: Path | None = None,
) -> tuple[SDTableEntry, str]:
    """Set (or replace) the lookup table a flow/auxiliary calls as ``TABLE(x)``."""
    paths = require_project(root)
    _, vid, label = _resolve(paths, target)
    _require_role(paths, vid, label, ("flow", "auxiliary"), "a table function")
    parse_unit(x_units)
    parse_unit(y_units)

    entry = SDTableEntry(
        target_id=vid,
        points=[TablePoint(x=x, y=y) for x, y in points],
        x_units=x_units.strip(),
        y_units=y_units.strip(),
        extrapolate=extrapolate,  # type: ignore[arg-type]
        origin=origin,
        source_id=source_id,
    )
    store = _load(paths, SDTableSet, "table")
    _upsert(store, entry)
    path = _path(paths, "table")
    dump_model(store, path)
    sha = auto_commit(
        paths.root,
        subject=f"Set SD table on {label} ({len(points)} point(s))",
        body=f"target: {vid}\npoints: {points}\nx_units: {entry.x_units}\ny_units: {entry.y_units}\n"
             f"extrapolate: {extrapolate}\norigin: {origin}\nsource_id: {source_id}",
        paths=[path],
    )
    return entry, sha


def equation_reads(expression: str, *, root: Path | None = None) -> dict[str, str]:
    """The names an equation reads, each with the factor it resolves to ({"drain_rate": "Drain Rate"});
    a name no factor has maps to itself, so a typo shows."""
    from latris.operations._sd_eval import parse, slugify

    paths = require_project(root)
    labels = [e.label for e in load_model(Substrate, paths.conceptual_yaml).entities]
    by_name = {slugify(label): label for label in labels}
    return {n: by_name.get(n, n) for n in sorted(parse(expression).names)}


# ── reads ────────────────────────────────────────────────────────────


def get_equations(*, root: Path | None = None) -> SDEquationSet:
    return _load(require_project(root), SDEquationSet, "equations")


def get_stocks(*, root: Path | None = None) -> SDStockSet:
    return _load(require_project(root), SDStockSet, "initial_value")


def get_constants(*, root: Path | None = None) -> SDConstantSet:
    return _load(require_project(root), SDConstantSet, "constant")


def get_tables(*, root: Path | None = None) -> SDTableSet:
    return _load(require_project(root), SDTableSet, "table")


# ── the structure check ──────────────────────────────────────────────────


def _validation_context(paths, substrate) -> ValidationContext:
    from latris.operations.checks.structure import ValidationContext

    entity_ids, edge_ids = _scope_ids(paths, substrate)
    return ValidationContext(
        substrate=substrate,
        view_entity_ids=entity_ids,
        view_edge_ids=edge_ids,
        spec=get_model_type(_MODEL_TYPE),
        roles=_load_roles(paths),
        paths=paths,
    )


def _all_gap_categories() -> frozenset[str]:
    return frozenset().union(
        sd_inference.CLASSIFICATION_GAPS, sd_inference.FLOW_GAPS, sd_inference.LOOP_GAPS,
        sd_inference.EQUATION_GAPS, sd_inference.VALUE_GAPS, sd_inference.TABLE_GAPS,
        sd_inference.UNIT_GAPS,
    )


# One analysis (operations/sd_inference.analyse) produces every SD problem, tagged by category; the
# formalism's validators (operations/formalisms/sd.py) each report some categories. That keeps a
# single definition of "well-formed SD model" shared by the structure check (`latris check structure`),
# and the simulator, which refuses to compile while any problem remains.


def problems_in(ctx: ValidationContext, categories: frozenset[str]) -> list[Problem]:
    from latris.operations import sd_inference
    from latris.repo.yaml_io import load_model_or_default
    from latris.schema.sd import SDConstantSet, SDEquationSet, SDStockSet, SDTableSet

    def _load(cls, attribute: str):
        path = ctx.paths.view_attribute_path(ctx.spec.id, attribute)
        return load_model_or_default(cls, path)

    if "sd_problems" not in ctx.cache:
        ctx.cache["sd_problems"] = sd_inference.analyse(
            ctx.substrate,
            ctx.roles,
            _load(SDEquationSet, "equations"),
            _load(SDStockSet, "initial_value"),
            _load(SDConstantSet, "constant"),
            _load(SDTableSet, "table"),
            entity_ids=ctx.view_entity_ids,
            edge_ids=ctx.view_edge_ids,
            lenient=_shares_map(ctx),
        )[1]
    problems = [p for p in ctx.cache["sd_problems"] if p.severity == "gap"]
    labels = {e.id: e.label for e in ctx.substrate.entities}
    labels.update(
        {e.id: f"{labels.get(e.from_id, e.from_id)} → {labels.get(e.to_id, e.to_id)}" for e in ctx.substrate.edges}
    )
    return [
        Problem(p.target_id, p.kind, p.message, label=labels.get(p.target_id, p.target_id or "(model)"))
        for p in problems
        if p.kind in categories
    ]


def _shares_map(ctx: ValidationContext) -> bool:
    from latris.operations.membership import shares_map

    return shares_map(ctx.paths, ctx.spec.id)  # type: ignore[arg-type]


def advisories(root: Path, polarity: dict[str, str] | None = None) -> list[Problem]:
    """What a run ignores but a reader should know: loop-map links into the simulation, (in a model
    sharing its map with a loop map) links into stocks or that no equation uses, what compiling the
    model notes (the clock disagreeing with the flows), and links whose polarity the equations
    contradict (:func:`sign_conflicts`, given the links' ``polarity``). Never blocks a run."""
    from latris.operations.membership import left_out, outside_links

    paths = require_project(root)
    ctx = _validation_context(paths, load_model(Substrate, paths.conceptual_yaml))
    problems_in(ctx, frozenset())  # fills the cache
    labels = {e.id: e.label for e in ctx.substrate.entities}
    labels.update(
        {e.id: f"{labels.get(e.from_id, e.from_id)} → {labels.get(e.to_id, e.to_id)}" for e in ctx.substrate.edges}
    )
    out = [
        Problem(p.target_id, p.kind, p.message, "advisory", label=labels.get(p.target_id, p.target_id))
        for p in ctx.cache["sd_problems"] if p.severity == "advisory"
    ]
    gone = left_out(ctx.paths, "sd")
    ends = {e.id: e.from_id for e in ctx.substrate.edges}
    out += [
        Problem(edge_id, "outside_link",
                f"{a} → {b} stays in the model map, outside the simulation: "
                + (f"{a} is left out of the simulation" if ends.get(edge_id) in gone else f"{a} has no SD role")
                + ", so the simulation doesn't use it.",
                "advisory", label=f"{a} → {b}")
        for edge_id, a, b in outside_links(ctx.paths, "sd")  # type: ignore[arg-type]
    ]
    if not any(p.severity == "gap" for p in ctx.cache["sd_problems"]):
        out += [Problem(None, "note", n, "advisory", label="(model)") for n in notes(root=paths.root)]
        out += [Problem(c.target_id, "polarity_equation_conflict", c.reason, "advisory",
                        label=labels.get(c.target_id, c.target_id))
                for c in sign_conflicts(polarity or {}, root=paths.root)]
    return out


def sign_conflicts(polarity: dict[str, str], *, root: Path | None = None) -> list:
    """The links whose polarity the simulation contradicts (``operations/sd_polarity.py``): a '+' link whose
    target's equation falls as its source rises, a '+' link from a flow that drains its stock. ``polarity``
    is link id → '+' / '-' (the formalism module reads it, so this module needn't import the registry).
    [] when the model doesn't compile or no link carries a polarity."""
    from latris.operations import sd_polarity

    paths = require_project(root)
    if not polarity:
        return []
    try:
        model = compile_project(root=paths.root)
    except (ValueError, sd_inference.EquationError):
        return []
    substrate = load_model(Substrate, paths.conceptual_yaml)
    _, edge_ids = _scope_ids(paths, substrate)
    in_scope = set(edge_ids)
    return sd_polarity.conflicts(
        model, [e for e in substrate.edges if e.id in in_scope], polarity,
        {e.id: e.label for e in substrate.entities},
    )


def structure_gaps(*, root: Path | None = None, _ctx: ValidationContext | None = None) -> list[Problem]:
    """Every structural gap in the SD model (severity ``gap``), labelled — the one analysis the
    formalism plugin's validators partition by kind.

    Scoped by ``operations/membership.py``: in a model that shares its map with a loop map only the
    factors with an SD role (and the links among them) are checked; otherwise the whole map is.
    Unlike BN, SD validators depend on view roles, so the real role set is loaded.
    """

    paths = require_project(root)
    ctx = _ctx or _validation_context(paths, load_model(Substrate, paths.conceptual_yaml))
    return problems_in(ctx, _all_gap_categories())


def _scope_ids(paths, substrate) -> tuple[list[str], list[str]]:
    from latris.operations.membership import check_scope

    scope = check_scope(paths, _MODEL_TYPE)
    # in the map's order, whatever the scope: a problem is reported at the same factor on every run
    return ([e.id for e in substrate.entities if scope is None or e.id in scope.entity_ids],
            [e.id for e in substrate.edges if scope is None or e.id in scope.edge_ids])


# ── simulation ───────────────────────────────────────────────────────


def build_settings(
    *,
    initial_time: float | None = None,
    final_time: float | None = None,
    dt: float | None = None,
    saveper: float | None = None,
    method: str | None = None,
    time_units: str | None = None,
    base: SDStoredSettings | None = None,
) -> SDSettings:
    """Run settings: the model's stored settings (``base``), then this run's options on top."""
    stored = base.model_dump(exclude={"outcome", *PROVENANCE_FIELDS}, exclude_none=True) if base else {}
    overrides = {
        "initial_time": initial_time, "final_time": final_time, "dt": dt, "saveper": saveper,
        "integration_method": method, "time_units": time_units,
    }
    return SDSettings(**{**stored, **{k: v for k, v in overrides.items() if v is not None}})


def _settings_path(paths) -> Path:
    return paths.view_attribute_path(_MODEL_TYPE, "settings")


def get_settings(*, root: Path | None = None) -> SDStoredSettings:
    p = _settings_path(require_project(root))
    return load_model_or_default(SDStoredSettings, p)


def set_settings(
    *,
    time_units: str | None = None,
    initial_time: float | None = None,
    final_time: float | None = None,
    dt: float | None = None,
    saveper: float | None = None,
    method: str | None = None,
    root: Path | None = None,
) -> tuple[SDStoredSettings, str]:
    """Store the model's clock and run settings (given fields change; the rest stay)."""
    paths = require_project(root)
    current = get_settings(root=paths.root)
    given = {"time_units": time_units, "initial_time": initial_time, "final_time": final_time, "dt": dt,
             "saveper": saveper, "integration_method": method}
    if not any(v is not None for v in given.values()):
        raise ValueError("give at least one setting, e.g. --time-units month --final-time 36")
    updated = current.model_copy(update={**{k: v for k, v in given.items() if v is not None},
                                         "origin": default_origin(), "checked": None})  # changed: unchecked
    effective = build_settings(base=updated)
    problems = sd_inference._settings_problems(effective)
    if problems:
        raise ValueError("; ".join(p.message for p in problems))
    path = _settings_path(paths)
    dump_model(updated, path)
    shown = ", ".join(f"{k}={v}" for k, v in given.items() if v is not None)
    sha = auto_commit(paths.root, subject=f"Set SD settings: {shown}", paths=[path])
    return updated, sha


def set_outcome(target: str, *, root: Path | None = None) -> tuple[str, str]:
    """Mark the factor the SD model explains (stored with the settings; SD roles are one per factor)."""
    paths = require_project(root)
    _, target_id, label = _resolve(paths, target)
    current = get_settings(root=paths.root)
    path = _settings_path(paths)
    dump_model(current.model_copy(update={"outcome": target_id}), path)
    sha = auto_commit(paths.root, subject=f"Set SD outcome: {label}", paths=[path])
    return target_id, sha


def notes(*, root: Path | None = None) -> list[str]:
    """Advisories about a model that compiles (e.g. the clock disagrees with the flows); [] if it doesn't."""
    try:
        return list(compile_project(root=root).notes)
    except (ValueError, sd_inference.EquationError):
        return []


def compile_project(
    *,
    initial_time: float | None = None,
    final_time: float | None = None,
    dt: float | None = None,
    saveper: float | None = None,
    method: str | None = None,
    time_units: str | None = None,
    root: Path | None = None,
) -> sd_inference.SDModel:
    """Load the project's SD model and compile it (raises if it isn't ready to simulate)."""
    paths = require_project(root)
    settings = build_settings(
        initial_time=initial_time, final_time=final_time, dt=dt, saveper=saveper,
        method=method, time_units=time_units, base=get_settings(root=paths.root),
    )
    from latris.operations.membership import shares_map

    substrate = load_model(Substrate, paths.conceptual_yaml)
    entity_ids, edge_ids = _scope_ids(paths, substrate)
    return sd_inference.build_model(
        substrate,
        _load_roles(paths),
        _load(paths, SDEquationSet, "equations"),
        _load(paths, SDStockSet, "initial_value"),
        _load(paths, SDConstantSet, "constant"),
        _load(paths, SDTableSet, "table"),
        settings,
        entity_ids=entity_ids,
        edge_ids=edge_ids,
        lenient=shares_map(paths, _MODEL_TYPE),
    )


def simulate(
    *,
    initial_time: float | None = None,
    final_time: float | None = None,
    dt: float | None = None,
    saveper: float | None = None,
    method: str | None = None,
    time_units: str | None = None,
    root: Path | None = None,
) -> SDSimulationResult:
    """Compile the project's SD model and run one deterministic simulation."""
    model = compile_project(
        initial_time=initial_time, final_time=final_time, dt=dt, saveper=saveper,
        method=method, time_units=time_units, root=root,
    )
    return sd_inference.simulate(model)


def simulate_scenarios(
    scenarios: list[str] | None = None,
    assignments: list[str] | None = None,
    *,
    initial_time: float | None = None,
    final_time: float | None = None,
    dt: float | None = None,
    saveper: float | None = None,
    method: str | None = None,
    time_units: str | None = None,
    apply_to_all: list[str] | None = None,
    root: Path | None = None,
) -> tuple[dict, list[sd_scenarios.ScenarioRun]]:
    """Simulate the baseline plus the named scenarios (and an ad-hoc what-if from ``assignments``, run as one
    more scenario). ``apply_to_all`` values hold in every run, the baseline included.

    Returns the comparison payload (what reports and agents read) and the raw runs.
    """
    paths = require_project(root)
    model = compile_project(
        initial_time=initial_time, final_time=final_time, dt=dt, saveper=saveper,
        method=method, time_units=time_units, root=paths.root,
    )
    model, world, _ = _with_world(model, apply_to_all, paths)
    chosen = [sd_scenarios.get(n, paths) for n in dict.fromkeys(scenarios or [])]
    if assignments:
        chosen.append(sd_scenarios.what_if(assignments, paths))
    runs = sd_scenarios.run(model, chosen)
    payload = sd_scenarios.comparison(runs, model)
    if world:
        payload["world"] = world
    return payload, runs


def _with_world(model, apply_to_all: list[str] | None, paths) -> tuple:
    """Apply values that hold in every run — the baseline and each scenario ("a high-internal-load world").

    Returns ``(model, descriptions, fixed target ids)``. Uncertainty ranges on a fixed value aren't sampled.
    """
    if not apply_to_all:
        return model, [], set()
    world = sd_scenarios.what_if(apply_to_all, paths)
    model = sd_scenarios.apply_overrides(model, world.overrides)
    desc = [f"{model.labels.get(o.target_id, o.target_id)}={o.value:g} {o.units}" for o in world.overrides]
    return model, desc, {o.target_id for o in world.overrides}


def _world_key(payload: dict) -> str:
    world = payload.get("world") or []
    return ("|world:" + json.dumps(sorted(world), ensure_ascii=False)) if world else ""


def _span(payload: dict) -> str:
    t = payload["times"]
    return f"{t[0]:g}–{t[-1]:g} {payload['time_units']}" if t else "(no output)"


def comparison_summary(payload: dict) -> str:
    """One line per run for the run log: each stock's start → end, and changes against the baseline."""
    labels, units = payload["labels"], payload["units"]
    stocks = [v for v, r in payload["roles"].items() if r == "stock"]
    parts = []
    for sc in payload["scenarios"]:
        failed = "" if sc["success"] else f" (FAILED: {sc['message']})"
        ends = "; ".join(
            f"{labels[s]} {sc['summary'][s]['start']:.6g} → {sc['summary'][s]['end']:.6g} {units[s]}"
            for s in stocks if sc["summary"].get(s)
        )
        parts.append(f"{sc['name']}{failed}: {ends}")
    return f"Simulated {_span(payload)}. " + " | ".join(parts)


def record_comparison(
    payload: dict, runs: list[sd_scenarios.ScenarioRun], *, root: Path | None = None
) -> tuple[str, str]:
    """Record a baseline/scenario comparison as a result the reports show. Returns (commit_sha, run_id)."""
    from latris.operations.analysis_results import record_result
    from latris.operations.units import library_version as pint_version

    saved = [r.name for r in runs[1:] if r.name != sd_scenarios.WHAT_IF]
    stocks = [v for v, r in payload["roles"].items() if r == "stock"]
    sha, run = record_result(
        kind="sd-simulation",
        key=sd_scenarios.key(runs) + _world_key(payload),
        payload=payload,
        purpose="simulation",
        algorithm=payload["algorithm"],
        library_version=f"{payload['library_version']}; pint {pint_version()}",
        summary=comparison_summary(payload),
        model_type=_MODEL_TYPE,
        hyperparameters={**payload["settings"], "scenarios": [r.name for r in runs[1:]],
                         "apply_to_all": payload.get("world") or []},
        scenarios=saved,
        metrics={
            "report_points": len(payload["times"]),
            "success": all(s["success"] for s in payload["scenarios"]),
            "warnings": sum(len(s["warnings"]) for s in payload["scenarios"]),
        },
        affected_target_ids=stocks,
        commit_subject=f"SD simulation: {len(runs)} run(s), {_span(payload)} [{payload['method']}]",
        root=root,
    )
    return sha, run.id


def record_simulation(result: SDSimulationResult, *, root: Path | None = None) -> tuple[str, str]:
    """Record a single baseline run (see :func:`record_comparison`). Returns (commit_sha, run_id)."""
    runs = [sd_scenarios.ScenarioRun(sd_scenarios.BASELINE, None, result)]
    return record_comparison(sd_scenarios.comparison(runs), runs, root=root)


# ── uncertainty: Monte Carlo and one-at-a-time sensitivity ───────────


def _settings_kwargs(settings: dict | None) -> dict:
    return dict(settings or {})


def _provenance(paths) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for store in (_load(paths, SDConstantSet, "constant"), _load(paths, SDStockSet, "initial_value")):
        for e in store.entries:
            out[e.target_id] = {
                "origin": e.origin, "checked": e.checked is not None, "source_id": e.source_id,
                "contested": e.contested,
            }
    return out


def run_monte_carlo(
    *,
    runs: int = 200,
    seed: int = 1234,
    sampling: str = "lhs",
    variables: list[str] | None = None,
    scenario: str | None = None,
    max_seconds: float = 60.0,
    settings: dict | None = None,
    apply_to_all: list[str] | None = None,
    thresholds: list[str] | None = None,
    root: Path | None = None,
) -> dict:
    """Sample every value that has an uncertainty range and summarise the runs as bands; with ``thresholds``
    ('Variable < value [units] [at T]'), also the share of the runs that meet each."""
    from latris.operations import sd_montecarlo, threshold_results

    paths = require_project(root)
    model = compile_project(**_settings_kwargs(settings), root=paths.root)
    model, world, fixed = _with_world(model, apply_to_all, paths)
    chosen = sd_scenarios.get(scenario, paths) if scenario else None
    payload = sd_montecarlo.monte_carlo(
        model, {k: v for k, v in ranges.by_target("sd", paths).items() if k not in fixed}, runs=runs, seed=seed,
        sampling=sampling, variables=variables, scenario=chosen, max_seconds=max_seconds,
        thresholds=threshold_results.default_thresholds(thresholds, paths),
    )
    if world:
        payload["world"] = world
    return payload


def record_monte_carlo(payload: dict, *, root: Path | None = None) -> tuple[str, str]:
    from latris.operations.analysis_results import record_result
    from latris.operations.sd_montecarlo import describe_end, describe_threshold
    from latris.operations.threshold_results import asked_texts

    scenario = payload.get("scenario")
    thresholds = payload.get("thresholds") or []
    summary = (
        f"Monte Carlo, {payload['succeeded']}/{payload['runs']} runs ({payload['sampling']}, seed {payload['seed']}"
        f"{', scenario ' + scenario if scenario else ''}): "
        + "; ".join([*(describe_end(payload, v) for v in payload["variables"]),
                     *(describe_threshold(payload, t) for t in thresholds)])
    )
    # The recorded decision thresholds a run asks by default are no part of which analysis it is: a run after
    # one changes replaces the run before (``threshold_results``).
    typed = asked_texts(payload)
    asked = "|" + ";".join(typed) if typed else ""
    sha, run = record_result(
        kind="sd-monte-carlo",
        key=f"sd-monte-carlo|{scenario or 'baseline'}|{','.join(payload['variables'])}" + asked
            + _world_key(payload),
        payload=payload,
        purpose="sensitivity-analysis",
        algorithm=f"monte-carlo[{payload['sampling']}]; {payload['algorithm']}",
        library_version=payload["library_version"],
        summary=summary,
        model_type=_MODEL_TYPE,
        hyperparameters={
            **payload["settings"], "runs": payload["runs"], "sampling": payload["sampling"],
            "variables": payload["variables"], "scenario": scenario,
            **({"thresholds": [t["asked"] for t in thresholds]} if thresholds else {}),
        },
        scenarios=[scenario] if scenario else None,
        uncertainty=True,
        seed=payload["seed"],
        metrics={"succeeded": payload["succeeded"], "failed": payload["failed"], "seconds": payload["seconds"]},
        affected_target_ids=payload["variables"],
        duration_seconds=payload["seconds"],
        commit_subject=f"SD Monte Carlo: {payload['succeeded']} runs, {len(payload['variables'])} variable(s)",
        root=root,
    )
    return sha, run.id


def run_sensitivity(
    variable: str,
    *,
    metric: str = "final",
    pct: float = 10.0,
    scenario: str | None = None,
    settings: dict | None = None,
    apply_to_all: list[str] | None = None,
    root: Path | None = None,
) -> dict:
    """Swing every constant and initial value low/high and rank them by effect on one result."""
    from latris.operations import sd_sensitivity

    paths = require_project(root)
    model = compile_project(**_settings_kwargs(settings), root=paths.root)
    model, world, _ = _with_world(model, apply_to_all, paths)
    chosen = sd_scenarios.get(scenario, paths) if scenario else None
    payload = sd_sensitivity.tornado(
        model, variable, metric=metric, specs=ranges.by_target("sd", paths), provenance=_provenance(paths),
        pct=pct, scenario=chosen,
    )
    if world:
        payload["world"] = world
    return payload


def record_sensitivity(payload: dict, *, root: Path | None = None) -> tuple[str, str]:
    from latris.operations.analysis_results import record_result

    top = [p for p in payload["parameters"] if p.get("swing") is not None][:3]
    scenario = payload.get("scenario")
    summary = (
        f"Sensitivity of {payload['label']} ({payload['metric_label']}, baseline {payload['baseline']:.4g}"
        f"{', scenario ' + scenario if scenario else ''}): "
        + "; ".join(f"{p['label']} swing {p['swing']:.4g}{' (weak)' if p['weak'] else ''}" for p in top)
    )
    metric = payload["metric"] if payload["at"] is None else f"at:{payload['at']:g}"
    sha, run = record_result(
        kind="sd-sensitivity",
        key=f"sd-sensitivity|{payload['variable']}:{metric}|{scenario or 'baseline'}" + _world_key(payload),
        payload=payload,
        purpose="sensitivity-analysis",
        algorithm=f"one-at-a-time; {payload['algorithm']}",
        library_version="latris",
        summary=summary,
        model_type=_MODEL_TYPE,
        hyperparameters={**payload["settings"], "variable": payload["variable"], "metric": metric,
                         "pct": payload["pct"], "scenario": scenario},
        scenarios=[scenario] if scenario else None,
        uncertainty=True,
        metrics={"runs": payload["runs"], "baseline": payload["baseline"]},
        affected_target_ids=[payload["variable"]],
        commit_subject=f"SD sensitivity: {payload['label']} ({payload['metric_label']})"[:120],
        root=root,
    )
    return sha, run.id


# ── comparing options under uncertainty ─────────────────────────────


def run_compare(
    scenarios: list[str],
    variable: str,
    *,
    metric: str = "final",
    runs: int = 200,
    seed: int = 1234,
    sampling: str = "lhs",
    max_seconds: float = 60.0,
    settings: dict | None = None,
    apply_to_all: list[str] | None = None,
    reference: str | None = None,
    thresholds: list[str] | None = None,
    root: Path | None = None,
) -> dict:
    """The baseline and each saved scenario on the same sampled draws, compared on one result metric.
    ``apply_to_all`` values hold in every option, the baseline included. ``reference`` ('baseline' or a
    compared scenario) is what every option is measured against; left out, an option that extends a
    compared scenario is measured against it and the rest against the baseline. ``thresholds``
    ('Variable < value [units] [at T]') add each option's share of draws that meet each, and its paired
    difference from its reference's."""
    from latris.operations import sd_montecarlo

    paths = require_project(root)
    model = compile_project(**_settings_kwargs(settings), root=paths.root)
    model, world, fixed = _with_world(model, apply_to_all, paths)
    options = [sd_scenarios.get(n, paths) for n in dict.fromkeys(scenarios)]
    payload = sd_montecarlo.compare_options(
        model, {k: v for k, v in ranges.by_target("sd", paths).items() if k not in fixed}, options,
        variable=variable, metric=metric, runs=runs, seed=seed, sampling=sampling, max_seconds=max_seconds,
        reference=reference, thresholds=thresholds,
    )
    if world:
        payload["world"] = world
    return payload


def record_compare(payload: dict, *, root: Path | None = None) -> tuple[str, str]:
    from latris.operations.analysis_results import record_result
    from latris.operations.sd_montecarlo import describe_option

    metric = payload["metric"] if payload["at"] is None else f"at:{payload['at']:g}"
    summary = (
        f"Options compared on {payload['label']} ({payload['metric_label']}), {payload['succeeded']} paired draws: "
        + "; ".join(describe_option(payload, r) for r in payload["options"])
    )
    sha, run = record_result(
        kind="sd-options",
        key=f"sd-options|{payload['variable']}:{metric}|" + json.dumps(sorted(payload["scenarios"]))
        + (f"|ref:{payload['reference']}" if payload.get("reference") else "")
        + ("|" + ";".join(payload["thresholds"]) if payload.get("thresholds") else "") + _world_key(payload),
        payload=payload,
        purpose="sensitivity-analysis",
        algorithm=f"paired monte-carlo[{payload['sampling']}]; {payload['algorithm']}",
        library_version=payload["library_version"],
        summary=summary[:2000],
        model_type=_MODEL_TYPE,
        hyperparameters={**payload["settings"], "variable": payload["variable"], "metric": metric,
                         "runs": payload["runs"], "sampling": payload["sampling"], "scenarios": payload["scenarios"],
                         **({"reference": payload["reference"]} if payload.get("reference") else {}),
                         **({"thresholds": payload["thresholds"]} if payload.get("thresholds") else {})},
        scenarios=payload["scenarios"],
        uncertainty=True,
        seed=payload["seed"],
        metrics={"succeeded": payload["succeeded"], "failed": payload["failed"], "seconds": payload["seconds"]},
        affected_target_ids=[payload["variable"]],
        duration_seconds=payload["seconds"],
        commit_subject=f"SD options compared: {', '.join(payload['scenarios'])}"[:120],
        root=root,
    )
    return sha, run.id


# ── loop dominance ───────────────────────────────────────────────────


def _edge_evidence(paths) -> tuple[dict[tuple[str, str], str], dict[str, dict]]:
    """(from, to) → edge id, and per edge: its confidence, supporting sources, evidence against."""
    from latris.schema import ConfidenceSet, EvidenceLog

    substrate = load_model(Substrate, paths.conceptual_yaml)
    lookup = {(e.from_id, e.to_id): e.id for e in substrate.edges}
    info: dict[str, dict] = {e.id: {"confidence": None, "sources": 0, "against": 0} for e in substrate.edges}
    if paths.confidence_yaml.exists():
        for c in load_model(ConfidenceSet, paths.confidence_yaml).entries:
            if c.target_id in info:
                info[c.target_id]["confidence"] = c.value
    if paths.evidence_yaml.exists():
        for ev in load_model(EvidenceLog, paths.evidence_yaml).entries:
            if ev.target_id in info:
                info[ev.target_id]["against" if ev.is_against else "sources"] += 1
    return lookup, info


def run_loops(
    *,
    scenario: str | None = None,
    start: float | None = None,
    end: float | None = None,
    settings: dict | None = None,
    root: Path | None = None,
) -> dict:
    """Score every feedback loop over a run and report when each one dominates (Loops That Matter)."""
    from latris.operations import sd_loops

    paths = require_project(root)
    model = compile_project(**_settings_kwargs(settings), root=paths.root)
    chosen = sd_scenarios.get(scenario, paths) if scenario else None
    lookup, info = _edge_evidence(paths)
    return sd_loops.loop_dominance(
        model, scenario=chosen, edge_lookup=lookup, edge_info=info, start=start, end=end,
    )


def record_loops(payload: dict, *, root: Path | None = None) -> tuple[str, str]:
    from latris.operations import sd_loops
    from latris.operations.analysis_results import record_result

    scenario = payload.get("scenario")
    lo, hi = payload["window"]
    sha, run = record_result(
        kind="sd-loops",
        key=f"sd-loops|{scenario or 'baseline'}|{lo:g}-{hi:g}",
        payload=payload,
        purpose="other",
        algorithm=f"loops-that-matter[2023 flow-to-stock]; {payload['algorithm']}",
        library_version="latris",
        summary=f"Loop dominance{' (scenario ' + scenario + ')' if scenario else ''}: {sd_loops.describe(payload)}",
        model_type=_MODEL_TYPE,
        hyperparameters={**payload["settings"], "scenario": scenario, "window": payload["window"]},
        scenarios=[scenario] if scenario else None,
        metrics={"loops": len(payload["loops"]), "links": payload["links"]},
        affected_target_ids=sorted({m for lp in payload["loops"] for m in lp["member_ids"]}),
        commit_subject=f"SD loop dominance: {len(payload['loops'])} loop(s)",
        root=root,
    )
    return sha, run.id
