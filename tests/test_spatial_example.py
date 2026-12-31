"""The spatial worked example (``worked_example/spatial_example.py``; latris#372): its data is what its
generator says, and the whole example runs with every command succeeding.

``pytest tests/test_spatial_example.py --slow`` regenerates ``worked_example/spatial_example_output.md``,
as ``tests/test_worked_example.py --slow`` does the main transcript; regenerate it on Linux.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from worked_example import spatial_data_make

pytest.importorskip("xarray")
pytest.importorskip("geopandas")


@pytest.mark.parametrize("name", sorted(spatial_data_make.GRIDS))
def test_each_shipped_grid_holds_what_its_function_makes(name: str) -> None:
    from latris.operations import _grids

    shipped = _grids.open_grid(spatial_data_make.FOLDER / name, "netcdf")
    try:
        made = spatial_data_make.GRIDS[name]()
        assert shipped.load().equals(made), name
        assert {str(v): shipped[v].attrs for v in shipped.variables} == {str(v): made[v].attrs for v in made.variables}
    finally:
        shipped.close()
    assert (spatial_data_make.FOLDER / name).stat().st_size < 100_000  # committed with the repository


def test_the_shipped_catchments_are_what_their_function_makes() -> None:
    text = (spatial_data_make.FOLDER / "catchments.geojson").read_text(encoding="utf-8")
    assert json.loads(text) == spatial_data_make.catchments()


def test_the_catchments_lie_over_the_grid_and_across_its_cells() -> None:
    """Each catchment is wholly over the grid (the template refuses one that isn't), and cuts through cells,
    so the example's means weigh cells by their share inside."""
    import shapely

    west, east = spatial_data_make.LONGITUDES[0] - 0.5, spatial_data_make.LONGITUDES[-1] + 0.5
    south, north = spatial_data_make.LATITUDES[0] - 0.5, spatial_data_make.LATITUDES[-1] + 0.5
    grid = shapely.box(west, south, east, north)
    for points in spatial_data_make.CATCHMENTS.values():
        outline = shapely.Polygon(points)
        assert grid.contains(outline)
        assert any(not float(x).is_integer() for x, _ in points)


@pytest.mark.slow
@pytest.mark.xdist_group("serial")
def test_the_spatial_example_completes_without_failures() -> None:
    from worked_example.spatial_example import TRANSCRIPT, run_spatial_example

    output_dir = Path(__file__).resolve().parent.parent / "worked_example"
    ex = run_spatial_example(output_dir=output_dir)
    assert not ex.failures, "\n".join(ex.failures)
    content = (output_dir / TRANSCRIPT).read_text(encoding="utf-8")
    for heading in ("## A recipe, built by command", "## Testing it", "## Binding two outputs", "## The trace"):
        assert heading in content
    assert "tests: " in content and "passed" in content
