"""The public Python API: load a model, pinned to a version if you like, and call it.

    import latris

    model = latris.load("path/to/project", version="Wider channel", milestone="Signed off")
    result = model.predict({"flow_depth": 2.5})
    result["outputs"]["discharge"]["value"]      # the number
    result["warnings"]                           # e.g. an input outside its valid range
    result["provenance"]["commit"]               # exactly which version produced it
    result["provenance"]["written_with"]         # the latris it was signed off with: the one to install

This is the whole supported surface for now (``docs/engineering/PREDICT.md``). Everything under
``latris.operations`` and ``latris.schema`` is internal and may change between releases.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


class Model:
    """A model at one version, ready to be called. Build it once; ``predict`` writes nothing."""

    def __init__(self, loaded: Any) -> None:
        self._loaded = loaded

    @property
    def model_type(self) -> str:
        return self._loaded.model_type

    @property
    def commit(self) -> str | None:
        """The commit this model was loaded from."""
        return self._loaded.commit

    @property
    def contract(self) -> dict[str, Any]:
        """The contract: ``inputs`` and ``outputs`` (name, label, kind, units, default, valid range, states),
        its ``hash``, any ``problems``, and this version's ``provenance``."""
        return self._loaded.describe()

    def predict(self, inputs: dict[str, Any] | None = None, *, require: str | None = None) -> dict[str, Any]:
        """Run the model. ``inputs``: contract input name → a number (in the input's units), a string with
        units (``"250 cm"``) or a state's name. Returns ``outputs``, the ``inputs`` used, ``warnings`` and
        ``provenance``. ``require="signed-off"`` (or ``"checked"``) refuses a version that hasn't reached that rung."""
        return self._loaded.predict(inputs, require=require)

    def predict_many(self, rows: list[dict[str, Any]], *, require: str | None = None) -> list[dict[str, Any]]:
        """``predict`` for each set of inputs."""
        return self._loaded.predict_many(rows, require=require)

    @property
    def written_with(self) -> str | None:
        """The latris this version was signed off with (its milestone's, else its contract's): the one a
        pipeline should install. None when it was written before latris recorded it."""
        return self._loaded.provenance["written_with"]

    def __repr__(self) -> str:
        return f"<latris.Model {self.model_type} at {(self.commit or 'working folder')[:10]}>"


def load(path: str | Path = ".", *, ref: str | None = None, version: str | None = None,
         milestone: str | None = None, model_type: str | None = None) -> Model:
    """Load the model in the project at ``path``.

    Pin it exactly with ``version`` (a version's name) and ``milestone`` (a milestone's name on it): either
    alone works too, a version alone being its latest save. ``ref`` is the loose form: a commit, or a
    milestone's or a version's name. With none of them, the project's files as they are now. A project
    cloned from elsewhere resolves the same names. ``model_type`` says which model when the project has
    contracts for several.

    Pin the third thing in your own requirements: ``Model.written_with`` is the latris this version was
    signed off with.
    """
    from latris.operations import predict as ops

    return Model(ops.load(model_type=model_type, ref=ref, version=version, milestone=milestone, root=Path(path)))
