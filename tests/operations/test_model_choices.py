"""Choosing a model type: the reason is a decision about the project (``model_type:<id>``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import provenance
from latris.operations import provenance_view as pv
from latris.operations.init import init_project
from latris.operations.project import (
    add_model_choice,
    current_model_choices,
    load_foundation,
    retire_model_choice,
    revise_model_choice,
    select_model_types,
    update_foundation,
)


@pytest.fixture
def project(tmp_path: Path, git_identity, monkeypatch):
    root = tmp_path / "proj"
    init_project(root, statement="Does X cause Y?")
    monkeypatch.chdir(root)
    return root


def _selected(root: Path) -> list[str]:
    _paths, foundation = load_foundation(root)
    return list(foundation.selected_model_types or [])


def _decisions(root: Path) -> list:
    return [d for d in provenance.list_entries("decision", root=root) if (d.attribute or "").startswith("model_type:")]


def test_choosing_a_type_with_a_reason_is_a_decision_about_the_project(project):
    root = project
    add_model_choice("cld", "Feedback loops are central to this question.", root=root)

    assert _selected(root) == ["cld"]
    (entry,) = _decisions(root)
    assert (entry.target_id, entry.attribute, entry.origin) == (None, "model_type:cld", "human-direct")
    assert entry.statement == "Use Causal Loop Diagram" and entry.rationale.startswith("Feedback loops")
    # It is shown with everything else recorded about the model, and found like any other entry.
    assert [v.id for v in pv.block(None, attribute="model_type:cld", root=root).entries["decision"]] == [entry.id]


def test_a_type_chosen_without_a_reason_writes_no_decision(project):
    add_model_choice("cld", "", root=project)
    assert _selected(project) == ["cld"] and _decisions(project) == []
    assert current_model_choices(root=project) == {}


def test_add_with_ai_origin(project):
    add_model_choice("dag", "Recommended for causal inference.", origin="ai-proposed", root=project)
    assert _decisions(project)[0].origin == "ai-proposed"


def test_a_new_reason_revises_the_one_decision_and_clears_its_check(project):
    root = project
    add_model_choice("cld", "first reason", root=root)
    provenance.edit_entry(_decisions(root)[0].id, statement="Use a causal loop diagram", root=root)
    revise_model_choice("cld", "refined reason", root=root)

    (entry,) = _decisions(root)
    assert entry.rationale == "refined reason" and entry.checked is None
    assert current_model_choices(root=root)["cld"].rationale == "refined reason"


def test_retiring_a_type_reverses_the_decision_and_keeps_it(project):
    root = project
    add_model_choice("cld", "because loops", root=root)
    retire_model_choice("cld", "switched to a DAG instead", root=root)

    assert _selected(root) == []
    (entry,) = _decisions(root)
    assert (entry.closed.outcome, entry.closed.rationale) == ("reversed", "switched to a DAG instead")
    assert current_model_choices(root=root) == {}
    # Chosen again, it is a new decision; the reversed one stays as history.
    add_model_choice("cld", "loops after all", root=root)
    assert [d.stands for d in _decisions(root)] == [False, True]


def test_setting_the_types_closes_the_decision_of_each_one_dropped(project):
    """Every way of taking a type off the project closes the decision that chose it, so none stands for a type
    the project no longer uses."""
    root = project
    add_model_choice("cld", "because loops", root=root)
    add_model_choice("dag", "to estimate an effect", root=root)
    select_model_types(["dag"], root=root)

    assert _selected(root) == ["dag"]
    assert set(current_model_choices(root=root)) == {"dag"}
    assert [d.closed.outcome for d in _decisions(root) if d.attribute == "model_type:cld"] == ["reversed"]

    update_foundation(selected_model_types=[], root=root)
    assert _selected(root) == [] and current_model_choices(root=root) == {}


def test_add_already_selected_revises(project):
    root = project
    add_model_choice("cld", "first", root=root)
    add_model_choice("cld", "second", root=root)  # already selected: a new reason

    assert _selected(root) == ["cld"]  # no duplicate
    assert [d.rationale for d in _decisions(root)] == ["second"]


def test_the_attribute_must_name_a_model_type(project):
    with pytest.raises(ValueError, match="names no model type"):
        provenance.add_entry("question", "Is this the right type?", attribute="model_type:nope", root=project)
    question, _ = provenance.add_entry("question", "Is a network too much here?", attribute="model_type:bn", root=project)
    assert question.attribute == "model_type:bn"
