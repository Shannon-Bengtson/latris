"""Contributions: what was said in a session's activities (``latris contribution …``,
``/api/provenance/contributions``). One is recorded with ``latris session answer`` and is never edited or
removed (``schema/provenance.VERBS_NOT_FOR``), so this declares the shared verbs it has and no ``add``."""

from __future__ import annotations

from latris.operations.specs._entries import entry_verbs

BASE = "/api/provenance/contributions"

entry_verbs("contribution", BASE, "references")
