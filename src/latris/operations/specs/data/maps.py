"""Map previews of what a step made, or of a registered dataset: a grid's slice or shapes, for an app to draw,
and a grid cell's series over time (``latris data map|map-series|map-dataset|map-dataset-series``;
docs/engineering/DATA.md → "Map previews").
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from latris.operations.map_preview import (
    CELLS,
    FEATURES,
    MOST_CELLS,
    MOST_FEATURES,
    DatasetMap,
    DatasetMapSeries,
    StepMap,
    StepMapSeries,
)
from latris.operations.spec import Arg, OpContext, Opt, operation
from latris.operations.specs.data import (
    EXAMPLE_GRID_RECIPE,
    EXAMPLE_GRID_STEP,
    EXAMPLE_SHAPES_RECIPE,
    EXAMPLE_SHAPES_STEP,
    STEP,
)
from latris.operations.specs.data.datasets import BASE as DATASETS
from latris.operations.specs.data.recipes import RECIPES

# The datasets the parity fixture registers (``tests/test_operation_parity.py``), which its recipes read.
EXAMPLE_GRID_DATASET = "tas"
EXAMPLE_SHAPES_DATASET = "areas"


class MapInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    step: str = Arg(help="Step name or ID.")
    variable: str | None = Opt(None, "--variable", help="A grid's variable to draw (default: the first by name).")
    at: list[str] = Opt([], "--at", help="Where a grid's other dimensions are fixed, as name=value (repeatable), "
                        "at the nearest coordinate value (time=2001-01-02). Default: the first of each.")
    cells: int = Opt(CELLS, "--cells", ge=1,
                     help=f"The most values a grid's preview has along a side (default {CELLS}). Past the cap "
                     f"({MOST_CELLS}) it is coarsened to the cap, never refused, and says so.")
    value: str | None = Opt(None, "--value", help="A numeric column of shapes to colour the features by: its "
                            "values come with their range and a suggested scale.")
    features: int = Opt(FEATURES, "--features", ge=1,
                        help=f"The most features a shapes preview has (default {FEATURES}). Past the cap "
                        f"({MOST_FEATURES}) it gives the cap's, and says so.")


@operation("data.map", cli="data map", route=("GET", f"{RECIPES}/{{recipe}}/steps/{{step}}/map"), step=STEP,
           output=StepMap, examples=[{"recipe": EXAMPLE_GRID_RECIPE, "step": EXAMPLE_GRID_STEP},
                                     {"recipe": EXAMPLE_SHAPES_RECIPE, "step": EXAMPLE_SHAPES_STEP,
                                      "value": "population"}])
def preview(inp: MapInput, ctx: OpContext) -> StepMap:
    """Give a map preview of what a step made in its newest successful run: values to draw, not colours.

    A grid: one slice of a variable across latitude and longitude, coarsened to fit, with its bounds, units,
    time steps, range and a suggested scale (sequential, or diverging around zero for a difference). Shapes:
    simplified geometry as GeoJSON with each feature's attributes, and with --value a value per feature to
    colour by. Longitudes come out from -180 to 180. A grid or shapes not in latitude and longitude, or a
    grid with two-dimensional coordinates, gives no preview and says why: nothing is reprojected. A preview
    has a cap; a larger request is coarsened or simplified further and says so. A lazy output never
    computed gives no preview and says to run the step first. Reads the run's record and the stored data;
    runs no step. Needs latris[grid] or latris[geo]."""
    from latris.operations import grid_view, map_preview

    return map_preview.step_map(inp.recipe, inp.step, variable=inp.variable, at=grid_view.parse_at(inp.at),
                                cells=inp.cells, value=inp.value, features=inp.features, root=ctx.root)


class MapSeriesInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    step: str = Arg(help="Step name or ID.")
    latitude: float = Opt(..., "--latitude", help="The latitude of the cell, from -90 to 90: the nearest cell's.")
    longitude: float = Opt(..., "--longitude", help="The longitude of the cell, from -180 to 180 or 0 to 360: "
                           "the nearest cell's.")
    variable: str | None = Opt(None, "--variable", help="The variable (default: the first by name).")
    at: list[str] = Opt([], "--at", help="Where other dimensions are fixed, as name=value (repeatable). "
                        "Default: the first of each.")


@operation("data.map-series", cli="data map-series",
           route=("GET", f"{RECIPES}/{{recipe}}/steps/{{step}}/map-series"), step=STEP, output=StepMapSeries,
           examples=[{"recipe": EXAMPLE_GRID_RECIPE, "step": EXAMPLE_GRID_STEP, "latitude": 10.0,
                      "longitude": -120.0}])
def series(inp: MapSeriesInput, ctx: OpContext) -> StepMapSeries:
    """Give the values over time of the grid cell nearest a latitude and longitude, from a step's grid.

    The step's newest successful run's grid, at the cell nearest the place given, along its time dimension;
    more than 2,000 time steps are thinned and say so. Reads the run's record and the stored grid; runs no
    step. Needs latris[grid]."""
    from latris.operations import grid_view, map_preview

    return map_preview.step_series(inp.recipe, inp.step, latitude=inp.latitude, longitude=inp.longitude,
                                   variable=inp.variable, at=grid_view.parse_at(inp.at), root=ctx.root)


def _as(inputs: type[BaseModel], option: str) -> Any:
    """An option exactly as the step's command declares it: one name, default and help for both."""
    return inputs.model_fields[option]


class DatasetMapInput(BaseModel):
    dataset: str = Arg(help="Dataset name or ID: a grid or shapes.")
    variable: str | None = _as(MapInput, "variable")
    at: list[str] = _as(MapInput, "at")
    cells: int = _as(MapInput, "cells")
    value: str | None = _as(MapInput, "value")
    features: int = _as(MapInput, "features")


@operation("data.map-dataset", cli="data map-dataset", route=("GET", f"{DATASETS}/{{dataset}}/map"), step=STEP,
           output=DatasetMap, examples=[{"dataset": EXAMPLE_GRID_DATASET},
                                        {"dataset": EXAMPLE_SHAPES_DATASET, "value": "population"}])
def dataset_preview(inp: DatasetMapInput, ctx: OpContext) -> DatasetMap:
    """Give a map preview of a registered grid or shapes dataset: values to draw, not colours.

    The same preview `data map` gives of what a step made, with the same options, of the bytes the dataset
    is registered with, read as a step is handed them: a dataset and a step that passes it on unchanged give
    the same values and bounds. A table dataset has no map (`data show` shows it). A dataset whose bytes
    aren't in this machine's store gives no preview and says so. Reads the registration and the stored
    bytes; runs nothing. Needs latris[grid] or latris[geo]."""
    from latris.operations import grid_view, map_preview

    return map_preview.dataset_map(inp.dataset, variable=inp.variable, at=grid_view.parse_at(inp.at),
                                   cells=inp.cells, value=inp.value, features=inp.features, root=ctx.root)


class DatasetMapSeriesInput(BaseModel):
    dataset: str = Arg(help="Dataset name or ID: a grid.")
    latitude: float = _as(MapSeriesInput, "latitude")
    longitude: float = _as(MapSeriesInput, "longitude")
    variable: str | None = _as(MapSeriesInput, "variable")
    at: list[str] = _as(MapSeriesInput, "at")


@operation("data.map-dataset-series", cli="data map-dataset-series",
           route=("GET", f"{DATASETS}/{{dataset}}/map-series"), step=STEP, output=DatasetMapSeries,
           examples=[{"dataset": EXAMPLE_GRID_DATASET, "latitude": 10.0, "longitude": -120.0}])
def dataset_series(inp: DatasetMapSeriesInput, ctx: OpContext) -> DatasetMapSeries:
    """Give the values over time of the grid cell nearest a latitude and longitude, from a grid dataset.

    As `data map-series` gives a step's: the registered grid's cell nearest the place given, along its time
    dimension; more than 2,000 time steps are thinned and say so. Reads the registration and the stored
    grid; runs nothing. Needs latris[grid]."""
    from latris.operations import grid_view, map_preview

    return map_preview.dataset_series(inp.dataset, latitude=inp.latitude, longitude=inp.longitude,
                                      variable=inp.variable, at=grid_view.parse_at(inp.at), root=ctx.root)
