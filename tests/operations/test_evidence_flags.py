"""The source flags of the gate into Communicate: a high confidence on news or web sources alone, a cited
source with no year or author, a quote too short to carry a claim. Each points a person at something to
look at, and none refuses anything (operations/evidence_flags.py)."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.exporters import markdown
from latris.operations import build as build_ops
from latris.operations.gates import gate
from latris.operations.init import init_project
from latris.operations.project import update_selected_models
from latris.operations.references import add_reference
from latris.repo.layout import ProjectPaths

LINKS = """
outcome: Departures
factors:
  - label: Workload
  - label: Burnout
  - label: Departures
links:
  - {from: Workload, to: Burnout, polarity: "+", confidence: high, sources: [%s]}
  - {from: Burnout, to: Departures, polarity: "+", confidence: %s, sources: [%s]}
"""


def _project(root: Path, sources: dict[str, dict], first: str, second_confidence: str, second: str) -> Path:
    init_project(root, statement="Why do volunteers leave?")
    update_selected_models(["cld"], root=root)
    for key, fields in sources.items():
        add_reference(key, f"About {key}", root=root, **fields)
    spec = build_ops.load_spec(LINKS % (first, second_confidence, second))
    build_ops.build_from_spec(spec, existing="reuse", root=root)
    return root


DATED = {"authors": ["Smith, A"], "year": 2021}


@pytest.fixture
def flagged(tmp_path: Path, git_identity, monkeypatch) -> Path:
    # Workload -> Burnout: high, on a newspaper and an untyped source (untyped counts neither way): flagged.
    # Burnout -> Departures: high, on a news article and a journal article: not flagged.
    # webby has no year, anon no author.
    root = _project(tmp_path / "vol", {
        "news": {**DATED, "type": "article-newspaper"},
        "untyped": DATED,
        "webby": {"authors": ["Lee, B"], "type": "webpage"},
        "anon": {"year": 2019, "type": "article-journal"},
    }, "news, untyped", "high", "webby, anon")
    monkeypatch.chdir(root)
    return root


@pytest.fixture
def clean(tmp_path: Path, git_identity, monkeypatch) -> Path:
    # High on a journal article and an untyped source; medium on web sources alone; every source dated, with
    # an author. (A high link on untyped sources alone is below.)
    root = _project(tmp_path / "vol", {
        "journal": {**DATED, "type": "article-journal"},
        "blog": {**DATED, "type": "post-weblog"},
        "mag": {**DATED, "type": "article-magazine"},
        "untyped": DATED,
    }, "journal, untyped", "medium", "blog, mag")
    monkeypatch.chdir(root)
    return root


def _items(root: Path) -> dict:
    return {i.kind: i for i in gate("communicate", root=root).items}


def _report(root: Path) -> str:
    return markdown.render(ProjectPaths(root), pack="review")


def test_a_high_confidence_on_news_or_web_alone_is_flagged(flagged: Path) -> None:
    item = _items(flagged)["high_confidence_on_web"]
    assert item.count == 1 and not item.blocks
    assert item.examples == ["Workload → Burnout: news, untyped"]
    assert item.bibkeys == ["news", "untyped"]
    assert "the link's high confidence rests on news or web sources alone" in _report(flagged)


def test_a_high_confidence_with_a_study_or_untyped_alone_or_a_lower_one_is_not_flagged(clean: Path) -> None:
    assert "high_confidence_on_web" not in _items(clean)
    assert "news or web sources alone" not in _report(clean)


def test_a_source_with_no_year_or_no_author_is_flagged(flagged: Path) -> None:
    item = _items(flagged)["sources_without_year_or_author"]
    assert item.count == 2 and item.bibkeys == ["anon", "webby"]
    assert item.examples == ["anon (no author)", "webby (no year)"]
    report = _report(flagged)
    assert "_no author recorded_" in report and "_no year recorded_" in report


def test_every_source_dated_with_an_author_is_not_flagged(clean: Path) -> None:
    assert "sources_without_year_or_author" not in _items(clean)
    report = _report(clean)
    assert "recorded_" not in report
    assert "(2021)" in report  # each source's year is beside it


def _check(quote: str):
    return CliRunner().invoke(app, ["evidence", "check", "Workload -> Burnout", "polarity", "news", "supports",
                                    "--quote", quote, "-r", "It says so."])


def test_a_quote_of_fewer_than_eight_words_is_flagged(flagged: Path) -> None:
    result = _check("hours predicted exhaustion")
    assert result.exit_code == 0, result.output  # flagged, never refused
    item = _items(flagged)["short_quotes"]
    assert item.count == 1 and item.bibkeys == ["news"]
    assert item.examples == ['news on Workload → Burnout: "hours predicted exhaustion"']
    assert "short quote (under 8 words)" in _report(flagged)


def test_a_quote_of_eight_words_is_not_flagged(clean: Path) -> None:
    result = CliRunner().invoke(app, ["evidence", "check", "Workload -> Burnout", "polarity", "journal", "supports",
                                      "--quote", "Rostered hours predicted emotional exhaustion among the volunteers",
                                      "-r", "It says so."])
    assert result.exit_code == 0, result.output
    assert "short_quotes" not in _items(clean)
    assert "short quote" not in _report(clean)


def test_the_quote_limit_is_counted_in_words() -> None:
    from types import SimpleNamespace

    from latris.operations.evidence_flags import MIN_QUOTE_WORDS, short_quote

    eight = "rostered hours predicted emotional exhaustion among the volunteers"
    assert len(eight.split()) == MIN_QUOTE_WORDS == 8
    assert not short_quote(SimpleNamespace(quote=eight))  # exactly eight: not flagged
    assert short_quote(SimpleNamespace(quote=eight.removesuffix(" volunteers")))  # seven: flagged
    assert not short_quote(SimpleNamespace(quote=None))  # no quote: nothing to flag


def test_the_fix_for_a_short_quote_keeps_the_checks_own_reading(flagged: Path) -> None:
    # A short quote on a check that reads the source as off topic is flagged like any other, and the command
    # offered doesn't turn it into a supporting one: it names every reading, and the fix says to keep it.
    result = CliRunner().invoke(app, ["evidence", "check", "Workload -> Burnout", "polarity", "news", "off-topic",
                                      "--quote", "hours predicted exhaustion", "-r", "It is about pay."])
    assert result.exit_code == 0, result.output
    item = _items(flagged)["short_quotes"]
    assert item.count == 1 and item.bibkeys == ["news"]
    assert "supports|against|off-topic" in item.command
    assert "<key> supports --quote" not in item.command
    assert "keeping the reading the check already records" in item.fix


def test_the_flags_leave_the_gate_yellow(flagged: Path) -> None:
    _check("hours predicted exhaustion")
    g = gate("communicate", root=flagged)
    flags = [i for i in g.items
             if i.kind in {"short_quotes", "high_confidence_on_web", "sources_without_year_or_author"}]
    assert len(flags) == 3 and not any(i.blocks for i in flags)


@pytest.mark.parametrize("web", ["article-newspaper", "article-magazine", "post-weblog", "webpage"])
def test_each_kind_of_news_or_web_source_alone_flags_a_high_confidence(web: str, tmp_path: Path, git_identity) -> None:
    root = _project(tmp_path / "vol", {"web": {**DATED, "type": web}, "study": {**DATED, "type": "report"}},
                    "web", "medium", "study")
    item = _items(root)["high_confidence_on_web"]
    assert item.count == 1 and item.bibkeys == ["web"]


def test_a_high_confidence_on_untyped_sources_alone_is_not_flagged(tmp_path: Path, git_identity) -> None:
    root = _project(tmp_path / "vol", {"one": DATED, "two": DATED}, "one, two", "high", "two")
    assert "high_confidence_on_web" not in _items(root)


def test_a_source_read_as_off_topic_or_contradicting_counts_neither_way(tmp_path: Path, git_identity,
                                                                         monkeypatch) -> None:
    # Workload -> Burnout: high, on a newspaper and a journal article. The journal article backs it, so no flag;
    # once a reader finds it off topic, the newspaper stands alone and the link is flagged.
    root = _project(tmp_path / "vol", {"news": {**DATED, "type": "article-newspaper"},
                                       "journal": {**DATED, "type": "article-journal"}},
                    "news, journal", "medium", "journal")
    monkeypatch.chdir(root)
    assert "high_confidence_on_web" not in _items(root)
    for verdict in ("off-topic", "against"):
        result = CliRunner().invoke(app, ["evidence", "check", "Workload -> Burnout", "polarity", "journal", verdict,
                                          "-r", "It is about something else."])
        assert result.exit_code == 0, result.output
        item = _items(root)["high_confidence_on_web"]
        assert item.bibkeys == ["news"]


@pytest.mark.parametrize("verdict", ["off-topic", "against"])
def test_the_report_marks_only_the_citations_the_flag_counts(verdict: str, tmp_path: Path, git_identity,
                                                              monkeypatch) -> None:
    # Workload -> Burnout: high, on a newspaper, once the journal article is read as off topic or as
    # contradicting it. The link is flagged for the newspaper; the journal article isn't one of the sources
    # the confidence rests on, so the report puts the mark beside the newspaper's citation alone.
    root = _project(tmp_path / "vol", {"news": {**DATED, "type": "article-newspaper"},
                                       "journal": {**DATED, "type": "article-journal"}},
                    "news, journal", "medium", "journal")
    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["evidence", "check", "Workload -> Burnout", "polarity", "journal", verdict,
                                      "-r", "It is about something else."])
    assert result.exit_code == 0, result.output
    assert _items(root)["high_confidence_on_web"].bibkeys == ["news"]
    mark = "the link's high confidence rests on news or web sources alone"
    marked = [line for line in _report(root).splitlines() if mark in line]
    assert len(marked) == 1, marked
    sections = _report(root).split("### ")
    by_source = {s.splitlines()[0]: s for s in sections[1:]}
    news = next(s for h, s in by_source.items() if "news" in h.lower())
    journal = next(s for h, s in by_source.items() if "journal" in h.lower())
    assert mark in news and mark not in journal
