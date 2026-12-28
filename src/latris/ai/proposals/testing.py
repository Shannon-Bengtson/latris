"""Proposals of tests of the model: expectations it must meet if it is right (``ProposeTests``)."""

from __future__ import annotations

from typing import Any

from pydantic import ConfigDict, Field, PrivateAttr
from pydantic.json_schema import GetJsonSchemaHandler, JsonSchemaValue
from pydantic_core import CoreSchema

from latris.ai.proposals._shared import _Base
from latris.operations.specs.test import TestAddInput
from latris.repo.layout import ProjectPaths

# What `test add` takes that a proposed test doesn't: the options of a test of a recipe's step (this prompt
# proposes tests of a model), and the model type, which the proposal names once for all its tests.
_OF_A_STEP = ("step", "inputs", "dates", "statistic")
_NOT_PROPOSED = (*_OF_A_STEP, "model_type")


class ProposedTest(TestAddInput):
    """One proposed test, in the fields `latris test add` takes (``TestAddInput``, so the two can't drift):
    the kind, what it reads, what it changes, what must be true of it, and why the model must behave so."""

    model_config = ConfigDict(extra="forbid")

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler) -> JsonSchemaValue:
        """The schema a model answers to: without the fields a proposed test doesn't take, and without the
        command line's own notes on each field."""
        schema = handler.resolve_ref_schema(handler(core_schema))
        properties: dict[str, Any] = schema.get("properties", {})
        for name in _NOT_PROPOSED:
            properties.pop(name, None)
        for said in properties.values():
            said.pop("cli", None)
        return schema

    def in_words(self) -> str:
        """The test in a line, for a reader: its statement, or its kind and what it reads."""
        return (self.statement or "").strip() or f"{self.kind} test" + (f" of {self.observe}" if self.observe else "")


class TestsProposal(_Base):
    """ProposeTests output: tests of one model type, each an expectation with its rationale.

    Applying it writes each test as `latris test add` does (through ``model_tests.add_test``), so each is
    recorded as proposed by an AI and not confirmed. Nothing is run. A test Latris refuses (a kind the model
    type can't have, a factor that isn't there) is skipped and reported (``skipped``), and the rest are
    written."""

    model_type: str = Field(..., description="The model type the tests are of, as the prompt named it.")
    proposals: list[ProposedTest] = Field(default_factory=list)
    approved_indices: list[int] | None = Field(
        None,
        description="Set after the person chooses which tests to write.",
    )
    _skipped: list[dict[str, str]] = PrivateAttr(default_factory=list)

    @property
    def skipped(self) -> list[dict[str, str]]:
        """The tests the last ``apply`` didn't write, each as ``{statement, why}``."""
        return list(self._skipped)

    def apply(self, paths: ProjectPaths) -> list[str]:
        from latris.operations.spec import OpContext
        from latris.operations.specs import test as test_spec

        if self.approved_indices is None:
            raise ValueError("No tests approved. Set approved_indices before apply().")
        self._skipped = []
        written: list[str] = []
        ctx = OpContext(root=paths.root)
        for i in dict.fromkeys(self.approved_indices):
            if i < 0 or i >= len(self.proposals):
                continue
            proposed = self.proposals[i]
            try:
                given = [name for name in _OF_A_STEP if getattr(proposed, name)]
                if given:
                    raise ValueError(f"it is a test of a step of a recipe ({given[0]}); this proposal holds tests "
                                     "of the model")
                # The same path as `latris test add`, so a proposed test is checked and recorded as a
                # person's is; who wrote it comes from the call being applied (``apply_proposal``).
                done = test_spec.add(proposed.model_copy(update={"model_type": self.model_type}), ctx)
            except (ValueError, LookupError) as exc:
                self._skipped.append({"statement": proposed.in_words(), "why": str(exc)})
                continue
            written.append(done.result.id)
        return written
