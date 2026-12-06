"""AI routes: built from the operations' specs (``operations/specs/ai.py``), as the ``ai`` commands are.

A call that proposes a change records it as pending (unless ``apply``); ``/apply/{id}`` and ``/reject/{id}``
act on it. Chains in progress are kept between requests (``operations/ai_chains.py``).
"""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("ai")
