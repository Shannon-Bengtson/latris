"""Routes built from the operations' specs (``operations/specs/elicit.py``), as the ``elicit`` commands are."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("elicit")
