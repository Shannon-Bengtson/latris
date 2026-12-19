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
    assert path.read_text(encoding="utf-8") == f"location: {location}\n"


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


@pytest.mark.parametrize("location", [
    "s3://?sig=topsecret",  # no place at all, only a query
    "s3://#access_token=topsecret",
    "s3://topsecret@",
    "x://key:topsecret@",
    "s3://[topsecret",  # not a URL any library can read
    "s3://bucket/project?",
    "s3://bucket/project#",
])
def test_a_refused_url_is_never_repeated_however_malformed(location: str) -> None:
    """The second review: a URL with no place was called "not a URL" with the URL quoted, key and all."""
    from latris.schema.data_remote import validate_location

    with pytest.raises(ValueError) as refused:
        validate_location(location)
    assert "topsecret" not in str(refused.value) and location not in str(refused.value)
    assert "never a credential" in str(refused.value)


@pytest.mark.parametrize("location", ["s3://", "://", "://topsecret"])
def test_a_url_with_no_place_is_refused_without_quoting_it(location: str) -> None:
    from latris.schema.data_remote import validate_location

    with pytest.raises(ValueError, match="not a URL") as refused:
        validate_location(location)
    assert "topsecret" not in str(refused.value) and repr(location) not in str(refused.value)
