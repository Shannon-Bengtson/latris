"""One thing wrong with a model, as every check reports it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import ConfigDict, with_config

Severity = Literal["gap", "advisory"]


@with_config(ConfigDict(json_schema_serialization_defaults_required=True))  # every field is sent
@dataclass
class Problem:
    """One thing wrong: what it is about, what kind it is, what is wrong and, where known, how to fix it.

    ``target_id`` is the factor or link concerned (``None``: the whole model); ``label`` names it for a reader.
    A ``gap`` blocks (the model isn't complete); an ``advisory`` is worth knowing and never blocks.
    """

    target_id: str | None
    kind: str
    message: str
    severity: Severity = "gap"
    label: str = ""
    fix: str = ""
