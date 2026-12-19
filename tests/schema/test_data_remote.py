"""The data store's remote as a stored file: a place, never a credential (#361)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from latris.repo.yaml_io import dump_model, load_model
from latris.schema import DataRemote
from latris.schema.data_remote import is_url


@pytest.mark.parametrize("location", ["../shared/volunteers-data", "/srv/data/volunteers", r"D:\data\volunteers",
                                      "s3://bucket/volunteers", "gs://bucket/a/b", "https://example.org/store",
                                      "memory://store"])
def test_a_place_round_trips(tmp_path: Path, location: str) -> None:
    path = tmp_path / "remote.yaml"
    dump_model(DataRemote(location=location), path)
    assert load_model(DataRemote, path) == DataRemote(location=location)
    assert path.read_text(encoding="utf-8").strip() == f"location: {location}".strip() or location in path.read_text()


def test_the_place_is_trimmed() -> None:
    assert DataRemote(location="  ../data \n").location == "../data"


@pytest.mark.parametrize("location", [
    "s3://key:secret@bucket/volunteers",  # a user name and password
    "https://token@example.org/store",  # a user name alone is a token as often as not
    "https://example.org/store?sig=abc123",  # a signed URL
    "https://example.org/store#access_token=abc",
])
def test_a_url_that_carries_a_credential_is_refused(location: str) -> None:
    with pytest.raises(ValidationError, match="never a credential"):
        DataRemote(location=location)


@pytest.mark.parametrize("location", ["", "   ", "s3://", "one\ntwo"])
def test_no_place_is_refused(location: str) -> None:
    with pytest.raises(ValidationError):
        DataRemote(location=location)


def test_an_unknown_field_is_refused() -> None:
    with pytest.raises(ValidationError):
        DataRemote.model_validate({"location": "../data", "password": "x"})


def test_a_url_is_told_from_a_folder() -> None:
    assert is_url("s3://bucket/x") and is_url("file:///srv/x")
    assert not is_url("../data") and not is_url(r"C:\data") and not is_url("/srv/data")
