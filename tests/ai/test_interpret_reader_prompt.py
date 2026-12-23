"""The interpretation sections someone deciding reads are told to write from the reader's claims as worded (#409).

Their claims are each result's reader's form (``InterpretSectionSpec.reader_form``); the prompt says to keep every
number as a claim gives it, use at most one or two numbers a paragraph and no statistics terms, and give a
probability as a count with its group named. The sections for the modeller aren't told this.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.ai.context import build_context
from latris.ai.context.interpret import READER_FORM_NOTE
from latris.operations.interpret_registry import INTERPRET_SECTION_REGISTRY
from latris.repo.layout import ProjectPaths

READING = ("answer_to_question", "confidence_assessment", "sensitivity", "implications", "key_findings")


def _asia(base: Path) -> Path:
    from latris.operations.library import new_project

    root = base / "asia"
    new_project("asia", root)
    return root


@pytest.fixture
def asia(built_once, monkeypatch) -> Path:
    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    return built_once(_asia)


def _prompt(root: Path, section: str) -> str:
    from latris.operations.interpret import extract_claims

    spec = INTERPRET_SECTION_REGISTRY[section]
    claims = extract_claims(section, "bn", root=root)
    pack = build_context(spec.prompt_name, {"section_type": section, "model_type": "bn", "claims": claims,
                                            "_prompt_name": spec.prompt_name}, ProjectPaths(root))
    return pack.user


def test_the_note_says_what_the_issue_asks() -> None:
    for rule in ("exactly as a claim gives it", "at most one or two numbers a paragraph", "no statistics terms",
                 "count with its group named"):
        assert rule in READER_FORM_NOTE


@pytest.mark.parametrize("section", READING)
def test_a_section_someone_deciding_reads_is_told_to_use_the_readers_form(asia: Path, section: str) -> None:
    prompt = _prompt(asia, section)
    assert READER_FORM_NOTE in prompt
    assert "Write for a non-technical stakeholder audience" in prompt
    assert "You may use formal terminology" not in prompt


@pytest.mark.parametrize("section", sorted(set(INTERPRET_SECTION_REGISTRY) - set(READING)))
def test_a_section_for_the_modeller_is_not(asia: Path, section: str) -> None:
    assert READER_FORM_NOTE not in _prompt(asia, section)


def test_the_answers_prompt_carries_the_readers_claims(asia: Path) -> None:
    prompt = _prompt(asia, "answer_to_question")
    claims = prompt.split("## Claims for this section", 1)[1].split("## Task", 1)[0]
    assert "in 100 cases like this" in claims and "P(" not in claims
