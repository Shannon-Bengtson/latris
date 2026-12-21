"""Decisions: what was chosen where something else could have been (``latris decision …``,
``/api/provenance/decisions``)."""

from __future__ import annotations

from latris.operations.specs._entries import add_entry_op, entry_verbs

BASE = "/api/provenance/decisions"

add_entry_op("decision", BASE, "references", statement_help="The decision taken.",
             rationale_help="Why this decision was taken.", rationale_required=True,
             doc="Log an unforced modelling decision.",
             examples=[{"statement": "Leave pay out.", "rationale": "Volunteers aren't paid."}])
entry_verbs("decision", BASE, "references")
