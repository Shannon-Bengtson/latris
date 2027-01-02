"""Provenance routes: built from the operations' specs, as the commands are.

``GET /api/provenance`` (``operations/specs/provenance.py``) is what an editor draws one panel from, for every
kind of thing: with ``target`` (or ``model=true``) the block for that thing, with neither the register of every
entry. Each kind of entry has its routes under ``/api/provenance/<kinds>`` (``specs/assumption.py`` …, the
shared verbs from ``specs/_entries.py``); sessions (``specs/session/``) and predictions are records of another sort. Challenges and
evidence have routes of their own (``challenges.py``, ``evidence.py``).
"""

from __future__ import annotations

from fastapi import APIRouter

from latris.server.routes._spec import router as spec_router

GROUPS = ("provenance", "assumption", "decision", "exclusion", "question", "signoff", "contribution", "session",
          "prediction")

router = APIRouter()
for group in GROUPS:
    router.include_router(spec_router(group))
