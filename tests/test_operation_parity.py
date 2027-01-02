"""Each operation described once (#155): its CLI command and its route are built from one spec, and give
the same JSON for the same input.

Every operation runs its declared examples twice, on two copies of one fixture project: once through the CLI
(``latris --json …``) and once through its route. A read's route answers what the CLI prints as
``result``; a change's answers the CLI's ``{"result", "commit_sha"}``. IDs made during the call, commits and
times differ between the copies, so they are blanked before comparing.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from latris.cli._spec import argv
from latris.cli.app import app as cli_app
from latris.operations.spec import OPERATIONS, load_all
from latris.schema.workflow import is_place
from latris.server.app import create_app

load_all()
runner = CliRunner()

_SHA = re.compile(r"\b[0-9a-f]{40}\b")
_ULID = re.compile(r"\b([a-z][a-z0-9-]*_)[0-9A-HJKMNP-TV-Z]{26}\b")
_BRANCH = re.compile(r"\blineage/[0-9A-HJKMNP-TV-Z]{26}\b")  # a version's branch, named for its ID
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})?")


_TIMINGS = {"seconds", "elapsed", "elapsed_seconds", "duration_ms", "latency_ms"}  # how long a run took differs between runs


def _untimed(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: "<timing>" if k in _TIMINGS else _untimed(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_untimed(v) for v in value]
    return value


def _blank(value: Any) -> Any:
    text = json.dumps(_untimed(value), sort_keys=True)
    text = _SHA.sub("<sha>", text)
    text = _ULID.sub(r"\1<id>", _BRANCH.sub("lineage/<id>", text))
    return json.loads(_TIME.sub("<time>", text))


def _fixture(base: Path) -> Path:
    """One project every example can run on: a link with a polarity (Burnout mapped to
    the DAG by an AI, unchecked), interpretation initialised, and a
    small system dynamics model (a stock drained by a flow at a constant rate)."""
    from latris.operations import edges as edge_ops
    from latris.operations import nodes as node_ops
    from latris.operations import view_attributes as view_attr_ops
    from latris.operations.init import init_project
    from latris.operations.interpret import initialise_sections
    from latris.operations.project import update_selected_models

    root = base / "parity"
    init_project(root, statement="Why are volunteers leaving?")
    update_selected_models(["cld"], root=root)
    w, _ = node_ops.add_node("Workload", kind="variable", root=root)
    b, _ = node_ops.add_node("Burnout", kind="state", root=root)
    for src, dst in ((w, b), (b, w)):
        e, _ = edge_ops.add_edge(src.id, dst.id, kind="causal", root=root)
        view_attr_ops.set_view_attribute(e.id, "cld", "polarity", "+", root=root)
    from latris.operations.mappings import map_to_view

    map_to_view(b.id, "dag", ai_proposed=True, root=root)  # for mapping.approve (a type not selected)
    initialise_sections(root=root)  # while the loop stands: the causal loop diagram's sections need one
    # Then one way only: effect estimation needs the causal links acyclic (the loop analysis still has the
    # stock-and-flow model's loop).
    edge_ops.remove_edge("Burnout -> Workload", root=root)
    _provenance(root)
    _session(root)
    _data_remote(root)
    _recipe(root)
    _sd(root)
    _bn(root)
    _formalisms(root)
    _dag(root)
    _lineage(root)
    _interpret(root)
    _thresholds(root)
    _bindings(root)
    _tests(root)  # last: a test's result goes stale when the model changes after it ran
    return root


def _data_remote(root: Path) -> None:
    """A folder remote for the data store, beside the project: what ``data push`` and ``data pull`` need."""
    from latris.operations import data_remote

    data_remote.set_remote("../parity-data-remote", root=root)


def _session(root: Path) -> None:
    """Two open, named sessions with the IDs the session examples name. The first has two participants and an
    open activity that asks a probability, with one answer (the contribution the examples name). The second
    has a private activity whose one answer isn't revealed yet."""
    from datetime import date
    from unittest import mock

    from latris.operations import provenance
    from latris.operations.sessions import activity, answer, start
    from latris.operations.specs import session as names
    from latris.operations.specs._entries import example_id

    def fixed(**ids: str):
        real = start.new_id  # schema.ids.new_id, as each module imported it
        return lambda kind: ids[kind] if kind in ids else real(kind)

    for session, title, act, act_title, settings in (
        (names.EXAMPLE_SESSION, "Scoping", names.EXAMPLE_ACTIVITY, "How likely?",
         {"form": "probability", "asks": [{"target": "Workload -> Burnout", "attribute": "existence"}]}),
        (names.EXAMPLE_PRIVATE_SESSION, "Interviews", names.EXAMPLE_PRIVATE_ACTIVITY, "Brainstorm",
         {"entry": "private-then-reveal", "asks": [{"structure": True}]}),
    ):
        with mock.patch.object(start, "new_id", fixed(session=session)):
            start.start_session(title, participants=[{"name": names.EXAMPLE_PARTICIPANT}, {"name": "Ben"}],
                                dates=[date(2026, 1, 2)], facilitator="Alice", root=root)
        with mock.patch.object(activity, "new_id", fixed(activity=act)):
            activity.add_activity(session, act_title, root=root, **settings)
    with mock.patch.object(provenance, "new_id", fixed(contribution=example_id("contribution"))):
        answer.record_answer(names.EXAMPLE_SESSION, names.EXAMPLE_ACTIVITY, "0.7", by="Ben", root=root)
    answer.record_answer(names.EXAMPLE_PRIVATE_SESSION, names.EXAMPLE_PRIVATE_ACTIVITY, "Sleep matters.", by="Ben",
                         root=root)


def _interpret(root: Path) -> None:
    """Two drafts of answer_to_question's prose, the earlier with the ID the restore example names."""
    from unittest import mock

    from latris.operations import interpret
    from latris.operations.specs.interpret import EXAMPLE_PROSE_VERSION

    with mock.patch.object(interpret, "new_id", lambda _kind: EXAMPLE_PROSE_VERSION):
        interpret.update_prose(interpret.resolve_section("answer_to_question", root=root).id,
                               "An earlier draft.", source="ai", root=root)
    interpret.update_prose(interpret.resolve_section("answer_to_question", root=root).id, "The current draft.",
                           root=root)


def _lineage(root: Path) -> None:
    """A milestone on the original version and an alternative made from it, with the names the version
    examples use; back on the original. The remote's copy of it is the milestone, as if fetched then: what
    ``version reconcile-preview`` compares with."""
    from latris.operations import lineage
    from latris.operations.specs.version import EXAMPLE_MILESTONE, EXAMPLE_VERSION
    from latris.repo import git

    milestone, _ = lineage.create_milestone(EXAMPLE_MILESTONE, root=root)
    lineage.create_alternative(EXAMPLE_VERSION, root=root)
    lineage.switch_version("main", root=root)
    git.run_git(["update-ref", "refs/remotes/origin/main", milestone.commit_sha], cwd=root)


def _sync_world(tmp_path: Path, monkeypatch) -> None:
    """A fake control plane and keyring (``tests/sync/fake_control_plane.py``), signed in, with one shared
    project: what the sync examples ask. Nothing reaches the network."""
    from latris.operations import sync
    from tests.sync.fake_control_plane import SyncWorld

    SyncWorld.install(tmp_path, monkeypatch).sign_in("rota-keeper@example.org")
    sync.SyncClient("https://sync.test", sync.credentials.get_session_token()).create_project("Volunteer rota")


def _dag(root: Path) -> None:
    """Age confounds Exercise and Heart health, with a survey that measures them (exercise under another
    column name); an external estimate and a finding recorded with the IDs the examples name."""
    from unittest import mock

    import numpy as np

    from latris.operations import edges, estimation_brief, findings, nodes
    from latris.operations.datasets import add_dataset
    from latris.operations.specs.analyse import EXAMPLE_EXTERNAL
    from latris.operations.specs.finding import EXAMPLE_FINDING

    ids = {label: nodes.add_node(label, kind="variable", root=root)[0].id
           for label in ("Age", "Exercise", "Heart health")}
    from latris.operations.mappings import map_to_view

    for src, dst in (("Age", "Exercise"), ("Age", "Heart health"), ("Exercise", "Heart health")):
        ids[f"{src}->{dst}"] = edges.add_edge(ids[src], ids[dst], kind="causal", root=root)[0].id
    for element in ids.values():  # the project's DAG: the d-separation, blanket and adjustment examples read it
        map_to_view(element, "dag", root=root)
    rng = np.random.default_rng(7)
    age = rng.uniform(20, 80, 200)
    exercise = 10 - 0.1 * age + rng.normal(0, 1, 200)
    heart = 50 + 2.0 * exercise - 0.5 * age + rng.normal(0, 2, 200)
    csv = root.parent / "survey.csv"
    csv.write_text("Age,exercise_hours,Heart health\n"
                   + "".join(f"{a:.1f},{e:.2f},{h:.1f}\n" for a, e, h in zip(age, exercise, heart, strict=True)), encoding="utf-8")
    add_dataset(csv, name="survey", root=root)
    with mock.patch("latris.operations.analysis_results.new_id", lambda _kind: EXAMPLE_EXTERNAL):
        estimation_brief.record_external("Exercise", "Heart health", 1.98, estimator="IPW", root=root)
    with mock.patch("latris.operations.findings.new_id", lambda _kind: EXAMPLE_FINDING):
        findings.record_new_finding("Exercise improves heart health.", "inference", None,
                                    target_ids=["Exercise -> Heart health"], root=root)


def _provenance(root: Path) -> None:
    """Two sources (smith2020 cited on Workload -> Burnout's polarity, lee2019 not), a dataset ("roster",
    whose exhaustion column is evidence on Burnout), and one entry of each kind a person adds and a claim, each
    with the ID its examples name (``specs/_entries.example_id``)."""
    from unittest import mock

    from latris.operations import datasets, evidence, outcomes, provenance, references
    from latris.operations.specs._entries import example_id

    references.add_reference("smith2020", "Hours and exhaustion", authors=["Smith, J"], year=2020, root=root)
    references.add_reference("lee2019", "Rosters", authors=["Lee, K"], year=2019, root=root)
    csv = root.parent / "roster.csv"
    csv.write_text("hours,exhaustion\n40,2\n55,4\n", encoding="utf-8")
    datasets.add_dataset(csv, name="roster", root=root)

    made: set[str] = set()
    real = provenance.new_id

    def first_by_example(kind: str) -> str:
        if kind in made:
            return real(kind)
        made.add(kind)
        return example_id(kind)

    with mock.patch.object(provenance, "new_id", first_by_example):
        evidence.add_evidence("Workload -> Burnout", "polarity", "smith2020", root=root)
        evidence.add_data_evidence("Burnout", "roster", column_names=["exhaustion"], root=root)
        for kind in ("assumption", "decision", "exclusion", "question", "challenge"):
            provenance.add_entry(kind, f"A {kind}.", rationale="Because.", target="Workload", root=root)
        provenance.record_signoff(target_id="Burnout", role="Reviewer", root=root)
        outcomes.add_prediction("Burnout falls.", "a year", root=root)


def _recipe(root: Path) -> None:
    """A recipe over the roster, with the name the data examples use: one step, which sorts it by hours,
    run once."""
    from latris.operations import recipes
    from latris.operations.specs.data import EXAMPLE_RECIPE
    from latris.repo.layout import ProjectPaths

    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True, exist_ok=True)
    (steps / "tidy.py").write_text(
        "def by_hours(table, *, ascending=True):\n    return table.sort_values('hours', ascending=ascending)\n\n\n"
        "def numbered(table):\n    table.insert(0, 'row', range(1, len(table) + 1))\n    return table\n\n\n"
        "def capped(table, *, most):\n    table['hours'] = table['hours'].clip(upper=most)\n"
        "    return table[table['row'] != 1]\n\n\n"
        "def numbered_and_capped(table, *, most):\n    return capped(numbered(table), most=most)\n",
        encoding="utf-8")
    # `capped` has a key and changes cells and drops a row, so `data view` has a change to give on both surfaces.
    recipes.create_recipe(EXAMPLE_RECIPE, datasets={"roster": "roster"}, outputs=["sorted", "capped"], root=root,
                          steps=[
        {"name": "sorted", "run": "steps/tidy.py:by_hours", "inputs": {"table": "roster"},
         "params": {"ascending": False}},
        {"name": "numbered", "run": "steps/tidy.py:numbered", "inputs": {"table": "roster"}},
        {"name": "capped", "run": "steps/tidy.py:capped", "inputs": {"table": "numbered"}, "params": {"most": 45},
         "key": ["row"]}])
    assert recipes.run(EXAMPLE_RECIPE, root=root)[0].succeeded  # a run to look at (`data view`)
    _grid_recipe(root)
    _shapes_recipe(root)
    _draft(root)


def _grid_recipe(root: Path) -> None:
    """A gridded dataset and a recipe whose one step warms it, run once: a grid to look at (`data grid`)."""
    import tempfile

    import numpy as np
    import xarray as xr

    from latris.operations import datasets, recipes
    from latris.operations.specs.data import EXAMPLE_GRID_RECIPE, EXAMPLE_GRID_STEP
    from latris.repo.layout import ProjectPaths

    field = xr.Dataset(
        {"tas": (("time", "lat", "lon"), 280.0 + np.arange(12.0).reshape(2, 2, 3), {"units": "K"})},
        coords={"time": np.array(["2001-01-01", "2001-01-02"], dtype="datetime64[ns]"),
                "lat": ("lat", [-10.0, 10.0], {"units": "degrees_north"}),
                "lon": ("lon", [0.0, 120.0, 240.0], {"units": "degrees_east"})},
        attrs={"Conventions": "CF-1.8"})
    with tempfile.TemporaryDirectory() as folder:
        field.to_netcdf(Path(folder) / "tas.nc", engine="h5netcdf")
        datasets.add_dataset(Path(folder) / "tas.nc", name="tas", root=root)
    (ProjectPaths(root).data_steps_dir / "warm.py").write_text(
        "def warmer(field, *, by=1.0):\n    out = field.copy()\n    out['tas'] = field['tas'] + by\n"
        "    return out\n", encoding="utf-8")
    recipes.create_recipe(EXAMPLE_GRID_RECIPE, datasets={"tas": "tas"}, outputs=[EXAMPLE_GRID_STEP], root=root,
                          steps=[{"name": EXAMPLE_GRID_STEP, "run": "steps/warm.py:warmer", "inputs": {"field": "tas"}}])
    assert recipes.run(EXAMPLE_GRID_RECIPE, root=root)[0].succeeded


def _shapes_recipe(root: Path) -> None:
    """A dataset of shapes and a recipe whose one step keeps the larger regions, run once: shapes to look at,
    with a change to give (`data shapes`)."""
    import tempfile

    import geopandas as gpd
    from shapely.geometry import box

    from latris.operations import datasets, recipes
    from latris.operations.specs.data import EXAMPLE_SHAPES_RECIPE, EXAMPLE_SHAPES_STEP
    from latris.repo.layout import ProjectPaths

    layer = gpd.GeoDataFrame({"id": ["north", "south", "east"], "population": [1200, 300, 40]},
                             geometry=[box(10.0, 50.0, 12.0, 52.0), box(10.0, 48.0, 12.0, 50.0),
                                       box(12.0, 48.0, 13.0, 52.0)], crs="EPSG:4326")
    with tempfile.TemporaryDirectory() as folder:
        layer.to_file(Path(folder) / "areas.geojson", driver="GeoJSON", engine="pyogrio")
        datasets.add_dataset(Path(folder) / "areas.geojson", name="areas", root=root)
    (ProjectPaths(root).data_steps_dir / "regions.py").write_text(
        "def larger(regions, *, least=0):\n    return regions[regions['population'] > least]\n", encoding="utf-8")
    recipes.create_recipe(EXAMPLE_SHAPES_RECIPE, datasets={"areas": "areas"}, outputs=[EXAMPLE_SHAPES_STEP],
                          root=root, steps=[{"name": EXAMPLE_SHAPES_STEP, "run": "steps/regions.py:larger",
                                             "inputs": {"regions": "areas"}, "params": {"least": 100}}])
    assert recipes.run(EXAMPLE_SHAPES_RECIPE, root=root)[0].succeeded


def _draft(root: Path) -> None:
    """A draft step of the recipe, with the ID the draft examples name (`data step keep`, `discard`)."""
    from unittest import mock

    from latris.operations import recipe_drafts
    from latris.operations.specs.data import EXAMPLE_DRAFT, EXAMPLE_RECIPE
    from latris.schema import new_id

    with mock.patch.object(recipe_drafts, "new_id", lambda kind: EXAMPLE_DRAFT if kind == "draft" else new_id(kind)):
        tried = recipe_drafts.try_step(EXAMPLE_RECIPE, "renumbered", run="steps/tidy.py:numbered",
                                       inputs={"table": "sorted"}, root=root)
    assert tried.draft.id == EXAMPLE_DRAFT and tried.draft.run.succeeded


def _mock_network(monkeypatch) -> None:
    """What OpenAlex and a source's site answer, for ``ref search``, ``ref import-doi`` and ``ref fetch``."""
    import httpx

    paper = {"title": "Why volunteers burn out", "publication_year": 2019, "doi": "https://doi.org/10.1234/vol.2019.1",
             "authorships": [{"author": {"display_name": "Kim Park"}}], "primary_location": {}}

    def get(url: str, **_kw: Any) -> httpx.Response:
        body = paper if "doi.org" in url else {"results": [paper]}
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))

    def safe_get(url: str, **_kw: Any) -> httpx.Response:
        return httpx.Response(200, text="Longer rosters, more exhaustion.", headers={"content-type": "text/plain"},
                              request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr("latris._net_guard.safe_get", safe_get)


def _formalisms(root: Path) -> None:
    """A little of each model type that has commands of its own, on factors of its own."""
    from latris.operations import ach, nodes

    for label in ("Logged hours", "Recruitment"):
        nodes.add_node(label, kind="variable", root=root)
    ach.set_element("Logged hours", "evidence_item", root=root)
    ach.set_element("Recruitment", "hypothesis", root=root)
    ach.set_rating("Logged hours", "Recruitment", "C", root=root)
    _mcda(root)
    _dt(root)
    _et(root)
    _argument(root)
    _bowtie(root)
    _ft(root)
    _toc(root)
    _markov(root)
    _eq(root)
    _completeness(root)
    _contract(root)


# ── mcda ─────────────────────────────────────────────────────────────────────────────────────────────


def _mcda(root: Path) -> None:
    """Two options scored on two criteria; a third factor ("Option East") with no element yet."""
    from latris.operations import mcda, nodes

    for label in ("Option North", "Option South", "Option East", "Criterion cost", "Criterion access"):
        nodes.add_node(label, kind="decision" if label.startswith("Option") else "variable", root=root)
    for label in ("Option North", "Option South"):
        mcda.set_element(label, "option", root=root)
    for label in ("Criterion cost", "Criterion access"):
        mcda.set_element(label, "criterion", root=root)
    mcda.set_criterion("Criterion cost", weight=2, direction="lower", root=root)
    mcda.set_criterion("Criterion access", weight=1, direction="higher", root=root)
    for option, cost, access in (("Option North", 30, 4), ("Option South", 50, 9)):
        mcda.set_score(option, "Criterion cost", cost, root=root)
        mcda.set_score(option, "Criterion access", access, root=root)


# ── dt ───────────────────────────────────────────────────────────────────────────────────────────────


def _dt(root: Path) -> None:
    """Launch (into an uncertain market) or wait; "Tree wait" has no node type yet."""
    from latris.operations import decision_tree as dt
    from latris.operations import edges, nodes

    ids = {label: nodes.add_node(label, kind="decision", root=root)[0].id
           for label in ("Tree launch", "Tree market", "Tree win", "Tree lose", "Tree wait")}
    for label, kind in (("Tree launch", "decision"), ("Tree market", "chance"), ("Tree win", "terminal"),
                        ("Tree lose", "terminal")):
        dt.set_element(label, kind, root=root)
    for src, dst in (("Tree launch", "Tree market"), ("Tree market", "Tree win"), ("Tree market", "Tree lose")):
        edges.add_edge(ids[src], ids[dst], kind="conditional", root=root)
    dt.set_branch("Tree market -> Tree win", probability=0.6, root=root)
    dt.set_branch("Tree market -> Tree lose", probability=0.4, root=root)
    dt.set_payoff("Tree win", 100, root=root)
    dt.set_payoff("Tree lose", -50, root=root)
    # Ranges on both payoffs, correlated: the range group's examples run on the type that correlates them.
    from latris.operations import ranges

    ranges.set_range("decision_tree", "Tree win", "normal", {"mean": 100, "sd": 10}, root=root)
    ranges.set_range("decision_tree", "Tree lose", "normal", {"mean": -50, "sd": 10}, root=root)
    ranges.set_correlation("decision_tree", "Tree win", "Tree lose", 0.3, root=root)


# ── et ───────────────────────────────────────────────────────────────────────────────────────────────


def _et(root: Path) -> None:
    """A leak, whether it is detected and whether it ignites; "ET explosion" has no element yet."""
    from latris.operations import event_tree as et
    from latris.operations import nodes

    for label in ("ET leak", "ET detected", "ET ignition", "ET safe", "ET fire", "ET explosion"):
        nodes.add_node(label, kind="event", root=root)
    et.set_element("ET leak", "initiating_event", root=root)
    for label in ("ET detected", "ET ignition"):
        et.set_element(label, "functional_event", root=root)
    for label in ("ET safe", "ET fire"):
        et.set_element(label, "end_state", root=root)
    et.set_order(["ET detected", "ET ignition"], root=root)
    et.set_sequence("ET safe", [("ET detected", "yes")], root=root)
    et.set_sequence("ET safe", [("ET detected", "no"), ("ET ignition", "no")], root=root)
    et.set_sequence("ET fire", [("ET detected", "no"), ("ET ignition", "yes")], root=root)
    et.set_probability("ET detected", 0.9, root=root)
    et.set_probability("ET ignition", 0.1, root=root)
    et.set_frequency("ET leak", 0.01, root=root)


def _argument(root: Path) -> None:
    """An argument map: a conclusion, one premise for it, and a factor not yet in the map."""
    from latris.operations import argument_map as am
    from latris.operations import edges, nodes

    for label in ("Keep the rota", "Volunteers can cope", "Rota is fair"):
        nodes.add_node(label, kind="concept", root=root)
    am.set_element("Keep the rota", "conclusion", root=root)
    am.set_element("Volunteers can cope", "claim", root=root)
    edges.add_edge("Volunteers can cope", "Keep the rota", kind="support", root=root)


def _bowtie(root: Path) -> None:
    """A bow-tie: a threat, through a barrier, to the top event, and on to a consequence."""
    from latris.operations import bow_tie as bt
    from latris.operations import edges, nodes

    line = ("Inflow left on", "High-level alarm", "Tank overflows", "Spill")
    for label, element in zip(line, ("threat", "barrier", "top_event", "consequence"), strict=True):
        nodes.add_node(label, kind="event", root=root)
        bt.set_element(label, element, root=root)
    for a, b in zip(line, line[1:], strict=False):
        edges.add_edge(a, b, kind="causal", root=root)


def _ft(root: Path) -> None:
    """A fault tree: a top event with two basic events under an OR gate, one with a probability."""
    from latris.operations import edges, nodes
    from latris.operations import fault_tree as ft

    for label, event in (("Pump fails", "top_event"), ("Seal leaks", "basic_event"),
                         ("Motor burns out", "basic_event")):
        nodes.add_node(label, kind="event", root=root)
        ft.set_event(label, event, root=root)
        if event == "basic_event":
            edges.add_edge(label, "Pump fails", kind="logical", root=root)
    ft.set_gate("Pump fails", "or", root=root)
    ft.set_probability("Motor burns out", 0.01, root=root)


def _toc(root: Path) -> None:
    """toc: an activity leading to an impact, a prior and two tests on the link, and attendance data."""
    from latris.operations import edges, nodes, toc
    from latris.operations import process_tracing as pt
    from latris.operations.datasets import add_dataset

    for label, level in (("Mentoring", "activity"), ("Attendance", "impact")):
        nodes.add_node(label, kind="variable", root=root)
        toc.set_level(label, level, root=root)
    edges.add_edge("Mentoring", "Attendance", kind="causal", root=root)
    pt.set_prior("Mentoring -> Attendance", 0.5, root=root)
    pt.set_test("Mentoring -> Attendance", "mentor credited", p_if_true=0.8, p_if_false=0.3, root=root)
    csv = root.parent / "attendance.csv"
    values = [80, 81, 80, 82, 81, 86, 87, 88, 88, 90, 91, 90]
    csv.write_text("month,Attendance\n" + "".join(f"{i + 1},{v}\n" for i, v in enumerate(values)), encoding="utf-8")
    add_dataset(csv, name="attendance", root=root)


def _markov(root: Path) -> None:
    """markov: Well → Ill → Dead with values, a hazard, a start, and follow-up data to fit survival to."""
    from latris.operations import edges, markov, nodes
    from latris.operations.datasets import add_dataset

    for label in ("Well", "Ill", "Dead"):
        nodes.add_node(label, kind="state", root=root)
        markov.set_element(label, "state", root=root)
    for link in (("Well", "Ill"), ("Ill", "Dead")):
        edges.add_edge(*link, kind="causal", root=root)
    markov.set_transition("Well -> Ill", 0.1, root=root)
    markov.set_hazard("Ill -> Dead", "exponential", 0.2, root=root)
    markov.set_reward("Well", cost=50, utility=0.95, root=root)
    markov.set_start("Well", 1, root=root)
    csv = root.parent / "followup.csv"
    rows = [(0.5, 1), (1.2, 1), (2.0, 0), (2.5, 1), (3.1, 1), (4.0, 0), (4.4, 1), (5.0, 0), (6.2, 1), (7.0, 0)]
    csv.write_text("years,ill\n" + "".join(f"{t},{e}\n" for t, e in rows), encoding="utf-8")
    add_dataset(csv, name="followup", root=root)


def _eq(root: Path) -> None:
    """eq: area = width × depth, and a scenario that makes it shallow."""
    from latris.operations import equation_model as eq
    from latris.operations import nodes

    for label in ("Depth", "Width", "Area"):
        nodes.add_node(label, kind="variable", root=root)
    eq.set_value("Depth", 1.2, "m", role="input", root=root)
    eq.set_value("Width", 8, "m", role="parameter", root=root)
    eq.set_formula("Area", "width * depth", "m**2", role="computed", root=root)
    eq.set_scenario("Shallow", ["Depth=0.5 m"], root=root)


def _thresholds(root: Path) -> None:
    """threshold: two decision thresholds on Burnout, with the IDs the examples name (one read, one removed)."""
    from unittest import mock

    from latris.operations import thresholds
    from latris.operations.specs.threshold import EXAMPLE_REMOVED, EXAMPLE_THRESHOLD

    for threshold_id, value in ((EXAMPLE_THRESHOLD, 3), (EXAMPLE_REMOVED, 9)):
        with mock.patch.object(thresholds, "new_id", lambda kind, _id=threshold_id: _id):
            thresholds.add_threshold("Burnout", "below", value, description="A line the board set.", root=root)


def _bindings(root: Path) -> None:
    """data binding: Burnout bound to a column of the recipe's `capped` output, with the ID the examples name."""
    from unittest import mock

    from latris.operations import bindings
    from latris.operations.specs._data_bindings import EXAMPLE_BINDING
    from latris.operations.specs.data import EXAMPLE_KEYED_STEP, EXAMPLE_RECIPE

    with mock.patch.object(bindings, "new_id", lambda _kind: EXAMPLE_BINDING):
        bindings.bind("Burnout", f"{EXAMPLE_RECIPE}/{EXAMPLE_KEYED_STEP}", "hours", root=root)


def _tests(root: Path) -> None:
    """test: two direction tests on the loop, with the IDs the examples name; the second expects the wrong
    direction and has run, so it failed."""
    from unittest import mock

    from latris.operations import model_tests
    from latris.operations.specs.test import EXAMPLE_FAILED, EXAMPLE_TEST

    for test_id, expect in ((EXAMPLE_TEST, "increases"), (EXAMPLE_FAILED, "decreases")):
        with mock.patch.object(model_tests, "new_id", lambda kind, _id=test_id: _id):
            model_tests.add_test("direction", None, observe={"target": "Burnout"},
                                 changes=[{"target": "Workload", "by": "+"}], expect=expect,
                                 rationale="More hours, more burnout.", root=root)
    model_tests.run_tests([EXAMPLE_FAILED], root=root)


def _contract(root: Path) -> None:
    """contract: the contract drafted for the first model type that has one (the system dynamics model here)."""
    from latris.operations import contract
    from latris.operations.specs.contract import example_type

    contract.init(example_type(), root=root)


def _completeness(root: Path) -> None:
    """completeness: one open missing-variable record, with the ID the examples name."""
    from latris.operations.completeness import save_report
    from latris.operations.specs.completeness import EXAMPLE_MISSING, example_type
    from latris.schema import CompletenessReport, MissingVariable

    record = MissingVariable(id=EXAMPLE_MISSING, name="Funding", rationale="Grants pay for coordinators.",
                             severity="required", confidence="high")
    save_report(CompletenessReport(model_type=example_type(), entries=[record]), subject="Completeness record",
                root=root)


def _bn(root: Path) -> None:
    from latris.operations import bn, bn_scenarios
    from latris.operations import edges as edge_ops
    from latris.operations import nodes as node_ops
    from latris.operations.project import update_selected_models

    update_selected_models(["cld", "sd", "bn", "dag"], root=root)
    ids = {label: node_ops.add_node(label, kind="variable", root=root)[0].id for label in ("Rain", "Wet", "Season", "Flood")}
    for child in ("Wet", "Flood"):
        edge_ops.add_edge(ids["Rain"], ids[child], kind="causal", root=root)
    for label in ("Rain", "Wet", "Flood"):
        bn.set_state_space(label, ["yes", "no"], root=root)
    bn.set_cpt("Rain", [], [0.2, 0.8], root=root)
    bn.set_cpt("Wet", ["Rain"], [0.9, 0.1, 0.1, 0.9], root=root)
    bn_scenarios.set_scenario("Wet week", observe=["Rain=yes"], root=root)
    from latris.operations.datasets import add_dataset

    csv = root.parent / "weather.csv"
    rows = [("yes", "yes", "no")] * 6 + [("yes", "no", "yes")] + [("no", "no", "no")] * 10 + [("no", "yes", "no")] * 2
    csv.write_text("Rain,Wet,Flood\n" + "".join(f"{r},{w},{f}\n" for r, w, f in rows), encoding="utf-8")
    add_dataset(csv, name="weather", root=root)


def _sd(root: Path) -> None:
    from latris.operations import edges as edge_ops
    from latris.operations import nodes as node_ops
    from latris.operations import sd
    from latris.operations.project import update_selected_models

    update_selected_models(["cld", "sd"], root=root)
    ids = {label: node_ops.add_node(label, kind="variable", root=root)[0].id
           for label in ("Water", "Drain", "Drain rate", "Outside")}
    for src, dst in (("Water", "Drain"), ("Drain", "Outside"), ("Drain rate", "Drain")):
        edge_ops.add_edge(ids[src], ids[dst], kind="flow" if src != "Drain rate" else "causal", root=root)
    for label, role in (("Water", "stock"), ("Drain", "flow"), ("Drain rate", "constant"),
                        ("Outside", "source_sink")):
        sd.set_role(label, role, root=root)
    sd.set_initial_value("Water", 100, "liter", root=root)
    sd.set_constant("Drain rate", 0.1, "1/year", root=root)
    sd.set_equation("Drain", "water * drain_rate", "liter/year", root=root)
    sd.set_settings(time_units="year", final_time=10, dt=0.5, root=root)
    from latris.operations.datasets import add_dataset
    from latris.operations.ranges import set_range
    from latris.operations.sd_scenarios import set_scenario

    set_scenario("Slow", ["Drain rate=0.05"], root=root)
    set_range("sd", "Drain rate", "uniform", {"min": 0.05, "max": 0.15}, root=root)
    csv = root.parent / "levels.csv"
    csv.write_text("year,Water\n" + "".join(f"{t},{100 * 0.88 ** t:.3f}\n" for t in range(0, 10, 2)), encoding="utf-8")
    add_dataset(csv, name="levels", root=root)


# The operations that are commands only, and why: everything else has a route too. It only grows by a
# decision (CLAUDE.md → "What an agent decides alone"), and an entry leaves when its route is added.
NO_ROUTE = {
    "data.remote.set": "it names a folder or URL the machine will reach; whether a server does that for its callers is #403",
    "data.push": "the machine writes objects to a place the remote names; over the API that is #403's question",
    "data.pull": "the machine reads objects from a place the remote names; over the API that is #403's question",
    "data.step.try": "runs the project's own step code, as data.run does (and, as for it, a host's runner is "
                     "the one way a server tries a step)",
    "data.step.keep": "it goes with trying one: a server has the route that keeps a draft only when its host "
                      "supplies a runner (server/recipe_runner.py), and that route calls this operation",
    "data.step.combine": "runs the project's own step code, as data.step.try does (and, as for it, a host's "
                         "runner is the one way a server combines steps: server/recipe_runner.py)",
    "data.run": "runs the project's own step code, which is the command line's; a server has a route that runs "
                "a recipe only when its host supplies a runner, and that route hands the run to it "
                "(docs/engineering/DATA.md → \"Where it runs\")",
}

CASES = [(name, i) for name, op in sorted(OPERATIONS.items()) if op.route is not None
         for i in range(len(op.example_inputs()))]
COMMAND_ONLY_CASES = [(name, i) for name, op in sorted(OPERATIONS.items()) if op.route is None
                      for i in range(len(op.example_inputs()))]


@pytest.fixture
def two_copies(built_once, tmp_path: Path, monkeypatch, request) -> tuple[Path, Path]:
    import shutil

    root = built_once(_fixture)
    other = tmp_path / "route-copy" / root.name  # the same folder name: a build spec names the folder it was made in
    shutil.copytree(root, other)
    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    _mock_ai(root)
    if request.node.callspec.params["name"].startswith("ref."):
        _mock_network(monkeypatch)
    if request.node.callspec.params["name"].startswith("sync."):
        _sync_world(tmp_path, monkeypatch)
    if request.node.callspec.params["name"].startswith("ai."):
        for copy in (root, other):
            _ai_examples(copy, monkeypatch)
    return root, other


def _mock_ai(root: Path) -> None:
    """What the mocked AI answers: prose for an interpretation section, an explanation, suggested variables,
    assumptions about Workload, and a new link from Workload to Drain."""
    from latris.ai.adapters import MockAdapter
    from latris.ai.adapters.base import ChatResult
    from latris.ai.prompts import get
    from latris.ai.proposals import (
        AssumptionsProposal,
        CompletenessGateResult,
        InterpretProseResult,
        NewConnectionsProposal,
        ProposedStep,
    )
    from latris.ai.proposals._shared import DraftAssumption
    from latris.ai.proposals.model import EdgeProposal
    from latris.operations.nodes import get_node

    workload, drain = get_node("Workload", root=root).id, get_node("Drain", root=root).id
    answers = [
        InterpretProseResult(prose="Mock prose."),
        get("ExplainThisElement").response_model(explanation="Workload drives burnout."),  # type: ignore[misc]
        get("SuggestVariables").response_model(),  # type: ignore[misc]
        AssumptionsProposal(target_id=workload, assumptions=[DraftAssumption(statement="Hours are logged.")]),
        NewConnectionsProposal(proposals=[EdgeProposal(from_id=workload, to_id=drain, rationale="Mock.")]),
        CompletenessGateResult(coverage_ratio=1.0),
        ProposedStep(template="sort_rows", settings=["by=[team]"], inputs=["table=roster"], rationale="Mock."),
    ]
    MockAdapter.reset_shared()
    for parsed in answers:
        MockAdapter.shared().register_default(
            response_cls=type(parsed), result=ChatResult(parsed=parsed, raw=parsed.model_dump_json(), model_id="mock"))


def _ai_examples(root: Path, monkeypatch) -> None:
    """What the ai examples act on, with the same IDs in each copy: a pending proposal and a chain whose
    first step waits (``operations/specs/ai.py``)."""
    import itertools

    from latris.ai import interactions
    from latris.operations import ai_calls, ai_chains
    from latris.operations.specs.ai import EXAMPLE_CHAIN, EXAMPLE_PENDING

    first = {"interaction": [EXAMPLE_PENDING], "chain": [EXAMPLE_CHAIN]}
    counter = itertools.count(10)

    def new_id(kind: str) -> str:
        return first[kind].pop() if first.get(kind) else f"{kind}_{next(counter):026d}"

    with monkeypatch.context() as m:
        m.setattr(interactions, "new_id", new_id)
        m.setattr("latris.schema.new_id", new_id)
        ai_calls.call("GenerateAssumptions", {"target_id": "Workload"}, root=root)
        ai_chains.start("find-connections", {}, root=root)


@pytest.mark.parametrize(("name", "i"), CASES, ids=[f"{n}[{i}]" for n, i in CASES])
def test_the_cli_and_the_route_give_the_same_json(name: str, i: int, two_copies, monkeypatch) -> None:
    op = OPERATIONS[name]
    inputs = dict(op.example_inputs()[i])
    cli_root, route_root = two_copies

    monkeypatch.chdir(cli_root)
    result = runner.invoke(cli_app, ["--json", *argv(op, inputs)])
    assert result.output.strip(), (result.exception, result.output)
    cli = json.loads(result.output)
    assert "error" not in cli, cli
    if op.route is None:  # the command line's alone (NO_ROUTE): its JSON is still what its output model describes
        assert name in NO_ROUTE
        assert _as_declared(op, cli) == [], "the command's JSON isn't what its output model describes"
        return

    method, path = op.route
    url = path.format(**{p: inputs[p] for p in op.path_params})
    rest = {k: v for k, v in inputs.items() if k not in op.path_params}
    client = TestClient(create_app(project_root=route_root))
    resp = client.request(method, url, params=rest if method == "GET" else None,
                          json=rest if method != "GET" and rest else None)
    assert resp.status_code == 200, resp.text
    route = resp.json()

    expected = cli if op.mutates else cli["result"]
    assert _blank(route) == _blank(expected), _differences(_blank(route), _blank(expected))
    assert _as_declared(op, route) == [], "the route's JSON isn't what its output model describes"


def _as_declared(op, payload: Any) -> list[str]:
    """Where ``payload`` and the same payload read into the operation's declared output (the route's
    response model, which the API description and typed clients are generated from) and written back
    differ: a field the model drops or adds, or a value it reads as another type."""
    from pydantic import TypeAdapter

    from latris.server.routes._envelope import Result

    if op.output is Any:
        return []
    adapter = TypeAdapter(Result[op.output] if op.mutates else op.output)
    back = adapter.dump_python(adapter.validate_python(payload), mode="json")
    return _differences(back, payload)


def _differences(a: Any, b: Any, at: str = "") -> list[str]:
    """Where the route's JSON (a) and the CLI's (b) differ, as paths."""
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b)) for d in _differences(a.get(k), b.get(k), f"{at}.{k}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b, strict=True)) for d in _differences(x, y, f"{at}[{i}]")]
    return [] if a == b else [f"{at}: route {str(a)[:60]!r} ≠ cli {str(b)[:60]!r}"]


def test_every_operation_has_a_command_a_route_and_an_example() -> None:
    """The parity above covers every operation: none is on one surface only but the ones ``NO_ROUTE``
    lists with why, and each has an example."""
    assert sorted(n for n, op in OPERATIONS.items() if op.route is None) == sorted(NO_ROUTE)
    assert [n for n, op in OPERATIONS.items() if not op.example_inputs()] == []


@pytest.mark.parametrize(("name", "i"), COMMAND_ONLY_CASES, ids=[f"{n}[{i}]" for n, i in COMMAND_ONLY_CASES])
def test_a_command_with_no_route_runs_its_example_and_has_no_route(name: str, i: int, two_copies, monkeypatch) -> None:
    """A command-only operation still gives its declared output as JSON, and the server offers no route
    built from it."""
    op = OPERATIONS[name]
    cli_root, route_root = two_copies
    monkeypatch.chdir(cli_root)
    result = runner.invoke(cli_app, ["--json", *argv(op, dict(op.example_inputs()[i]))])
    assert result.output.strip(), (result.exception, result.output)
    cli = json.loads(result.output)
    assert "error" not in cli, cli
    assert _as_declared(op, cli if op.mutates else cli["result"]) == []
    described = TestClient(create_app(project_root=route_root)).get("/openapi.json").json()
    assert _routes_for(described, op) == [], name


def _routes_for(described: dict, op) -> list[str]:
    """The routes a server offers for a command-only operation: none, if it is one. Looked for three ways,
    since a route can be built from the operation or written by hand: a route that says it is the
    operation (every built one does), a path spelt as the command, and any way of changing something at
    the path of the thing the command acts on (``data remote set`` acts on ``/api/data/remote``, which
    may be read and nothing else)."""
    words = list(op.cli)
    spelt = "/api/" + "/".join(words)
    acted_on = "/api/" + "/".join(words[:-1]) if len(words) > 2 else None
    found = []
    for path, methods in described["paths"].items():
        for method, route in methods.items():
            if not isinstance(route, dict):
                continue
            where = path.rstrip("/")
            if (
                route.get("x-latris-operation") == op.name
                or where == spelt
                or (where == acted_on and method.lower() not in ("get", "head", "options"))
            ):
                found.append(f"{method.upper()} {path}")
    return found


def test_the_look_for_a_command_only_operations_route_finds_one() -> None:
    """The guard above is only as good as what it would catch: a route built from the operation, one
    spelt as the command, and one that changes the thing the command acts on. Reading it is not a route
    for the command."""
    op = OPERATIONS["data.remote.set"]

    def api(path: str, method: str, **extra: object) -> dict:
        return {"paths": {path: {method: {"summary": "x", **extra}}}}

    assert _routes_for(api("/api/anything", "post", **{"x-latris-operation": "data.remote.set"}), op)
    assert _routes_for(api("/api/data/remote/set", "post"), op)
    assert _routes_for(api("/api/data/remote", "put"), op) == ["PUT /api/data/remote"]
    assert _routes_for(api("/api/data/remote", "post"), op)
    assert _routes_for(api("/api/data/remote/", "patch"), op)
    assert _routes_for(api("/api/data/remote", "get"), op) == []
    assert _routes_for(api("/api/data", "post"), op) == []  # adding a dataset is another command's
    push = OPERATIONS["data.push"]
    assert _routes_for(api("/api/data/push", "post"), push) and _routes_for(api("/api/data", "post"), push) == []


def test_every_operation_has_a_place() -> None:
    assert [n for n, op in OPERATIONS.items() if not is_place(op.step)] == []


def test_operation_names_follow_their_commands() -> None:
    """``group.verb`` is ``latris group verb``: one name for the operation everywhere."""
    assert [n for n, op in OPERATIONS.items() if n.replace(".", " ") != " ".join(op.cli)] == []


# The commands that aren't operations, and why: nothing else may be hand-written (#155). It only shrinks.
_SHORTCUTS = ("explain", "challenge", "draft", "attack", "find-counter-pathway", "scope-check", "find-connections",
              "suggest-citations", "peer-review", "research-gaps", "steelman", "project-view")
NOT_OPERATIONS = {
    "init": "creates a folder on this machine",
    "doctor": "checks this machine's git",
    "capabilities": "the installed package's manifest, outside any project; agents read its JSON as it is",
    "foundations": "the installed package's registry, outside any project",
    "docs": "the installed package's docs, outside any project",
    "ai key set": "a key never travels through a route or JSON",
    "ai key list": "a key never travels through a route or JSON",
    "ai key unset": "a key never travels through a route or JSON",
    **{f"ai call {s}": "a short name for `ai call run`" for s in _SHORTCUTS},
    "export md": "writes a document, not a result; GET /api/export/markdown serves it",
    "export dot": "writes a document, not a result; GET /api/export/dot serves it",
    "data add": "reads a file on the caller's machine; the app uploads one (POST /api/datasets/upload)",
    **{f"sync {v}": "signs in, or moves the project to or from the shared copy with credentials"
       for v in ("login", "share", "clone", "push", "pull", "fetch", "link")},
    **{f"version {v}": "pushes to or fetches from the shared copy with credentials"
       for v in ("publish", "get-latest", "add", "reconcile")},
    "replicate check": "builds the textbook models into folders on this machine",
    "replicate build": "builds a textbook model into a folder on this machine",
}


def _commands() -> list[str]:
    from typer.main import get_command

    found: list[str] = []

    def walk(cmd: Any, path: list[str]) -> None:
        subs = getattr(cmd, "commands", None)
        if subs:
            for name, sub in subs.items():
                walk(sub, [*path, name])
        else:
            found.append(" ".join(path))

    walk(get_command(cli_app), [])
    return found


def test_every_command_is_an_operation_or_says_why_not() -> None:
    from_specs = {" ".join(op.cli) for op in OPERATIONS.values()}
    commands = set(_commands())
    assert sorted(commands - from_specs - set(NOT_OPERATIONS)) == [], "build it from an operation spec"
    assert sorted(set(NOT_OPERATIONS) - (commands - from_specs)) == [], "gone or ported: take it off NOT_OPERATIONS"


# What cli/ and server/ still import that is private to operations, as (file, module, name). It only shrinks:
# a group ported to specs takes its entries off (#155).
PRIVATE_IMPORTS_LEFT: set[tuple[str, str, str]] = set()


def _private_imports() -> set[tuple[str, str, str]]:
    import ast

    src = Path(__file__).resolve().parents[1] / "src" / "latris"
    found = set()
    for surface in ("cli", "server"):
        for path in (src / surface).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not (isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("latris.operations")):
                    continue
                private_module = any(p.startswith("_") and p != "__init__" for p in node.module.split("."))
                for alias in node.names:
                    if private_module or alias.name.startswith("_"):
                        found.add((str(path.relative_to(src)), node.module, alias.name))
    return found


def test_no_new_private_imports_from_the_surfaces() -> None:
    """The CLI and the routes call operations through their public names (#155): a private name they reach
    for is logic that belongs in an operation."""
    found = _private_imports()
    assert found - PRIVATE_IMPORTS_LEFT == set(), "new private imports from cli/ or server/"
    assert PRIVATE_IMPORTS_LEFT - found == set(), "gone: take them off PRIVATE_IMPORTS_LEFT"


def test_every_api_schema_has_a_name_of_its_own() -> None:
    """Two models with one name come out of the OpenAPI document under their module paths
    (``latris__operations__specs__sd__Removed``), which is what the app's generated types are called by.
    Name each one for what it is (``SdRemoved``) so the names stay readable and stable."""
    from latris.server.app import create_app

    names = create_app(project_root=None).openapi()["components"]["schemas"]
    assert sorted(n for n in names if n.startswith("latris__")) == []


def test_a_persons_check_has_one_option_name() -> None:
    """A person's check is ``--checked`` on every command (#445): no operation also names it
    ``--verified`` (or ``--unverified``), the second name it once had. ``--verified-by`` (who built a
    model) is another option."""
    from latris.operations.spec import cli_form

    second_names = []
    for op in OPERATIONS.values():
        for field_name, info in op.inputs.model_fields.items():
            for decl in cli_form(info).get("flags", []):
                names = [n.strip() for n in decl.split("/")]
                if any(n in ("--verified", "--unverified") for n in names):
                    second_names.append(f"{op.name}.{field_name}: {decl}")
    assert second_names == [], second_names
