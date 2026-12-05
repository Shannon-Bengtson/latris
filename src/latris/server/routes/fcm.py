"""Routes built from the operations' specs (``operations/specs/fcm.py``), as the ``fcm`` commands are."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("fcm")
