"""Root-accepting orchestration for the analysis compute kernels.

The kernels in :mod:`graph_analysis`, :mod:`fcm_inference`, and
:mod:`latris.operations.checks.coherence` are pure — they take pre-loaded data so they stay
trivially testable. These wrappers own the data-assembly half: given a project
``root`` they load the substrate (plus polarity / weights / descriptions as
needed) and call the kernel, so the CLI and the server share one loading path
instead of duplicating it.

Graph-analysis wrappers always operate on the *causal* subgraph
(``causal_edges``) of one model type: d-separation, Markov blankets, path
enumeration, and the backdoor criterion are only defined over causal edges,
and only inside a model type that accepts them (:func:`reading_type`), never
on the map as such.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from latris.operations import graph_analysis as ga
from latris.operations.checks.coherence import (
    CoherenceFinding,
    check_polarity_description_coherence,
)
from latris.operations.fcm_inference import FCMInferenceResult, change_from_baseline, fcm_infer, trajectory
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model
from latris.schema import DescriptionSet, Substrate
from latris.schema.settings import FCMSettings


def _polarity_map(paths: ProjectPaths) -> dict[str, str]:
    from latris.operations import formalisms

    return {e.target_id: e.value for e in formalisms.link_values(paths, "polarity").entries}


# ── Graph analysis ──────────────────────────────────────────────────────
#
# A graph analysis is never run on the map itself. Each one is accepted by some model types
# (``Formalism.graph_analyses``), and runs inside one of them, on what that type is made of
# (``membership.as_read``, which is ``membership.members``): without what a person left out of the type,
# and, for a type whose factors join it by holding its values, only those factors and the links among them.
# :func:`reading_type` says which type that is.


def command_of(analysis: str) -> str:
    return f"`latris analyse {analysis}`"


def reading_type(analysis: str, model_type: str | None = None, *, root: Path | None = None) -> str:
    """The model type a graph analysis (one of ``formalisms.GRAPH_ANALYSES``) runs inside.

    The one named, when it is one of the project's and accepts the analysis. With none named, the
    project's only model type that accepts it. Anything else is refused, saying which types accept the
    analysis: a project with none of them, one with several and none named, a named type that doesn't
    accept it or isn't the project's. No type is ever assumed.
    """
    from latris.operations import formalisms
    from latris.operations.project import load_foundation

    accept = formalisms.accepting(analysis)
    _, foundation = load_foundation(root)
    selected = list(foundation.selected_model_types)
    able = [t for t in selected if t in accept]
    what, they = command_of(analysis), ", ".join(accept)
    if model_type:
        if model_type not in accept:
            raise ValueError(f"{what} doesn't run inside {model_type}: the model types that accept it are {they}"
                             + (f" (this project has {', '.join(able)})" if able else ""))
        if model_type not in selected:
            has = f"its model types are {', '.join(selected)}" if selected else "it has no model type yet"
            raise ValueError(f"{model_type} isn't one of this project's model types ({has}), and {what} runs "
                             "inside one of them"
                             + (f": name {' or '.join(able)}" if able else
                                f": add one that accepts it ({they}) with `latris project select-models`"))
        return model_type
    if len(able) == 1:
        return able[0]
    if able:
        raise ValueError(f"{what} runs inside one model type, and this project has {len(able)} that accept it: "
                         f"name one with --type ({', '.join(able)})")
    has = f"its model types are {', '.join(selected)}" if selected else "it has no model type yet"
    raise ValueError(f"{what} runs inside a model type that accepts it ({they}), and this project has none of "
                     f"them ({has}): add one with `latris project select-models`")


def _read(analysis: str, model_type: str | None, root: Path | None, *factor_ids: str) -> tuple[
        str, ProjectPaths, Substrate]:
    """(the type read, the project, the map as that type reads it), refusing a factor the analysis
    is asked about that isn't part of the type."""
    from latris.operations.membership import as_read, left_out

    read = reading_type(analysis, model_type, root=root)
    paths = require_project(root)
    whole = load_model(Substrate, paths.conceptual_yaml)
    substrate = as_read(paths, read, whole)
    kept = {e.id for e in substrate.entities}
    gone = list(dict.fromkeys(f for f in factor_ids if f not in kept))
    if gone:
        labels = {e.id: e.label for e in whole.entities}
        out = left_out(paths, read)
        why = ("left out of it: put it back with `latris mapping add`" if all(f in out for f in gone)
               else "not part of it")
        raise ValueError(f"{', '.join(labels.get(f, f) for f in gone)}: {command_of(analysis)} reads {read}, "
                         f"and {'this factor is' if len(gone) == 1 else 'these factors are'} {why}")
    return read, paths, substrate


def analyse_loops(root: Path | None = None, *, model_type: str | None = None) -> ga.Loops:
    """The feedback loops of ``model_type`` (:func:`reading_type`) — its causal links plus the
    stock-and-flow structure among its factors — R/B-classified; at most ``graph_analysis.LOOP_CAP`` of
    them (``complete`` says whether that is all)."""
    from latris.operations.feedback import feedback_edges, link_polarity

    _, paths, substrate = _read("loops", model_type, root)
    polarity = {**link_polarity(substrate.edges, paths), **_polarity_map(paths)}
    raw = ga.find_loops(feedback_edges(substrate.edges, paths))
    out = ga.Loops(ga.classify_loop(loop, polarity) for loop in raw)
    out.complete = raw.complete
    return out


def loop_model_types(loops: list[ga.Loop], root: Path | None = None) -> list[list[str]]:
    """For each loop, the selected model types it lies in: the whole-map types always, a simulation or
    network only when every factor on the loop belongs to it (``operations/membership.py``)."""
    from latris.operations.membership import members
    from latris.schema import ProjectFoundation

    paths = require_project(root)
    selected = load_model(ProjectFoundation, paths.project_yaml).selected_model_types
    scopes = {mt: members(paths, mt) for mt in selected}
    return [
        [mt for mt, scope in scopes.items()
         if scope is None or (set(loop.node_ids) <= scope.entity_ids and _links_in(loop, mt, paths))]
        for loop in loops
    ]


def _links_in(loop: ga.Loop, model_type: str, paths: ProjectPaths) -> bool:
    """Whether none of the loop's links was left out of ``model_type``: a loop a person broke for a type by
    leaving a link out of it doesn't lie in that type."""
    from latris.operations.membership import left_out

    return not set(loop.edge_ids) & left_out(paths, model_type)


def _map_of(model_type: str, root: Path | None) -> Substrate:
    """The map as ``model_type`` reads it for an analysis of the whole map: without what a person left out
    of that type (``operations/membership.py``)."""
    from latris.operations.membership import without_left_out

    return without_left_out(require_project(root), model_type)


def _links(read: str, substrate: Substrate, paths: ProjectPaths, *, every: bool = False) -> tuple[
        list[Any], dict[str, str]]:
    """(the links propagate, drivers and paths walk inside ``read``, the signs they carry): the type's own
    reading (``Formalism.analysis_links``) when it declares one, otherwise the mechanism links (every link,
    for drivers: ``every``) with the loop map's signs."""
    from latris.operations import formalisms

    reader = formalisms.FORMALISMS[read].analysis_links
    if reader is None:
        return (list(substrate.edges) if every else ga.causal_edges(substrate.edges)), _polarity_map(paths)
    links, signs = reader(substrate.edges, paths)
    return links, {**signs, **_polarity_map(paths)}


def analyse_propagation(entity_id: str, root: Path | None = None, *,
                        model_type: str | None = None) -> list[ga.PropagationEffect]:
    """Qualitative impact of an increase in ``entity_id`` along the links of ``model_type``
    (:func:`reading_type`), as the type reads them (:func:`_links`)."""
    read, paths, substrate = _read("propagate", model_type, root, entity_id)
    links, polarity = _links(read, substrate, paths)
    return ga.propagate_polarity(entity_id, links, polarity)


def analyse_d_separation(
    x_ids: Iterable[str],
    y_ids: Iterable[str],
    given_ids: Iterable[str] = (),
    root: Path | None = None,
    *,
    model_type: str | None = None,
) -> bool:
    """Whether X ⊥ Y given Z on the causal links of ``model_type`` (:func:`reading_type`)."""
    x, y, given = set(x_ids), set(y_ids), set(given_ids)
    _, _, substrate = _read("d-sep", model_type, root, *sorted(x), *sorted(y), *sorted(given))
    return ga.d_separation(ga.causal_edges(substrate.edges), x, y, given)


def analyse_blanket(entity_id: str, root: Path | None = None, *, model_type: str | None = None) -> set[str]:
    """Markov blanket of ``entity_id`` on the causal links of ``model_type`` (:func:`reading_type`)."""
    _, _, substrate = _read("blanket", model_type, root, entity_id)
    return ga.markov_blanket(entity_id, ga.causal_edges(substrate.edges))


def analyse_paths(from_id: str, to_id: str, root: Path | None = None, *,
                  model_type: str | None = None) -> list[ga.GraphPath]:
    """All paths from ``from_id`` to ``to_id`` on the links of ``model_type`` (:func:`reading_type`), as the
    type reads them (:func:`_links`). Paths walk links without regard to direction, so a link read twice,
    once each way (a stock's drain), is walked once: as it is drawn."""
    from latris.operations.feedback import FeedbackEdge

    read, paths, substrate = _read("paths", model_type, root, from_id, to_id)
    links, _ = _links(read, substrate, paths)
    return ga.enumerate_paths(from_id, to_id, [e for e in links if not isinstance(e, FeedbackEdge)])


def analyse_adjustment_search(
    exposure_id: str, outcome_id: str, root: Path | None = None, *, model_type: str | None = None
) -> ga.AdjustmentSearch:
    """Every minimal backdoor adjustment set for exposure → outcome on the causal links of ``model_type``
    (:func:`reading_type`), and whether the search was complete."""
    _, _, substrate = _read("adjustment-sets", model_type, root, exposure_id, outcome_id)
    return ga.find_adjustment_sets(exposure_id, outcome_id, ga.causal_edges(substrate.edges))


def analyse_drivers(target_id: str, root: Path | None = None, *, steps: int | None = None,
                    model_type: str | None = None) -> list[dict[str, Any]]:
    """What drives ``target_id`` in ``model_type`` (:func:`reading_type`): every factor with a chain of its
    directed links to it, nearest first (``network_measures.drivers``), on the links as the type reads them
    (:func:`_links`)."""
    from latris.operations import network_measures as nm

    read, paths, substrate = _read("drivers", model_type, root, target_id)
    label = {e.id: e.label for e in substrate.entities}
    links, _ = _links(read, substrate, paths, every=True)
    pairs = [(e.from_id, e.to_id) for e in links]
    found = nm.drivers(list(label), pairs, target_id, steps=steps)
    return [{**d, "label": label[d["id"]], "next_label": label[d["next"]]} for d in found]


# ── FCM ─────────────────────────────────────────────────────────────────


def infer_fcm(
    root: Path | None = None,
    *,
    initial_activations: dict[str, float] | None = None,
    clamped: dict[str, float] | None = None,
    settings: FCMSettings | None = None,
) -> FCMInferenceResult:
    """Run FCM inference to steady state from a project's edges + weights, with the model's stored settings
    (``operations/fcm.py``) unless ``settings`` are given."""
    from latris.operations import fcm

    paths = require_project(root)
    substrate = _map_of(fcm.MODEL_TYPE, paths.root)  # what was left out of the fuzzy cognitive map isn't run
    from latris.operations import formalisms

    store = formalisms.link_values(paths, "weight")
    weight_map = {e.target_id: e.value for e in store.entries}
    entity_ids = [e.id for e in substrate.entities]
    return fcm_infer(
        substrate.edges,
        weight_map,
        entity_ids,
        initial_activations=initial_activations,
        clamped=clamped,
        settings=settings or fcm.get_settings(root=paths),
    )


def fcm_steady_state(
    *,
    clamp: dict[str, float] | None = None,
    initial: dict[str, float] | None = None,
    settings: dict[str, Any] | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """FCM inference as a result: factors named by label (as a build spec names them), each factor's
    activation at the end, ranked, whether it settled, and the scenario (``clamp``) it ran under.

    A scenario is also run with nothing held (the baseline: the same settings and starting values), and
    each factor then has its ``baseline`` level and its ``change`` from it, with whether the baseline
    settled; a run with no clamp is the baseline itself, and those are ``None``. ``trajectory`` is the run
    step by step (``fcm_inference.trajectory``).

    It runs with the model's stored settings, with ``settings`` (those not ``None``) over them for this run;
    the result's ``settings`` are what it ran with that isn't the default."""
    from latris.operations import fcm
    from latris.operations._resolve import resolve_target

    paths = require_project(root)
    substrate = _map_of(fcm.MODEL_TYPE, paths.root)  # a factor left out of it can't be clamped or started
    label = {e.id: e.label for e in substrate.entities}
    ids = lambda d: {resolve_target(k, substrate): float(v) for k, v in (d or {}).items()}  # noqa: E731
    for name, values in (("clamp", clamp), ("initial", initial)):
        for k, v in (values or {}).items():
            if not 0.0 <= float(v) <= 1.0:
                raise ValueError(f"{name} {k} = {v}: activations run from 0 to 1")
    used, given = fcm.for_run(paths, settings)
    result = infer_fcm(paths.root, initial_activations=ids(initial) or None, clamped=ids(clamp) or None,
                       settings=used)
    clamped = ids(clamp)
    base = infer_fcm(paths.root, initial_activations=ids(initial) or None, settings=used) if clamped else None
    moved = change_from_baseline(result, base) if base else {}
    ranked = sorted(result.activations.items(), key=lambda kv: -kv[1])
    steps, levels = trajectory(result)
    return {
        "activations": [{"id": i, "label": label.get(i, i), "activation": round(a, 4), "clamped": i in clamped,
                         "baseline": round(base.activations[i], 4) if base else None,
                         "change": round(moved[i], 4) if base else None}
                        for i, a in ranked],
        "converged": result.converged,
        "iterations": result.iterations,
        "baseline_converged": base.converged if base else None,
        "baseline_iterations": base.iterations if base else None,
        "trajectory": {"steps": steps,
                       "series": [{"id": i, "label": label.get(i, i), "values": [round(v, 4) for v in levels[i]]}
                                  for i, _ in ranked]},
        "clamp": {label.get(i, i): v for i, v in clamped.items()},
        "initial": {label.get(i, i): v for i, v in ids(initial).items()},
        "settings": given,
    }


def describe_fcm(p: dict[str, Any]) -> str:
    top = [a for a in p["activations"] if not a["clamped"]][:3]
    under = f" with {', '.join(f'{k} held at {v:g}' for k, v in p['clamp'].items())}" if p["clamp"] else ""
    head = ", ".join(f"{a['label']} {a['activation']:.2f}" for a in top) or "no free factors"
    settled = f"{'settled' if p['converged'] else 'not settled'} after {p['iterations']} steps"
    return f"Fuzzy cognitive map{under}: most active {head} ({settled})"


def record_fcm(payload: dict[str, Any], *, root: Path | None = None) -> tuple[str, str]:
    """Record a steady state for the report; one per scenario (its clamp)."""
    import json

    from latris.operations.analysis_results import record_result

    rule = "Stylios-Groumpos update with memory" if payload["settings"].get("memory") else "Kosko update"
    sha, run = record_result(
        kind="fcm-inference",
        # The rule with memory is its own analysis, so a report can show both; Kosko's keeps the key it had.
        key="fcm-inference:" + json.dumps(payload["clamp"], sort_keys=True)
            + ("|memory" if payload["settings"].get("memory") else ""),
        payload=payload,
        purpose="simulation",
        algorithm=f"FCM iteration to steady state ({payload['settings'].get('transfer_function', 'sigmoid')} "
                  f"transfer, {rule})",
        library_version="latris",
        summary=describe_fcm(payload),
        model_type="fcm",
        hyperparameters={"clamp": payload["clamp"], "initial": payload["initial"], **payload["settings"]},
        root=root,
    )
    return sha, run.id


# ── Coherence ───────────────────────────────────────────────────────────


def run_coherence_check(root: Path | None = None) -> list[CoherenceFinding]:
    """Flag links whose polarity contradicts their description (opposite causal stories) or what a model
    type computes from them (``Formalism.sign_conflicts``: a simulation's equation)."""
    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    descs = load_model(DescriptionSet, paths.descriptions_yaml)
    from latris.operations import formalisms

    pol_set = formalisms.link_values(paths, "polarity")

    desc_lookup = {(d.target_id, d.attribute): d for d in descs.entries}
    pol_lookup = {(p.target_id, p.attribute): p for p in pol_set.entries}

    found = check_polarity_description_coherence(substrate.edges, desc_lookup, pol_lookup)
    for f in formalisms.all_formalisms():
        if f.sign_conflicts is None:
            continue
        for c in f.sign_conflicts(paths.root):
            desc = desc_lookup.get((c.target_id, "description"))
            pol = pol_lookup.get((c.target_id, "polarity"))
            found.append(CoherenceFinding(
                target_id=c.target_id, kind="polarity_equation_conflict",
                description=desc.value if desc else "", polarity=c.polarity,
                polarity_rationale=pol.rationale if pol else "", severity="likely", reason=c.reason,
            ))
    return found
