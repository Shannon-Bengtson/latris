"""Routes built from the operations' specs (``operations/specs/check.py``), as the ``check`` commands are."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("check")
