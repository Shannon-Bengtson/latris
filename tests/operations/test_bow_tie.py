"""Bow-ties on a project: elements, barriers, readiness, flags and LOPA frequencies."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import bow_tie as bt
from latris.operations import edges as edge_ops
from latris.operations import nodes as node_ops
from latris.operations.analysis_results import report_results
from latris.operations.checks.structure import structure
from latris.operations.init import init_project

ELEMENTS = {
    "Flammable gas under pressure": "hazard",
    "Loss of containment": "top_event",
    "Corrosion": "threat", "Overpressure": "threat", "Impact damage": "threat",
    "Inspection programme": "barrier", "Corrosion inhibitor": "barrier", "Pressure relief valve": "barrier",
    "Gas detection": "barrier", "Emergency shutdown": "barrier", "Bypass permit": "barrier",
    "Fire": "consequence", "Toxic exposure": "consequence",
    "Detector bypassed for maintenance": "escalation_factor", "Relief valve not tested": "escalation_factor",
}
LINKS = [
    ("Flammable gas under pressure", "Loss of containment"),
    ("Corrosion", "Inspection programme"), ("Inspection programme", "Corrosion inhibitor"),
    ("Corrosion inhibitor", "Loss of containment"),
    ("Overpressure", "Pressure relief valve"), ("Pressure relief valve", "Loss of containment"),
    ("Impact damage", "Loss of containment"),
    ("Loss of containment", "Gas detection"), ("Gas detection", "Emergency shutdown"), ("Emergency shutdown", "Fire"),
    ("Gas detection", "Toxic exposure"),
    ("Detector bypassed for maintenance", "Bypass permit"), ("Bypass permit", "Gas detection"),
    ("Relief valve not tested", "Pressure relief valve"),
]


def _build_project(base: Path):
    root = base / "gas"
    init_project(root, statement="How well protected are we against a loss of containment?")
    for label in ELEMENTS:
        node_ops.add_node(label, kind="event", root=root)
    for a, b in LINKS:
        edge_ops.add_edge(a, b, root=root)
    return root


@pytest.fixture
def project(built_once, monkeypatch):
    root = built_once(_build_project)
    monkeypatch.chdir(root)
    return root


def _classify(root):
    for label, el in ELEMENTS.items():
        bt.set_element(label, el, root=root)


def _quantify(root):
    for t, f in (("Corrosion", 0.1), ("Overpressure", 0.5), ("Impact damage", 0.01)):
        bt.set_frequency(t, f, root=root)
    for b, p in (("Inspection programme", 0.1), ("Corrosion inhibitor", 0.1), ("Pressure relief valve", 0.01),
                 ("Gas detection", 0.1), ("Emergency shutdown", 0.05), ("Bypass permit", 0.5)):
        bt.set_barrier(b, pfd=p, owner="Ops", root=root)


def test_readiness(project):
    r = structure("bow_tie", root=project)
    assert not r.ready and {"bt_no_top", "bt_no_threat", "bt_no_consequence"} <= {g.kind for g in r.gaps}
    _classify(project)
    r = structure("bow_tie", root=project)
    assert r.ready, r.gaps


def test_structure_problems(project):
    _classify(project)
    edge_ops.add_edge("Corrosion", "Fire", root=project)  # threat straight to a consequence
    node_ops.add_node("Spare barrier", root=project)
    bt.set_element("Spare barrier", "barrier", root=project)
    kinds = {p.kind for p in bt.structure_problems(root=project)}
    assert {"bt_bad_link", "bt_barrier_off_line"} <= kinds


def test_element_count_problems_in_order(project):
    """Two top events and two hazards: the count problems, and no line tracing (there is no single top)."""
    _classify(project)
    for label, el in (("Second top event", "top_event"), ("Second hazard", "hazard")):
        node_ops.add_node(label, root=project)
        bt.set_element(label, el, root=project)
    t = bt.load_bow_tie(root=project)
    assert t.top is None and not t.left and not t.right
    assert [(t.labels.get(p.target_id or "", None), p.kind) for p in t.problems] == [
        ("Second top event", "bt_many_tops"), ("Second hazard", "bt_many_hazards")]


def test_unlinked_elements_in_order(project):
    """Each kind of element that no line reaches gets its own problem, in a stable order."""
    _classify(project)
    for label, el in (("Stored energy", "hazard"), ("Lightning", "threat"), ("Explosion", "consequence"),
                      ("Fatigue", "escalation_factor")):
        node_ops.add_node(label, root=project)
        bt.set_element(label, el, root=project)
    node_ops.add_node("Weather", root=project)  # not a bow-tie element: an input from outside
    edge_ops.add_edge("Weather", "Corrosion", root=project)
    t = bt.load_bow_tie(root=project)
    assert [(t.labels.get(p.target_id or "", None), p.kind) for p in t.problems] == [
        ("Stored energy", "bt_many_hazards"), ("Stored energy", "bt_hazard_unlinked"),
        ("Lightning", "bt_threat_unlinked"), ("Explosion", "bt_consequence_unlinked"),
        ("Fatigue", "bt_escalation_unlinked")]
    assert [(t.labels[a], t.labels[b]) for a, b in t.outside_inputs] == [("Weather", "Corrosion")]
    p = bt.analyse(root=project)
    assert p["outside_inputs"] == ["Weather → Corrosion"] and p["lines"] == [] and p["barriers"] == []


def test_zero_frequency_leaves_the_risk_ratio_open(project):
    """With every threat at zero frequency nothing reaches the top event: no ratio can be formed."""
    _classify(project)
    _quantify(project)
    for t in ("Corrosion", "Overpressure", "Impact damage"):
        bt.set_frequency(t, 0.0, root=project)
    p = bt.analyse(root=project)
    assert p["quantified"] and p["frequency"]["top"] == 0.0
    assert all(b["raw"] is None for b in p["barriers"])
    assert [b["barrier"] for b in p["barriers"]] == sorted(b["barrier"] for b in p["barriers"])


def test_missing_numbers_are_listed(project):
    _classify(project)
    bt.set_frequency("Corrosion", 0.1, root=project)
    p = bt.analyse(root=project)
    assert not p["quantified"] and p["frequency"] is None
    assert p["missing"][:2] == ["Overpressure (frequency)", "Impact damage (frequency)"]  # threats, then barriers
    assert "Gas detection (failure probability)" in p["missing"]
    sides = {b["barrier"]: (b["side"], b["status"], b["weak"], b["lines"]) for b in p["barriers"]}
    assert sides["Bypass permit"] == ("escalation control", "in_place", True, 0)
    assert sides["Gas detection"] == ("mitigation", "in_place", True, 2)
    assert sides["Inspection programme"] == ("prevention", "in_place", True, 1)


def test_barrier_on_both_sides_is_a_loop(project):
    _classify(project)
    edge_ops.add_edge("Loss of containment", "Pressure relief valve", root=project)
    edge_ops.add_edge("Pressure relief valve", "Fire", root=project)
    assert {p.kind for p in bt.structure_problems(root=project)} == {"bt_cycle"}


def test_setters(project):
    _classify(project)
    with pytest.raises(ValueError, match="only a barrier takes"):
        bt.set_barrier("Corrosion", pfd=0.1, root=project)
    with pytest.raises(ValueError, match="only a threat takes a frequency"):
        bt.set_frequency("Gas detection", 0.1, root=project)
    with pytest.raises(ValueError, match="nothing to set"):
        bt.set_barrier("Gas detection", root=project)
    node_ops.add_node("Night shift", root=project)
    bt.set_element("Night shift", "escalation_factor", root=project)
    with pytest.raises(ValueError, match="Night shift is an escalation factor; only a barrier takes"):
        bt.set_barrier("Night shift", pfd=0.1, root=project)
    edge_ops.add_edge("Night shift", "Loss of containment", root=project)
    assert any(p.message.startswith("An escalation factor can't lead to a top event.")
               for p in bt.structure_problems(root=project) if p.kind == "bt_bad_link")
    bt.set_barrier("Gas detection", barrier_type="active_hardware", owner="Instrument tech", root=project)
    entry, _ = bt.set_barrier("Gas detection", pfd=0.1, source_id="vendor", root=project)
    assert (entry.barrier_type, entry.owner, entry.pfd, entry.source_id) == ("active_hardware", "Instrument tech",
                                                                            0.1, "vendor")
    from latris.operations.view_roles import set_role

    with pytest.raises(ValueError, match="top_event"):
        set_role("Loss of containment", "bow_tie", "outcome", root=project)


def test_lines_and_flags(project):
    _classify(project)
    payload = bt.analyse(root=project)
    assert payload["hazard"] == "Flammable gas under pressure"
    f = bt.flags(payload)
    assert f["unprotected"] == ["Impact damage → Loss of containment"]
    assert sorted(f["single_barrier"]) == ["Loss of containment → Toxic exposure",
                                           "Overpressure → Loss of containment"]
    assert f["shared"] == ["Gas detection"]
    assert f["uncontrolled_escalation"] == ["Relief valve not tested → Pressure relief valve"]
    gd = next(b for b in payload["barriers"] if b["barrier"] == "Gas detection")
    assert gd["escalation_factors"] == [{"factor": "Detector bypassed for maintenance", "controls": ["Bypass permit"]}]
    permit = next(b for b in payload["barriers"] if b["barrier"] == "Bypass permit")
    assert permit["side"] == "escalation control"
    assert not payload["quantified"] and "Corrosion (frequency)" in payload["missing"]


def test_degraded_barrier_not_effective(project):
    _classify(project)
    bt.set_barrier("Corrosion inhibitor", status="degraded", root=project)
    f = bt.flags(bt.analyse(root=project))
    assert "Corrosion → Loss of containment" in f["single_barrier"]
    assert f["not_in_place"] == ["Corrosion inhibitor"]


@pytest.mark.parametrize("status", ["degraded", "not_in_place"])
def test_uncredited_barrier_reads_the_same_in_count_and_frequency(project, status):
    """A barrier left out of a line's effective barriers fails every time in the frequencies too (latris#192):
    the analysis with it degraded or missing equals the analysis with its PFD set to 1."""
    _classify(project)
    _quantify(project)
    before = bt.analyse(root=project)["frequency"]
    bt.set_barrier("Corrosion inhibitor", status=status, root=project)
    p = bt.analyse(root=project)
    assert "Corrosion → Loss of containment" in bt.flags(p)["single_barrier"]
    assert p["frequency"]["top"] > before["top"]
    bt.set_barrier("Corrosion inhibitor", status="in_place", pfd=1.0, root=project)
    assert bt.analyse(root=project)["frequency"] == p["frequency"]


def test_lopa_frequencies(project):
    _classify(project)
    _quantify(project)
    p = bt.analyse(root=project)
    f_top = 0.1 * 0.1 * 0.1 + 0.5 * 0.01 + 0.01 * 1.0
    assert p["frequency"]["top"] == pytest.approx(f_top)
    assert p["frequency"]["consequences"]["Fire"] == pytest.approx(f_top * 0.1 * 0.05)
    assert p["frequency"]["consequences"]["Toxic exposure"] == pytest.approx(f_top * 0.1)
    relief = next(b for b in p["barriers"] if b["barrier"] == "Pressure relief valve")
    assert relief["raw"] == pytest.approx((0.001 + 0.5 + 0.01) / f_top)
    # Not in place counts as always failing.
    bt.set_barrier("Pressure relief valve", status="not_in_place", root=project)
    assert bt.analyse(root=project)["frequency"]["top"] == pytest.approx(0.001 + 0.5 + 0.01)


def test_each_threats_contribution(project):
    _classify(project)
    _quantify(project)
    fr = bt.analyse(root=project)["frequency"]
    by = {"Corrosion": 0.1 * 0.1 * 0.1, "Overpressure": 0.5 * 0.01, "Impact damage": 0.01}
    assert list(fr["contributions"]) == list(fr["threats"])
    for threat, top in by.items():
        c = fr["contributions"][threat]
        assert c["top"] == pytest.approx(top)
        assert c["consequences"]["Fire"] == pytest.approx(top * 0.1 * 0.05)
        assert c["consequences"]["Toxic exposure"] == pytest.approx(top * 0.1)
    # The contributions are the whole of it: they add up to the totals.
    assert sum(c["top"] for c in fr["contributions"].values()) == pytest.approx(fr["top"])
    for cons, total in fr["consequences"].items():
        assert sum(c["consequences"][cons] for c in fr["contributions"].values()) == pytest.approx(total)


def test_frequency_without_the_prevention_barriers(project):
    _classify(project)
    _quantify(project)
    fr = bt.analyse(root=project)["frequency"]
    bare = fr["without_prevention"]
    assert bare["top"] == pytest.approx(0.1 + 0.5 + 0.01)  # every threat arrives
    # The mitigation barriers are still credited.
    assert bare["consequences"]["Fire"] == pytest.approx(0.61 * 0.1 * 0.05)
    assert bare["consequences"]["Toxic exposure"] == pytest.approx(0.61 * 0.1)


def test_target_frequency(project):
    _classify(project)
    _quantify(project)
    assert bt.analyse(root=project)["frequency"]["targets"] == []
    f_top = 0.1 * 0.1 * 0.1 + 0.5 * 0.01 + 0.01
    (entry, sha) = bt.set_target("Fire", 1e-5, source_id="site-criteria", root=project)
    assert sha and entry.frequency == 1e-5 and entry.attribute == "target"
    bt.set_target("Toxic exposure", 0.01, root=project)
    p = bt.analyse(root=project)
    fire, toxic = p["frequency"]["targets"]
    assert (fire["consequence"], fire["met"], fire["source"]) == ("Fire", False, "site-criteria")
    assert fire["frequency"] == pytest.approx(f_top * 0.005)
    assert fire["ratio"] == pytest.approx(1e-5 / (f_top * 0.005))  # target over result: under 1, not met
    # What one more independent layer would have to be: target over the frequency now.
    assert fire["required_pfd"] == pytest.approx(1e-5 / (f_top * 0.005))
    assert fire["frequency"] * fire["required_pfd"] == pytest.approx(1e-5)
    assert (toxic["met"], toxic["required_pfd"]) == (True, None)
    assert toxic["ratio"] == pytest.approx(0.01 / (f_top * 0.1))
    assert "1 of 2 target(s) not met" in bt.describe(p)
    # Setting it again replaces it; a frequency exactly on the target meets it.
    bt.set_target("Fire", fire["frequency"], root=project)
    assert len(bt.get_targets(root=project).entries) == 2
    p = bt.analyse(root=project)
    assert p["frequency"]["targets"][0]["met"] and "2 target(s) met" in bt.describe(p)


def test_target_refusals(project):
    _classify(project)
    with pytest.raises(ValueError, match="consequence"):
        bt.set_target("Corrosion", 1e-4, root=project)
    with pytest.raises(ValueError):
        bt.set_target("Fire", 0, root=project)
    # A target changes what the recorded result says, so the result goes stale.
    _quantify(project)
    bt.record(bt.analyse(root=project), root=project)
    bt.set_target("Fire", 1e-5, root=project)
    assert report_results(model_types=["bow_tie"], root=project)[0].stale


def test_shared_barrier_counted_once_across_routes(project):
    _classify(project)
    _quantify(project)
    # A second route from Overpressure that also passes the relief valve: P(through) stays 0.01, not 1-(0.99)^2.
    node_ops.add_node("Operator response", root=project)
    bt.set_element("Operator response", "barrier", root=project)
    edge_ops.add_edge("Pressure relief valve", "Operator response", root=project)
    edge_ops.add_edge("Operator response", "Loss of containment", root=project)
    bt.set_barrier("Operator response", pfd=0.5, root=project)
    p = bt.analyse(root=project)
    over = 0.5 * 0.01  # either route needs the relief valve to fail; the direct route needs nothing else
    assert p["frequency"]["top"] == pytest.approx(0.001 + over + 0.01)


def test_record_and_stale(project):
    _classify(project)
    _quantify(project)
    sha, run_id = bt.record(bt.analyse(root=project), root=project)
    res = report_results(model_types=["bow_tie"], root=project)
    assert [r.run.id for r in res] == [run_id] and not res[0].stale
    bt.set_barrier("Gas detection", pfd=0.2, root=project)
    assert report_results(model_types=["bow_tie"], root=project)[0].stale


# ── surfaces ────────────────────────────────────────────────────────

SPEC = """
model_type: bow_tie
outcome: Loss of containment
factors:
  - {label: Loss of containment, kind: event}
  - {label: Corrosion, kind: event}
  - {label: Inspection programme}
  - {label: Gas detection}
  - {label: Fire, kind: event}
links:
  - {from: Corrosion, to: Inspection programme}
  - {from: Inspection programme, to: Loss of containment}
  - {from: Loss of containment, to: Gas detection}
  - {from: Gas detection, to: Fire}
bowtie:
  elements:
    - {node: Corrosion, type: threat}
    - {node: Inspection programme, type: barrier}
    - {node: Gas detection, type: barrier}
    - {node: Fire, type: consequence}
  barriers:
    - {node: Inspection programme, type: human, owner: Integrity engineer, pfd: 0.1, source: lopa2001, verified: true}
    - {node: Gas detection, type: active_hardware, status: degraded, pfd: 0.2}
  frequencies:
    - {node: Corrosion, frequency: 0.1, source: incident-log, origin: data-derived}
  targets:
    - {node: Fire, frequency: 0.001, source: site-criteria, verified: true}
analyses:
  - kind: bowtie_analyse
"""


def _build_built(base: Path):
    with pytest.MonkeyPatch.context() as _mp:
        from latris.operations.build import build_from_spec, load_spec

        root = base / "built"
        init_project(root, statement="How well protected are we against a loss of containment?")
        _mp.chdir(root)
        result = build_from_spec(load_spec(SPEC), root=root)
    return root, result


@pytest.fixture
def built(built_once, monkeypatch):
    root, result = built_once(_build_built)
    monkeypatch.chdir(root)
    return root, result


def test_build_spec(built):
    root, result = built
    assert result.analyses and not result.notes
    p = bt.analyse(root=root)
    assert p["frequency"]["top"] == pytest.approx(0.01)
    # Gas detection is degraded, so it gets no credit (latris#192): Fire = top × 1, not top × its PFD 0.2.
    assert p["frequency"]["consequences"]["Fire"] == pytest.approx(0.01)
    ins = next(b for b in p["barriers"] if b["barrier"] == "Inspection programme")
    assert (ins["type"], ins["owner"], ins["checked"]) == ("human", "Integrity engineer", True)
    assert bt.flags(p)["unprotected"] == ["Loss of containment → Fire"]  # the only mitigation barrier is degraded
    (target,) = p["frequency"]["targets"]
    assert (target["target"], target["met"], target["checked"], target["source"]) == (
        0.001, False, True, "site-criteria")
    assert target["required_pfd"] == pytest.approx(0.1)  # 0.001 / 0.01


def test_share_link_round_trip(built, tmp_path, git_identity):
    from latris.operations.build import build_from_spec
    from latris.operations.share_link import export_spec

    root, _ = built
    _, spec = export_spec(model_type="bow_tie", root=root)
    assert spec.bowtie and len(spec.bowtie.elements) == 5 and [a.kind for a in spec.analyses] == ["bowtie_analyse"]
    copy = tmp_path / "copy"
    init_project(copy, statement="copy")
    build_from_spec(spec, root=copy)
    assert spec.bowtie.targets[0].frequency == 0.001 and spec.bowtie.targets[0].checked
    assert bt.analyse(root=copy)["frequency"] == bt.analyse(root=root)["frequency"]


def test_report_diagram_claims(built):
    from latris.exporters.markdown import render
    from latris.exporters.mermaid import render as mermaid
    from latris.operations import formalisms
    from latris.operations.interpret import extract_claims
    from latris.repo.layout import ProjectPaths

    root, _ = built
    md = render(ProjectPaths(root), model_type="bow_tie", ai=False)
    assert "Bow-tie: lines, barriers and frequencies" in md and "Bow-tie barrier analysis" in md
    src = mermaid(ProjectPaths(root), model_type="bow_tie")
    assert src.startswith("flowchart LR") and "<br/>degraded" in src and "stroke-dasharray" in src
    # The type's own claims, as the modeller reads them.
    paths = ProjectPaths(root)
    answer = formalisms.claims("bow_tie", paths, "answer")
    assert any("no effective barrier" in c for c in answer) and any("per year" in c for c in answer)
    impl = formalisms.claims("bow_tie", paths, "implications")
    assert any("degraded or not in place: Gas detection" in c for c in impl)
    assert any("nobody owns: Gas detection" in c for c in impl)
    assert any("Fire does not meet its target" in c and "0.1 or less" in c for c in answer)
    sens = formalisms.claims("bow_tie", paths, "sensitivity")
    assert sens[0].startswith("Barriers by how much they buy")
    assert any("With no credit for the prevention barriers" in c and "10 times as often" in c for c in sens)
    # The interpretation's sections someone deciding reads say the same in a reader's words (#464).
    answer = extract_claims("answer_to_question", "bow_tie", root=root)
    assert any("Nothing effective stands in the way on the line from Loss of containment to Fire" in c
               for c in answer)
    assert any("Fire is expected about once in 100 years, against a target of once in 1,000 years" in c
               for c in answer)
    impl = extract_claims("implications", "bow_tie", root=root)
    assert "Not fully in place yet: Gas detection." in impl and "Nobody is named as owning Gas detection." in impl
    assert any("fail no more than about 10 in 100 times it is needed" in c for c in impl)
    sens = extract_claims("sensitivity", "bow_tie", root=root)
    assert not [c for c in sens if "RAW" in c]
    assert any("Without the prevention barriers" in c and "10 times in 100 years" in c for c in sens)
    assert "Each threat's own contribution" in md and "With no credit for the prevention barriers" in md
    assert "**not met**" in md and "site-criteria" in md


def test_routes(built):
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    root, _ = built
    c = TestClient(create_app(project_root=root))
    assert c.get("/api/checks/structure", params={"model_type": "bow_tie"}).json()[0]["ready"] is True
    assert len(c.get("/api/bowtie/elements").json()["elements"]) == 5
    assert c.post("/api/bowtie/frequency", json={"target": "Fire", "frequency": 1}).status_code == 422
    r = c.post("/api/bowtie/barrier", json={"target": "Gas detection", "status": "in_place"})
    assert r.status_code == 200 and r.json()["result"]["pfd"] == 0.2  # untouched fields kept
    r = c.post("/api/bowtie/analyse", json={"record": False}).json()
    assert r["commit_sha"] is None and r["result"]["quantified"]
    assert r["result"]["frequency"]["contributions"]["Corrosion"]["top"] == pytest.approx(0.01)
    assert c.post("/api/bowtie/target", json={"target": "Corrosion", "frequency": 0.1}).status_code == 422
    r = c.post("/api/bowtie/target", json={"target": "Fire", "frequency": 0.1})
    assert r.status_code == 200 and r.json()["commit_sha"]
    assert c.get("/api/bowtie/elements").status_code == 200
    r = c.post("/api/bowtie/analyse", json={"record": False}).json()
    assert r["result"]["frequency"]["targets"][0]["met"] is True


def test_cli(project):
    from typer.testing import CliRunner

    from latris.cli.app import app

    runner = CliRunner()
    assert runner.invoke(app, ["check", "structure", "--type", "bow_tie"]).exit_code == 1
    for label, el in ELEMENTS.items():
        assert runner.invoke(app, ["bowtie", "element", label, el]).exit_code == 0
    assert runner.invoke(app, ["check", "structure", "--type", "bow_tie"]).exit_code == 0
    out = runner.invoke(app, ["bowtie", "barrier", "Gas detection", "--type", "active_hardware", "--pfd", "0.1",
                              "--owner", "Instrument tech", "--source", "vendor", "--checked"])
    assert out.exit_code == 0, out.output
    assert runner.invoke(app, ["bowtie", "frequency", "Corrosion", "0.1"]).exit_code == 0
    out = runner.invoke(app, ["bowtie", "show"])
    assert out.exit_code == 0 and "(no barrier)" in out.output and "pfd 0.1" in out.output
    out = runner.invoke(app, ["bowtie", "analyse"])
    assert out.exit_code == 0, out.output
    assert "No effective barrier" in out.output and "recorded" in out.output
    for threat, f in (("Overpressure", "0.5"), ("Impact damage", "0.01")):
        assert runner.invoke(app, ["bowtie", "frequency", threat, f]).exit_code == 0
    for barrier in ("Inspection programme", "Corrosion inhibitor", "Pressure relief valve", "Emergency shutdown",
                    "Bypass permit"):
        assert runner.invoke(app, ["bowtie", "barrier", barrier, "--pfd", "0.1"]).exit_code == 0
    out = runner.invoke(app, ["bowtie", "target", "Fire", "1e-6", "--source", "site-criteria"])
    assert out.exit_code == 0 and "target 1e-06/year" in out.output, out.output
    assert runner.invoke(app, ["bowtie", "target", "Corrosion", "1e-6"]).exit_code != 0
    out = runner.invoke(app, ["bowtie", "analyse", "--no-record"])
    assert out.exit_code == 0, out.output
    assert "each one's own contribution" in out.output and "With no credit for the prevention barriers" in out.output
    assert "Target not met" in out.output and "0.00164 or less" in " ".join(out.output.split())
    assert runner.invoke(app, ["bowtie", "barrier", "Gas detection", "--type", "procedural"]).exit_code != 0
