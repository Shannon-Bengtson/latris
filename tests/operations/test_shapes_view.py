"""The view of a step that made shapes (#371; docs/engineering/DATA.md → "Seeing each step"): the layer and
its attributes over every feature, a drawing that says when it is simplified, and, with a key or an ``id``
column, the features added, removed and changed in geometry or attributes."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import shapely
from shapely.geometry import LineString, Point, box

from latris.operations import _shapes, _shapes_identity, datasets, recipes, shapes_view, step_view
from latris.operations._table_identity import table_fingerprint
from latris.operations.errors import NotFoundError
from latris.repo import store
from latris.repo.layout import ProjectPaths
from tests.operations.test_shapes import fiji, regions, write

STEPS = '''
"""Steps for the regions. Plain functions: nothing here knows about Latris."""
import geopandas as gpd
import pandas as pd
from shapely.geometry import box


def as_they_are(regions):
    return regions


def edited(regions):
    """One region dropped, one added, one outline moved, one population corrected."""
    kept = regions[regions["id"] != "south"].copy()
    kept.loc[kept["id"] == "north", "population"] = 1250
    kept.loc[kept["id"] == "island", "geometry"] = box(13.0, 49.0, 14.0, 49.6)
    new = gpd.GeoDataFrame({"id": ["west"], "name": ["West"], "population": [40], "density": [0.2],
                            "surveyed": pd.to_datetime(["2022-03-01"])},
                           geometry=[box(8.0, 50.0, 9.0, 51.0)], crs=regions.crs)
    # The same resolution of time as the layer's: pandas 2.0 turns two resolutions joined into Python objects.
    new["surveyed"] = new["surveyed"].astype(kept["surveyed"].dtype)
    return pd.concat([kept, new], ignore_index=True)


def reversed_order(regions):
    return regions.iloc[::-1]


def in_metres(regions):
    return regions.to_crs("EPSG:3857")


def renamed_system(regions):
    """Another coordinate system named over the same coordinates: nothing is converted."""
    return regions.set_crs("EPSG:4258", allow_override=True)


def labelled(regions, names):
    """The regions with each one's label from a table: a set of shapes and a table read together."""
    return regions.merge(names, on="id")


def together(regions, more):
    return pd.concat([regions, more], ignore_index=True)


def without_id(regions):
    return regions.drop(columns=["id"])


def twice(regions):
    return pd.concat([regions, regions], ignore_index=True)


def areas(regions):
    return pd.DataFrame({"id": regions["id"], "population": regions["population"]})


def wiggly(regions):
    """One long line with a thousand small wiggles, and a point."""
    from shapely.geometry import LineString, Point

    line = LineString([(i / 10.0, (i % 2) * 0.001) for i in range(1001)])
    return gpd.GeoDataFrame({"id": ["line", "point"]}, geometry=[line, Point(50.0, 10.0)], crs=regions.crs)


def odd(regions):
    """A feature with no geometry, an empty one and a collection."""
    from shapely.geometry import GeometryCollection, LineString, Point, Polygon

    both = GeometryCollection([Point(1.0, 2.0), GeometryCollection([LineString([(0, 0), (1, 1)])])])
    return gpd.GeoDataFrame({"id": ["none", "empty", "both"]}, geometry=[None, Polygon(), both], crs=regions.crs)
'''


def _base(base: Path) -> Path:
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="Who lives where?")
    datasets.add_dataset(write(regions(), base, "gpkg"), name="regions", root=root)
    datasets.add_dataset(write(fiji(), base, "geojson", "fiji"), name="fiji", root=root)
    (base / "names.csv").write_text("id,label\nnorth,N\nsouth,S\nisland,I\n", encoding="utf-8")
    datasets.add_dataset(base / "names.csv", name="names", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "shapes.py").write_text(STEPS, encoding="utf-8")
    reads = {"regions": "regions", "fiji": "fiji", "names": "names"}

    def step(name: str, function: str, inputs: dict[str, str] | None = None, **more) -> dict:
        return {"name": name, "run": f"steps/shapes.py:{function}", "inputs": inputs or {"regions": "regions"}, **more}

    names = ["edited", "by_id", "same", "backwards", "metres", "labelled", "together", "nameless", "doubled",
             "areas", "again", "pacific", "wiggly", "odd", "renamed", "odd_metres"]
    recipes.create_recipe("who", datasets=reads, outputs=names, root=root, steps=[
        step("edited", "edited", key=["id"]),
        step("by_id", "edited"),  # no key: features are matched by their `id` column
        step("same", "as_they_are"),
        step("backwards", "reversed_order"),
        step("metres", "in_metres"),
        step("labelled", "labelled", {"regions": "regions", "names": "names"}),
        step("together", "together", {"regions": "regions", "more": "fiji"}),
        step("nameless", "without_id"),
        step("doubled", "twice"),
        step("areas", "areas"),
        step("again", "as_they_are", {"regions": "edited"}),
        step("pacific", "as_they_are", {"regions": "fiji"}),
        step("wiggly", "wiggly"),
        step("odd", "odd"),
        step("renamed", "renamed_system"),
        step("odd_metres", "in_metres", {"regions": "odd"}),
    ])
    assert recipes.run("who", root=root)[0].succeeded
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


def test_the_output_is_the_layer_its_attributes_and_a_drawing(root: Path) -> None:
    view = shapes_view.view_shapes("who", "same", root=root)
    run = [r for r in recipes.list_runs(root=root) if r.step == "same"][-1]
    assert (view.recipe, view.step, view.run_id, view.failed_since) == ("who", "same", run.id, None)
    shown = view.output
    assert shown.fingerprint == run.output and run.shapes is not None
    # The layer, over every feature: the run's own record of it.
    assert shown.layer.model_dump() == run.shapes.model_dump(exclude={"columns"})
    assert shown.layer.geometry_types == {"MultiPolygon": 1, "Polygon": 2}
    assert (shown.layer.coordinate_system, shown.layer.extent) == ("EPSG:4326", [10.0, 48.0, 14.0, 52.0])
    # The attributes, as a table's view shows a table: the geometry isn't a column of them.
    assert shown.attributes.rows == 3 and shown.attributes.columns == run.shapes.columns
    # Their fingerprint is the attribute table's own, by a table's rules: not the shapes'.
    stored = _shapes.from_store(root, run.stored_as or "")
    assert shown.attributes.fingerprint == table_fingerprint(_shapes_identity.attributes(stored))
    assert shown.attributes.fingerprint != shown.fingerprint
    assert [c.name for c in shown.attributes.columns] == ["id", "name", "population", "density", "surveyed"]
    assert shown.attributes.sample.rows[0] == {"id": "north", "name": "North", "population": 1200, "density": 1.5,
                                               "surveyed": "2020-01-01T00:00:00"}
    # The drawing: every feature, as stored (three squares have nothing to leave out).
    drawing = shown.drawing
    assert (drawing.shown, drawing.of, drawing.complete, drawing.simplified, drawing.tolerance) == (3, 3, True, False, None)
    assert drawing.how == "every feature (3), as they are stored" and drawing.points == drawing.points_stored == 20
    first = drawing.geometries[0]
    assert (first.row, first.key, first.type) == (0, {"id": "north"}, "Polygon")
    assert shapely.from_geojson(json.dumps({"type": first.type, "coordinates": first.coordinates})).equals(
        box(10.0, 50.0, 12.0, 52.0))
    assert [g.type for g in drawing.geometries] == ["Polygon", "Polygon", "MultiPolygon"]
    # Which parts are over everything and which are a sample.
    assert "output.layer" in view.whole_layer and "output.drawing" in view.sampled
    assert "output.attributes.sample" in view.sampled and "change" in view.whole_layer
    assert view.model_dump(mode="json")["output"]["drawing"]["sampled"] is True


def test_identical_shapes_are_a_change_of_nothing(root: Path) -> None:
    view = shapes_view.view_shapes("who", "same", root=root)
    change = view.change
    assert view.comparison == "change" and change is not None and view.key == ["id"]
    assert "matched by their 'id' column (the step names no key)" in view.explanation
    assert (change.features_before, change.features_after, change.features_matched) == (3, 3, 3)
    assert (change.features_added, change.features_removed, change.features_changed) == (0, 0, 0)
    assert (change.geometries_changed, change.attributes_changed, change.geometry_changes) == (0, 0, [])
    assert change.attributes.cells_changed == 0 and not change.attributes.row_order_changed
    [read] = view.inputs
    assert (read.argument, read.source, read.kind, read.unavailable) == ("regions", "regions", "dataset", None)
    assert read.shapes is not None and read.shapes.fingerprint == view.output.fingerprint


@pytest.mark.parametrize("step", ["edited", "by_id"])
def test_features_added_removed_and_changed_in_geometry_or_attributes(root: Path, step: str) -> None:
    """With the step's key, or with none and an ``id`` column in both: the same change."""
    view = shapes_view.view_shapes("who", step, root=root)
    change = view.change
    assert view.comparison == "change" and change is not None and view.key == ["id"] == change.key
    assert (change.input, change.features_before, change.features_after) == ("regions", 3, 3)
    assert (change.features_matched, change.features_added, change.features_removed) == (2, 1, 1)
    # North's population was corrected; the island's outline moved: two features changed, one in each way.
    assert (change.geometries_changed, change.attributes_changed, change.features_changed) == (1, 1, 2)
    assert change.attributes.added_keys == [{"id": "west"}] and change.attributes.removed_keys == [{"id": "south"}]
    assert change.attributes.cells_changed == 1
    [cell] = change.attributes.largest
    assert (cell.key, cell.column, cell.before, cell.after, cell.difference) == ({"id": "north"}, "population", 1200, 1250, 50)
    [moved] = change.geometry_changes
    assert (moved.key, moved.type_before, moved.type_after) == ({"id": "island"}, "MultiPolygon", "Polygon")
    assert (moved.points_before, moved.points_after) == (10, 5)
    assert (change.coordinate_system_before, change.coordinate_system_after) == ("EPSG:4326", "EPSG:4326")
    assert ("the step names no key" in view.explanation) == (step == "by_id")
    assert view.model_dump(mode="json")["change"]["attributes"]["rows_added"] == 1


def test_features_in_another_order_are_matched_and_said_to_be_reordered(root: Path) -> None:
    change = shapes_view.view_shapes("who", "backwards", root=root).change
    assert change is not None and change.features_changed == 0 and change.attributes.row_order_changed


def test_a_step_that_changes_the_coordinate_system_is_said_to(root: Path) -> None:
    view = shapes_view.view_shapes("who", "metres", root=root)
    change = view.change
    assert change is not None
    assert (change.coordinate_system_before, change.coordinate_system_after) == ("EPSG:4326", "EPSG:3857")
    assert change.geometries_changed == 3 and change.attributes_changed == 0
    assert "The coordinate system changed (EPSG:4326 to EPSG:3857)." in view.explanation
    assert "compared as they are stored, each in its own system" in view.explanation
    assert "doesn't say it moved" in view.explanation
    # Each is shown in its own coordinates: nothing is brought into the other's to compare or to draw.
    assert view.output.layer.extent == pytest.approx(list(regions().to_crs("EPSG:3857").total_bounds))
    assert view.inputs[0].shapes is not None and view.inputs[0].shapes.layer.extent == [10.0, 48.0, 14.0, 52.0]
    # The attributes didn't change, and their own fingerprint says so; the shapes' fingerprints differ.
    assert view.inputs[0].shapes.attributes.fingerprint == view.output.attributes.fingerprint
    assert view.inputs[0].shapes.fingerprint != view.output.fingerprint


def test_a_changed_coordinate_system_is_not_said_to_change_every_geometry(root: Path) -> None:
    """Geometries are compared as stored whatever the coordinate system: one named over the same coordinates
    changes none of them, and a reprojection changes only those that have coordinates."""
    renamed = shapes_view.view_shapes("who", "renamed", root=root)
    change = renamed.change
    assert change is not None
    assert (change.coordinate_system_before, change.coordinate_system_after) == ("EPSG:4326", "EPSG:4258")
    assert (change.features_matched, change.geometries_changed, change.features_changed) == (3, 0, 0)
    assert "The coordinate system changed (EPSG:4326 to EPSG:4258)." in renamed.explanation
    assert "every geometry" not in renamed.explanation
    # Reprojected: the feature with no geometry and the one whose geometry is empty are stored as they were.
    odd = shapes_view.view_shapes("who", "odd_metres", root=root)
    assert odd.change is not None and odd.change.coordinate_system_after == "EPSG:3857"
    assert (odd.change.features_matched, odd.change.geometries_changed) == (3, 1)
    assert [c.key for c in odd.change.geometry_changes] == [{"id": "both"}]


def test_shapes_read_with_a_table_are_set_against_the_shapes(root: Path) -> None:
    view = shapes_view.view_shapes("who", "labelled", root=root)
    change = view.change
    assert view.comparison == "change" and change is not None and change.input == "regions"
    assert (change.features_changed, change.geometries_changed) == (0, 0)
    assert [(c.name, c.status) for c in change.attributes.columns if c.status != "in_both"] == [("label", "added")]
    by_argument = {i.argument: i for i in view.inputs}
    assert by_argument["names"].shapes is None and by_argument["names"].unavailable == "dataset 'names' is a table"
    assert "Not shown: names: dataset 'names' is a table." in view.explanation


def test_two_sets_of_shapes_are_side_by_side(root: Path) -> None:
    view = shapes_view.view_shapes("who", "together", root=root)
    assert view.comparison == "side_by_side" and view.change is None
    assert "reads 2 sets of shapes" in view.explanation and len(view.inputs) == 2
    assert all(i.shapes is not None for i in view.inputs) and "change" not in view.whole_layer


def test_two_sets_of_shapes_one_of_which_cannot_be_shown_are_not_called_a_change(root: Path, tmp_path: Path) -> None:
    """A change is for a step that read one set of shapes. One that read two, of which one has changed since
    the run, gets no change against the other alone."""
    moved = fiji()
    moved.loc[0, "id"] = "elsewhere"
    datasets.add_dataset(write(moved, tmp_path, "geojson", "fiji"), name="fiji", root=root)
    view = shapes_view.view_shapes("who", "together", root=root)
    assert view.comparison == "side_by_side" and view.change is None and "change" not in view.whole_layer
    assert "Besides regions, the step read more, which can't be shown and may be shapes too" in view.explanation
    assert "dataset 'fiji' has changed since this run" in view.explanation
    shown = {i.argument: i for i in view.inputs}
    assert shown["regions"].shapes is not None and shown["more"].shapes is None
    assert "has changed since this run" in (shown["more"].unavailable or "")
    # An input known to be another kind of data doesn't stand in the way: the change is against the shapes.
    labelled = shapes_view.view_shapes("who", "labelled", root=root)
    assert labelled.comparison == "change" and labelled.change is not None and labelled.change.input == "regions"


def test_without_a_key_or_an_id_nothing_is_called_a_change(root: Path) -> None:
    nameless = shapes_view.view_shapes("who", "nameless", root=root)
    assert nameless.comparison == "side_by_side" and nameless.change is None and nameless.key == []
    assert "don't both have a column named 'id'" in nameless.explanation
    assert "this is not a view of what changed" in nameless.explanation
    assert nameless.output.drawing.geometries[0].key == {}
    # An `id` nobody declared a key and that names two features matches nothing, and is no error.
    doubled = shapes_view.view_shapes("who", "doubled", root=root)
    assert doubled.comparison == "side_by_side" and doubled.key == []
    assert "'id' doesn't identify a feature of the output" in doubled.explanation


def test_a_key_that_does_not_identify_a_feature_is_refused(root: Path) -> None:
    recipes.create_recipe("keyed", datasets={"regions": "regions"}, outputs=["doubled"], root=root, steps=[
        {"name": "doubled", "run": "steps/shapes.py:twice", "inputs": {"regions": "regions"}, "key": ["id"]}])
    assert recipes.run("keyed", root=root)[0].succeeded
    with pytest.raises(step_view.KeyNotUniqueError, match="doesn't identify a row of the step's output"):
        shapes_view.view_shapes("keyed", "doubled", root=root)


def test_shapes_made_from_a_steps_shapes_are_set_against_them(root: Path) -> None:
    view = shapes_view.view_shapes("who", "again", root=root)
    [read] = view.inputs
    assert (read.source, read.kind, read.unavailable) == ("edited", "step", None)
    assert view.change is not None and view.change.features_changed == 0 and view.change.features_matched == 3


def test_a_box_across_the_antimeridian_is_shown_and_drawn_as_stored(root: Path) -> None:
    view = shapes_view.view_shapes("who", "pacific", root=root)
    layer = view.output.layer
    assert layer.crosses_antimeridian and layer.extent == [178.5, -19.0, -178.2, -16.2]
    # The layer is 3.3 degrees across the line, not 358.2 round the world: so is what the drawing may leave out.
    assert shapes_view._tolerance(layer) == pytest.approx(3.3 / shapes_view.FINENESS)
    first = view.output.drawing.geometries[0]
    assert first.type == "MultiPolygon" and first.key == {"id": "taveuni"}
    longitudes = np.array(first.coordinates, dtype="float64")[..., 0]
    assert longitudes.min() == -180.0 and longitudes.max() == 180.0  # as written: nothing wrapped or joined
    assert view.change is not None and view.change.features_changed == 0


def test_a_drawing_that_leaves_points_out_says_so_and_changes_no_count(root: Path) -> None:
    view = shapes_view.view_shapes("who", "wiggly", root=root)
    drawing = view.output.drawing
    assert drawing.simplified and drawing.complete and drawing.points_stored == 1002
    assert drawing.points < 20 and drawing.tolerance == pytest.approx(0.1)
    assert "simplified for drawing" in drawing.how and "Not for measuring" in drawing.how
    assert f"{drawing.points} of their 1002 points" in drawing.how
    line, point = drawing.geometries
    assert line.type == "LineString" and len(line.coordinates) == drawing.points - 1  # type: ignore[arg-type]
    assert (point.type, point.coordinates) == ("Point", [50.0, 10.0])
    # Every drawn point is within the tolerance of the stored line.
    stored = LineString([(i / 10.0, (i % 2) * 0.001) for i in range(1001)])
    assert all(stored.distance(Point(x, y)) <= drawing.tolerance for x, y in line.coordinates)  # type: ignore[union-attr,misc]
    # The layer is the stored one's: nothing is counted or measured from the drawing.
    assert view.output.layer.extent == [0.0, 0.0, 100.0, 10.0] and view.output.layer.features == 2


def test_only_as_many_features_are_drawn_and_sampled_as_asked(root: Path) -> None:
    view = shapes_view.view_shapes("who", "same", sample=1, drawn=2, listed=0, root=root)
    drawing = view.output.drawing
    assert (drawing.shown, drawing.of, drawing.complete) == (2, 3, False)
    assert drawing.how.startswith("the first 2 of 3 features, in the layer's order")
    assert [g.row for g in drawing.geometries] == [0, 1]
    assert view.output.attributes.sample.shown == 1 and view.output.attributes.rows == 3
    assert view.inputs[0].shapes is not None and view.inputs[0].shapes.drawing.shown == 2
    none = shapes_view.view_shapes("who", "edited", drawn=0, listed=0, root=root)
    assert none.output.drawing.geometries == [] and none.output.drawing.points == 0
    assert none.change is not None and none.change.geometries_changed == 1 and none.change.geometry_changes == []
    for option in ("sample", "listed", "drawn"):
        with pytest.raises(ValueError, match=f"{option} is -1: give a number from 0 to"):
            shapes_view.view_shapes("who", "same", root=root, **{option: -1})
    with pytest.raises(ValueError, match="drawn is 5001"):
        shapes_view.view_shapes("who", "same", drawn=5001, root=root)


def test_features_with_no_geometry_an_empty_one_and_a_collection_are_drawn_as_they_are(root: Path) -> None:
    view = shapes_view.view_shapes("who", "odd", root=root)
    # Both have an `id`, and none of these ids is a region's: every feature is added and every region removed.
    assert view.change is not None
    assert (view.change.features_matched, view.change.features_added, view.change.features_removed) == (0, 3, 3)
    none, empty, both = view.output.drawing.geometries
    assert (none.type, none.coordinates, none.parts) == (None, None, [])
    assert empty.type == "Polygon" and np.array(empty.coordinates).size == 0  # a type, and no position
    assert (both.type, both.coordinates) == ("GeometryCollection", None)
    assert [(p.type, p.coordinates) for p in both.parts] == [("Point", [1.0, 2.0]),
                                                             ("LineString", [[0.0, 0.0], [1.0, 1.0]])]
    assert (view.output.layer.missing, view.output.layer.empty) == (1, 1)


def test_each_kind_of_data_is_shown_by_its_own_view(root: Path) -> None:
    with pytest.raises(ValueError, match="step 'areas' of recipe 'who' makes a table, not shapes: latris data view who areas"):
        shapes_view.view_shapes("who", "areas", root=root)
    with pytest.raises(ValueError, match="step 'same' of recipe 'who' makes shapes, not a table: latris data shapes who same"):
        step_view.view_step("who", "same", root=root)
    from latris.operations import grid_view

    with pytest.raises(ValueError, match="step 'same' of recipe 'who' makes shapes, not a grid: latris data shapes who same"):
        grid_view.view_grid("who", "same", root=root)
    with pytest.raises(NotFoundError, match="has no step 'nowhere'"):
        shapes_view.view_shapes("who", "nowhere", root=root)


def test_a_step_with_no_run_and_a_store_without_its_output_say_so(root: Path) -> None:
    recipes.create_recipe("unrun", datasets={"regions": "regions"}, outputs=["same"], root=root, steps=[
        {"name": "same", "run": "steps/shapes.py:as_they_are", "inputs": {"regions": "regions"}}])
    with pytest.raises(ValueError, match="has no run to show: run the recipe first \\(latris data run unrun\\)"):
        shapes_view.view_shapes("unrun", "same", root=root)
    run = [r for r in recipes.list_runs(root=root) if r.step == "metres"][-1]
    assert run.stored_as is not None
    gone = store.path(root, run.stored_as)
    gone.chmod(0o644)  # a stored object is read-only, and Windows won't delete one
    gone.unlink()
    with pytest.raises(ValueError, match="the output of step 'metres' can't be shown: the data store doesn't hold it"):
        shapes_view.view_shapes("who", "metres", root=root)


def test_an_input_that_has_changed_since_the_run_is_not_compared(root: Path, tmp_path: Path) -> None:
    moved = regions()
    moved.loc[0, "population"] = 1
    datasets.add_dataset(write(moved, tmp_path, "gpkg"), name="regions", root=root)
    view = shapes_view.view_shapes("who", "same", root=root)
    assert view.comparison == "output_only" and view.change is None
    assert "dataset 'regions' has changed since this run" in view.explanation
    assert view.inputs[0].shapes is None and view.output.layer.features == 3


def test_a_view_reads_no_step_code(root: Path) -> None:
    (ProjectPaths(root).data_steps_dir / "shapes.py").write_text("raise SystemExit('a view ran step code')\n",
                                                                 encoding="utf-8")
    assert shapes_view.view_shapes("who", "edited", root=root).change is not None


def test_the_drawing_is_typed_as_geojson_nests_coordinates() -> None:
    # Not "some JSON": a position, or a list of these, to any depth.
    schema = shapes_view.ShapesView.model_json_schema()
    assert schema["$defs"]["Coordinates"]["anyOf"][0] == {"items": {"type": "number"}, "type": "array"}
