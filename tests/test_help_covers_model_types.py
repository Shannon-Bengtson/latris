"""Guard: every model type a person can choose is in the help.

A stable model type (``ModelTypeSpec.availability``) has a help topic of its own, placed at model type
selection (``place: frame.model_type``), and a line in the overview topic's list of current types, where people choose between them.
A type added to the registry without them fails here, naming what to write. Planned types need neither.

``tests/operations/test_formalisms.py`` checks, per plugin, that some topic shows its commands; this
checks, per registered type, that the type itself is described and offered. See
docs/engineering/TESTING.md.
"""

from __future__ import annotations

import re

import pytest

from latris.schema.model_types import ModelTypeSpec, list_model_types
from latris.server.help import HELP_TOPICS, HelpTopic

OVERVIEW = "model-types-overview"
PLACE = "frame.model_type"  # where people read what each type is for
STABLE = list_model_types()
# Words of a display name that a title or a list entry may leave out ("Bow-Tie Diagram" is "Bow-Ties",
# "Markov Cohort Model" is "Markov model").
_GENERIC = {"diagram", "model", "cohort"}


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def names(spec: ModelTypeSpec, text: str) -> bool:
    """Whether ``text`` names the type: by its short name as a word ("MCDA"), or by every distinguishing
    word of its display name, plural or not ("Fault Trees" names "Fault Tree")."""
    words = _words(text)
    if spec.short_name.lower() in words:
        return True
    wanted = [w for w in _words(spec.display_name) if w not in _GENERIC]
    return all(any(w == x or w + "s" == x for x in words) for w in wanted)


def topic_for(spec: ModelTypeSpec) -> HelpTopic | None:
    """The type's own topic: the first placed at model type selection whose title names it."""
    own = [t for t in HELP_TOPICS if t.place == PLACE and t.id != OVERVIEW and names(spec, t.title)]
    preferred = [t for t in own if t.id.startswith("model-type-")]
    return (preferred or own or [None])[0]


def _current_types_list() -> list[str]:
    """The bold lead of each entry in the overview's first list: "- **Fault Tree:** best for …"."""
    overview = next(t for t in HELP_TOPICS if t.id == OVERVIEW)
    return re.findall(r"^- \*\*(.+?):?\*\*", overview.body, flags=re.MULTILINE)


@pytest.mark.parametrize("spec", STABLE, ids=[s.id for s in STABLE])
def test_stable_type_has_its_own_help_topic(spec: ModelTypeSpec) -> None:
    assert topic_for(spec) is not None, (
        f"write src/latris/server/help_topics/model-type-<name>.md (place: frame.model_type) with "
        f"{spec.display_name!r} in its title, and list it in _order.txt"
    )


@pytest.mark.parametrize("spec", STABLE, ids=[s.id for s in STABLE])
def test_stable_type_is_in_the_overview(spec: ModelTypeSpec) -> None:
    listed = _current_types_list()
    assert any(names(spec, entry) for entry in listed), (
        f"add {spec.display_name!r} to the list of current model types in {OVERVIEW}.md "
        f"(it has: {', '.join(listed)})"
    )


def test_each_type_topic_is_one_types() -> None:
    """No two stable types share a topic: each is described in its own."""
    owners: dict[str, list[str]] = {}
    for spec in STABLE:
        topic = topic_for(spec)
        if topic is not None:
            owners.setdefault(topic.id, []).append(spec.id)
    shared = {topic: ids for topic, ids in owners.items() if len(ids) > 1}
    assert shared == {}, f"one topic stands for more than one model type: {shared}"


def test_the_overview_lists_only_types_that_exist() -> None:
    stray = [entry for entry in _current_types_list() if not any(names(s, entry) for s in STABLE)]
    assert stray == [], f"{OVERVIEW}.md lists what isn't a stable model type: {stray}"
