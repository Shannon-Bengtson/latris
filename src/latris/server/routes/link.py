"""Routes built from the operation's spec (``operations/specs/link.py``), as ``latris link`` is: the link that
opens the model in the Latris app, made offline."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("link")
