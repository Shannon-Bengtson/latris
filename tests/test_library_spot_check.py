"""The weekly spot-check of the library's values (``scripts/library_spot_check.py``): which values it
chooses on a made-up library, the issue it writes, and the record in REPLICATIONS.md."""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS
from urllib.parse import parse_qs

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


sc = _load("library_spot_check")
lc = _load("library_coverage")
health_report = _load("health_report")


# ── A made-up library ─────────────────────────────────────────────────────────


def _check(id_: str, checked: str = "ai", basis: str = "published", expected=0.5, **more):
    fields = {"claim": f"the {id_} figure", "abs_tol": 0.0, "rel_tol": 0.0, "where": f"Table of {id_}, p. 3"}
    return NS(id=id_, checked=checked, basis=basis, expected=expected, **{**fields, **more})


def _model(id_: str, model_type: str, checks: list, **source):
    return NS(id=id_, title=f"The {id_} model", model_type=model_type, checks=checks,
              source=NS(citation=f"Author ({id_}).\n  A   book.", doi=source.get("doi"), url=source.get("url")))  # fmt: skip


def _library() -> list:
    """Three model types. "net": one value a person checked and three published ones to go. "tree": two
    published values, one nobody has read, and one calculated. "web": nothing published."""
    return [
        _model("alpha", "net", [_check("a1", "person"), _check("a2"), _check("a3")], doi="10.1/alpha"),
        _model("beta", "net", [_check("b1")]),
        _model("gamma", "tree", [_check("g1"), _check("g2", "no"), _check("g3", "no", basis="exact")],
               url="https://example.org/gamma"),
        _model("delta", "web", [_check("d1", "no", basis="closed_form"), _check("d2", "no", basis="exact")]),
    ]  # fmt: skip


def _ids(values) -> list[tuple[str, str]]:
    return [(m.id, c.id) for m, c in values]


# ── The choosing ──────────────────────────────────────────────────────────────


def test_the_model_type_with_the_fewest_person_checked_values_goes_first():
    # "tree" has none checked by a person and "net" has one, so both of the week's values are tree's
    # before net is level with it: tree, then (one each) net by name
    assert _ids(sc.choose(_library(), count=1)) == [("gamma", "g2")]
    assert _ids(sc.choose(_library())) == [("gamma", "g2"), ("alpha", "a2")]


def test_a_value_nobody_has_read_comes_before_one_an_ai_has():
    assert _ids(sc.choose(_library(), count=1)) == [("gamma", "g2")]  # g1 is `ai` and comes first in the file


def test_only_published_values_no_person_has_checked_are_chosen():
    every = _ids(sc.choose(_library(), count=99))
    assert sorted(every) == [("alpha", "a2"), ("alpha", "a3"), ("beta", "b1"), ("gamma", "g1"), ("gamma", "g2")]
    assert ("alpha", "a1") not in every  # a person has checked it
    assert ("gamma", "g3") not in every and not [v for v in every if v[0] == "delta"]  # calculated, not published


def test_a_value_named_in_an_open_spot_check_is_never_chosen_again():
    first = _ids(sc.choose(_library()))
    second = _ids(sc.choose(_library(), named=first))
    assert not set(first) & set(second)
    assert second == [("gamma", "g1"), ("alpha", "a3")]


def test_the_model_types_take_turns_from_week_to_week():
    """With last week's spot-check still open, its values count for their model types as though checked,
    so a type isn't asked about twice while another waits."""
    library = [
        _model("one", "net", [_check("n1"), _check("n2"), _check("n3")]),
        _model("two", "tree", [_check("t1"), _check("t2")]),
        _model("three", "web", [_check("w1")]),
    ]
    week1 = _ids(sc.choose(library))
    assert week1 == [("one", "n1"), ("two", "t1")]
    week2 = _ids(sc.choose(library, named=week1))
    assert week2 == [("three", "w1"), ("one", "n2")]
    week3 = _ids(sc.choose(library, named=week1 + week2))
    assert week3 == [("two", "t2"), ("one", "n3")]
    assert sc.choose(library, named=week1 + week2 + week3) == []


def test_once_the_answers_are_recorded_the_rotation_moves_on():
    library = _library()
    for _, check in sc.choose(library):
        check.checked = "person"  # the builder's part, once the person has answered
    assert _ids(sc.choose(library)) == [("gamma", "g1"), ("alpha", "a3")]


def test_fewer_than_two_left_gives_what_there_is():
    library = [_model("one", "net", [_check("n1"), _check("n2", "person")])]
    assert _ids(sc.choose(library)) == [("one", "n1")]
    assert sc.choose(library, named=[("one", "n1")]) == []


# ── The issue ─────────────────────────────────────────────────────────────────


def test_the_marker_names_the_values_and_reads_back():
    values = sc.choose(_library())
    body = sc.issue_body(values)
    assert body.startswith("## In short\n")  # a decision issue starts with what to do
    assert body.endswith("\n<!-- library-spot-check\ngamma g2\nalpha a2\n-->\n")
    assert sc.named_in(body) == {("gamma", "g2"), ("alpha", "a2")}
    assert sc.named_in("An issue about something else") == set()
    assert sc.named_in(None) == set()


def test_an_agents_issue_ends_with_the_agents_line_and_the_workflows_does_not(monkeypatch):
    """Agents post from the owner's account, so what one opens must be told from the owner's own words."""
    import re

    agent_line = re.compile(r"Generated by \[[^\]\n]+\]\([^)\n]*\)_?\s*\Z")  # as issue_gate.AGENT_LINE reads it
    values = sc.choose(_library())
    plain, signed = sc.issue_body(values), sc.issue_body(values, signed=True)
    assert not agent_line.search(plain)
    assert signed.startswith(plain) and signed.endswith("\n---\n_Generated by [Claude Code](https://claude.ai/code)_\n")
    assert agent_line.search(signed)
    assert sc.named_in(signed) == sc.named_in(plain) == {("gamma", "g2"), ("alpha", "a2")}
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert not sc.signed_by_an_agent()
    monkeypatch.delenv("GITHUB_ACTIONS")
    assert sc.signed_by_an_agent()


@pytest.mark.parametrize(("in_actions", "signed"), [(False, True), (True, False)])
def test_the_issue_opened_is_signed_unless_the_workflow_opens_it(monkeypatch, library, in_actions, signed):
    gh = _Gh()
    monkeypatch.setattr(sc, "_gh", gh)
    if in_actions:
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
    else:
        monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    sc.open_issue("Owner/repo", now=NOW)
    (posted,) = gh.posted
    assert posted["body"].rstrip().endswith("_Generated by [Claude Code](https://claude.ai/code)_") is signed
    assert sc.named_in(posted["body"]) == {("gamma", "g2"), ("alpha", "a2")}


def test_the_issue_gives_a_person_all_they_need_for_each_value():
    library = _library()
    library[2].checks[1] = _check("g2", "no", expected=0.2, abs_tol=0.001)
    body = sc.issue_body(sc.choose(library))
    in_short = body.split("## In short")[1].split("##")[0]
    assert "For each of the 2 values below" in in_short and '"matches", or what the source says' in in_short
    first = body.split("## 1. ")[1].split("## 2. ")[0]
    assert first.startswith("The gamma model: the g2 figure\n")
    assert "(`gamma`); `latris init --from gamma` starts a project from it." in first
    assert "- **Check:** `g2`: the g2 figure" in first
    assert "- **Expected value:** `0.2`, which Latris must reproduce to within 0.001." in first
    assert "- **Source:** Author (gamma). A book." in first  # a folded citation on one line
    assert "- **Link:** https://example.org/gamma" in first
    assert "- **Where in the source:** Table of g2, p. 3" in first
    assert '- **Reply:** "1 matches", or "1:" and what the source says there.' in first
    second = body.split("## 2. ")[1]
    assert "- **Link:** https://doi.org/10.1/alpha" in second and '"2 matches"' in second
    assert "## What happens next" in second
    assert body.index("## In short") < body.index("## 1. ") < body.index("## What happens next") < body.index("<!--")


@pytest.mark.parametrize(
    ("check", "words"),
    [
        (_check("x", expected=0.01, abs_tol=0.001), "`0.01`, which Latris must reproduce to within 0.001"),
        (_check("x", expected=1250.0, rel_tol=0.02), "`1250`, which Latris must reproduce to within 2% of it"),
        (_check("x", expected=3, abs_tol=0.5, rel_tol=0.01),
         "`3`, which Latris must reproduce to within 0.5 or 1% of it, whichever is more"),
        (_check("x", expected=7), "`7`, which Latris must reproduce exactly"),
        (_check("x", expected=True), "`true`"),
        (_check("x", expected="+"), '`"+"`'),
        (_check("x", expected=[["A", "B"]]), '`[["A", "B"]]`'),
    ],
)  # fmt: skip
def test_the_expected_value_in_words(check, words):
    assert sc.expected_words(check) == words


def test_a_source_with_no_link_says_so():
    assert sc.source_link(NS(doi=None, url=None)) == "none recorded: find it from the citation"
    assert sc.source_link(NS(doi="10.1/x", url="https://e.org")) == "https://doi.org/10.1/x or https://e.org"


def test_the_models_with_no_link_are_listed_in_the_librarys_order():
    assert [m.id for m in sc.unlinked(_library())] == ["beta", "delta"]  # alpha has a DOI, gamma a URL
    text = sc.unlinked_text(_library())
    assert text.splitlines() == [
        "2 library model(s) record no DOI or URL for their source:",
        "- beta (1 published value(s)): Author (beta). A book.",
        "- delta (0 published value(s)): Author (delta). A book.",
    ]


def test_a_library_where_every_model_has_a_link_says_so():
    linked = [m for m in _library() if m.source.doi or m.source.url]
    assert sc.unlinked(linked) == []
    assert sc.unlinked_text(linked) == "Every library model records a DOI or a URL for its source."


def test_the_real_librarys_unlinked_models_record_neither():
    from latris.operations.replications import list_replications

    models = list_replications()
    found = sc.unlinked(models)
    assert all(not m.source.doi and not m.source.url for m in found)
    assert len(found) < len(models)


def test_one_value_reads_as_one():
    body = sc.issue_body(sc.choose(_library(), count=1))
    assert "For the value below, open the source" in body and "## 2." not in body


# ── GitHub ────────────────────────────────────────────────────────────────────

NOW = dt.datetime(2026, 12, 20, 19, 30, tzinfo=dt.UTC)


def _issue(number: int, body: str, *, login: str = sc.OPENER, created: str = "2026-12-13T19:30:00Z", **more):
    return {"number": number, "body": body, "user": {"login": login}, "created_at": created, **more}


def test_only_the_workflows_or_the_owners_issue_is_a_spot_check():
    body = sc.marker([(NS(id="gamma"), NS(id="g2"))])
    issues = [
        _issue(1, body),
        _issue(2, body, login="Owner"),
        _issue(3, body, login="a-stranger"),  # anyone can open an issue here: its marker holds nothing back
        _issue(4, "Should X be Y?"),
        _issue(5, body, pull_request={}),
        _issue(6, None),
    ]
    assert [i["number"] for i in sc.spot_checks(issues, "Owner")] == [1, 2]


def test_one_opened_in_the_last_days_is_recent():
    body = sc.marker([(NS(id="gamma"), NS(id="g2"))])
    old, new = _issue(1, body), _issue(2, body, created="2026-12-20T19:25:00Z")
    assert sc.opened_recently([old], NOW) is None  # a week ago
    assert sc.opened_recently([old, new], NOW)["number"] == 2


def test_the_cooldown_is_six_days_to_the_second():
    """Within six days of the last one nothing opens; just after, a weekly run that starts early still does."""
    body = sc.marker([(NS(id="gamma"), NS(id="g2"))])
    inside = _issue(1, body, created="2026-12-14T19:30:01Z")  # six days less a second before NOW
    outside = _issue(2, body, created="2026-12-14T19:29:59Z")  # six days and a second before NOW
    assert sc.opened_recently([inside], NOW)["number"] == 1
    assert sc.opened_recently([outside], NOW) is None


class _Gh:
    """Stands in for `gh`: lists ``open_`` and ``closed`` issues, and keeps what is posted."""

    def __init__(self, open_: list | None = None, closed: list | None = None):
        self.open, self.closed, self.posted, self.asked = open_ or [], closed or [], [], []

    def __call__(self, args: list[str], stdin: str | None = None) -> str:
        if "POST" in args:
            self.posted.append(json.loads(stdin or ""))
            return json.dumps({"number": 77})
        query = args[1]
        assert "labels=decision" in query
        self.asked.append(query)
        found = self.open if "state=open" in query else self.open + self.closed
        asked = parse_qs(query.split("?", 1)[1])
        size, page = int(asked["per_page"][0]), int(asked["page"][0])
        return json.dumps(found[(page - 1) * size : page * size])


@pytest.fixture
def library(monkeypatch):
    import latris.operations.replications as replications

    models = _library()
    monkeypatch.setattr(replications, "list_replications", lambda: models)
    return models


def test_the_weeks_issue_is_opened_as_a_decision(monkeypatch, library):
    gh = _Gh()
    monkeypatch.setattr(sc, "_gh", gh)
    said = sc.open_issue("Owner/repo", now=NOW)
    assert said == "Opened #77: gamma g2, alpha a2"
    (posted,) = gh.posted
    assert posted["labels"] == ["decision"]
    assert posted["title"] == "Spot-check: do these library values match their sources? (2026-12-20)"
    assert sc.named_in(posted["body"]) == {("gamma", "g2"), ("alpha", "a2")}


def test_a_second_run_in_the_week_opens_nothing(monkeypatch, library):
    body = sc.marker([(NS(id="gamma"), NS(id="g2"))])
    gh = _Gh(closed=[_issue(9, body, created="2026-12-20T19:21:00Z")])  # even one already answered and closed
    monkeypatch.setattr(sc, "_gh", gh)
    assert sc.open_issue("Owner/repo", now=NOW).startswith("Nothing opened: #9 was opened within the last")
    assert not gh.posted


def test_values_in_an_open_spot_check_are_left_out_and_a_closed_ones_come_back(monkeypatch, library):
    last_week = sc.marker([(NS(id="gamma"), NS(id="g2")), (NS(id="alpha"), NS(id="a2"))])
    gh = _Gh(open_=[_issue(9, last_week)])
    monkeypatch.setattr(sc, "_gh", gh)
    assert sc.open_issue("Owner/repo", now=NOW) == "Opened #77: gamma g1, alpha a3"
    gh = _Gh(closed=[_issue(9, last_week)])  # closed unanswered: nothing was recorded, so they are offered again
    monkeypatch.setattr(sc, "_gh", gh)
    assert sc.open_issue("Owner/repo", now=NOW) == "Opened #77: gamma g2, alpha a2"


def test_an_open_spot_check_beyond_the_first_page_still_holds_its_values_back(monkeypatch, library):
    """More open decisions than one page lists: the oldest, a spot-check, is on the second."""
    old = _issue(1, sc.marker([(NS(id="gamma"), NS(id="g2")), (NS(id="alpha"), NS(id="a2"))]),
                 created="2026-10-04T19:30:00Z")  # fmt: skip
    others = [_issue(n, "Should X be Y?", login="Owner") for n in range(2, sc.PER_PAGE + 2)]
    gh = _Gh(open_=[*others, old])  # newest first, as GitHub lists them
    monkeypatch.setattr(sc, "_gh", gh)
    assert sc.open_issue("Owner/repo", now=NOW) == "Opened #77: gamma g1, alpha a3"
    assert [q for q in gh.asked if "state=open" in q and "page=2" in q]


def test_the_listing_reads_every_page(monkeypatch):
    issues = [_issue(n, "x") for n in range(1, 2 * sc.PER_PAGE + 4)]
    gh = _Gh(open_=issues)
    monkeypatch.setattr(sc, "_gh", gh)
    assert sc._listed("repos/Owner/repo/issues?labels=decision&state=open") == issues
    assert len(gh.asked) == 3


def test_nothing_left_opens_nothing(monkeypatch, library):
    for model in library:
        for check in model.checks:
            check.checked = "person"
    gh = _Gh()
    monkeypatch.setattr(sc, "_gh", gh)
    assert sc.open_issue("Owner/repo", now=NOW).startswith("Nothing opened: every published value")
    assert not gh.posted


def test_a_dry_run_prints_the_issue_and_posts_nothing(monkeypatch, library):
    gh = _Gh()
    monkeypatch.setattr(sc, "_gh", gh)
    text = sc.open_issue("Owner/repo", dry_run=True, now=NOW)
    assert text.startswith("Spot-check: do these library values") and "## 2. " in text
    assert not gh.posted


# ── The real library ──────────────────────────────────────────────────────────


def test_the_real_library_offers_two_published_values_no_person_has_checked():
    from latris.operations.replications import list_replications

    models = list_replications()
    values = sc.choose(models)
    eligible = sum(c.basis == "published" and c.checked != "person" for m in models for c in m.checks)
    assert len(values) == min(sc.COUNT, eligible)  # fewer once the library is nearly all checked
    if not values:
        return
    assert all(c.basis == "published" and c.checked != "person" for _, c in values)
    body = sc.issue_body(values)
    assert sc.named_in(body) == set(_ids(values))
    assert len(body) < 60000  # GitHub's limit on an issue's text is 65536 characters
    # and next week's are others
    assert not set(_ids(sc.choose(models, named=_ids(values)))) & set(_ids(values))


def test_the_person_checked_table_in_the_docs_is_current():
    """REPLICATIONS.md's table of person-checked values is generated; regenerate it when one is recorded."""
    from latris.operations.replications import list_replications

    text = sc.DOC.read_text(encoding="utf-8")
    assert sc.TABLE_START in text and sc.TABLE_END in text
    assert sc.render(text, list_replications()) == text, (
        "REPLICATIONS.md's person-checked table is stale: run python scripts/library_spot_check.py table"
    )


def test_the_table_lists_each_value_a_person_checked():
    assert sc.person_checked_markdown(_library()).splitlines()[2:] == [
        "| `alpha` | `a1` | the a1 figure | Table of a1, p. 3 |"
    ]
    nobody = [_model("one", "net", [_check("n1")])]
    assert sc.person_checked_markdown(nobody) == "No value has been checked by a person yet."
    text = f"before\n{sc.TABLE_START}\nold\n{sc.TABLE_END}\nafter\n"
    again = sc.render(text, _library())
    assert again.startswith("before\n") and again.endswith(f"{sc.TABLE_END}\nafter\n") and "`alpha` | `a1`" in again
    assert sc.render(again, _library()) == again


@pytest.mark.parametrize(
    "damaged",
    [
        "before\n{start}\nold\nafter, and no end marker\n",
        "before\nold\n{end}\nafter, and no start marker\n",
        "no markers at all\n",
        "before\n{end}\nold\n{start}\nafter: out of order\n",
        "before\n{start}\nold\n{end}\nmore\n{start}\nold\n{end}\nafter: two tables\n",
        "before\n{start}\nold\n{end}\nmore\n{end}\nafter: two ends\n",
    ],
)
def test_damaged_table_markers_are_refused_and_nothing_is_written(monkeypatch, tmp_path, capsys, damaged):
    """Without both markers, once each and in order, rewriting would drop what follows the start marker."""
    text = damaged.format(start=sc.TABLE_START, end=sc.TABLE_END)
    with pytest.raises(ValueError, match="markers are damaged"):
        sc.render(text, _library())
    doc = tmp_path / "REPLICATIONS.md"
    doc.write_text(text, encoding="utf-8")
    monkeypatch.setattr(sc, "DOC", doc)
    monkeypatch.setattr("sys.argv", ["library_spot_check.py", "table"])
    assert sc.main() == 1
    assert doc.read_text(encoding="utf-8") == text
    assert "markers are damaged" in capsys.readouterr().err


# ── The health report's counts ────────────────────────────────────────────────


def test_who_checked_is_what_the_schema_allows():
    from typing import get_args

    from latris.schema.replication import ReplicationChecked

    assert set(lc.WHO) == set(get_args(ReplicationChecked))


def test_the_report_counts_who_checked_each_value_per_model_type():
    counts = lc.checked_counts(_library())
    assert counts == {
        "net": {"person": 1, "ai": 3, "no": 0},
        "tree": {"person": 0, "ai": 1, "no": 2},
        "web": {"person": 0, "ai": 0, "no": 2},
    }
    rep = health_report.Report()
    assert lc.write_checked(rep, counts) == (1, 9)
    text = "\n".join(rep.lines)
    assert "**1 of 9 expected values have been compared with their source by a person**" in text
    assert "| net | 4 | 1 | 3 | 0 |" in text and "| tree | 3 | 0 | 1 | 2 |" in text
    assert "| **All** | 9 | 1 | 4 | 4 |" in text


def test_the_section_reports_who_checked_the_real_library():
    from latris.operations.replications import list_replications

    rep = health_report.Report()
    lc.section(rep, root=ROOT, run=False)
    values = sum(len(m.checks) for m in list_replications())
    by_person = sum(c.checked == "person" for m in list_replications() for c in m.checks)
    assert f"**{by_person} of {values} expected values have been compared with their source by a person**" in "\n".join(
        rep.lines
    )
    assert rep.headline[0].endswith(f"; {by_person} of {values} expected values checked by a person |")
    assert not rep.failed
