"""Questions: what isn't settled, open until answered or abandoned (``latris question …``,
``/api/provenance/questions``)."""

from __future__ import annotations

from latris.operations.specs._entries import add_entry_op, entry_verbs

BASE = "/api/provenance/questions"

add_entry_op("question", BASE, "references", statement_help="The open question.", rationale_help="Why it matters.",
             doc="Log an unresolved question.",
             examples=[{"statement": "Does burnout lag workload?", "target": "Workload -> Burnout"}])
entry_verbs("question", BASE, "references")
