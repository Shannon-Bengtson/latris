"""The record of an import round-trips, with the format of a file brought in."""

from __future__ import annotations

from pathlib import Path

from latris.repo.yaml_io import dump_model, load_model
from latris.schema.common import HumanActor
from latris.schema.imports import ImportLog, ImportRecord


def test_a_file_import_round_trips(tmp_path: Path) -> None:
    record = ImportRecord(
        id="import_01", kind="file", name="links.csv", format="links-csv", latris_version="1.0.0",
        author=HumanActor(name="R. Haddad", email="r@example.invalid"), things=["node_1"],
        items={"factor: Training": "abc"},
    )
    path = tmp_path / "imports.yaml"
    dump_model(ImportLog(entries=[record]), path)
    assert load_model(ImportLog, path).entries == [record]


def test_a_record_written_before_formats_still_reads() -> None:
    old = {"id": "import_01", "kind": "library", "name": "Asia (library)", "latris_version": "0.20.0",
           "author": {"kind": "human", "name": "R. Haddad", "email": "r@example.invalid"}}
    assert ImportRecord.model_validate(old).format is None
