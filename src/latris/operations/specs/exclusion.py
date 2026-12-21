"""Exclusions: what was left out on purpose, scope boundaries and validity limits (``latris exclusion …``,
``/api/provenance/exclusions``)."""

from __future__ import annotations

from latris.operations.specs._entries import add_entry_op, entry_verbs

BASE = "/api/provenance/exclusions"

add_entry_op("exclusion", BASE, "references", statement_help="What is being excluded.",
             rationale_help="Why it's excluded.", rationale_required=True,
             doc="Log a scope boundary, negative claim, or validity limit.",
             examples=[{"statement": "Paid staff.", "rationale": "Outside the question."}])
entry_verbs("exclusion", BASE, "references")
