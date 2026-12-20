"""`latris link`: the model travels inside an app.latris.app link, offline."""

from __future__ import annotations

import base64
import json
import zlib
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import ranges, share_link
from latris.operations.build import build_from_spec, load_spec
from latris.operations.findings import list_findings
from latris.operations.init import init_project
from latris.operations.interpret import load_interpretation
from latris.operations.project import update_selected_models
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import AssumptionLog, ChallengeLog, ReferenceLibrary

SPEC = """
outcome: Volunteer departures
factors:
  - {label: Workload, description: Hours asked of each volunteer.}
  - {label: Burnout}
  - {label: Volunteer departures}
links:
  - {from: Workload, to: Burnout, polarity: "+", rationale: "More hours, more exhaustion.", confidence: high,
     sources: [smith2021], contradicts: [tuohy2015]}
  - {from: Burnout, to: Volunteer departures, polarity: "+", rationale: Exhausted volunteers leave.}
  - {from: Volunteer departures, to: Workload, polarity: "+", rationale: Fewer people share the work.}
sources:
  - {key: smith2021, title: Volunteer burnout, authors: ["Smith, J"], year: 2021, notes: "n=412; burnout OR 2.1"}
  - {key: tuohy2015, title: Workload and retention revisited, year: 2015}
assumptions:
  - Service demand stays steady.
  - {text: Hours are comparable across programs., target: Workload -> Burnout, rationale: Same roster rules.}
questions: ["Does recognition matter independently of workload?"]
findings:
  - {statement: Overload is a reinforcing loop., category: structure, targets: [Workload, Burnout -> Volunteer departures]}
challenges:
  - {statement: Burnout may lag workload by months., target: Workload -> Burnout}
interpretation:
  - {section: answer_to_question, prose: Workload drives departures through burnout.}
"""


def _project(root: Path) -> Path:
    init_project(root, statement="Why are volunteers leaving?", name="Volunteers")
    update_selected_models(["cld"], root=root)
    return root


@pytest.fixture
def built(tmp_path: Path, git_identity) -> Path:
    root = _project(tmp_path / "a")
    build_from_spec(load_spec(SPEC), root=root)
    return root


def test_the_spec_carries_targets_findings_challenges_and_prose(built: Path) -> None:
    paths = ProjectPaths(built)
    assumptions = load_model(AssumptionLog, paths.assumptions_yaml).entries
    assert assumptions[1].target_id and assumptions[1].target_id.startswith("edge_")
    assert assumptions[1].rationale == "Same roster rules."
    assert load_model(ReferenceLibrary, paths.references_yaml).entries[0].notes == "n=412; burnout OR 2.1"
    (finding,) = list_findings(root=built)
    assert finding.checked is None and len(finding.target_ids) == 2
    (challenge,) = load_model(ChallengeLog, paths.challenges_yaml).entries
    assert challenge.state == "open" and challenge.target_id.startswith("edge_")
    answer = next(s for s in load_interpretation(root=built).sections if s.section_type == "answer_to_question")
    assert answer.prose == "Workload drives departures through burnout."
    assert answer.claims and answer.claims_at_generation == answer.claims  # not stale on arrival


def test_bad_targets_are_refused_before_anything_changes(tmp_path: Path, git_identity) -> None:
    root = _project(tmp_path / "b")
    bad = SPEC.replace("target: Workload -> Burnout, rationale", "target: Workload -> Nowhere, rationale")
    bad = bad.replace("section: answer_to_question", "section: the_answer")
    with pytest.raises(ValueError) as exc:
        build_from_spec(load_spec(bad), root=root)
    assert "no link 'Workload -> Nowhere'" in str(exc.value)
    assert "no section 'the_answer'" in str(exc.value)


def test_the_exported_spec_says_what_was_built(built: Path) -> None:
    _, spec = share_link.export_spec(root=built)
    d = share_link.spec_data(spec)
    assert d["model_type"] == "cld" and d["outcome"] == "Volunteer departures"
    assert d["factors"][0] == {"label": "Workload", "description": "Hours asked of each volunteer."}
    first = d["links"][0]
    assert (first["from"], first["to"], first["polarity"], first["rationale"], first["confidence"]) == (
        "Workload", "Burnout", "+", "More hours, more exhaustion.", "high")
    assert first["sources"] == ["smith2021"] and first["contradicts"] == ["tuohy2015"]
    assert [a.get("target") for a in d["assumptions"]] == [None, "Workload -> Burnout"]
    assert d["questions"] == [{"text": "Does recognition matter independently of workload?",
                              "origin": "human-direct", "by": "Test Runner"}]
    assert d["findings"][0]["targets"] == ["Workload", "Burnout -> Volunteer departures"]
    assert d["challenges"] == [{"statement": "Burnout may lag workload by months.", "target": "Workload -> Burnout",
                                "origin": "human-direct", "by": "Test Runner"}]
    assert (d["made_in"], d["origin"], d["by"]) == ("Volunteers", "human-direct", "Test Runner")
    assert [(i["section"], i.get("by", "ai")) for i in d["interpretation"]] == [("answer_to_question", "ai")]
    assert [s["key"] for s in d["sources"]] == ["smith2021", "tuohy2015"]


def test_export_refuses_an_unknown_type_and_duplicate_labels(built: Path) -> None:
    from latris.repo.yaml_io import dump_model
    from latris.schema import Substrate
    from latris.schema.ids import new_id

    with pytest.raises(ValueError, match="unknown model type 'nope'"):
        share_link.export_spec(model_type="nope", root=built)
    paths = ProjectPaths(built)
    sub = load_model(Substrate, paths.conceptual_yaml)  # a hand edit: the setters keep labels unique
    sub.entities.append(sub.entities[1].model_copy(update={"id": new_id("node"), "label": "burnout"}))
    dump_model(sub, paths.conceptual_yaml)
    with pytest.raises(ValueError, match="two factors are both called 'burnout'"):
        share_link.export_spec(root=built)


def test_round_trip_through_a_link(built: Path, tmp_path: Path, git_identity) -> None:
    link = share_link.make_link(root=built)
    assert link.url.startswith("https://app.latris.app/open#")
    assert (link.factors, link.links, link.long) == (3, 3, False)

    payload = share_link.decode_payload(link.url.split("#", 1)[1])
    assert payload.name == "Volunteers" and payload.question == "Why are volunteers leaving?"

    copy = _project(tmp_path / "copy")
    build_from_spec(payload.spec, root=copy)
    _, original = share_link.export_spec(root=built)
    _, again = share_link.export_spec(root=copy)
    assert again == original


def test_app_url_can_be_overridden(built: Path, monkeypatch) -> None:
    monkeypatch.setenv(share_link.APP_URL_ENV, "http://localhost:8770/")
    assert share_link.make_link(root=built).url.startswith("http://localhost:8770/open#")


@pytest.mark.parametrize(
    "fragment",
    ["", "not-base64!!", base64.urlsafe_b64encode(b"plain").decode(), "#" + "A" * 50],
)
def test_malformed_links_are_refused(fragment: str) -> None:
    with pytest.raises(ValueError, match="isn't a Latris model link"):
        share_link.decode_payload(fragment)


def _pack(obj: object) -> str:
    comp = zlib.compressobj(level=9, wbits=-15)
    data = comp.compress(json.dumps(obj).encode()) + comp.flush()
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def test_oversized_and_future_links_are_refused() -> None:
    huge = {"v": 1, "name": "x", "question": "q", "spec": {"questions": ["y" * 500_000]}}
    with pytest.raises(ValueError, match="too large"):
        share_link.decode_payload(_pack(huge))
    with pytest.raises(ValueError, match="newer Latris"):
        share_link.decode_payload(_pack({"v": 9, "name": "x", "question": "q", "spec": {}}))


def test_cli_prints_the_link_and_json(built: Path, monkeypatch) -> None:
    monkeypatch.chdir(built)
    out = CliRunner().invoke(app, ["link"])
    assert out.exit_code == 0, out.output
    assert out.output.splitlines()[0].startswith("https://app.latris.app/open#")
    assert "Nothing was uploaded" in " ".join(out.output.split())  # the console wraps long lines
    data = json.loads(CliRunner().invoke(app, ["--json", "link"]).stdout.strip().splitlines()[-1])["result"]
    assert data["factors"] == 3 and data["url"].startswith("https://app.latris.app/open#")


def test_export_points_agents_at_the_link(built: Path, monkeypatch) -> None:
    monkeypatch.chdir(built)
    out = CliRunner().invoke(app, ["export", "md", "--no-ai", "-o", "r.md"])
    assert "`latris link`" in out.output
    quiet = CliRunner().invoke(app, ["--json", "export", "md", "--no-ai", "-o", "r.md"])
    assert "latris link" not in quiet.output


# ── quantified models: parameters travel, results are recomputed on arrival ──


def _comparable(root: Path) -> list[tuple[str, dict]]:
    """Report results with node ids replaced by labels (ids differ between projects)."""
    from latris.operations import analysis_results as ar
    from latris.schema import Substrate

    sub = load_model(Substrate, ProjectPaths(root).conceptual_yaml)
    names = {e.id: e.label for e in sub.entities} | {e.id: "edge" for e in sub.edges}
    out = []
    for r in ar.report_results(root=root):
        text = json.dumps({k: v for k, v in r.payload.items() if k != "seconds"}, sort_keys=True)
        for i, label in names.items():
            text = text.replace(i, label)
        out.append((r.run.result_kind, json.loads(text)))
    return out


def test_an_sd_model_travels_with_its_analyses(sd_bathtub_root: Path, tmp_path: Path) -> None:
    pytest.importorskip("scipy")
    from latris.operations import sd as sd_ops
    from latris.operations import sd_scenarios, uncertainty

    root = sd_bathtub_root
    update_selected_models(["sd"], root=root)
    settings = {"final_time": 10, "dt": 0.25, "method": "euler"}
    sd_scenarios.set_scenario("Faster drain", ["Drain Rate=0.2"], rationale="plumber's quote", root=root)
    ranges.set_range("sd", "Drain Rate", "triangular", {"min": 0.05, "mode": 0.1, "max": 0.2},
                                origin="ai-proposed", root=root)
    payload, runs = sd_ops.simulate_scenarios(["Faster drain"], ["Inflow Rate=6"], **settings, root=root)
    sd_ops.record_comparison(payload, runs, root=root)
    sd_ops.record_monte_carlo(sd_ops.run_monte_carlo(runs=50, seed=7, settings=settings, root=root), root=root)
    sd_ops.record_sensitivity(sd_ops.run_sensitivity("Water", metric="at:5", settings=settings, root=root),
                              root=root)
    sd_ops.record_loops(sd_ops.run_loops(scenario="Faster drain", settings=settings, root=root), root=root)

    link = share_link.make_link(root=root)
    assert not link.long and link.chars < 10_000
    spec = share_link.decode_payload(link.url.split("#", 1)[1]).spec
    assert [a.kind for a in spec.analyses] == ["simulate", "monte_carlo", "sensitivity", "loops"]

    copy = tmp_path / "copy"
    init_project(copy, statement="How full does the bathtub get?")
    update_selected_models(["sd"], root=copy)
    result = build_from_spec(spec, verified_by="ai", root=copy)
    assert not result.notes and len(result.analyses) == 4 and result.parameters >= 10
    assert _comparable(copy) == _comparable(root)
    (range_,) = uncertainty.load(sd_ops.require_project(copy)).entries
    assert range_.origin == "ai-proposed" and range_.checked is None


def test_a_bn_model_travels_with_its_query(tmp_path: Path, git_identity) -> None:
    pytest.importorskip("pgmpy")
    from latris.operations import bn as bn_ops
    from latris.operations import edges as edge_ops
    from latris.operations import nodes as node_ops

    root = tmp_path / "bn"
    init_project(root, statement="Will it be wet?")
    update_selected_models(["bn"], root=root)
    rain = node_ops.add_node("Rain", kind="variable", root=root)[0]
    sprinkler = node_ops.add_node("Sprinkler", kind="variable", root=root)[0]
    wet = node_ops.add_node("Wet", kind="variable", root=root)[0]
    edge_ops.add_edge(rain.id, wet.id, kind="causal", root=root)
    edge_ops.add_edge(sprinkler.id, wet.id, kind="causal", root=root)
    for n in ("Rain", "Sprinkler", "Wet"):
        bn_ops.set_state_space(n, ["yes", "no"], root=root)
    bn_ops.set_cpt("Rain", [], [0.2, 0.8], root=root)
    bn_ops.set_cpt("Sprinkler", [], [0.4, 0.6], root=root)
    bn_ops.set_cpt("Wet", ["Rain", "Sprinkler"], [0.99, 0.01, 0.9, 0.1, 0.8, 0.2, 0.05, 0.95], root=root)
    bn_ops.record_query(bn_ops.infer(query=["Rain"], evidence={"Wet": "yes"}, root=root), root=root)

    spec = share_link.decode_payload(share_link.make_link(root=root).url.split("#", 1)[1]).spec
    assert spec.bn and spec.bn.tables[2].probabilities == [0.99, 0.01, 0.9, 0.1, 0.8, 0.2, 0.05, 0.95]
    copy = tmp_path / "copy"
    init_project(copy, statement="Will it be wet?")
    update_selected_models(["bn"], root=copy)
    build_from_spec(spec, root=copy)
    assert _comparable(copy) == _comparable(root)


# ── The evidence trail travels, and isn't taken on trust (#55) ────────────────

EXTRACT = ("In a survey of 412 volunteers, those asked to work longer hours reported markedly higher "
           "burnout scores, with the odds of burnout doubling above twenty hours a week.")
QUOTE = "those asked to work longer hours reported markedly higher burnout scores"


@pytest.fixture
def checked(tmp_path: Path, git_identity) -> Path:
    """The volunteer model with smith2021's passage held, its citation checked, and the answer written after."""
    from latris.operations.evidence import set_evidence_support_verdict
    from latris.operations.interpret import update_prose
    from latris.operations.references import set_source_snapshot

    root = _project(tmp_path / "checked")
    build_from_spec(load_spec(SPEC), root=root)
    set_source_snapshot("smith2021", retrieval_url="https://example.org/smith2021", extract=EXTRACT,
                        kind="abstract", root=root)
    edge = next(link["id"] for link in _links(root) if link["from"] == "Workload")
    set_evidence_support_verdict(edge, "polarity", "smith2021", new_verdict="supports", rationale="read it",
                                 quote=QUOTE, checked_by="human", root=root)
    section = _section(root, "evidence_coverage")
    update_prose(section.id, "The burnout link is checked against its source, with the quote on record.",
                 root=root)
    return root


def _links(root: Path) -> list[dict]:
    from latris.schema import Substrate

    sub = load_model(Substrate, ProjectPaths(root).conceptual_yaml)
    labels = {e.id: e.label for e in sub.entities}
    return [{"id": e.id, "from": labels[e.from_id], "to": labels[e.to_id]} for e in sub.edges]


def _section(root: Path, section_type: str):  # noqa: ANN202
    return next(s for s in load_interpretation(root=root).sections
                if s.section_type == section_type and s.model_type == "cld")


def _smith(root: Path):  # noqa: ANN202
    from latris.schema import EvidenceLog

    return next(e for e in load_model(EvidenceLog, ProjectPaths(root).evidence_yaml).entries
                if e.bibkey == "smith2021")


def _open(link: share_link.ShareLink | share_link.LinkPayload, root: Path):  # noqa: ANN202
    payload = link if isinstance(link, share_link.LinkPayload) else share_link.decode_payload(link.url.split("#")[1])
    return build_from_spec(payload.spec, root=_project(root))


def test_a_check_travels_with_its_quote_and_is_labelled_carried(checked: Path, tmp_path: Path) -> None:
    link = share_link.make_link(root=checked)
    assert link.left_out == ()
    result = _open(link, tmp_path / "copy")
    assert (result.carried_checks, result.dropped_checks) == (1, 0)
    assert any("carried over from the original model" in i for i in result.info)
    e = _smith(tmp_path / "copy")
    assert e.support_verdict == "supports" and e.quote == QUOTE and e.quote_verified is True
    assert "carried over from the original model" in (e.notes or "")
    # The person's check behind the verdict is inherited (#384): theirs, on its date, made in the original
    # model, like the check of a factor or a link. Never a check made by whoever opened the link.
    made = _smith(checked).checked
    assert made is not None and e.checked is not None
    assert (e.checked.author.name, e.checked.at) == (made.author.name, made.at)
    assert e.checked.given_in and made.given_in is None
    assert any("1 of them a person's check" in i for i in result.info)
    # A reader of the record is told where it was checked, from the stored check and not from the note.
    from latris.operations.provenance_view import view

    assert view(e, root=tmp_path / "copy").checked.endswith(f", in {e.checked.given_in}")
    assert ", in " not in view(_smith(checked), root=checked).checked
    # The prose was written against the same record the copy now holds: not out of date.
    assert _section(checked, "evidence_coverage").is_stale() is False
    assert _section(tmp_path / "copy", "evidence_coverage").is_stale() is False


def test_a_carried_check_goes_when_its_verdict_is_changed_in_the_copy(checked: Path, tmp_path: Path) -> None:
    """An inherited check is a check like any other: changing what it was a check of clears it (#384)."""
    from latris.operations.evidence import set_evidence_support_verdict

    copy = tmp_path / "copy"
    _open(share_link.make_link(root=checked), copy)
    e = _smith(copy)
    assert e.checked is not None
    set_evidence_support_verdict(e.target_id, e.attribute, "smith2021", new_verdict="unverified",
                                 rationale="reopened", root=copy)
    assert _smith(copy).checked is None


def test_an_ai_verdict_is_carried_without_a_check(checked: Path, tmp_path: Path) -> None:
    """Only a person's check is inherited: a verdict an AI recorded arrives as that, with no check (#384)."""
    from latris.operations.evidence import set_evidence_support_verdict

    e = _smith(checked)
    set_evidence_support_verdict(e.target_id, e.attribute, "smith2021", new_verdict="orthogonal",
                                 rationale="about something else", checked_by="ai", root=checked)
    assert _smith(checked).checked is None
    result = _open(share_link.make_link(root=checked), tmp_path / "copy")
    assert result.carried_checks == 1
    got = _smith(tmp_path / "copy")
    assert got.support_verdict == "orthogonal" and got.checked is None
    assert any("none of them a person's check" in i for i in result.info)


def test_a_carried_check_without_a_quote_is_not_said_to_have_one(checked: Path, tmp_path: Path) -> None:
    """A verdict other than supports may rest on no quote: it is carried, and nothing says a quote was found."""
    from latris.operations.evidence import set_evidence_support_verdict

    e = _smith(checked)
    set_evidence_support_verdict(e.target_id, e.attribute, "smith2021", new_verdict="orthogonal",
                                 rationale="about something else", checked_by="human", root=checked)
    assert _smith(checked).quote is None
    result = _open(share_link.make_link(root=checked), tmp_path / "copy")
    assert (result.carried_checks, result.dropped_checks) == (1, 0)
    got = _smith(tmp_path / "copy")
    assert got.support_verdict == "orthogonal" and got.quote is None and got.checked is not None
    assert "carried over from the original model" in (got.notes or "") and "quote" not in (got.notes or "")
    info = next(i for i in result.info if "carried over" in i)
    assert "0 of them with a quote" in info and "each with its quote" not in info


def test_an_ai_agents_build_keeps_the_verdict_and_not_the_check(checked: Path, tmp_path: Path) -> None:
    """An agent can write any name into a spec, so its build inherits no check, here as everywhere (#384)."""
    payload = share_link.decode_payload(share_link.make_link(root=checked).url.split("#")[1])
    result = build_from_spec(payload.spec, verified_by="ai", root=_project(tmp_path / "copy"))
    assert result.carried_checks == 1
    got = _smith(tmp_path / "copy")
    assert got.support_verdict == "supports" and got.checked is None


def test_a_link_made_before_checks_named_their_person_still_opens(checked: Path, tmp_path: Path) -> None:
    payload = share_link.decode_payload(share_link.make_link(root=checked).url.split("#")[1])
    data = payload.model_dump(mode="json", by_alias=True, exclude_none=True)
    link = next(k for k in data["spec"]["links"] if k["from"] == "Workload")
    assert link["sources"][0]["check"].pop("checked")["by"]
    result = _open(share_link.LinkPayload.model_validate(data), tmp_path / "copy")
    got = _smith(tmp_path / "copy")
    assert result.carried_checks == 1 and got.support_verdict == "supports" and got.checked is None


def test_a_hand_crafted_check_is_not_taken_on_trust(checked: Path, tmp_path: Path) -> None:
    payload = share_link.decode_payload(share_link.make_link(root=checked).url.split("#")[1])
    data = payload.model_dump(mode="json", by_alias=True, exclude_none=True)
    link = next(k for k in data["spec"]["links"] if k["from"] == "Workload")
    link["sources"] = [{"key": "smith2021", "check": {"verdict": "supports", "quote": "a quote the source never had"}}]
    first = next(k for k in data["spec"]["links"] if k["from"] == "Burnout")
    first["sources"] = [{"key": "smith2021", "check": {"verdict": "supports"}}]  # supports, no quote
    result = _open(share_link.LinkPayload.model_validate(data), tmp_path / "copy")
    assert (result.carried_checks, result.dropped_checks) == (0, 2)
    assert any("left unchecked" in n for n in result.notes)
    assert _smith(tmp_path / "copy").support_verdict == "unverified"


def test_prose_shows_as_out_of_date_where_the_copy_holds_less(checked: Path, tmp_path: Path) -> None:
    """A link stripped of its checks (or hand-crafted) can't carry prose that claims them as current."""
    payload = share_link.decode_payload(share_link.make_link(root=checked).url.split("#")[1])
    stripped = payload.model_copy(update={"spec": share_link._without_extracts(payload.spec)})
    _open(stripped, tmp_path / "copy")
    assert _smith(tmp_path / "copy").support_verdict == "unverified"
    assert _section(tmp_path / "copy", "evidence_coverage").is_stale() is True


def test_a_link_too_large_for_its_source_texts_says_what_it_left_out(checked: Path, monkeypatch) -> None:
    full = share_link.make_link(root=checked)
    raw = len(zlib.decompress(base64.urlsafe_b64decode(full.url.split("#")[1] + "=="), wbits=-15))
    monkeypatch.setattr(share_link, "MAX_PAYLOAD_BYTES", raw - 50)
    trimmed = share_link.make_link(root=checked)
    assert trimmed.left_out and "source texts" in trimmed.left_out[0]
    spec = share_link.decode_payload(trimmed.url.split("#")[1]).spec
    assert all(s.extract is None for s in spec.sources)
    monkeypatch.setattr(share_link, "MAX_PAYLOAD_BYTES", 100)
    with pytest.raises(ValueError, match="sync share"):
        share_link.make_link(root=checked)


def test_links_made_before_checks_travelled_still_open() -> None:
    old = {"v": 1, "name": "x", "question": "q", "spec": {"factors": [{"label": "A"}]}}
    assert share_link.decode_payload(_pack(old)).spec.factors[0].label == "A"


def test_a_checked_finding_travels_as_checked_in_the_original(built: Path, tmp_path: Path, monkeypatch) -> None:
    """#93: a finding a person checked arrives as checked by them, in the original model: never as checked
    by whoever opens the link, and never as proposed."""
    from latris.operations import maturity
    from latris.operations.provenance_view import check_words

    finding = list_findings(model_type="cld", root=built)[0]
    maturity.mark_checked(finding.id, root=built)
    original = list_findings(model_type="cld", root=built)[0].checked
    assert original is not None and original.given_in is None

    payload = share_link.decode_payload(share_link.make_link(root=built).url.split("#", 1)[1])
    assert payload.spec.findings[0].checked is not None

    for var in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(var, "Someone Opening")
    copy = _project(tmp_path / "copy")
    build_from_spec(payload.spec, root=copy)  # a person opens it: only a person's build keeps a check
    arrived = list_findings(model_type="cld", root=copy)[0]
    assert arrived.checked is not None
    assert (arrived.checked.author.name, arrived.checked.at) == (original.author.name, original.at)
    assert arrived.checked.given_in  # the model it was checked in, so it never reads as checked here
    assert maturity.rung(arrived.id, root=copy) == "checked"
    assert check_words(arrived.checked).endswith(f", in {arrived.checked.given_in}")

    agents = _project(tmp_path / "agents")
    build_from_spec(payload.spec, verified_by="ai", root=agents)  # an AI agent's own build keeps none
    assert list_findings(model_type="cld", root=agents)[0].checked is None


def test_an_unchecked_finding_arrives_proposed(built: Path, tmp_path: Path) -> None:
    payload = share_link.decode_payload(share_link.make_link(root=built).url.split("#", 1)[1])
    assert payload.spec.findings[0].checked is None
    copy = _project(tmp_path / "copy")
    build_from_spec(payload.spec, root=copy)
    arrived = list_findings(model_type="cld", root=copy)[0]
    assert arrived.checked is None

    from latris.operations import maturity

    assert maturity.rung(arrived.id, root=copy) == "proposed"
