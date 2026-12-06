"""Routes built from the operation's spec (``operations/specs/gate.py``), as ``latris gate`` is: can the model
move on to the next stage, and what is left?"""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("gate")
