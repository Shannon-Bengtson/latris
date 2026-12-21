"""The health report's "Library coverage" (``scripts/library_coverage.py``): the capability map on a made-up
registry, on the real one, and the library's own code coverage."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


lc = _load("library_coverage")
health_report = _load("health_report")


# ── A made-up registry ────────────────────────────────────────────────────────

# Two model types: "tree" with a base analysis, a sensitivity analysis and one offering two methods;
# "web" with one analysis nobody checks.
OWNED = [
    ("tree", NS(analysis="tree_analyse", title="Tree: best choice", methods=())),
    ("tree", NS(analysis="tree_tornado", title="Tree: tornado", methods=("tornado",))),
    ("tree", NS(analysis="tree_gsa", title="Tree: global sensitivity", methods=("sobol", "morris"))),
    ("web", NS(analysis="web_measures", title="Network measures", methods=())),
]
MEASURES = ["loop_count", "centrality"]


def _check(kind: str, analysis: int | None = None, path: str | None = None, basis: str = "published"):
    measure = NS(kind=kind)
    if analysis is not None:
        measure.analysis = analysis
    if path is not None:
        measure.path = path
    return NS(measure=measure, basis=basis)


MODELS = [
    NS(id="oil-wildcatter", model_type="tree",
       checks=[_check("result_value", 0, "best.value"), _check("result_value", 0, "options[name=drill].ev"),
               _check("result_value", 1, "outputs.@Cost.ST")]),
    NS(id="archetypes", model_type="web", checks=[_check("loop_count")]),
    NS(id="unnamed-method", model_type="tree", checks=[_check("result_value", 0, "outputs")]),
    NS(id="out-of-range", model_type="tree", checks=[_check("result_value", 5, "x")]),
]  # fmt: skip
ANALYSES = {
    "oil-wildcatter": [{"kind": "tree_analyse"}, {"kind": "tree_gsa", "method": "sobol"}],
    "archetypes": [],
    "unnamed-method": [{"kind": "tree_gsa"}],
    "out-of-range": [{"kind": "tree_analyse"}],
}
RECORDED = {
    "tree_analyse": {"best", "options", "evpi", "units"},
    "tree_gsa:sobol": {"outputs", "n"},
    "web_measures": {"x"},
}
FIGURES = {"tree_analyse": {"best", "options", "evpi"}, "tree_gsa:sobol": {"outputs"}, "web_measures": {"x"}}


@pytest.fixture
def found():
    return lc.capability_map(lc.analysis_capabilities(OWNED), MEASURES, MODELS, ANALYSES.__getitem__, RECORDED, FIGURES)


def _row(found, key: str, model_type: str | None = None):
    rows = [r for r in found.rows if r.capability.key == key and model_type in (None, r.capability.model_type)]
    assert len(rows) == 1, (key, rows)
    return rows[0]


def test_a_checked_and_an_unchecked_capability_are_reported_as_such(found):
    covered = _row(found, "tree_analyse")
    assert covered.models == ["oil-wildcatter"] and covered.capability.name == "best choice"
    uncovered = _row(found, "tree_tornado")
    assert uncovered.models == [] and uncovered in found.never_checked
    assert _row(found, "web_measures").models == []  # a type's library model checking something else isn't enough
    never = {r.capability.key for r in found.never_checked}
    assert never == {"tree_tornado", "tree_gsa:morris", "web_measures", "map:centrality"}


def test_an_analysis_with_several_methods_is_one_capability_per_method(found):
    assert _row(found, "tree_gsa:sobol").models == ["oil-wildcatter"]
    assert _row(found, "tree_gsa:sobol").capability.name == "global sensitivity (sobol)"
    assert _row(found, "tree_gsa:morris").models == []
    assert not [r for r in found.rows if r.capability.key == "tree_gsa"]
    # one method alone isn't split
    assert _row(found, "tree_tornado").capability.name == "tornado"


def test_a_map_measure_is_listed_with_the_types_that_use_it_or_as_never_checked(found):
    loops = _row(found, "map:loop_count")
    assert loops.capability.model_type == "web" and loops.models == ["archetypes"]
    assert _row(found, "map:centrality").capability.model_type == lc.ANY_MAP


def test_what_cannot_be_placed_is_noted_not_counted(found):
    assert any("unnamed-method" in n and "names no method" in n for n in found.notes)
    assert any("out-of-range" in n and "analysis 5" in n for n in found.notes)
    assert "unnamed-method" not in _row(found, "tree_gsa:sobol").models


def test_the_parts_of_a_result_read_and_unread(found):
    row = _row(found, "tree_analyse")
    assert row.read == ["best", "options"] and row.unread == ["evpi", "units"]
    assert _row(found, "tree_gsa:sobol").read == ["outputs"] and _row(found, "tree_gsa:sobol").unread == ["n"]
    unchecked = _row(found, "web_measures")
    assert unchecked.read == [] and unchecked.unread == []  # nothing ran it, so there is no result to read
    assert unchecked.unread_figures == []


def test_an_analysis_checked_only_in_part_is_a_gap_sentence(found):
    """The issue's own example: a decision tree is checked, and nothing reads its value of information."""
    row = _row(found, "tree_analyse")
    assert row.models and row.unread_figures == ["evpi"]  # ``units`` is unread too, and holds no figure
    assert _row(found, "tree_gsa:sobol").unread_figures == []
    assert lc.part_sentences(found) == [
        "**tree**: best choice (`tree_analyse`) is checked, but no check reads `evpi` of its result."
    ]
    rep = health_report.Report()
    lc.write_map(rep, found)
    text = "\n".join(rep.lines)
    assert "**1 more are checked only in part**" in text
    assert text.index("are never checked.") < text.index("no check reads `evpi`") < text.index("The whole map")
    # without a run there are no results to look in, and nothing is said about parts
    bare = lc.capability_map(lc.analysis_capabilities(OWNED), MEASURES, MODELS, ANALYSES.__getitem__)
    assert lc.part_sentences(bare) == []


@pytest.mark.parametrize("basis", ["exact", "closed_form"])
def test_only_a_check_against_a_published_value_counts(basis: str):
    """An analysis whose only checks are exact or closed-form stays never checked against a published result,
    and what those checks read is not counted as read."""
    models = [
        NS(id="worked-out", model_type="tree",
           checks=[_check("result_value", 0, "best.value", basis), _check("result_value", 0, "evpi", basis),
                   _check("loop_count", basis=basis)]),
        NS(id="from-a-source", model_type="tree",
           checks=[_check("result_value", 0, "options[name=drill].ev"), _check("result_value", 1, "x", basis)]),
    ]  # fmt: skip
    analyses = {"worked-out": [{"kind": "tree_analyse"}],
                "from-a-source": [{"kind": "tree_analyse"}, {"kind": "tree_tornado"}]}  # fmt: skip
    found = lc.capability_map(
        lc.analysis_capabilities(OWNED), MEASURES, models, analyses.__getitem__, RECORDED, FIGURES
    )
    assert _row(found, "tree_tornado").models == []  # its only check is worked out
    assert "worked-out" not in _row(found, "tree_analyse").models
    assert _row(found, "tree_analyse").models == ["from-a-source"]
    assert _row(found, "tree_analyse").read == ["options"]  # not ``best`` or ``evpi``, read only by worked-out checks
    assert _row(found, "tree_analyse").unread_figures == ["best", "evpi"]
    never = {r.capability.key for r in found.never_checked}
    assert {"tree_tornado", "map:loop_count"} <= never
    # a map measure read only by worked-out checks stays under the model type that reads it, never checked
    loops = _row(found, "map:loop_count")
    assert loops.capability.model_type == "tree" and loops.models == []
    assert _row(found, "map:centrality").capability.model_type == lc.ANY_MAP  # nobody reads this one
    assert "tree_analyse" not in never
    assert any("`tree_tornado`" in g for g in lc.gap_sentences(found))


def test_each_method_has_its_own_parts_read_and_unread():
    """Two methods of one analysis are two capabilities: what one's check reads, or its result holds, isn't
    the other's."""
    models = [
        NS(id="both", model_type="tree",
           checks=[_check("result_value", 0, "outputs.@Cost.ST"), _check("result_value", 1, "mu_star.@Cost")]),
    ]  # fmt: skip
    analyses = {"both": [{"kind": "tree_gsa", "method": "sobol"}, {"kind": "tree_gsa", "method": "morris"}]}
    recorded = {"tree_gsa:sobol": {"outputs", "first_order"}, "tree_gsa:morris": {"mu_star", "sigma"}}
    figures = {"tree_gsa:sobol": {"outputs", "first_order"}, "tree_gsa:morris": {"mu_star", "sigma"}}
    found = lc.capability_map(
        lc.analysis_capabilities(OWNED), MEASURES, models, analyses.__getitem__, recorded, figures
    )
    sobol, morris = _row(found, "tree_gsa:sobol"), _row(found, "tree_gsa:morris")
    assert sobol.read == ["outputs"] and sobol.unread_figures == ["first_order"]
    assert morris.read == ["mu_star"] and morris.unread_figures == ["sigma"]


def test_a_recorded_result_is_placed_under_its_method(tmp_path: Path, monkeypatch):
    """``recorded_parts`` keys a result of an analysis that offers several methods by its method too."""
    from latris.operations import analysis_results, formalisms

    (tmp_path / "m" / "project.yaml").parent.mkdir()
    (tmp_path / "m" / "project.yaml").write_text("x: 1\n", encoding="utf-8")
    several = NS(analysis="tree_gsa", methods=("sobol", "morris"))
    one = NS(analysis="tree_analyse", methods=())
    runs = [NS(result_kind="gsa", payload={"method": "sobol", "outputs": [0.5]}),
            NS(result_kind="gsa", payload={"method": "morris", "mu_star": [0.25], "n": 3}),
            NS(result_kind="gsa", payload={"sigma": [0.5]}),  # no method: placed nowhere
            NS(result_kind="tree", payload={"best": 1.5})]  # fmt: skip
    monkeypatch.setattr(analysis_results, "list_results", lambda root: [(r, None, None) for r in runs])
    monkeypatch.setattr(analysis_results, "load_payload", lambda run, root: run.payload)
    monkeypatch.setattr(formalisms, "result_kind", lambda k: (None, several if k == "gsa" else one))
    parts, figures = lc.recorded_parts(tmp_path, ["m"])
    assert parts == {"tree_gsa:sobol": {"method", "outputs"}, "tree_gsa:morris": {"method", "mu_star", "n"},
                     "tree_analyse": {"best"}}  # fmt: skip
    assert figures == {"tree_gsa:sobol": {"outputs"}, "tree_gsa:morris": {"mu_star"}, "tree_analyse": {"best"}}


def test_a_part_holds_figures_when_a_decimal_number_is_in_it():
    assert lc._holds_figures(0.5) and lc._holds_figures({"a": [{"b": 1.5}]}) and lc._holds_figures([1, 2.0])
    for no in ("text", 7, True, None, {"seed": 1234, "names": ["a"]}, [], {}):
        assert not lc._holds_figures(no)


def test_the_gaps_are_plain_sentences(found):
    sentences = lc.gap_sentences(found)
    assert "**tree**: tornado (`tree_tornado`) and global sensitivity (morris) (`tree_gsa:morris`) are never checked." \
        in sentences  # fmt: skip
    assert "**web**: Network measures (`web_measures`) is never checked." in sentences
    assert any(s.startswith(f"**{lc.ANY_MAP}**: centrality") for s in sentences)
    nothing = lc.capability_map(lc.analysis_capabilities(OWNED[3:]), [], [], ANALYSES.__getitem__)
    assert lc.gap_sentences(nothing) == ["**web**: nothing is checked: no library model checks any of its analyses."]


def test_the_section_writes_the_gaps_first_and_a_headline(found):
    rep = health_report.Report()
    lc.write_map(rep, found)
    text = "\n".join(rep.lines)
    assert text.startswith("**4 of 7 capabilities are never checked**")
    assert text.index("**tree**: tornado") < text.index("The whole map")
    assert "| tree | best choice (`tree_analyse`) | oil-wildcatter | `best`, `options` | `evpi`, `units` |" in text
    assert "| web | Network measures (`web_measures`) | **never checked** |  |  |" in text


# ── The real registries ───────────────────────────────────────────────────────


def test_every_measure_is_a_map_measure_or_names_the_part_it_reads():
    """A new kind of measure can't arrive without the map knowing where it reads."""
    from typing import get_args

    from latris.schema.replication import ReplicationMeasure

    every = {
        k for cls in get_args(get_args(ReplicationMeasure)[0]) for k in get_args(cls.model_fields["kind"].annotation)
    }
    on_map, on_analysis = set(lc.map_measure_kinds()), set(lc.analysis_measure_kinds())
    assert on_map | on_analysis == every and not on_map & on_analysis
    assert on_analysis - {"result_value"} == set(lc.READS)
    assert {"loop_count", "dag_d_separated"} <= on_map and "bn_probability" in on_analysis


def test_the_map_of_the_real_library():
    from latris.operations import formalisms
    from latris.operations.replications import list_replications

    found = lc.library_map()
    # every check of every library model lands on a capability
    assert not [n for n in found.notes if "no model type registers" in n or "which it doesn't have" in n], found.notes
    keys = {r.capability.key.split(":")[0] for r in found.rows}
    assert {r.analysis for r in formalisms.result_kinds()} <= keys
    assert len({(r.capability.model_type, r.capability.key) for r in found.rows}) == len(found.rows)
    checking = {m for r in found.rows for m in r.models}
    # a library model credits a capability exactly when one of its checks is against a published value
    published = {m.id for m in list_replications() if any(c.basis == "published" for c in m.checks)}
    assert checking == published
    assert _row(found, "bn_query").models and "asia" in _row(found, "bn_query").models
    assert set(map(id, found.never_checked)) == {id(r) for r in found.rows if not r.models}
    rep = health_report.Report()
    lc.write_map(rep, found)
    assert f"**{len(found.never_checked)} of {len(found.rows)} capabilities are never checked**" in rep.lines[0]


# ── Code coverage of the library alone ────────────────────────────────────────


def test_the_modules_measured_are_the_formalisms_and_what_they_import(tmp_path: Path):
    ops = tmp_path / "operations"
    (ops / "formalisms").mkdir(parents=True)
    (ops / "pkg").mkdir()
    for name in ("engine.py", "other.py", "unused.py", "pkg/__init__.py", "pkg/deep.py"):
        (ops / name).write_text("x = 1\n", encoding="utf-8")
    (ops / "formalisms" / "__init__.py").write_text("from latris.operations.formalisms import tree\n", encoding="utf-8")
    (ops / "formalisms" / "tree.py").write_text(
        "from latris.operations import engine\nimport json\nfrom latris.schema import x\n"
        "def run():\n    from latris.operations.pkg.deep import f\n    import latris.operations.other\n",
        encoding="utf-8")  # fmt: skip
    own, called = lc.formalism_modules(ops)
    assert own == ["formalisms/__init__.py", "formalisms/tree.py"]
    assert called == ["engine.py", "other.py", "pkg/deep.py"]
    # relative imports are followed too: a sibling formalism isn't "called", a module a package up is
    for name in ("rel_a.py", "rel_b.py", "pkg/rel_c.py"):
        (ops / name).write_text("x = 1\n", encoding="utf-8")
    (ops / "formalisms" / "web.py").write_text(
        "from . import tree\nfrom .tree import run\nfrom .. import rel_a\nfrom ..rel_b import x\n"
        "from ..pkg import rel_c\nfrom ...schema import y\n",
        encoding="utf-8")  # fmt: skip
    own, called = lc.formalism_modules(ops)
    assert own == ["formalisms/__init__.py", "formalisms/tree.py", "formalisms/web.py"]
    assert called == ["engine.py", "other.py", "pkg/__init__.py", "pkg/deep.py", "pkg/rel_c.py", "rel_a.py", "rel_b.py"]


def test_module_coverage_is_least_covered_first():
    files = {
        "src/latris/operations/formalisms/tree.py": {"summary": {"num_statements": 100, "missing_lines": 75}},
        "src\\latris\\operations\\formalisms\\web.py": {"summary": {"num_statements": 50, "missing_lines": 5}},
        "src/latris/operations/engine.py": {"summary": {"num_statements": 200, "missing_lines": 100}},
        "src/latris/operations/formalisms/empty.py": {"summary": {"num_statements": 0, "missing_lines": 0}},
        "src/latris/operations/elsewhere.py": {"summary": {"num_statements": 10, "missing_lines": 10}},
    }
    modules = lc.module_coverage(
        files, ["formalisms/tree.py", "formalisms/web.py", "formalisms/empty.py"], ["engine.py"]
    )
    assert [(m.module, m.formalism, round(m.percent)) for m in modules] == [
        ("formalisms/tree.py", True, 25), ("engine.py", False, 50), ("formalisms/web.py", True, 90)]  # fmt: skip
    assert lc.overall([m for m in modules if m.formalism]) == pytest.approx(100 * 70 / 150)
    assert lc.overall(modules) == pytest.approx(100 * 170 / 350)
    assert lc.overall([]) is None
    rep = health_report.Report()
    lc.write_coverage(rep, modules)
    text = "\n".join(rep.lines)
    assert "covers **47%** of the formalism modules, and 49% of those together" in text
    assert text.index("formalisms/tree.py") < text.index("formalisms/web.py") < text.index("engine.py")


def test_without_a_run_the_section_is_the_map_alone():
    rep = health_report.Report()
    lc.section(rep, root=ROOT, run=False)
    assert rep.lines[1].startswith("## Library coverage")
    assert not rep.failed
    assert len(rep.headline) == 1 and rep.headline[0].startswith("| Library coverage | ")
    assert "capabilities never checked" in rep.headline[0] and "covers" not in rep.headline[0]


@pytest.mark.xdist_group("library_coverage")
def test_one_library_model_run_under_coverage(tmp_path: Path):
    """The whole path on one small model: built by ``latris replicate check`` under coverage, its result's
    parts read from the project kept, and the formalism module it runs measured."""
    kept, cov_json = tmp_path / "projects", tmp_path / "coverage.json"
    out = lc.run_library(kept, cov_json, root=ROOT, ids=["dung-grounded"])
    assert out.returncode == 0, out.stdout + out.stderr
    parts, figures = lc.recorded_parts(kept, ["dung-grounded", "not-built"])
    assert {"status", "claims"} <= parts["argument_analyse"]
    assert figures["argument_analyse"] <= parts["argument_analyse"]
    own, called = lc.formalism_modules(ROOT / "src" / "latris" / "operations")
    modules = lc.module_coverage(json.loads(cov_json.read_text(encoding="utf-8"))["files"], own, called)
    by_name = {m.module: m for m in modules}
    assert 0 < by_name["formalisms/argument_map.py"].percent < 100
    assert by_name["formalisms/argument_map.py"].formalism and not by_name["argument_map.py"].formalism
    assert by_name["formalisms/argument_map.py"].percent > by_name["formalisms/bn.py"].percent


def test_the_health_report_has_the_section_where_there_is_a_library(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
):
    called = []
    monkeypatch.setattr(health_report, "library_coverage", lambda rep: called.append(rep))
    monkeypatch.setattr(health_report, "pip_dependencies", lambda rep: None)
    for name in ("security_patterns", "complexity", "sizes", "dead_code", "lint_breadth"):
        monkeypatch.setattr(health_report, name, lambda rep, srcs: None)
    monkeypatch.setattr(health_report, "test_only_code", lambda rep, srcs, tests: None)
    monkeypatch.setattr(health_report, "duplication", lambda rep, label, src, ignore="": None)
    monkeypatch.setattr(health_report, "layering", lambda rep: None)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    def run(*args: str, root: Path = ROOT) -> None:
        monkeypatch.setattr(health_report, "ROOT", root)
        monkeypatch.setattr(sys, "argv", ["health_report.py", "--src", "src/latris", "--skip-tests", *args])
        health_report.main()
        capsys.readouterr()

    run()
    assert len(called) == 1
    run("--skip-library")
    assert len(called) == 1
    run(root=tmp_path)  # a repository with no library (the app's) has no such section
    assert len(called) == 1
