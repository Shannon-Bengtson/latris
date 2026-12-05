"""Routes built from the operations' specs (``operations/specs/et.py``), as the ``et`` commands are."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("et")
