"""The data store's remote: where a project's stored objects are pushed to and pulled from
(docs/engineering/DATA.md → "No data in git").

One committed file, ``data/remote.yaml``, holding one field: the place. A place is a folder (a path, read
from the project's root when it is relative) or a URL a filesystem library can reach. It is never a
credential: a URL with a user name, a password, a query or a fragment is refused, since those are where a
key or a token is written (``CLAUDE.md`` → "No secrets on disk"). Credentials come from the environment or
the filesystem library's own configuration, or, for a shared project whose remote is the collaboration
service's, from the service, for the length of a command (``operations/data_remote_shared.py``).
"""

from __future__ import annotations

from urllib.parse import urlsplit

from pydantic import field_validator

from latris.schema._base import SchemaModel


def is_url(location: str) -> bool:
    """Whether *location* is a URL (``scheme://…``) and not a folder's path."""
    return "://" in location


def validate_location(value: str) -> str:
    """Return *value*, trimmed, when it names a place and carries no credential; else raise ``ValueError``."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("a remote needs a place: a folder's path, or a URL such as s3://bucket/project")
    location = value.strip()
    if any(ch in location for ch in "\n\r\0"):
        raise ValueError("a remote's place is one line")
    if is_url(location):
        # Nothing raised here repeats the URL: a refused one may carry a key, and an error is printed. So
        # the credential is looked for first, and a URL that can't be read is refused without quoting it.
        try:
            parts = urlsplit(location)
        except ValueError:
            parts = None
        if parts is None or "@" in parts.netloc or parts.query or parts.fragment or "?" in location or "#" in location:
            raise ValueError(
                "a remote is a place, never a credential: give a URL of the form scheme://place (such as "
                "s3://bucket/project) without a user name, password, query or fragment, and keep keys in the "
                "environment or the filesystem library's own configuration"
            )
        if not parts.scheme or not (parts.netloc or parts.path):
            raise ValueError("not a URL (expected scheme://place, such as s3://bucket/project)")
    return location


class DataRemote(SchemaModel):
    """Where the project's stored objects are pushed to and pulled from."""

    location: str

    @field_validator("location")
    @classmethod
    def _a_place_never_a_credential(cls, value: str) -> str:
        return validate_location(value)
