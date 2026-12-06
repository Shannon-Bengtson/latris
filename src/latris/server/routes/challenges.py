"""Challenge routes: built from the operations' specs (``operations/specs/challenge.py``), as the
``challenge`` commands are."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("challenge")
