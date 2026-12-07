"""A model brought in from somewhere else: the record of the import.

A project that starts from a library model, opens a share link or builds a spec exported from another
project arrives with work already in it, and keeps the provenance that work had. The import itself is
recorded once: what was brought in, from where, by whom and when, and which things came with it. Nothing
about having been imported is a state of the things themselves.

``items`` holds a fingerprint of each thing as the source stated it, so a later change in the source (a
corrected value in the installed library model) can be found and asked about
(``operations/imports.py``). Design: docs/engineering/PROVENANCE.md → "Taken from somewhere else".
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from latris.schema._base import SchemaModel
from latris.schema.common import HumanActor, now_utc

# "file": a file in another tool's format (``operations/formats``); ``format`` names which.
ImportKind = Literal["library", "share-link", "spec", "file"]


class ImportRecord(SchemaModel):
    id: str
    kind: ImportKind
    name: str  # the model it was taken from, as a reader names it: "Asia (library)"
    library_id: str | None = None  # the library model, when it is one
    format: str | None = None  # the format it was read from, when it is a file ("links-csv")
    latris_version: str  # the Latris that built it here
    author: HumanActor  # who brought it in
    at: datetime = Field(default_factory=now_utc)
    things: list[str] = Field(default_factory=list)  # the factors, links and sources that came with it
    # Each thing the source stated, by a name a reader can follow ("factor: Smoking", "sd.constants:
    # Contact rate"), with a fingerprint of what it said.
    items: dict[str, str] = Field(default_factory=dict)


class ImportLog(SchemaModel):
    entries: list[ImportRecord] = Field(default_factory=list)
