"""A project with no model type chosen is a model map and nothing more: it is never read as a causal loop
diagram by default."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import build as build_ops
from latris.operations.edges import list_edges
from latris.operations.findings import record_new_finding
from latris.operations.handover import handover_check
from latris.operations.project import active_model_type, update_selected_models
from latris.operations.share_link import export_spec, make_link

MAP = "factors: [{label: Depth}, {label: Area}]\nlinks: [{from: Depth, to: Area}]\n"


def test_the_handover_check_says_no_type_is_chosen(two_node_project_root: Path) -> None:
    report = handover_check(root=two_node_project_root)
    assert report.model_types == [] and report.model_type == ""
    kinds = {i.kind for i in report.items}
    assert "no_model_type" in kinds and "missing_rationale" not in kinds
    assert "Causal Loop Diagram" not in " ".join(x for i in report.items for x in [i.message, *i.examples])
    links = next(i for i in report.items if i.kind == "unsourced_links")
    assert "description" in links.command and "polarity" not in links.command  # a map's link has no sign
    update_selected_models(["cld"], root=two_node_project_root)
    report = handover_check(root=two_node_project_root)
    assert "no_model_type" not in {i.kind for i in report.items}
    assert "polarity" in next(i for i in report.items if i.kind == "unsourced_links").command


def test_a_spec_with_no_type_builds_the_map_alone(empty_project_root: Path) -> None:
    build_ops.build_from_spec(build_ops.load_spec(MAP), root=empty_project_root)
    assert [e.kind for e in list_edges(empty_project_root)] == ["relation"]
    _, spec = export_spec(root=empty_project_root)
    assert spec.model_type is None and spec.outcome is None and [f.label for f in spec.factors] == ["Depth", "Area"]


@pytest.mark.parametrize("extra", ["outcome: Area\n", "findings: [{statement: Depth sets area., category: structure}]\n"])
def test_what_needs_a_type_is_refused_without_one(empty_project_root: Path, extra: str) -> None:
    with pytest.raises(ValueError, match="no model type to read"):
        build_ops.build_from_spec(build_ops.load_spec(MAP + extra), root=empty_project_root)
    assert list_edges(empty_project_root) == []  # nothing was built
    build_ops.build_from_spec(build_ops.load_spec("model_type: cld\n" + MAP + extra), root=empty_project_root)


def test_per_type_commands_ask_for_a_type(two_node_project_root: Path) -> None:
    with pytest.raises(ValueError, match="no model type yet"):
        active_model_type(root=two_node_project_root)
    with pytest.raises(ValueError, match="no model type yet"):
        record_new_finding("A finding.", "structure", None, root=two_node_project_root)
    with pytest.raises(ValueError, match="no model type yet"):
        make_link(root=two_node_project_root)
    assert active_model_type("sd", root=two_node_project_root) == "sd"
    update_selected_models(["fault_tree", "cld"], root=two_node_project_root)
    assert active_model_type(root=two_node_project_root) == "fault_tree"
    assert record_new_finding("A finding.", "structure", None, root=two_node_project_root)[0].model_type == "fault_tree"


def test_a_per_type_prompt_gets_the_projects_own_type(two_node_project_root: Path) -> None:
    from latris.ai.context import _with_active_model_type
    from latris.repo.layout import ProjectPaths

    paths = ProjectPaths(two_node_project_root)
    assert "model_type" not in _with_active_model_type("EdgeReclassify", {}, paths)  # nothing chosen: unchanged
    update_selected_models(["fault_tree"], root=two_node_project_root)
    assert _with_active_model_type("EdgeReclassify", {}, paths)["model_type"] == "fault_tree"
    assert _with_active_model_type("EdgeReclassify", {"model_type": "dag"}, paths)["model_type"] == "dag"
    assert "model_type" not in _with_active_model_type("SuggestEdgePolarities", {}, paths)  # polarity's own type
    assert "model_type" not in _with_active_model_type("ExplainThisElement", {"target_id": "x"}, paths)
