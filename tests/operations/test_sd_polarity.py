"""A link's polarity against the simulation (latris#122): the sign of the target's equation with respect to
the source at the baseline, and a flow's direction into its stock. Reported as an SD advisory and by
``check coherence``."""

from __future__ import annotations

from pathlib import Path

from latris.operations import formalisms
from latris.operations import sd as sd_ops
from latris.operations._resolve import resolve_edge_by_name
from latris.operations.analysis import run_coherence_check
from latris.operations.edges import add_edge
from latris.operations.nodes import add_node
from latris.operations.project import select_model_types
from latris.operations.sd_inference import baseline_names
from latris.operations.sd_polarity import equation_sign
from latris.operations.view_attributes import set_view_attribute
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import Substrate


def _edge(root: Path, a: str, b: str) -> str:
    return resolve_edge_by_name(f"{a} -> {b}", load_model(Substrate, ProjectPaths(root).conceptual_yaml)).id


def _mark(root: Path, a: str, b: str, sign: str) -> str:
    edge_id = _edge(root, a, b)
    set_view_attribute(edge_id, "cld", "polarity", sign, rationale="test", root=root)
    return edge_id


def _with_a_year(root: Path) -> None:
    """A constant of one year feeding the outflow, so its equation can make the drain rate dimensionless."""
    node, _ = add_node("Year", kind="variable", root=root)
    add_edge(node.id, "Outflow", kind="causal", root=root)
    sd_ops.set_role("Year", "constant", root=root)
    sd_ops.set_constant("Year", 1, "year", root=root)


def _advised(root: Path) -> list[str]:
    sd = formalisms.get("sd")
    return [p.target_id for p in sd.advisories(root) if p.kind == "polarity_equation_conflict"]


def test_equation_sign_is_the_derivative_sign_at_the_baseline(sd_bathtub_root):
    model = sd_ops.compile_project(root=sd_bathtub_root)
    names = baseline_names(model)
    ids = {label: i for i, label in model.labels.items()}
    # Outflow = water * drain_rate: rises with both (water 100 L, drain rate 0.1/yr, both positive).
    assert equation_sign(model, ids["Drain Rate"], ids["Outflow"], names) == 1
    assert equation_sign(model, ids["Water"], ids["Outflow"], names) == 1
    # Inflow = inflow_rate: doesn't read the drain rate, so no reading.
    assert equation_sign(model, ids["Drain Rate"], ids["Inflow"], names) is None


def test_a_falling_equation_is_reported_against_a_plus_link(sd_bathtub_root):
    root = sd_bathtub_root
    _with_a_year(root)
    sd_ops.set_equation("Outflow", "water / (1 + drain_rate * year) / year", "liter/year", root=root)
    # d/dr of water / (1 + r·1yr) / 1yr is −water / (1 + r·1yr)² < 0: the outflow falls as the drain rate rises.
    wrong = _mark(root, "Drain Rate", "Outflow", "+")
    assert _advised(root) == [wrong]
    found = [f for f in run_coherence_check(root) if f.kind == "polarity_equation_conflict"]
    assert [(f.target_id, f.polarity, f.severity) for f in found] == [(wrong, "+", "likely")]
    assert "falls as Drain Rate rises" in found[0].reason

    set_view_attribute(wrong, "cld", "polarity", "-", rationale="test", root=root)
    assert _advised(root) == []
    assert not [f for f in run_coherence_check(root) if f.kind == "polarity_equation_conflict"]


def test_agreeing_and_unsigned_links_are_left_alone(sd_bathtub_root):
    root = sd_bathtub_root
    _mark(root, "Drain Rate", "Outflow", "+")
    _mark(root, "Inflow Rate", "Inflow", "+")
    assert _advised(root) == []
    # A flat equation (no slope at the baseline) can't contradict anything.
    sd_ops.set_equation("Outflow", "water * drain_rate * 0", "liter/year", root=root)
    _mark(root, "Drain Rate", "Outflow", "-")
    assert _advised(root) == []


def test_a_slope_that_changes_sign_is_read_where_the_run_starts(sd_bathtub_root):
    root = sd_bathtub_root
    # A hump in the drain rate: d/dr of r(1 − 2r·1yr) is 1 − 4r·1yr, rising below 0.25/yr and falling above.
    # The baseline is 0.1/yr: rising.
    _with_a_year(root)
    sd_ops.set_equation("Outflow", "water * drain_rate * (1 - 2 * drain_rate * year)", "liter/year", root=root)
    edge = _mark(root, "Drain Rate", "Outflow", "-")
    assert _advised(root) == [edge]
    sd_ops.set_constant("Drain Rate", 0.9, "1/year", root=root)
    assert _advised(root) == []


def test_a_plus_link_from_a_draining_flow_disagrees(sd_bathtub_root):
    root = sd_bathtub_root
    select_model_types(["cld", "sd"], root=root)  # a loop map on the same map: links into a stock are its own
    ids = {e.label: e.id for e in load_model(Substrate, ProjectPaths(root).conceptual_yaml).entities}
    drain, fill = (add_edge(ids["Outflow"], ids["Water"], kind="causal", root=root)[0].id,
                   add_edge(ids["Inflow"], ids["Water"], kind="causal", root=root)[0].id)
    set_view_attribute(drain, "cld", "polarity", "+", rationale="test", root=root)
    set_view_attribute(fill, "cld", "polarity", "+", rationale="test", root=root)
    assert _advised(root) == [drain]
    found = [f for f in run_coherence_check(root) if f.kind == "polarity_equation_conflict"]
    assert [f.target_id for f in found] == [drain] and "drains Water" in found[0].reason

    set_view_attribute(drain, "cld", "polarity", "-", rationale="test", root=root)
    set_view_attribute(fill, "cld", "polarity", "-", rationale="test", root=root)
    assert _advised(root) == [fill]


def test_no_polarities_reports_nothing(sd_bathtub_root):
    assert formalisms.get("sd").sign_conflicts(sd_bathtub_root) == []


def test_a_model_that_does_not_compile_reports_nothing(sd_diagram_root):
    edge = _edge(sd_diagram_root, "Drain Rate", "Outflow")
    set_view_attribute(edge, "cld", "polarity", "-", rationale="test", root=sd_diagram_root)
    assert formalisms.get("sd").sign_conflicts(sd_diagram_root) == []


def test_a_non_finite_reading_gives_no_sign(sd_bathtub_root):
    """An equation that gives NaN beside the baseline can't say which way it moves (second review, #305)."""
    import math

    model = sd_ops.compile_project(root=sd_bathtub_root)
    names = baseline_names(model)
    ids = {label: i for i, label in model.labels.items()}
    from latris.operations import sd_polarity

    real = sd_polarity.evaluate_variable
    try:
        sd_polarity.evaluate_variable = lambda m, v, n: real(m, v, n) * math.nan
        assert equation_sign(model, ids["Drain Rate"], ids["Outflow"], names) is None
        sd_polarity.evaluate_variable = lambda m, v, n: real(m, v, n) * math.inf
        assert equation_sign(model, ids["Drain Rate"], ids["Outflow"], names) is None
    finally:
        sd_polarity.evaluate_variable = real


def test_flow_links_are_read_when_the_baseline_cannot_be(sd_bathtub_root, monkeypatch):
    """A baseline that fails to evaluate skips the equation readings, not the flow links after them."""
    from types import SimpleNamespace

    from latris.operations import sd_polarity

    model = sd_ops.compile_project(root=sd_bathtub_root)
    ids = {label: i for i, label in model.labels.items()}

    def broken(_model):
        raise ValueError("can't evaluate at the start")

    monkeypatch.setattr(sd_polarity, "baseline_names", broken)
    edges = [  # the information link first, so the baseline is tried before the flow link is reached
        SimpleNamespace(id="info", from_id=ids["Drain Rate"], to_id=ids["Outflow"], kind="causal"),
        SimpleNamespace(id="drain", from_id=ids["Outflow"], to_id=ids["Water"], kind="causal"),
    ]
    found = sd_polarity.conflicts(model, edges, {"info": "-", "drain": "+"}, model.labels)
    assert [c.target_id for c in found] == ["drain"]
