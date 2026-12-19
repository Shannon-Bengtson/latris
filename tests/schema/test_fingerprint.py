"""A fingerprint is ``sha256:<64 lowercase hex>``, validated wherever a model holds one (#355)."""

from __future__ import annotations

import hashlib

import pytest
from pydantic import BaseModel, ValidationError

from latris.schema import Fingerprint, fingerprint_of, validate_fingerprint
from latris.schema.fingerprint import fingerprint_from_hex, fingerprint_hex, is_fingerprint


class Holder(BaseModel):
    digest: Fingerprint


GOOD = "sha256:" + hashlib.sha256(b"abc").hexdigest()


def test_the_fingerprint_of_bytes_is_their_sha256() -> None:
    assert fingerprint_of(b"abc") == GOOD
    assert fingerprint_hex(GOOD) == hashlib.sha256(b"abc").hexdigest()
    assert fingerprint_from_hex(fingerprint_hex(GOOD)) == GOOD


@pytest.mark.parametrize("bad", [
    "", "sha256:", GOOD.upper(), GOOD[:-1], GOOD + "0", GOOD.replace("sha256:", "sha1:"),
    GOOD.replace("sha256:", ""), " " + GOOD, GOOD + "\n", "sha256:" + "g" * 64,
])
def test_anything_else_is_refused(bad: str) -> None:
    assert not is_fingerprint(bad)
    with pytest.raises(ValueError, match="not a fingerprint"):
        validate_fingerprint(bad)
    with pytest.raises(ValidationError):
        Holder(digest=bad)


def test_a_model_round_trips_it() -> None:
    held = Holder(digest=GOOD)
    assert Holder.model_validate_json(held.model_dump_json()) == held
    assert held.model_dump() == {"digest": GOOD}
