"""A shapes registration and a shapes step's record round-trip through their files (#371)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from latris.repo.yaml_io import dump_jsonl_append, dump_model, iter_jsonl, load_model
from latris.schema import (
    ColumnSpec,
    ColumnSummary,
    Dataset,
    DatasetLibrary,
    HumanActor,
    ShapesInfo,
    ShapesLayer,
    ShapesSummary,
    StepRun,
    new_id,
)
from latris.schema.datasets import KIND_SAID
from latris.schema.fingerprint import fingerprint_of

LAYER = dict(features=3, geometry_column="geometry", geometry_types={"MultiPolygon": 1, "Polygon": 2}, missing=0,
             empty=0, coordinate_system="EPSG:4326", coordinate_system_name="WGS 84", geographic=True,
             extent=[178.5, -19.0, -178.2, -16.2], crosses_antimeridian=True)


def test_a_shapes_dataset_round_trips(tmp_path: Path) -> None:
    info = ShapesInfo(**LAYER, layer="islands", not_found=[], fingerprint=fingerprint_of(b"shapes"),
                      rules="latris-shapes/1")
    dataset = Dataset(id=new_id("dataset"), name="islands", description="", kind="shapes", format="gpkg",
                      source_type="file", location="islands.gpkg", fingerprint=fingerprint_of(b"file"), size=10,
                      rows=3, columns=[ColumnSpec(name="id", dtype="string")], shapes=info)
    library = DatasetLibrary(entries=[dataset])
    dump_model(library, tmp_path / "datasets.yaml")
    assert load_model(DatasetLibrary, tmp_path / "datasets.yaml") == library
    # A registration written before shapes existed still reads: the new field is optional.
    table = Dataset(id=new_id("dataset"), name="rain", description="", source_type="file", location="rain.csv",
                    fingerprint=fingerprint_of(b"csv"), size=3)
    assert (table.kind, table.shapes) == ("table", None)


def test_a_shapes_run_round_trips(tmp_path: Path) -> None:
    summary = ShapesSummary(**LAYER, columns=[
        ColumnSummary(name="id", type="string", missing=0, distinct=3),
        ColumnSummary(name="population", type="int64", missing=0, distinct=3, minimum=0, maximum=1200, mean=500.0,
                      std=510.0)])
    run = StepRun(id=new_id("data-run"), step_id=new_id("step"), step="near", recipe_id=new_id("recipe"),
                  recipe="who", recipe_commit="", succeeded=True, author=HumanActor(name="Ana", email="a@example.org"),
                  duration_seconds=0.1, output_type="shapes", output=fingerprint_of(b"shapes"),
                  stored_as=fingerprint_of(b"parquet"), shapes=summary)
    dump_jsonl_append(run, tmp_path / "runs.jsonl")
    assert list(iter_jsonl(StepRun, tmp_path / "runs.jsonl")) == [run]
    # A shapes record keeps its attributes' statistics in ``shapes``, and the table's fields stay a table's.
    assert (run.rows, run.columns, run.grid) == (None, [], None)
    # A table's record, written before shapes existed, still reads.
    table = StepRun.model_validate({k: v for k, v in run.model_dump(mode="json").items()
                                    if k not in ("shapes", "output_type")})
    assert (table.output_type, table.shapes) == (None, None)


def test_what_is_not_one_is_refused() -> None:
    with pytest.raises(ValidationError):
        ShapesInfo(**LAYER, fingerprint="not-a-fingerprint", rules="latris-shapes/1")
    with pytest.raises(ValidationError):
        ShapesLayer(features=1, geometry_column="geometry", outline="x")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        Dataset(id=new_id("dataset"), name="s", description="", kind="outline", source_type="file",  # type: ignore[arg-type]
                location="s", fingerprint=fingerprint_of(b"s"), size=1)


def test_every_kind_has_the_words_a_sentence_names_it_by() -> None:
    from typing import get_args

    from latris.operations import data_kinds
    from latris.schema.datasets import DatasetKind
    from latris.schema.recipes import DataType

    assert set(KIND_SAID) == set(get_args(DatasetKind)) == set(get_args(DataType)) == set(data_kinds.KINDS)
    assert {name: kind.said for name, kind in data_kinds.KINDS.items()} == KIND_SAID
    assert len({kind.view for kind in data_kinds.KINDS.values()}) == len(data_kinds.KINDS)
