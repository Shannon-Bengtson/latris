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
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})?")


def _blank(value: Any) -> Any:
    text = json.dumps(value, sort_keys=True)
    text = _SHA.sub("<sha>", text)
    text = _ULID.sub(r"\1<id>", text)
    return json.loads(_TIME.sub("<time>", text))


def _fixture(base: Path) -> Path:
    """One project every example can run on: a two-factor loop with polarities, interpretation initialised."""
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
    initialise_sections(root=root)
    return root


CASES = [(name, i) for name, op in sorted(OPERATIONS.items()) for i in range(len(op.examples))]


@pytest.fixture
def two_copies(built_once, tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    import shutil

    root = built_once(_fixture)
    other = tmp_path / "route-copy"
    shutil.copytree(root, other)
    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    _mock_ai()
    return root, other


def _mock_ai() -> None:
    """What the mocked AI answers: prose for an interpretation section."""
    from latris.ai.adapters import MockAdapter
    from latris.ai.adapters.base import ChatResult
    from latris.ai.proposals import InterpretProseResult

    MockAdapter.reset_shared()
    MockAdapter.shared().register_default(
        response_cls=InterpretProseResult,
        result=ChatResult(parsed=InterpretProseResult(prose="Mock prose."), raw="(mock prose)", model_id="mock"),
    )


@pytest.mark.parametrize(("name", "i"), CASES, ids=[f"{n}[{i}]" for n, i in CASES])
def test_the_cli_and_the_route_give_the_same_json(name: str, i: int, two_copies, monkeypatch) -> None:
    op = OPERATIONS[name]
    inputs = dict(op.examples[i])
    cli_root, route_root = two_copies

    monkeypatch.chdir(cli_root)
    result = runner.invoke(cli_app, ["--json", *argv(op, inputs)])
    assert result.output.strip(), (result.exception, result.output)
    cli = json.loads(result.output)
    assert "error" not in cli, cli

    method, path = op.route  # type: ignore[misc]
    url = path.format(**{p: inputs[p] for p in op.path_params})
    rest = {k: v for k, v in inputs.items() if k not in op.path_params}
    client = TestClient(create_app(project_root=route_root))
    resp = client.request(method, url, params=rest if method == "GET" else None,
                          json=rest if method != "GET" and rest else None)
    assert resp.status_code == 200, resp.text
    route = resp.json()

    expected = cli if op.mutates else cli["result"]
    assert _blank(route) == _blank(expected)


def test_every_operation_has_a_command_a_route_and_an_example() -> None:
    """The parity above covers every operation: none is on one surface only, and each has an example."""
    assert [n for n, op in OPERATIONS.items() if op.route is None] == []
    assert [n for n, op in OPERATIONS.items() if not op.examples] == []


def test_every_operation_has_a_place() -> None:
    assert [n for n, op in OPERATIONS.items() if not is_place(op.step)] == []


def test_operation_names_follow_their_commands() -> None:
    """``group.verb`` is ``latris group verb``: one name for the operation everywhere."""
    assert [n for n, op in OPERATIONS.items() if n.replace(".", " ") != " ".join(op.cli)] == []


# What cli/ and server/ still import that is private to operations, as (file, module, name). It only shrinks:
# a group ported to specs takes its entries off (#155).
PRIVATE_IMPORTS_LEFT = {
    ("cli/dt_cmd.py", "latris.operations.formalisms.decision_tree", "_threshold_lines"),
    ("cli/edge_cmd.py", "latris.operations._cascade", "records_about"),
    ("cli/sd_cmd.py", "latris.operations._sd_eval", "slugify"),
    ("cli/ach_cmd.py", "latris.operations.formalisms.ach", "_SOURCE_WORDS"),
    ("cli/_errors.py", "latris.operations._resolve", "ResolveError"),
    ("cli/eq_cmd.py", "latris.operations._units", "display"),
    ("cli/analyse_cmd.py", "latris.operations._resolve", "resolve_target"),
    ("cli/markov_cmd.py", "latris.operations.markov", "_money"),
    ("cli/argument_cmd.py", "latris.operations.formalisms.argument_map", "_BASIS"),
    ("cli/node_cmd.py", "latris.operations._cascade", "records_about"),
    ("cli/mcda_cmd.py", "latris.operations.formalisms.mcda", "_reversal_lines"),
    ("cli/contract_cmd.py", "latris.operations._units", "display"),
    ("cli/contract_cmd.py", "latris.operations._units", "with_units"),
    ("server/app.py", "latris.operations._resolve", "ResolveError"),
}


def _private_imports() -> set[tuple[str, str, str]]:
    import ast

    src = Path(__file__).resolve().parents[1] / "src" / "latris"
    found = set()
    for surface in ("cli", "server"):
        for path in (src / surface).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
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
