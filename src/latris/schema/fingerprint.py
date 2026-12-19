"""A fingerprint: the name of a stored object, the hash of its content (docs/engineering/DATA.md → "No data in git").

Written ``sha256:<64 lowercase hex>``. The algorithm is part of the string, so a later one can sit beside it
without two fingerprints ever reading alike. The store (``repo/store.py``) names each object by one; anything
that refers to stored bytes (a dataset's registration, a step's run record) holds one.
"""

from __future__ import annotations

import hashlib
import re
from typing import Annotated

from pydantic import AfterValidator

ALGORITHM = "sha256"
PREFIX = f"{ALGORITHM}:"
_PATTERN = re.compile(r"sha256:[0-9a-f]{64}")


def validate_fingerprint(value: str) -> str:
    """Return *value* when it is a fingerprint (``sha256:`` and 64 lowercase hex digits), else raise ``ValueError``."""
    if not isinstance(value, str) or not _PATTERN.fullmatch(value):
        raise ValueError(f"not a fingerprint: {value!r} (expected 'sha256:' and 64 lowercase hex digits)")
    return value


def is_fingerprint(value: object) -> bool:
    """Whether *value* is a fingerprint."""
    return isinstance(value, str) and _PATTERN.fullmatch(value) is not None


def fingerprint_from_hex(hexdigest: str) -> str:
    """The fingerprint of a SHA-256 hex digest."""
    return validate_fingerprint(PREFIX + hexdigest)


def fingerprint_hex(fingerprint: str) -> str:
    """The 64 hex digits of a fingerprint."""
    return validate_fingerprint(fingerprint)[len(PREFIX):]


def fingerprint_of(data: bytes) -> str:
    """The fingerprint of *data*."""
    return fingerprint_from_hex(hashlib.sha256(data).hexdigest())


# A field that holds a fingerprint: ``digest: Fingerprint``.
Fingerprint = Annotated[str, AfterValidator(validate_fingerprint)]
