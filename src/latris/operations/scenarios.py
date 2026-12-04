"""Saved scenarios, whatever model type holds them: finding one, keeping its ID, renaming it.

Each model type with scenarios keeps its own store (``Formalism.scenario_store``: a module with
``load(paths).scenarios`` and ``path(paths)``). A scenario has an ID (``scenario_…``): entries about it
and the results that ran it refer to that, so both follow a rename. Design:
docs/engineering/PROVENANCE.md → "Targets".
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

from latris.operations.commit import auto_commit
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model
from latris.schema.ids import new_id


def stores() -> Iterator[tuple[str, ModuleType]]:
    """(model type, its scenario store) for every model type that saves scenarios."""
    from latris.operations import formalisms

    for plugin in formalisms.all_formalisms():
        if plugin.scenario_store:
            yield plugin.model_type, importlib.import_module(plugin.scenario_store)


def saved(paths: ProjectPaths) -> list[tuple[str, Any]]:
    """Every saved scenario in the project, with the model type that holds it."""
    return [(model_type, s) for model_type, store in stores() for s in store.load(paths).scenarios]


def kept_id(name: str, scenarios: list[Any]) -> str:
    """The ID a scenario saved under ``name`` has: the one already saved under it, or a new one."""
    wanted = name.strip().casefold()
    return next((s.id for s in scenarios if s.name.casefold() == wanted), None) or new_id("scenario")


def ids_of(model_type: str, names: list[str], paths: ProjectPaths) -> dict[str, str]:
    """name → ID for the saved scenarios among ``names`` (an ad-hoc what-if has none)."""
    store = dict(stores()).get(model_type)
    if store is None:
        return {}
    by_name = {s.name.casefold(): s.id for s in store.load(paths).scenarios}
    return {n: by_name[n.casefold()] for n in names if n.casefold() in by_name}


def find(model_type: str, scenario: str, paths: ProjectPaths) -> Any:
    """The saved scenario of ``model_type`` with this name or ID."""
    store = dict(stores()).get(model_type)
    if store is None:
        able = ", ".join(t for t, _ in stores())
        raise ValueError(f"{model_type} has no saved scenarios. The model types that do: {able}")
    have = store.load(paths).scenarios
    wanted = scenario.strip()
    found = next((s for s in have if s.id == wanted or s.name.casefold() == wanted.casefold()), None)
    if found is None:
        raise ValueError(f"no scenario {scenario!r}. Saved: {', '.join(s.name for s in have) or '(none)'}")
    return found


def start(model_type: str, scenario_id: str, paths: ProjectPaths, inputs: dict[str, Any]) -> tuple[
        str, dict[str, Any], dict[str, str]]:
    """A saved scenario as a run's inputs: its name, and (with the scenarios it extends) the values and
    modes it sets, keyed as the predictor's ``inputs`` are (``inputs``: key → candidate), in the model's
    own units. Refuses a scenario that changes something a run's inputs can't carry."""
    store = dict(stores()).get(model_type)
    found = next((s for s in store.load(paths).scenarios if s.id == scenario_id), None) if store else None
    if store is None or found is None:
        raise ValueError("the scenario it starts from is no longer saved")
    values, modes = store.inputs(found.name, store.load(paths).scenarios, inputs)
    return found.name, values, modes


def in_units_of(candidate: Any, value: float, units: str) -> float:
    """A scenario's value in the units the model holds the input in."""
    from latris.operations._units import Quantity, parse_unit

    return float(Quantity(value, parse_unit(units)).to(parse_unit(candidate.units or "dimensionless")).magnitude)


def gone_with(paths: ProjectPaths, scenario: Any) -> list[Path]:
    """Remove the evidence about a scenario being removed (it describes the scenario and goes with it;
    what was argued about it stays). Returns the files changed, for the commit."""
    from latris.operations.provenance import drop_evidence_about

    changed, _ = drop_evidence_about(paths, {scenario.id})
    return [changed] if changed is not None else []


def rename_scenario(scenario: str, new_name: str, *, root: Path | None = None) -> tuple[Any, str]:
    """Give a saved scenario another name. Its ID stays, so what is recorded about it and the results
    that ran it stay with it; scenarios that extend it follow."""
    from latris.operations.targets import resolve

    paths = require_project(root)
    address = resolve(scenario if ":" in scenario else f"scenario:{scenario}", paths)
    if address.kind != "scenario":
        raise ValueError(f"{scenario!r} is {address.kind}, not a scenario")
    for _model_type, store in stores():
        held = store.load(paths)
        found = next((s for s in held.scenarios if s.id == address.target_id), None)
        if found is None:
            continue
        wanted = new_name.strip()
        if any(s.name.casefold() == wanted.casefold() and s.id != found.id for s in held.scenarios):
            raise ValueError(f"there is already a scenario named {wanted!r}")
        old = found.name
        renamed = type(found).model_validate({**found.model_dump(mode="json"), "name": wanted})
        children = [
            type(s).model_validate({**s.model_dump(mode="json"), "extends": renamed.name})
            if (getattr(s, "extends", None) or "").casefold() == old.casefold() else s
            for s in held.scenarios
        ]
        held.scenarios = [renamed if s.id == found.id else s for s in children]
        dump_model(held, store.path(paths))
        sha = auto_commit(paths.root, subject=f"Renamed scenario {old} to {renamed.name}",
                          body=f"id: {renamed.id}", paths=[store.path(paths)])
        return renamed, sha
    raise ValueError(f"no scenario {scenario!r}")


def list_scenarios(*, root: Path | None = None) -> list[dict[str, Any]]:
    """Every saved scenario: its ID, name, the model type that holds it and where it stands."""
    from latris.operations import formalisms
    from latris.operations.maturity import Ladder

    paths = require_project(root)
    ladder = Ladder(paths)
    return [
        {"id": s.id, "name": s.name, "model_type": model_type, "model_type_label": formalisms.label(model_type),
         "description": s.description, "extends": getattr(s, "extends", None), "origin": s.origin,
         "rung": ladder.rung(s)}
        for model_type, s in saved(paths)
    ]
