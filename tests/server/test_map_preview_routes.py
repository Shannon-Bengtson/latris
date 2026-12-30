"""Map previews through the routes: a step's and a registered dataset's (docs/engineering/DATA.md → "Map
previews"). What a preview holds is tested in ``tests/operations/test_map_preview.py``, whose project this uses."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from latris.operations import map_preview, recipe_edit
from latris.repo.layout import ProjectPaths
from latris.server.app import create_app
from tests.operations.test_map_preview import _base


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


@pytest.mark.parametrize(("step", "dim"), [("no-rows", "lat"), ("no-columns", "lon")])
def test_a_steps_empty_grid_gives_no_preview_through_the_routes(root: Path, step: str, dim: str) -> None:
    shown = map_preview.step_map("heat", step, root=root)
    assert shown.preview.grid is None and shown.run_id is not None
    assert f"no values along {dim}" in (shown.preview.unavailable or "")
    client = TestClient(create_app(project_root=root))
    answer = client.get(f"/api/data/recipes/heat/steps/{step}/map")
    assert answer.status_code == 200, answer.text
    preview = answer.json()["preview"]
    assert preview["layer"] == "grid" and preview["grid"] is None and preview["how"] == "no preview"
    assert f"is empty: it has no values along {dim}" in preview["unavailable"]
    # A cell's series is refused as any other request that can't be met, not answered with a server error.
    series = client.get(f"/api/data/recipes/heat/steps/{step}/map-series", params={"latitude": 0, "longitude": 0})
    assert 400 <= series.status_code < 500, series.text
    assert f"no values along {dim}" in series.text


def test_step_show_says_which_kind_of_data_a_steps_run_made(root: Path) -> None:
    """An app asks which view shows a step before it asks for one: `data step show` names
    the kind of data the step's newest successful run made, and nothing for a step that never ran."""
    client = TestClient(create_app(project_root=root))
    shown = {s: client.get(f"/api/data/recipes/{r}/steps/{s}").json()["output_type"]
             for r, s in (("heat", "warm"), ("heat", "table"), ("places", "kept"))}
    assert shown == {"warm": "grid", "table": "table", "kept": "shapes"}
    recipe_edit.add_step("heat", "again", run="steps/maps.py:same", inputs={"field": "tas"}, root=root)
    assert client.get("/api/data/recipes/heat/steps/again").json()["output_type"] is None


def test_a_datasets_map_reads_no_step_file_and_records_nothing_through_the_routes(root: Path) -> None:
    paths = ProjectPaths(root)
    (paths.data_steps_dir / "maps.py").write_text("raise SystemExit('a preview imported the step file')\n",
                                                  encoding="utf-8")
    before = (paths.root / "data" / "runs.jsonl").read_bytes()
    client = TestClient(create_app(project_root=root))
    answer = client.get("/api/datasets/tas/map", params={"at": "time=2001-01-02"})
    assert answer.status_code == 200, answer.text
    assert answer.json()["preview"] == map_preview.dataset_map(
        "tas", at={"time": "2001-01-02"}, root=root).preview.model_dump(mode="json")
    shapes = client.get("/api/datasets/areas/map", params={"value": "population"})
    assert shapes.status_code == 200 and shapes.json()["preview"]["shapes"]["shown"] == 3
    series = client.get("/api/datasets/tas/map-series", params={"latitude": 14, "longitude": -136})
    assert series.status_code == 200 and series.json()["series"]["cell_longitude"] == -135.0
    refused = client.get("/api/datasets/areas/map-series", params={"latitude": 0, "longitude": 0})
    assert refused.status_code == 422 and "not a grid" in refused.text
    assert (paths.root / "data" / "runs.jsonl").read_bytes() == before
