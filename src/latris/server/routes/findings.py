"""Routes built from the operations' specs (``operations/specs/finding.py``), as the ``finding`` commands are:
``/api/findings/…``. A finding moves on the ladder through ``POST /api/maturity``."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("finding")
