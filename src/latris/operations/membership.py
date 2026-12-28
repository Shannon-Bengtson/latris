"""Which factors and links belong to each model type — one rule for every reader.

A project is one model map (the substrate) that can be several model types at
once: a causal loop diagram, a system dynamics simulation and a Bayesian network
can share it. The map itself is no model type: with none selected, nothing here
reads it as one. Readiness, result staleness, interpretation claims, the handover
check and the report's diagrams all ask the same question — *what is this model
type made of?* — and they must get the same answer, or a loop-map edit ages a
simulation result and the loop map's feedback loops count as cycles in the
network.

The rule:

- Explicit view mappings (``mappings.yaml``) win when a model type has any.
- A **system dynamics** model is the factors with an SD role, plus anything a
  flow edge touches, and the links among them.
- A **Bayesian network** is the factors with states or a probability table
  (and those tables' parents), and the links among them.
- The qualitative types (CLD, DAG, FCM) are the whole map.

So a factor joins the simulation when it gets an SD role and the network when
it gets states; everything else stays in the model map (and in the loop map,
where the project has one).

**What a person left out stays out, for every model type** (``latris mapping
leave-out``; ``MappingRegistry.left_out``). A factor left out of a type is not a
member of it, whatever states, roles or tables it holds there, and neither is a
link left out of it, nor a link with an end left out: a model type holds a link
only with both its ends. This holds whether or not anything is mapped yet (a type
that would read the whole map reads the whole map without them) and whether or not
the type shares its map. Mapping the element again puts it back, with everything it
held. Nothing here removes a left-out factor's states or tables; a table or an
equation that still depends on one is a problem the type's own check reports
(``operations/bn.py``, ``operations/sd.py``), and nothing is computed from it.

A graph analysis of the map (``latris analyse loops``, ``d-sep`` and the rest) reads no map of its own: it
runs inside a model type that accepts it and reads :func:`as_read`, what that type is made of.

:func:`members` is what a model type *computes on*. :func:`check_scope` is what
its readiness checks look at: the same set when the model shares its map with a
qualitative type, but the whole map when the model is only that type — in a
model that is only a network, a factor without states is a gap to fill, not a
loop-map factor to leave alone.
"""

from __future__ import annotations

from dataclasses import dataclass

from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model

WHOLE_MAP = "system_map"


def _quantified(model_type: str) -> bool:
    from latris.operations import formalisms

    return formalisms.quantified(model_type)


@dataclass(frozen=True)
class Members:
    entity_ids: frozenset[str]
    edge_ids: frozenset[str]

    @property
    def ids(self) -> frozenset[str]:
        return self.entity_ids | self.edge_ids


def _substrate(paths: ProjectPaths):
    from latris.schema import Substrate

    return load_model(Substrate, paths.conceptual_yaml)


def _registry(paths: ProjectPaths):
    from latris.schema import MappingRegistry

    return load_model(MappingRegistry, paths.mappings_yaml) if paths.mappings_yaml.exists() else None


def _mapped(paths: ProjectPaths, model_type: str) -> set[str]:
    registry = _registry(paths)
    return {m.l2_id for m in registry.entries if m.l3_view == model_type} if registry else set()


def left_out(paths: ProjectPaths, model_type: str | None) -> frozenset[str]:
    """The factors and links a person left out of ``model_type``, by ID."""
    registry = _registry(paths) if model_type else None
    return frozenset(x.l2_id for x in registry.left_out if x.l3_view == model_type) if registry else frozenset()


def _without(paths: ProjectPaths, found: Members | None, out: frozenset[str]) -> Members | None:
    """``found`` (``None``: the whole map) without what was left out: those factors and links, and every
    link with an end left out. Unchanged, ``None`` included, when nothing is left out."""
    if not out:
        return found
    substrate = _substrate(paths)
    if found is None:
        found = Members(frozenset(e.id for e in substrate.entities), frozenset(e.id for e in substrate.edges))
    gone = {e.id for e in substrate.edges if e.id in out or e.from_id in out or e.to_id in out}
    return Members(found.entity_ids - out, found.edge_ids - gone)


def parameterised_nodes(paths: ProjectPaths, model_type: str) -> set[str]:
    """The factors a quantified model type computes on (empty for the qualitative types)."""
    from latris.operations import formalisms

    plugin = formalisms.get(model_type)
    return plugin.parameterised_nodes(paths) if plugin and plugin.parameterised_nodes else set()


def held_values(paths: ProjectPaths, model_type: str, factor_id: str) -> frozenset[str] | None:
    """Which of ``model_type``'s values (``ModelTypeSpec.values``, without the type: ``constant``) the factor
    holds now, as the type declares (``Formalism.held_values``); ``None`` when the type doesn't say."""
    from latris.operations import formalisms

    plugin = formalisms.get(model_type)
    return plugin.held_values(paths, factor_id) if plugin and plugin.held_values else None


def _with_links(paths: ProjectPaths, nodes: set[str]) -> Members:
    substrate = _substrate(paths)
    known = {e.id for e in substrate.entities}
    nodes = nodes & known
    edges = {e.id for e in substrate.edges if e.from_id in nodes and e.to_id in nodes}
    return Members(frozenset(nodes), frozenset(edges))


def shares_map(paths: ProjectPaths, model_type: str) -> bool:
    """True when ``model_type`` shares the project's map with a qualitative model type (a loop map, DAG or FCM)."""
    from latris.operations import formalisms
    from latris.schema import ProjectFoundation

    if not _quantified(model_type) or not paths.project_yaml.exists():
        return False
    selected = load_model(ProjectFoundation, paths.project_yaml).selected_model_types
    return any(t in formalisms.whole_map_types() for t in selected)


def members(paths: ProjectPaths, model_type: str | None) -> Members | None:
    """What ``model_type`` computes on, or ``None`` for the whole map.

    A quantified type with no parameters yet is empty when it shares the map with a qualitative
    type (nothing has joined it yet) and the whole map otherwise. What a person left out of the type
    is never in it (the module docstring): with something left out, the whole map is given as its
    factors and links without those, never as ``None``.
    """
    if not model_type or model_type == WHOLE_MAP:
        return None
    return _without(paths, _as_joined(paths, model_type), left_out(paths, model_type))


def _as_joined(paths: ProjectPaths, model_type: str) -> Members | None:
    """What ``model_type`` is made of before anything is left out of it."""
    mapped = _mapped(paths, model_type)
    if _quantified(model_type):
        # Mappings add to what a simulation or network computes on; only leaving out takes away (``members``).
        substrate = _substrate(paths)
        nodes = parameterised_nodes(paths, model_type) | {e.id for e in substrate.entities if e.id in mapped}
        if nodes or shares_map(paths, model_type):
            found = _with_links(paths, nodes)
            extra = {e.id for e in substrate.edges if e.id in mapped}
            return Members(found.entity_ids, found.edge_ids | extra)
        return None
    if mapped:
        substrate = _substrate(paths)
        nodes = {e.id for e in substrate.entities if e.id in mapped}
        edges = {e.id for e in substrate.edges if e.id in mapped}
        return Members(frozenset(nodes), frozenset(edges))
    return None


def without_left_out(paths: ProjectPaths, model_type: str, substrate=None):  # noqa: ANN001, ANN201
    """The map (``substrate``, or the project's) without what a person left out of ``model_type``: for an
    analysis that reads the whole map on that one type's behalf (a fuzzy cognitive map's run and indices,
    the effect a DAG identifies), so it reads what the type's checks read. The same object when nothing is
    left out. The graph analyses that take no model type don't use it (latris#483)."""
    substrate = substrate if substrate is not None else _substrate(paths)
    out = left_out(paths, model_type)
    if not out:
        return substrate
    return substrate.model_copy(update={
        "entities": [e for e in substrate.entities if e.id not in out],
        "edges": [e for e in substrate.edges if e.id not in out and e.from_id not in out and e.to_id not in out],
    })


def reads_whole_map(paths: ProjectPaths, model_type: str) -> bool:
    """True while ``model_type`` is the whole map (but for what was left out of it): nothing is mapped to it
    and nothing has joined it by holding its values."""
    return _as_joined(paths, model_type) is None


def check_scope(paths: ProjectPaths, model_type: str) -> Members | None:
    """What ``model_type``'s readiness checks look at (``None``: the whole map). See the module docstring."""
    if _quantified(model_type) and not shares_map(paths, model_type):
        return _without(paths, None, left_out(paths, model_type))  # the whole map, but for what was left out
    return members(paths, model_type)


def as_read(paths: ProjectPaths, model_type: str, substrate=None):  # noqa: ANN001, ANN201
    """The map (``substrate``, or the project's) as ``model_type`` reads it (:func:`members`): only the
    factors and links the type is made of, without what a person left out of it. What a graph analysis
    of the map reads, since it only ever runs inside a model type (``operations/analysis.py``). The same
    object when the type is the whole map with nothing left out.

    It is :func:`members`, as latris#491 names, not :func:`check_scope`: the two differ only for a
    quantified type that is a project's only type and has values on some of its factors, where the
    readiness check also looks at the factors still to be filled in and this reads the ones that have
    joined."""
    substrate = substrate if substrate is not None else _substrate(paths)
    scope = members(paths, model_type)
    if scope is None:
        return substrate
    return substrate.model_copy(update={
        "entities": [e for e in substrate.entities if e.id in scope.entity_ids],
        "edges": [e for e in substrate.edges if e.id in scope.edge_ids],
    })


def outside_links(paths: ProjectPaths, model_type: str) -> list[tuple[str, str, str]]:
    """Causal links from outside a quantified model into it: ``(edge id, from label, to label)``.

    They stay in the loop map; the simulation or network doesn't use them. Reported as advisories.
    """
    scope = members(paths, model_type)
    if scope is None:
        return []
    substrate = _substrate(paths)
    labels = {e.id: e.label for e in substrate.entities}
    return [
        (e.id, labels.get(e.from_id, e.from_id), labels.get(e.to_id, e.to_id))
        for e in substrate.edges
        if e.to_id in scope.entity_ids and e.from_id not in scope.entity_ids and e.kind != "flow"
    ]
