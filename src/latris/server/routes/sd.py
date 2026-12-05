"""System Dynamics routes: built from the operations' specs (``operations/specs/sd.py``), as the ``sd``
commands are."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("sd")
