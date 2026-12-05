"""Round trips through YAML, for generated text and numbers.

``test_round_trip.py`` holds one hand-written instance of every schema model to "what is written reads
back, and writing it again changes no byte". These hold a few core models to the same rule for *any*
content a person or an AI might put in them: a label that looks like a YAML keyword (``yes``, ``null``,
``1e3``), text with quotes, colons, line breaks or other scripts, numbers at the edges of floating point.
A file is the stored model, so a value that comes back changed is a silently different model.
Settings: ``tests/properties.py``.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import BaseModel

from latris.repo.yaml_io import dump_model, load_model
from latris.schema import (
    CPTEntry,
    CPTRow,
    CPTSet,
    Edge,
    Entity,
    FloatEntry,
    FloatSet,
    ParameterUncertainty,
    ParameterUncertaintySet,
    Substrate,
)
from latris.schema.ids import new_id
from tests.properties import PROPERTY

# Anything a person can type or paste: every script, punctuation, line breaks and tabs. Left out: lone
# surrogates (not text: they can't be written as UTF-8) and the other control characters, which no
# keyboard or paste produces.
typed_text = st.text(
    alphabet=st.one_of(
        st.characters(exclude_categories=("Cs", "Cc")),
        st.sampled_from(["\n", "\t"]),
    ),
    max_size=40,
)
# What YAML would read as something other than text if it were written bare.
yaml_lookalikes = st.sampled_from([
    "yes", "no", "on", "off", "true", "False", "null", "~", "", " ", "1", "1.0", "1e3", ".inf", ".nan", "0x1F",
    "0o17", "1_000", "2026-12-05", "12:30:00", "- item", "key: value", "# not a comment", "a #b", "'", '"',
    "{a: 1}", "[1, 2]", "&anchor", "*alias", "!tag", "|", ">", "%directive", "@at", "`tick", "? q", ": c",
    "trailing ", " leading", "line\nbreak", "tab\there", "two\n\nbreaks\n", "\n", "\u00e9", "\u65e5\u672c\u8a9e",
    "\U0001f642", "\u2028", "\ufeff", "a\u00a0b",
])
text = st.one_of(typed_text, yaml_lookalikes)
numbers = st.floats(allow_nan=False, allow_infinity=False)


def _round_trip(model: BaseModel) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "m.yaml"
        dump_model(model, path)
        first = path.read_bytes()
        loaded = load_model(type(model), path)
        assert loaded == model
        dump_model(loaded, path)
        assert path.read_bytes() == first, "writing what was just read changed the file"


@st.composite
def model_maps(draw) -> Substrate:
    entities = [
        Entity(id=new_id("node"), kind=draw(st.sampled_from(["concept", "variable", "event"])),
               label=draw(text), rationale=draw(text))
        for _ in range(draw(st.integers(0, 4)))
    ]
    edges = []
    if entities:
        ids = st.sampled_from([e.id for e in entities])
        edges = [
            Edge(id=new_id("edge"), from_id=draw(ids), to_id=draw(ids),
                 kind=draw(st.sampled_from(["relation", "causal", "logical", "flow"])), rationale=draw(text))
            for _ in range(draw(st.integers(0, 4)))
        ]
    return Substrate(entities=entities, edges=edges)


@PROPERTY
@given(model_maps())
@example(Substrate(entities=[Entity(id=new_id("node"), kind="concept", label="no", rationale="null")]))
def test_model_map_round_trips_whatever_its_text(model_map: Substrate) -> None:
    _round_trip(model_map)


@PROPERTY
@given(st.lists(st.tuples(text, numbers), max_size=5))
@example([("weight", 5e-324), ("weight", 1.7976931348623157e308), ("weight", -0.0), ("weight", 1e16),
          ("weight", 0.1 + 0.2), ("weight", 1e-7), ("weight", 123456789012345680.0)])
def test_numbers_round_trip_exactly(rows: list[tuple[str, float]]) -> None:
    """A stored number reads back as the same float, to the last bit: no rounding on the way to the file."""
    _round_trip(FloatSet(entries=[FloatEntry(target_id=new_id("edge"), attribute=name, value=x)
                                  for name, x in rows]))


@st.composite
def probability_tables(draw) -> CPTSet:
    entries = []
    for _ in range(draw(st.integers(0, 3))):
        states = draw(st.lists(text.filter(lambda s: s.strip() != ""), min_size=2, max_size=3, unique=True))
        raw = [draw(st.floats(0.01, 1.0)) for _ in states]
        entries.append(CPTEntry(target_id=new_id("node"), states=states,
                                rows=[CPTRow(p=[x / sum(raw) for x in raw], rationale=draw(text))]))
    return CPTSet(entries=entries)


@PROPERTY
@given(probability_tables())
def test_probability_tables_round_trip(tables: CPTSet) -> None:
    _round_trip(tables)


@st.composite
def uncertainties(draw) -> ParameterUncertaintySet:
    entries = []
    for _ in range(draw(st.integers(0, 4))):
        lo, mode, hi = sorted(draw(st.lists(st.floats(-1e9, 1e9), min_size=3, max_size=3)))
        entries.append(ParameterUncertainty(target_id=new_id("node"), distribution="triangular",
                                            params={"min": lo, "mode": mode, "max": hi + 1.0},
                                            parameter_cell_id=draw(st.none() | text), rationale=draw(text)))
    return ParameterUncertaintySet(entries=entries)


@PROPERTY
@given(uncertainties())
def test_uncertainty_round_trips(spec: ParameterUncertaintySet) -> None:
    _round_trip(spec)


@pytest.mark.xfail(strict=True, reason="found by these properties: U+0085 (NEL, 'next line') in any text is "
                   "written as a line break inside a quoted scalar and read back as a space, so the stored "
                   "text changes silently. It reaches text pasted from a Windows-1252 source read as Latin-1, "
                   "where it is the ellipsis byte. Take the xfail off, and put the character back in "
                   "``yaml_lookalikes``, when yaml_io escapes or refuses it.")
def test_next_line_character_round_trips() -> None:
    _round_trip(Substrate(entities=[Entity(id=new_id("node"), kind="concept", label="wait\x85then")]))
