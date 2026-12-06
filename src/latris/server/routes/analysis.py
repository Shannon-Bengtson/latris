"""Routes built from the operations' specs (``operations/specs/analyse.py``), as the ``analyse`` commands are:
``/api/analysis/…``."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("analyse")
