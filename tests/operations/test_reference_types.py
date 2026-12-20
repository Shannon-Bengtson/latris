"""A source's type: set by `ref add`, mapped from BibTeX's entry types and from what the DOI service says."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from latris.operations import references as ref_ops
from latris.operations.init import init_project


@pytest.fixture
def project(tmp_path: Path, git_identity):
    root = tmp_path / "demo"
    init_project(root, statement="Q?")
    return root


# ── ref add ─────────────────────────────────────────────────────────


def test_a_source_added_with_a_type_keeps_it(project) -> None:
    ref, _ = ref_ops.add_reference("epa2019", "Air quality report", type="report", root=project)
    assert ref.type == "report"
    assert ref_ops.get_reference("epa2019", root=project).type == "report"


def test_a_source_added_without_one_is_untyped(project) -> None:
    ref, _ = ref_ops.add_reference("a2020", "T", root=project)
    assert ref.type is None


@pytest.mark.parametrize(("given", "closest"), [
    ("journal-article", "article-journal"),
    ("techreport", "report"),
    ("@inproceedings", "paper-conference"),
    ("web-page", "webpage"),
    ("newspaper", "article-newspaper"),
])
def test_a_type_outside_csls_list_is_refused_naming_the_closest(project, given: str, closest: str) -> None:
    with pytest.raises(ValueError, match=f"isn't a CSL item type; the closest is '{closest}'"):
        ref_ops.add_reference("a2020", "T", type=given, root=project)
    assert ref_ops.list_references(project) == []


# ── BibTeX ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(("entry", "kind"), [
    ("article", "article-journal"),
    ("book", "book"),
    ("incollection", "chapter"),
    ("inbook", "chapter"),
    ("inproceedings", "paper-conference"),
    ("conference", "paper-conference"),
    ("techreport", "report"),
    ("report", "report"),
    ("phdthesis", "thesis"),
    ("mastersthesis", "thesis"),
    ("thesis", "thesis"),
    ("online", "webpage"),
    ("misc", None),
    ("unpublished", None),
    ("Article", "article-journal"),
])
def test_each_bibtex_entry_type_maps_to_its_csl_type(project, entry: str, kind: str | None) -> None:
    added, _ = ref_ops.import_bibtex(f"@{entry}{{key1,\n  title = {{A title}},\n  year = {{2020}}\n}}\n",
                                     root=project)
    assert [r.type for r in added] == [kind]
    assert ref_ops.get_reference("key1", root=project).type == kind


@pytest.mark.parametrize(("subtype", "kind"), [
    ("newspaper", "article-newspaper"),
    ("magazine", "article-magazine"),
    ("other", "article-journal"),
])
def test_a_biblatex_article_takes_its_entrysubtype(project, subtype: str, kind: str) -> None:
    added, _ = ref_ops.import_bibtex(
        f"@article{{key1,\n  title = {{Story}},\n  entrysubtype = {{{subtype}}},\n  date = {{2024}}\n}}\n",
        root=project)
    assert added[0].type == kind


# ── DOI ─────────────────────────────────────────────────────────────

# OpenAlex's replies for two works, as recorded on 2026-12-20 (the fields `import_doi` asks for, trimmed):
# a review article in a journal, and a conference paper. OpenAlex no longer fills `type_crossref`.
_REVIEW_IN_A_JOURNAL = {
    "title": "Deep learning",
    "authorships": [{"author_position": "first", "author": {"display_name": "Yann LeCun"}}],
    "publication_year": 2015,
    "doi": "https://doi.org/10.1038/nature14539",
    "primary_location": {"landing_page_url": "https://doi.org/10.1038/nature14539",
                         "source": {"display_name": "Nature", "type": "journal"}},
    "abstract_inverted_index": None,
    "type": "review",
    "type_crossref": None,
}
_CONFERENCE_PAPER = {
    "title": "Deep Residual Learning for Image Recognition",
    "authorships": [{"author_position": "first", "author": {"display_name": "Kaiming He"}}],
    "publication_year": 2016,
    "doi": "https://doi.org/10.1109/cvpr.2016.90",
    "primary_location": {"landing_page_url": "https://doi.org/10.1109/cvpr.2016.90",
                         "source": {"display_name": "IEEE Computer Society Conference on Computer Vision and "
                                                   "Pattern Recognition", "type": "conference"}},
    "abstract_inverted_index": None,
    "type": "conference-paper",
    "type_crossref": None,
}


def _reply(paper: dict) -> MagicMock:
    fake = MagicMock()
    fake.status_code = 200
    fake.raise_for_status = MagicMock()
    fake.json.return_value = paper
    return fake


@pytest.mark.parametrize(("paper", "doi", "kind"), [
    (_REVIEW_IN_A_JOURNAL, "10.1038/nature14539", "article-journal"),
    (_CONFERENCE_PAPER, "10.1109/cvpr.2016.90", "paper-conference"),
])
def test_a_doi_import_takes_the_type_the_service_gives(project, paper: dict, doi: str, kind: str) -> None:
    with patch("httpx.get", return_value=_reply(paper)) as get:
        ref, _ = ref_ops.import_doi(doi, root=project)
    assert ref.type == kind
    assert ref_ops.get_reference(ref.bibkey, root=project).type == kind
    assert "type" in get.call_args.kwargs["params"]["select"].split(",")


@pytest.mark.parametrize(("work", "kind"), [
    ({"type_crossref": "journal-article", "type": "article"}, "article-journal"),
    ({"type_crossref": "proceedings-article"}, "paper-conference"),
    ({"type_crossref": "book-chapter"}, "chapter"),
    ({"type_crossref": "report"}, "report"),
    ({"type_crossref": "dissertation"}, "thesis"),
    ({"type_crossref": "posted-content"}, "article"),
    ({"type_crossref": "journal"}, None),
    ({"type_crossref": "other", "type": "report"}, None),
    ({"type": "article", "primary_location": {"source": {"type": "journal"}}}, "article-journal"),
    ({"type": "article", "primary_location": {"source": {"type": "conference"}}}, "paper-conference"),
    ({"type": "article", "primary_location": {"source": {"type": "repository"}}}, None),
    ({"type": "article", "primary_location": None}, None),
    ({"type": "letter", "primary_location": {"source": {"type": "journal"}}}, "article-journal"),
    ({"type": "book"}, "book"),
    ({"type": "book-chapter"}, "chapter"),
    ({"type": "dataset"}, "dataset"),
    ({"type": "dissertation"}, "thesis"),
    ({"type": "preprint"}, "article"),
    ({"type": "software"}, "software"),
    ({"type": "paratext"}, None),
    ({}, None),
])
def test_the_services_types_map_to_csl_types(work: dict, kind: str | None) -> None:
    assert ref_ops.csl_type_of_work(work) == kind


def test_the_route_takes_the_type_and_refuses_one_outside_csls_list(project) -> None:
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    client = TestClient(create_app(project_root=project))
    ok = client.post("/api/references", json={"bibkey": "a2020", "title": "T", "type": "article-newspaper"})
    assert ok.status_code == 200 and ok.json()["result"]["type"] == "article-newspaper"
    assert client.get("/api/references/a2020").json()["type"] == "article-newspaper"
    bad = client.post("/api/references", json={"bibkey": "b2020", "title": "T", "type": "techreport"})
    assert bad.status_code == 422 and "the closest is 'report'" in bad.json()["detail"]
