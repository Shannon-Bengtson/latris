"""A densely linked map has more feedback loops than can be listed: every path that reads loops stops at the cap
and says so, or asks only whether there is one, and finishes quickly (#193)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from latris.operations import edges as edge_ops
from latris.operations import graph_analysis as ga
from latris.operations import nodes as node_ops
from latris.operations.batch import batch
from latris.operations.init import init_project
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import ProjectFoundation

N = 12  # every factor linked to every other: about 1e8 elementary loops, far too many to list
BOUND = 20.0  # seconds per path, generous for a slow CI machine; listing every loop would take hours


def _dense(base: Path) -> Path:
    root = base / "dense"
    init_project(root, statement="What drives what?")
    paths = ProjectPaths(root)
    foundation = load_model(ProjectFoundation, paths.project_yaml)
    foundation.selected_model_types = ["cld"]
    with batch(root, subject="A densely linked map"):
        dump_model(foundation, paths.project_yaml)
        ids = [node_ops.add_node(f"F{i}", kind="variable", root=root)[0].id for i in range(N)]
        for i, a in enumerate(ids):
            for j, b in enumerate(ids):
                if i != j:
                    edge_ops.add_edge(a, b, kind="causal", root=root)
    return root


@pytest.fixture
def dense(built_once, monkeypatch):
    root = built_once(_dense)
    monkeypatch.chdir(root)
    return root


def _quick(f, *args, **kwargs):
    start = time.perf_counter()
    out = f(*args, **kwargs)
    assert time.perf_counter() - start < BOUND, f"{f.__name__} took too long"
    return out


def test_find_loops_stops_at_the_cap_and_says_so():
    class E:
        def __init__(self, a, b):
            self.from_id, self.to_id, self.id = a, b, f"{a}{b}"

    edges = [E(f"n{i}", f"n{j}") for i in range(N) for j in range(N) if i != j]
    loops = _quick(ga.find_loops, edges, cap=50)
    assert len(loops) == 50 and not loops.complete and loops.count_text() == "more than 50"
    assert ga.has_loop(edges) and not ga.has_loop([E("a", "b"), E("b", "c"), E("a", "c")])
    assert ga.has_loop([E("a", "a")])
    small = ga.find_loops([E("a", "b"), E("b", "a")])
    assert len(small) == 1 and small.complete and small.count_text() == "1"
    with pytest.raises(ga.TooManyLoops, match="more than 50"):
        ga.find_all_loops(edges, max_loops=50)


def test_every_path_that_reads_loops_finishes(dense):
    from typer.testing import CliRunner

    from latris.ai.context._shared import _cld_loop_guidance
    from latris.cli.app import app
    from latris.exporters.mermaid import loop_legend
    from latris.operations import interpret
    from latris.operations.analysis import analyse_loops
    from latris.operations.checks.structure import structure
    from latris.schema import Substrate

    paths = ProjectPaths(dense)
    loops = _quick(analyse_loops, root=dense)
    assert len(loops) == ga.LOOP_CAP and not loops.complete

    out = _quick(CliRunner().invoke, app, ["--json", "analyse", "loops"])
    assert out.exit_code == 0 and '"complete": false' in out.output, out.output
    human = _quick(CliRunner().invoke, app, ["analyse", "loops"])
    assert f"More than {ga.LOOP_CAP} loops" in human.output

    assert not any(g.kind == "no_loops" for g in _quick(structure, "cld", root=dense).gaps)
    legend = _quick(loop_legend, paths, model_type="cld")
    assert legend and f"more than {ga.LOOP_CAP} feedback loops" in legend[-1]
    for section in ("structural_summary", "key_findings", "sensitivity", "answer"):
        _quick(interpret.extract_claims, section, model_type="cld", root=dense)
    guidance = _quick(_cld_loop_guidance, load_model(ProjectFoundation, paths.project_yaml),
                      load_model(Substrate, paths.conceptual_yaml), paths)
    assert f"more than {ga.LOOP_CAP} feedback loop(s)" in guidance
