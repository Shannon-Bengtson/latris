"""A new link's kind, when nobody names one, comes from the project's model types."""

from __future__ import annotations

import pytest

from latris.operations.edges import add_edge, list_edges, project_default_edge_kind, remove_edge
from latris.operations.project import update_selected_models
from latris.schema.model_types import default_edge_kind, list_model_types


def test_each_type_says_what_its_links_mean():
    assert default_edge_kind(["equation_model"]) == "dependency"
    assert default_edge_kind(["fault_tree"]) == "logical"
    assert default_edge_kind(["argument_map"]) == "support"
    assert default_edge_kind(["cld"]) == default_edge_kind(["sd"]) == "causal"
    assert default_edge_kind(["equation_model", "cld"]) == "dependency"  # the first selected type decides
    assert default_edge_kind(["decision_tree"]) == "relation"  # read by the roles at its ends, not its kind
    assert default_edge_kind(["not-a-type", "fault_tree"]) == "logical"
    assert default_edge_kind([]) == "relation"  # no model type: the model map claims nothing about a link


@pytest.mark.parametrize("spec", list_model_types(include_planned=True), ids=lambda s: s.id)
def test_every_default_is_a_real_kind(spec):
    from latris.schema.substrate import _EDGE_KINDS

    assert spec.default_edge_kind in _EDGE_KINDS


@pytest.mark.parametrize(("types", "kind"), [([], "relation"), (["cld"], "causal"),
                                             (["equation_model"], "dependency"), (["fault_tree"], "logical")])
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


def test_a_general_link_is_read_by_whichever_type_is_chosen_later(two_node_project_root):
    """Links drawn before a model type is chosen are general; a loop map then reads them as its own."""
    from latris.operations.analysis import analyse_loops
    from latris.operations.nodes import list_nodes

    a, b = list_nodes(root=two_node_project_root)[:2]
    for edge in list_edges(two_node_project_root):
        remove_edge(edge.id, root=two_node_project_root)
    assert add_edge(a.id, b.id, root=two_node_project_root)[0].kind == "relation"
    assert add_edge(b.id, a.id, root=two_node_project_root)[0].kind == "relation"
    update_selected_models(["cld"], root=two_node_project_root)
    assert len(analyse_loops(root=two_node_project_root)) == 1
