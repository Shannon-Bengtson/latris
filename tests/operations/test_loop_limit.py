"""Listing feedback loops stops at a limit (latris#193).

The number of elementary circuits grows exponentially with how densely a map is linked: twelve factors each
linked to every other have tens of millions. Everything that lists loops stops at
``graph_analysis.MAX_LOOPS`` and says so; the structure check, which only needs to know that one exists,
doesn't list them at all. Each path is held to a time bound on such a map.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from latris.operations import graph_analysis as ga
from latris.repo.layout import ProjectPaths

N = 12  # factors, each linked to every other: 12 · 11 links, and more than 4e7 loops
SECONDS = 20.0  # what any one path may take; unlimited listing of this map runs for hours


@dataclass(frozen=True)
class E:
    id: str
    from_id: str
    to_id: str
    kind: str = "causal"


def _complete(n: int) -> list[E]:
    return [E(f"e{a}_{b}", f"n{a:02d}", f"n{b:02d}") for a in range(n) for b in range(n) if a != b]


def test_find_loops_stops_at_the_limit_and_says_there_are_more():
    loops, more = ga.find_loops(_complete(N), limit=50)
    assert len(loops) == 50 and more
    assert len({frozenset(loop.edge_ids) for loop in loops}) == 50  # fifty different loops
    assert ga.find_loops(_complete(N), limit=50)[0] == loops  # the same ones each time


def test_find_loops_below_the_limit_is_every_loop():
    edges = _complete(4)  # 6 two-cycles + 8 three-cycles + 6 four-cycles
    loops, more = ga.find_loops(edges, limit=20)
    assert len(loops) == 20 and not more
    assert loops == ga.find_all_loops(edges)
    loops, more = ga.find_loops(edges, limit=19)
    assert len(loops) == 19 and more


def test_find_all_loops_refuses_beyond_its_limit():
    with pytest.raises(ga.TooManyLoops, match="more than 19"):
        ga.find_all_loops(_complete(4), max_loops=19)
    assert len(ga.find_all_loops(_complete(4), max_loops=20)) == 20


def test_has_loop():
    assert not ga.has_loop([])
    assert not ga.has_loop([E("e1", "a", "b"), E("e2", "b", "c"), E("e3", "a", "c")])
    assert ga.has_loop([E("e1", "a", "a")])
    assert ga.has_loop([E("e1", "a", "b"), E("e2", "b", "c"), E("e3", "c", "a")])
    assert ga.has_loop(_complete(N))


def test_loop_count_reads_as_a_lower_bound_when_listing_stopped():
    assert ga.loop_count(12, False) == "12"
    assert ga.loop_count(1000, True) == "more than 1000"


# ── a densely linked project, through each path that lists loops ─────────────


@pytest.fixture(scope="module")
def dense(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from latris.operations.batch import batch
    from latris.operations.edges import add_edge
    from latris.operations.init import init_project
    from latris.operations.nodes import add_node
    from latris.operations.project import select_model_types
    from tests.conftest import build_with_template_identity

    def build() -> Path:
        root = tmp_path_factory.mktemp("dense") / "proj"
        init_project(root, statement="What keeps this going?")
        select_model_types(["cld"], root=root)
        with batch(root, subject="A densely linked map"):
            ids = [add_node(f"Factor {i:02d}", kind="variable", root=root)[0].id for i in range(N)]
            for a in ids:
                for b in ids:
                    if a != b:
                        add_edge(a, b, kind="causal", root=root)
        return root

    return build_with_template_identity(build)


def _timed(what: str, call):  # noqa: ANN001, ANN202
    start = time.perf_counter()
    out = call()
    took = time.perf_counter() - start
    assert took < SECONDS, f"{what} took {took:.1f}s on a densely linked map"
    return out


pytestmark = pytest.mark.xdist_group("loop-limit")


def test_analyse_loops_stops_and_says_so(dense: Path, monkeypatch: pytest.MonkeyPatch):
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.operations.analysis import analyse_loops, analyse_loops_listed

    loops, more = _timed("analyse loops", lambda: analyse_loops_listed(dense))
    assert len(loops) == ga.MAX_LOOPS and more
    assert analyse_loops(dense) == loops
    monkeypatch.chdir(dense)
    done = _timed("latris analyse loops", lambda: CliRunner().invoke(app, ["analyse", "loops"]))
    assert done.exit_code == 0, done.output
    assert f"Stopped at {ga.MAX_LOOPS} loops: the map has more." in " ".join(done.output.split())


def test_the_route_says_there_are_more(dense: Path):
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    with TestClient(create_app(project_root=dense)) as client:
        body = _timed("GET /api/analysis/loops", lambda: client.get("/api/analysis/loops")).json()
    assert body["count"] == ga.MAX_LOOPS and body["more"] is True and len(body["loops"]) == ga.MAX_LOOPS


def test_the_structure_check_needs_one_loop_not_all(dense: Path):
    from latris.operations.checks.structure import structure

    out = _timed("check structure", lambda: structure("cld", root=dense))
    assert "no_loops" not in {g.kind for g in out.gaps}


def test_the_report_and_its_claims(dense: Path):
    from latris.exporters import markdown
    from latris.operations.interpret import extract_claims
    from latris.operations.interpret_registry import INTERPRET_SECTION_REGISTRY

    report = _timed("export md", lambda: markdown.render(ProjectPaths(dense), ai=False))
    assert f"The map has more than {ga.MAX_LOOPS} loops: only the first {ga.MAX_LOOPS} found are read here." in report
    claims = [c for section in INTERPRET_SECTION_REGISTRY
              for c in _timed(f"claims for {section}", lambda s=section: extract_claims(s, "cld", root=dense))]
    assert any(c.startswith(f"More than {ga.MAX_LOOPS} feedback loops") for c in claims)
    assert not any("feedback mechanism(s)" in c for c in claims)  # not counted over part of the loops


def test_the_prompts_that_describe_the_loops(dense: Path):
    from latris.ai.context._shared import _cld_loop_guidance
    from latris.ai.context.configure import _build_recommend_approach
    from latris.repo.yaml_io import load_model
    from latris.schema import ProjectFoundation, Substrate

    paths = ProjectPaths(dense)
    foundation = load_model(ProjectFoundation, paths.project_yaml)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    guidance = _timed("loop guidance", lambda: _cld_loop_guidance(foundation, substrate, paths))
    assert f"more than {ga.MAX_LOOPS} feedback loop(s)" in guidance
    pack = _timed("recommend approach", lambda: _build_recommend_approach(paths, {}))
    assert f"more than {ga.MAX_LOOPS} feedback loop(s)" in pack.user
