"""Routes built from the operations' specs (``operations/specs/results.py``), as the ``results`` commands are."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("results")
