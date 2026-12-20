"""A source's type: one of the CSL item types, optional, and written to the file only when set."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from latris.repo.yaml_io import dump_model, load_model
from latris.schema import Reference, ReferenceLibrary
from latris.schema.common import default_provenance
from latris.schema.references import CSL_TYPES


def _ref(bibkey: str, **kw) -> Reference:
    return Reference(bibkey=bibkey, title="T", **default_provenance(), **kw)


def test_the_types_are_csl_1_0_2s_item_types_as_csl_spells_them():
    # the 45 item types of CSL 1.0.2 (csl-types.rnc), written out here apart from the schema's list
    csl_1_0_2 = [
        "article", "article-journal", "article-magazine", "article-newspaper", "bill", "book",
        "broadcast", "chapter", "classic", "collection", "dataset", "document", "entry",
        "entry-dictionary", "entry-encyclopedia", "event", "figure", "graphic", "hearing", "interview",
        "legal_case", "legislation", "manuscript", "map", "motion_picture", "musical_score", "pamphlet",
        "paper-conference", "patent", "performance", "periodical", "personal_communication", "post",
        "post-weblog", "regulation", "report", "review", "review-book", "software", "song", "speech",
        "standard", "thesis", "treaty", "webpage",
    ]
    assert sorted(CSL_TYPES) == sorted(csl_1_0_2) and len(set(CSL_TYPES)) == 45


@pytest.mark.parametrize("kind", ["article-journal", "report", "webpage", "legal_case"])
def test_a_typed_source_round_trips(tmp_path: Path, kind: str):
    path = tmp_path / "references.yaml"
    dump_model(ReferenceLibrary(entries=[_ref("a2020", type=kind)]), path)
    assert f"type: {kind}" in path.read_text(encoding="utf-8")
    assert load_model(ReferenceLibrary, path).entries[0].type == kind


def test_an_untyped_source_reads_as_untyped_and_its_file_holds_no_type(tmp_path: Path):
    path = tmp_path / "references.yaml"
    library = ReferenceLibrary(entries=[_ref("a2020"), _ref("b2021", type="book")])
    dump_model(library, path)
    text = path.read_text(encoding="utf-8")
    assert text.count("type:") == 1  # only the typed source's
    again = load_model(ReferenceLibrary, path)
    assert [r.type for r in again.entries] == [None, "book"]
    assert again == library


BEFORE = Path(__file__).parent / "fixtures" / "references_before_type.yaml"  # written by Latris before `type`


def test_a_library_saved_before_the_type_existed_loads_and_is_written_back_unchanged(tmp_path: Path):
    path = tmp_path / "references.yaml"
    path.write_bytes(BEFORE.read_bytes())
    library = load_model(ReferenceLibrary, path)
    assert [r.type for r in library.entries] == [None, None]
    dump_model(library, path)
    assert path.read_bytes() == BEFORE.read_bytes()


def test_typing_one_source_of_such_a_library_adds_only_its_type_line(tmp_path: Path):
    path = tmp_path / "references.yaml"
    path.write_bytes(BEFORE.read_bytes())
    library = load_model(ReferenceLibrary, path)
    library.entries[1].type = "report"
    dump_model(library, path)
    before, after = BEFORE.read_text(encoding="utf-8").splitlines(), path.read_text(encoding="utf-8").splitlines()
    assert after == [*before, "    type: report"]


@pytest.mark.parametrize("kind", ["journal-article", "Article-Journal", "techreport", ""])
def test_a_type_outside_csls_list_is_refused_by_the_schema(kind: str):
    with pytest.raises(ValidationError):
        _ref("a2020", type=kind)
