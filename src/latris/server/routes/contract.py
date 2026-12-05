"""Routes built from the operations' specs (``operations/specs/contract.py`` and ``predict.py``), as the
``contract`` and ``predict`` commands are. ``POST /api/predict`` computes and returns; it records nothing."""

from __future__ import annotations

from latris.server.routes._spec import router as spec_router

router = spec_router("contract")
predict_router = spec_router("predict")
