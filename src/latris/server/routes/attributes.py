"""Routes built from the operations' specs (``operations/specs/attr.py``), as the ``attr`` commands are."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("attr")
