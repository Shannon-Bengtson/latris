"""The check on a value: a person records it, an edit clears it, and an AI-driven session can't make one.

Design: docs/engineering/PROVENANCE.md → "One ladder".
"""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import ach, edges, nodes
from latris.operations import fault_tree as ft
from latris.operations._actor import check, with_check
from latris.operations.commit import FOR_PERSON_ENV
from latris.operations.init import init_project
from latris.schema.common import DEFAULT_ORIGIN_ENV


@pytest.fixture
def project(tmp_path: Path, git_identity: tuple[str, str]) -> Path:
    init_project(tmp_path, statement="Why does the pump fail?")
    return tmp_path


def test_a_check_names_the_person_and_the_time(project: Path, git_identity: tuple[str, str]) -> None:
    made = check(project)
    assert made is not None and (made.author.name, made.author.email) == git_identity
    assert made.at.tzinfo is not None
    assert check(project, False) is None


def test_an_ai_driven_session_cannot_check(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(DEFAULT_ORIGIN_ENV, "ai-proposed")
    assert check(project, False) is None  # leaving a thing unchecked is always allowed
    with pytest.raises(ValueError, match="only a person can mark something checked"):
        check(project)


def test_an_agent_recording_what_the_person_told_it_can(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`--confirmed-by-person` (cli/_agent.py::require_person): the person checked it and asked for it to be recorded."""
    monkeypatch.setenv(DEFAULT_ORIGIN_ENV, "ai-proposed")
    monkeypatch.setenv(FOR_PERSON_ENV, "1")
    assert check(project) is not None


def test_an_edit_that_does_not_say_checked_clears_the_check(project: Path) -> None:
    assert with_check(project, {"notes": "n"}) == {"notes": "n", "checked": None}
    assert with_check(project, {"notes": "n", "checked": False})["checked"] is None
    assert with_check(project, {"notes": "n", "checked": True})["checked"] is not None


def test_setting_a_value_again_without_checking_it_leaves_it_unchecked(project: Path) -> None:
    nodes.add_node("Pump fails", kind="event", root=project)
    nodes.add_node("Seal leaks", kind="event", root=project)
    edges.add_edge("Seal leaks", "Pump fails", kind="logical", root=project)
    ft.set_event("Pump fails", "top_event", root=project)
    ft.set_event("Seal leaks", "basic_event", root=project)

    entry, _ = ft.set_probability("Seal leaks", 0.01, checked=True, root=project)
    assert entry.checked is not None and not entry.is_weak
    entry, _ = ft.set_probability("Seal leaks", 0.02, root=project)
    assert entry.checked is None and entry.is_weak
    assert ft.get_probabilities(root=project).entries[0].checked is None


def test_editing_one_field_of_a_checked_entry_clears_its_check(project: Path) -> None:
    nodes.add_node("Logbook entry", root=project)
    ach.set_element("Logbook entry", "evidence_item", root=project)
    entry, _ = ach.set_item("Logbook entry", credibility="high", checked=True, root=project)
    assert entry.checked is not None
    entry, _ = ach.set_item("Logbook entry", notes="read again", root=project)
    assert entry.credibility == "high" and entry.notes == "read again" and entry.checked is None
