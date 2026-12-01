"""A new link's kind, when nobody names one, comes from the project's model types."""

from __future__ import annotations

import pytest

from latris.operations.edges import add_edge, project_default_edge_kind
from latris.operations.project import update_selected_models
from latris.schema.model_types import default_edge_kind, list_model_types


def test_each_type_says_what_its_links_mean():
    assert default_edge_kind(["equation_model"]) == "dependency"
    assert default_edge_kind(["fault_tree"]) == "logical"
    assert default_edge_kind(["argument_map"]) == "support"
    assert default_edge_kind(["cld"]) == default_edge_kind(["sd"]) == "causal"
    assert default_edge_kind(["equation_model", "cld"]) == "dependency"  # the first selected type decides
    assert default_edge_kind(["not-a-type", "fault_tree"]) == "logical"
    assert default_edge_kind([]) == "causal"


@pytest.mark.parametrize("spec", list_model_types(include_planned=True), ids=lambda s: s.id)
def test_every_default_is_a_real_kind(spec):
    from latris.schema.substrate import _EDGE_KINDS

    assert spec.default_edge_kind in _EDGE_KINDS


@pytest.mark.parametrize(("types", "kind"), [([], "causal"), (["equation_model"], "dependency"),
                                             (["fault_tree"], "logical")])
def test_add_edge_takes_the_projects_default(two_node_project_root, types, kind):
    if types:
        update_selected_models(types, root=two_node_project_root)
    assert project_default_edge_kind(two_node_project_root) == kind
    from latris.operations.nodes import list_nodes

    a, b = list_nodes(root=two_node_project_root)[:2]
    edge, _ = add_edge(b.id, a.id, root=two_node_project_root)
    assert edge.kind == kind
    named, _ = add_edge(b.id, a.id, kind="temporal", root=two_node_project_root)  # a named kind always wins
    assert named.kind == "temporal"
