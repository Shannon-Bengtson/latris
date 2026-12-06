"""Routes built from the operations' specs (``operations/specs/checkpoint.py``), as the ``checkpoint`` commands
are."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("checkpoint")
