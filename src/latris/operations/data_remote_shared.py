"""A shared project's data remote: reached with a short-lived credential from the collaboration service
(docs/engineering/DATA.md → "No data in git"; #380).

A project shared through the collaboration service can keep its data objects with the service. Its
``data/remote.yaml`` then names the place the service gave it, and nobody holds a key to that place: a
signed-in member asks the service for a credential (``operations/sync.data_credential``) that reaches
this project's objects only and lapses within the hour. ``open_for`` is what ``data push`` and ``data
pull`` open their remote with: for such a project it asks the service, uses the answer, and asks again
shortly before it lapses (``repo/store_remote.RenewedRemote``); for every other remote it opens the
place as before, with whatever the environment holds.

**Which remotes are the service's.** The service keeps each project's objects at a place that ends with
the project's own id, the same for every member. So a remote is the service's when the project is shared
(``latris sync share`` or ``latris sync clone`` recorded its id in this copy's git configuration) and the
last part of the place is that id. This is told from the project alone, with no network, so someone who
isn't signed in is told to sign in and isn't sent to the environment for a key nobody has. The service's
answer names the place too, and a credential is used only for a remote that is exactly that place: one
the service doesn't answer for is never handed its credential.

**Nothing is written.** The credential is held in memory for the length of the command, handed to the
filesystem library as its options, and kept out of every message. The keyring entry ``latris sync
login`` made is the only thing on the machine, as before (CLAUDE.md → "Working principles": no secrets on
disk).
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from latris.operations import sync
from latris.repo import store_remote

# The service's answer, under the names the filesystem library for its storage takes them by.
_OPTIONS = {"account": "account_name", "sas_token": "sas_token"}


def shared_project_id(root: Path, location: str) -> str | None:
    """The project's id with the collaboration service when *location* is the place the service keeps
    this project's objects at; ``None`` for any other remote, and for a project that isn't shared."""
    project_id = sync.project_id(root=root)
    if not project_id:
        return None
    last = re.split(r"[\\/]", location.rstrip("/\\"))[-1]
    return project_id if last == project_id else None


def open_for(root: Path, location: str) -> store_remote.Remote:
    """The remote at *location*, for the project at *root*: with a credential from the collaboration
    service when it is the service's place for this project, otherwise as the environment reaches it."""
    project_id = shared_project_id(root, location)
    if project_id is None:
        return store_remote.open_remote(location, root)
    return store_remote.RenewedRemote(location, root, lambda: _access(project_id, location))


def _access(project_id: str, location: str) -> store_remote.Access:
    """Ask the service for a credential and read its answer. ``SyncError`` when there is none to be had,
    or the answer isn't one for this remote."""
    answer = sync.data_credential(project_id)
    place = answer.get("remote")
    if not isinstance(place, str) or place.rstrip("/") != location.rstrip("/"):
        # The place the service names is repeated only when it is a place: nothing else of the answer is.
        named = place if isinstance(place, str) and _is_a_place(place) else "<the service's place>"
        raise sync.SyncError(
            "the collaboration service keeps this project's data at another place than data/remote.yaml "
            f"names, so its credential wasn't used. Name the service's place: `latris data remote set {named}`"
        )
    options = {theirs: answer.get(ours) for ours, theirs in _OPTIONS.items()}
    expires_at = _when(answer.get("expires_at"))
    held = {name: value for name, value in options.items() if isinstance(value, str) and value}
    if expires_at is None or len(held) != len(options):
        raise sync.SyncError(
            "the collaboration service's answer isn't a credential this version of Latris can use; "
            "update Latris (`pip install -U latris`)"
        )
    return store_remote.Access(options=held, expires_at=expires_at)


def _is_a_place(value: str) -> bool:
    from latris.schema.data_remote import validate_location

    try:
        validate_location(value)
    except ValueError:
        return False
    return True


def _when(value: object) -> datetime | None:
    """The time *value* names (ISO 8601, with its offset), or ``None`` when it names none."""
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None
