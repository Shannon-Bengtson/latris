"""Assumptions: what is taken as true without being shown (``latris assumption …``,
``/api/provenance/assumptions``)."""

from __future__ import annotations

from latris.operations.specs._entries import add_entry_op, entry_verbs

BASE = "/api/provenance/assumptions"

add_entry_op("assumption", BASE, "references", statement_help="The assumption being made.",
             rationale_help="Why this assumption holds.", doc="Log a modelling assumption.",
             examples=[{"statement": "Hours are logged.", "target": "Workload", "rationale": "The rota says so."}])
entry_verbs("assumption", BASE, "references")
