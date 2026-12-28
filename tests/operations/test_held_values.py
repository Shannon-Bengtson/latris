"""Which values a factor holds, for the tree, Markov and decision types (``Formalism.held_values``; latris#514).

``data bind --attribute <type>:<value>`` refuses a value the factor doesn't hold (latris#479). Each type here
declares which of its values (``ModelTypeSpec.values``) a factor holds, by its place in the model: a test per
type binds a value a factor holds and is refused one it doesn't, the refusal naming what it does hold.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from latris.operations import bindings, membership
from latris.operations.datasets import add_dataset
from latris.repo.layout import ProjectPaths

FAULT_TREE = """
model_type: fault_tree
outcome: Loss of cooling
factors:
  - {label: Loss of cooling, kind: event}
  - {label: Both pumps fail, kind: event}
  - {label: Pump A fails, kind: event}
  - {label: Pump B fails, kind: event}
  - {label: Control fault, kind: event}
links:
  - {from: Both pumps fail, to: Loss of cooling, kind: logical}
  - {from: Control fault, to: Loss of cooling, kind: logical}
  - {from: Pump A fails, to: Both pumps fail, kind: logical}
  - {from: Pump B fails, to: Both pumps fail, kind: logical}
ft:
  events:
    - {node: Both pumps fail, type: intermediate_event}
    - {node: Pump A fails, type: basic_event}
    - {node: Pump B fails, type: basic_event}
    - {node: Control fault, type: undeveloped_event}
  gates:
    - {node: Loss of cooling, gate: or}
    - {node: Both pumps fail, gate: and}
  probabilities:
    - {node: Pump A fails, probability: 0.01}
    - {node: Pump B fails, probability: 0.02}
    - {node: Control fault, probability: 0.001}
"""

EVENT_TREE = """
model_type: event_tree
factors:
  - {label: Gas release, kind: event}
  - {label: Gas detected, kind: event}
  - {label: Ignition, kind: event}
  - {label: Contained release, kind: event}
  - {label: Fire, kind: event}
event_tree:
  elements:
    - {node: Gas release, type: initiating_event}
    - {node: Gas detected, type: functional_event}
    - {node: Ignition, type: functional_event}
    - {node: Contained release, type: end_state}
    - {node: Fire, type: end_state}
  order: [Gas detected, Ignition]
  sequences:
    - {answers: {Gas detected: "yes"}, end_state: Contained release}
    - {answers: {Gas detected: "no", Ignition: "yes"}, end_state: Fire}
    - {answers: {Gas detected: "no", Ignition: "no"}, end_state: Contained release}
  probabilities:
    - {node: Gas detected, p_yes: 0.9}
    - {node: Ignition, p_yes: 0.3, given: {Gas detected: "no"}}
  frequency: {node: Gas release, frequency: 0.02}
"""

BOW_TIE = """
model_type: bow_tie
outcome: Loss of containment
factors:
  - {label: Loss of containment, kind: event}
  - {label: Corrosion, kind: event}
  - {label: Inspection programme}
  - {label: Gas detection}
  - {label: Fire, kind: event}
links:
  - {from: Corrosion, to: Inspection programme}
  - {from: Inspection programme, to: Loss of containment}
  - {from: Loss of containment, to: Gas detection}
  - {from: Gas detection, to: Fire}
bowtie:
  elements:
    - {node: Corrosion, type: threat}
    - {node: Inspection programme, type: barrier}
    - {node: Gas detection, type: barrier}
    - {node: Fire, type: consequence}
  barriers:
    - {node: Inspection programme, type: human, pfd: 0.1}
    - {node: Gas detection, type: active_hardware, pfd: 0.2}
  frequencies:
    - {node: Corrosion, frequency: 0.1}
  targets:
    - {node: Fire, frequency: 0.001}
"""

MCDA = """
model_type: mcda
factors: [{label: Site A}, {label: Site B}, {label: Cost}, {label: Travel time}]
mcda:
  elements:
    - {node: Site A, type: option}
    - {node: Site B, type: option}
    - {node: Cost, type: criterion}
    - {node: Travel time, type: criterion}
  criteria:
    - {node: Cost, weight: 60, direction: lower, worst: 80, best: 20}
    - {node: Travel time, weight: 40, direction: lower}
  scores:
    - {option: Site A, criterion: Cost, value: 40}
    - {option: Site A, criterion: Travel time, value: 25}
    - {option: Site B, criterion: Cost, value: 55}
    - {option: Site B, criterion: Travel time, value: 15}
"""

DECISION_TREE = """
model_type: decision_tree
factors: [{label: Strategy}, {label: Demand}, {label: Launch high}, {label: Launch low}, {label: Stay out}]
links:
  - {from: Strategy, to: Demand, kind: conditional}
  - {from: Strategy, to: Stay out, kind: conditional}
  - {from: Demand, to: Launch high, kind: conditional}
  - {from: Demand, to: Launch low, kind: conditional}
decision_tree:
  objective: maximise
  units: $k
  elements:
    - {node: Strategy, type: decision}
    - {node: Demand, type: chance}
    - {node: Launch high, type: terminal}
    - {node: Launch low, type: terminal}
    - {node: Stay out, type: terminal}
  branches:
    - {link: Strategy -> Demand, label: Launch, value: -50}
    - {link: Demand -> Launch high, label: High, probability: 0.3}
    - {link: Demand -> Launch low, label: Low, probability: 0.7}
  payoffs:
    - {node: Launch high, value: 400}
    - {node: Launch low, value: 20}
    - {node: Stay out, value: 0}
  uncertainties:
    - {node: Demand, name: Market demand}
"""

MARKOV = """
model_type: markov
factors: [{label: Well}, {label: Ill}, {label: Dead}, {label: Usual care}, {label: Screening}]
links:
  - {from: Well, to: Ill}
  - {from: Ill, to: Dead}
markov:
  elements:
    - {node: Well, type: state}
    - {node: Ill, type: state}
    - {node: Dead, type: state}
    - {node: Usual care, type: strategy}
    - {node: Screening, type: strategy}
  settings: {num_cycles: 20, wtp: 30000, cost_units: £, outcome_units: QALY}
  transitions:
    - {link: Well -> Ill, probability: 0.05}
    - {link: Ill -> Dead, probability: 0.15}
  rewards:
    - {state: Well, utility: 1, cost: 0}
    - {state: Ill, utility: 0.5, cost: 5000}
    - {state: Dead, utility: 0, cost: 0}
  start: [{state: Well, proportion: 1}]
"""

SPECS = {"fault_tree": FAULT_TREE, "event_tree": EVENT_TREE, "bow_tie": BOW_TIE, "mcda": MCDA,
         "decision_tree": DECISION_TREE, "markov": MARKOV}

# (model type, factor, a value it holds, a value of the type it doesn't, everything it holds)
CASES = [
    ("fault_tree", "Pump A fails", "probability", "gate", {"probability"}),
    ("fault_tree", "Control fault", "probability", "gate", {"probability"}),
    ("event_tree", "Gas detected", "probability", "frequency", {"probability"}),
    ("event_tree", "Gas release", "frequency", "probability", {"frequency"}),
    ("bow_tie", "Inspection programme", "pfd", "frequency", {"barrier", "pfd"}),
    ("bow_tie", "Corrosion", "frequency", "pfd", {"frequency"}),
    ("mcda", "Cost", "weight", "score", {"criterion", "weight"}),
    ("mcda", "Site A", "score:Cost", "weight", {"score"}),
    ("decision_tree", "Launch high", "payoff", "probabilities", {"payoff"}),
    ("markov", "Well", "cost", "transition", {"reward", "cost", "utility", "start", "leaving"}),
    ("markov", "Dead", "utility", "leaving", {"reward", "cost", "utility", "start"}),
]


def _builder(model_type: str):  # noqa: ANN202
    def build(base: Path) -> Path:
        from latris.operations.build import build_from_spec, load_spec
        from latris.operations.init import init_project

        root = base / model_type
        init_project(root, statement=f"A {model_type} to bind data to.")
        build_from_spec(load_spec(SPECS[model_type]), root=root)
        csv = base / f"{model_type}-obs.csv"
        pd.DataFrame({"x": [0.1, 0.2, 0.3]}).to_csv(csv, index=False)
        add_dataset(csv, name="obs", root=root)
        return root

    build.__name__ = build.__qualname__ = f"_build_{model_type}"  # built_once's cache key
    return build


@pytest.fixture
def projects(built_once, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    def get(model_type: str) -> Path:
        root = built_once(_builder(model_type))
        monkeypatch.chdir(root)
        return root

    return get


@pytest.mark.parametrize(("model_type", "factor", "held", "not_held", "holds"), CASES,
                         ids=[f"{c[0]}-{c[1]}" for c in CASES])
def test_a_value_the_factor_holds_is_bound_and_one_it_does_not_is_refused_naming_what_it_holds(
    projects, model_type: str, factor: str, held: str, not_held: str, holds: set[str],
) -> None:
    root = projects(model_type)
    paths = ProjectPaths(root)
    from latris.operations._resolve import resolve_entity
    from latris.repo.yaml_io import load_model
    from latris.schema.substrate import Substrate

    fid = resolve_entity(factor, load_model(Substrate, paths.conceptual_yaml).entities).id
    assert membership.held_values(paths, model_type, fid) == frozenset(holds)

    bound = bindings.bind(factor, "obs", "x", attribute=f"{model_type}:{held}", root=root)[0]
    assert bound.attribute == f"{model_type}:{held}"
    said = ", ".join(f"{model_type}:{v}" for v in sorted(holds))
    with pytest.raises(ValueError, match=rf"{factor} holds no '{model_type}:{not_held}': in {model_type} it holds "
                                         rf"{said}\."):
        bindings.bind(factor, "obs", "x", attribute=f"{model_type}:{not_held}", root=root)
    assert bindings.load(paths) == [bound]


def test_a_chance_node_holds_its_uncertainty_and_its_branches_probabilities(projects) -> None:
    """Held, though the decision tree's predictor computes on its branches, not on the node, so a binding to it
    is refused before what it holds is read (latris#479: a type that doesn't compute on a factor holds none of it)."""
    paths = ProjectPaths(projects("decision_tree"))
    from latris.operations._resolve import resolve_entity
    from latris.repo.yaml_io import load_model
    from latris.schema.substrate import Substrate

    fid = resolve_entity("Demand", load_model(Substrate, paths.conceptual_yaml).entities).id
    assert membership.held_values(paths, "decision_tree", fid) == frozenset({"chance", "probabilities"})


@pytest.mark.parametrize(("model_type", "factor"), [
    ("event_tree", "Fire"),          # an end state
    ("bow_tie", "Loss of containment"),  # the top event
    ("decision_tree", "Strategy"),   # a decision node
    ("markov", "Screening"),         # a strategy
])
def test_a_factor_whose_place_holds_no_value_of_its_type_holds_none(projects, model_type: str, factor: str) -> None:
    paths = ProjectPaths(projects(model_type))
    from latris.operations._resolve import resolve_entity
    from latris.repo.yaml_io import load_model
    from latris.schema.substrate import Substrate

    fid = resolve_entity(factor, load_model(Substrate, paths.conceptual_yaml).entities).id
    assert membership.held_values(paths, model_type, fid) == frozenset()


def test_every_value_a_factor_is_said_to_hold_is_one_its_type_declares() -> None:
    """What ``held_values`` gives is drawn from ``ModelTypeSpec.values``, so the refusal never names a value the
    type would itself refuse."""
    from latris.operations.formalisms import bow_tie, decision_tree, event_tree, fault_tree, markov, mcda
    from latris.schema.model_types import MODEL_TYPE_REGISTRY

    for module, model_type in ((fault_tree, "fault_tree"), (event_tree, "event_tree"), (bow_tie, "bow_tie"),
                               (mcda, "mcda"), (decision_tree, "decision_tree")):
        named = {v for vs in module._HELD_BY_ROLE.values() for v in vs}
        assert named <= set(MODEL_TYPE_REGISTRY[model_type].values), model_type
    assert {*markov._HELD_BY_STATE, "leaving"} <= set(MODEL_TYPE_REGISTRY["markov"].values)
