"""Interchange formats: a model read from and written in a format another tool reads
(``operations/formats.py``), and the first of them, the link list (``operations/link_list.py``)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import formalisms, formats, imports
from latris.operations.capabilities import build_surface_manifest
from latris.operations.errors import NotFoundError
from latris.operations.init import init_project
from latris.operations.link_list import LINK_LIST
from latris.operations.share_link import export_spec
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import Substrate
from latris.schema.build_spec import BuildSpec, SpecFactor, SpecLink
from latris.server.app import create_app

FILE = (
    "from,to,polarity,weight,kind,confidence,rationale,description\n"
    'Training,Retention,+,0.6,causal,high,"People who are trained, stay longer.",\n'
    "Workload,Retention,-,,causal,,,Hours asked of a volunteer\n"
    "Weather,,,,,,,\n"
)


@pytest.fixture
def project(tmp_path: Path, git_identity: tuple[str, str]) -> Path:
    root = tmp_path / "p"
    init_project(root, statement="Why do volunteers leave?")
    return root


def _map(root: Path) -> tuple[list[str], list[tuple]]:
    _, spec = export_spec(root=root)
    return ([f.label for f in spec.factors],
            [(ln.from_, ln.to, ln.polarity, ln.weight, ln.kind, ln.confidence, ln.rationale, ln.description)
             for ln in spec.links])


# ── the link list itself ──────────────────────────────────────────────────────────────────────────────


def test_a_link_list_reads_as_factors_and_links() -> None:
    read = LINK_LIST.read(FILE, "links.csv")
    assert [f.label for f in read.spec.factors] == ["Training", "Retention", "Workload", "Weather"]
    first, second = read.spec.links
    assert (first.from_, first.to, first.polarity, first.kind, first.confidence) == (
        "Training", "Retention", "+", "causal", "high")
    assert first.rationale == "People who are trained, stay longer."
    assert (second.polarity, second.description) == ("-", "Hours asked of a volunteer")
    assert (read.spec.origin, read.spec.made_in, read.spec.model_type) == ("imported", "links.csv", None)
    assert read.left_out == []


def test_what_it_writes_it_reads_back_the_same() -> None:
    spec = LINK_LIST.read(FILE, "links.csv").spec
    written = LINK_LIST.write(spec)
    assert written.text == FILE and written.left_out == []
    assert LINK_LIST.read(written.text, "links.csv").spec == spec


def test_other_tools_column_names_and_columns_it_doesnt_read() -> None:
    read = LINK_LIST.read("\ufeffSource, Target ,Weight,Colour\nA,B,0.4,red\n\n", "edges.csv")
    assert [(ln.from_, ln.to, ln.weight) for ln in read.spec.links] == [("A", "B", 0.4)]
    assert read.left_out == ["column 'colour' (1 row(s)): not a link list column"]


@pytest.mark.parametrize(("text", "says"), [
    ("", "empty"),
    ("a,b\n1,2\n", "needs a 'from' column"),
    ("from,to,source\nA,B,C\n", "column given twice: from"),
    ("from,to\n,B\n", "row 2: no 'from'"),
    ("from,to,polarity\nA,,+\n", "row 2: polarity given with no 'to'"),
    ("from,to,polarity\nA,B,up\n", "row 2: polarity"),
    ("from,to,confidence\nA,B,high\nA,C,certain\n", "row 3: confidence"),
])
def test_a_file_it_cant_read_says_where(text: str, says: str) -> None:
    with pytest.raises(ValueError, match=says):
        LINK_LIST.read(text, "x.csv")


def test_writing_says_what_the_file_doesnt_carry() -> None:
    spec = BuildSpec(
        factors=[SpecFactor(label="A", description="The first", sources=["smith2020"]),
                 SpecFactor(label="B", kind="event")],
        links=[SpecLink.model_validate({"from": "A", "to": "B", "weight": 0.5})],
        assumptions=["A comes before B"], sources=[{"key": "smith2020", "title": "A study"}],
    )
    left = LINK_LIST.write(spec).left_out
    assert left[:3] == ["1 factor's description", "1 factor's kind", "1 citation"]
    assert "sources (1)" in left and "assumptions (1)" in left
    assert left[-1].startswith("each thing's origin")


# ── importing and exporting a project ─────────────────────────────────────────────────────────────────


def test_an_import_builds_the_model_as_imported_and_is_recorded(project: Path, git_identity) -> None:
    before = git.head_sha(project)
    done = formats.import_model(FILE, format="links-csv", name="links.csv", root=project)
    assert done.built is not None and done.built.factors == 4 and len(done.built.links) == 2
    assert done.built.commit_sha == git.head_sha(project) != before
    paths = ProjectPaths(project)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    assert {e.origin for e in substrate.entities} | {e.origin for e in substrate.edges} == {"imported"}
    (record,) = imports.load_imports(paths)
    assert (record.kind, record.format, record.name, record.author.name) == (
        "file", "links-csv", "links.csv", git_identity[0])
    assert {e.id for e in substrate.entities} | {e.id for e in substrate.edges} <= set(record.things)
    assert "link: Training -> Retention" in record.items


def test_an_agents_import_is_imported_too(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LATRIS_DEFAULT_ORIGIN", "ai-proposed")
    formats.import_model(FILE, format="links-csv", verified_by="ai", root=project)
    substrate = load_model(Substrate, ProjectPaths(project).conceptual_yaml)
    assert {e.origin for e in substrate.entities} == {"imported"}
    assert imports.load_imports(ProjectPaths(project))[0].name == "a Link list (CSV) file"


def test_export_then_import_gives_the_same_model(project: Path, tmp_path: Path) -> None:
    formats.import_model(FILE, format="links-csv", name="links.csv", root=project)
    out = formats.export_model(format="links-csv", root=project)
    assert out.filename == "p.csv" and out.text == FILE
    other = tmp_path / "q"
    init_project(other, statement="The same?")
    formats.import_model(out.text, format="links-csv", name=out.filename, root=other)
    assert _map(other) == _map(project)


def test_a_dry_run_changes_nothing_and_a_second_import_is_refused_or_reuses(project: Path) -> None:
    before = git.head_sha(project)
    tried = formats.import_model(FILE, format="links-csv", dry_run=True, root=project)
    assert tried.preview is not None and tried.preview.ok and tried.built is None
    assert git.head_sha(project) == before
    formats.import_model(FILE, format="links-csv", root=project)
    with pytest.raises(ValueError, match="already in the project"):
        formats.import_model(FILE, format="links-csv", root=project)
    more = formats.import_model(FILE + "Weather,Workload,,,,,,\n", format="links-csv", existing="reuse", root=project)
    assert more.built is not None and (more.built.reused_factors, len(more.built.links)) == (4, 1)


# ── the registry ──────────────────────────────────────────────────────────────────────────────────────


def test_an_unknown_format_names_the_ones_there_are() -> None:
    with pytest.raises(NotFoundError, match="Formats: links-csv, matrix-csv, graphml"):
        formats.get_format("xmile")


def test_format_ids_are_unique_and_each_reads_or_writes() -> None:
    listed = formats.list_formats()
    assert len({f.id for f in listed}) == len(listed)
    assert all(f.reads or f.writes for f in listed)


def test_a_model_types_format_is_declared_on_its_plugin(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Shared code finds a type's format through ``Formalism.formats`` and writes that type's spec."""
    seen: list[str | None] = []

    def write(spec: BuildSpec) -> formats.Written:
        seen.append(spec.model_type)
        return formats.Written("<model/>", ["its layout"])

    plugin = next(f for f in formalisms.all_formalisms() if f.spec_field)
    theirs = formats.ModelFormat(id="made-up", title="Made up", extension="xml", carries="Nothing.", write=write)
    others = [f for f in formalisms.all_formalisms() if f is not plugin]
    monkeypatch.setattr(formalisms, "all_formalisms", lambda: [*others, replace(plugin, formats=(theirs,))])
    assert formats.get_format("made-up") == (plugin.model_type, theirs)
    info = next(f for f in formats.list_formats() if f.id == "made-up")
    assert (info.model_type, info.reads, info.writes) == (plugin.model_type, False, True)
    out = formats.export_model(format="made-up", root=project)
    assert (out.text, out.left_out, out.filename, seen) == ("<model/>", ["its layout"], "p.xml", [plugin.model_type])
    with pytest.raises(ValueError, match="can be written, not read"):
        formats.import_model("x", format="made-up", root=project)


def test_the_surface_manifest_lists_the_formats() -> None:
    manifest = build_surface_manifest()
    assert [f["id"] for f in manifest["map_formats"]] == [
        f.id for f in formats.list_formats() if f.model_type is None]
    assert all("formats" in t for t in manifest["model_types"])


# ── the command and the route ─────────────────────────────────────────────────────────────────────────


def test_the_commands(project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(project)
    file = tmp_path / "links.csv"
    file.write_text(FILE.replace("description", "notes"), encoding="utf-8")  # a column it doesn't read
    runner = CliRunner()
    done = runner.invoke(app, ["import", str(file), "--format", "links-csv"])
    assert done.exit_code == 0, done.output
    assert "links.csv" in done.output and "built 4 factors" in done.output.replace("\n", " ")
    assert "not taken" in done.output and "'notes'" in done.output
    assert imports.load_imports(ProjectPaths(project))[0].name == "links.csv"
    out = runner.invoke(app, ["export", "model", "-f", "links-csv"])
    assert out.exit_code == 0 and out.stdout.startswith("from,to,polarity")
    from_stdin = runner.invoke(app, ["import", "-", "-f", "links-csv", "--dry-run"], input=FILE)
    assert from_stdin.exit_code == 1 and "already in the project" in from_stdin.output
    listed = runner.invoke(app, ["export", "formats"])
    assert "links-csv" in listed.output and "the model map" in listed.output
    assert runner.invoke(app, ["import", str(file), "-f", "nope"]).exit_code != 0


def test_the_routes(project: Path) -> None:
    client = TestClient(create_app(project_root=project))
    listed = client.get("/api/export/formats").json()
    assert listed[0]["id"] == "links-csv" and listed[0]["model_type"] is None
    assert {"matrix-csv", "graphml"} <= {f["id"] for f in listed}
    done = client.post("/api/import", json={"format": "links-csv", "text": FILE, "name": "links.csv"})
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["commit_sha"] and body["result"]["built"]["factors"] == 4 and body["result"]["source"] == "links.csv"
    out = client.get("/api/export/model", params={"format": "links-csv"}).json()
    assert out["text"] == FILE and out["filename"] == "p.csv" and out["left_out"] == []
    assert client.get("/api/export/model", params={"format": "nope"}).status_code == 404
    assert client.post("/api/import", json={"format": "links-csv", "text": "a,b\n"}).status_code == 422


# ── the adjacency matrix and GraphML ──────────────────────────────────────────────────────────────────

MATRIX = (
    ",Training,Retention,Workload,Weather\n"
    "Training,,0.6,,\n"
    "Retention,,,,\n"
    "Workload,x,-,,\n"
    "Weather,,,,\n"
)


def _links(spec: BuildSpec) -> list[tuple]:
    return [(ln.from_, ln.to, ln.polarity, ln.weight) for ln in spec.links]


def test_a_matrix_reads_signs_weights_and_bare_links() -> None:
    from latris.operations.adjacency_matrix import ADJACENCY_MATRIX

    read = ADJACENCY_MATRIX.read(MATRIX, "m.csv")
    assert [f.label for f in read.spec.factors] == ["Training", "Retention", "Workload", "Weather"]
    assert _links(read.spec) == [("Training", "Retention", "+", 0.6), ("Workload", "Training", None, None),
                                 ("Workload", "Retention", "-", None)]
    assert read.spec.origin == "imported" and read.left_out == []
    written = ADJACENCY_MATRIX.write(read.spec)
    assert written.text == MATRIX and written.left_out == []
    negative = ADJACENCY_MATRIX.read(",A,B,\nA,0,-0.25,\nB,0.0,,\n", "m.csv")  # a spreadsheet's trailing commas
    assert _links(negative.spec) == [("A", "B", "-", -0.25)]


@pytest.mark.parametrize(("text", "says"), [
    ("", "empty"),
    (",A,A\nA,,\nA,,\n", "named twice"),
    (",A,B\nA,,\n", "no row for B"),
    (",A,B\nB,,\nA,,\n", "different order"),
    (",A,B\nA,,\nC,,\n", "no row for B; no column for C"),
    (",A,B\nA,,2\nB,,\n", "A → B: 2 isn't from -1 to 1"),
    (",A,B\nA,,up\nB,,\n", "A → B: 'up' isn't"),
    (",A,B\nA,,,+\nB,,\n", "row A: more cells"),
])
def test_a_matrix_it_cant_read_says_where(text: str, says: str) -> None:
    from latris.operations.adjacency_matrix import ADJACENCY_MATRIX

    with pytest.raises(ValueError, match=says):
        ADJACENCY_MATRIX.read(text, "m.csv")


def test_a_matrix_says_what_a_cell_cant_hold() -> None:
    from latris.operations.adjacency_matrix import ADJACENCY_MATRIX

    spec = LINK_LIST.read(FILE + "Training,Retention,-,,temporal,,,\n", "links.csv").spec
    left = ADJACENCY_MATRIX.write(spec).left_out
    assert left[0] == "a second link Training -> Retention (a cell holds one link)"
    assert {"3 links' kind", "1 link's confidence", "1 link's rationale", "1 link's description"} <= set(left)


def test_graphml_round_trips_everything_the_link_list_does() -> None:
    from latris.operations.graphml import GRAPHML

    spec = LINK_LIST.read(FILE, "links.csv").spec
    spec.factors[0].description = "Hours of <induction> & mentoring"
    spec.factors[1].kind = "event"
    written = GRAPHML.write(spec)
    assert written.left_out == []
    assert GRAPHML.read(written.text, "links.csv").spec == spec


def test_graphml_from_another_tool() -> None:
    from latris.operations.graphml import GRAPHML

    text = """<?xml version="1.0"?>
    <graphml xmlns="http://graphml.graphdrawing.org/xmlns">
      <key id="d0" for="node" attr.name="Label" attr.type="string"/>
      <key id="d1" for="edge" attr.name="weight" attr.type="double"/>
      <key id="d2" for="node" attr.name="colour" attr.type="string"/>
      <graph edgedefault="undirected">
        <node id="a"><data key="d0">Training</data><data key="d2">red</data></node>
        <node id="b"/>
        <edge source="a" target="b"><data key="d1">0.5</data></edge>
        <edge source="b" target="a" directed="true"/>
      </graph>
      <graph/>
    </graphml>"""
    read = GRAPHML.read(text, "g.graphml")
    assert [f.label for f in read.spec.factors] == ["Training", "b"]
    assert _links(read.spec) == [("Training", "b", None, 0.5), ("b", "Training", None, None)]
    assert read.left_out == [
        "1 further graph(s): only the first is read", "node data 'colour' (1 node(s)): not read",
        "1 edge(s) have no direction: each is read as a link from its source to its target"]


@pytest.mark.parametrize(("text", "says"), [
    ("nonsense", "not XML"),
    ("<svg/>", "not GraphML"),
    ("<graphml/>", "no <graph>"),
    ('<!DOCTYPE g [<!ENTITY a "b">]><graphml/>', "document type declaration"),
    ("<graphml><graph><node/></graph></graphml>", "has no id"),
    ('<graphml><graph><node id="a"/><node id="a"/></graph></graphml>', "two nodes have the id 'a'"),
    ('<graphml><graph><node id="a"/><edge source="a" target="z"/></graph></graphml>', "edge 1: no node 'z'"),
    ('<graphml><key id="w" attr.name="weight"/><graph><node id="a"/><node id="b"/>'
     '<edge source="a" target="b"><data key="w">7</data></edge></graph></graphml>', r"edge 1 \(a -> b\): weight"),
])
def test_graphml_it_cant_read_says_why(text: str, says: str) -> None:
    from latris.operations.graphml import GRAPHML

    with pytest.raises(ValueError, match=says):
        GRAPHML.read(text, "g.graphml")


@pytest.mark.parametrize("format_id", ["matrix-csv", "graphml"])
def test_each_map_format_goes_out_of_one_project_and_into_another(format_id: str, project: Path, tmp_path: Path) -> None:
    formats.import_model(FILE, format="links-csv", root=project)
    out = formats.export_model(format=format_id, root=project)
    other = tmp_path / "q"
    init_project(other, statement="The same?")
    formats.import_model(out.text, format=format_id, name=out.filename, root=other)
    mine, theirs = _map(project), _map(other)
    assert theirs[0] == mine[0]
    carried = slice(0, 4) if format_id == "matrix-csv" else slice(0, 8)  # a cell holds a sign and a weight
    assert sorted(ln[carried] for ln in theirs[1]) == sorted(ln[carried] for ln in mine[1])
    assert imports.load_imports(ProjectPaths(other))[0].format == format_id
