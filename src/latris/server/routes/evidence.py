"""Evidence routes: built from the operations' specs (``operations/specs/evidence.py``), as the ``evidence``
commands are."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("evidence")
