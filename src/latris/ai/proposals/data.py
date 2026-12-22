"""ProposeStep's answer: one step of a data recipe (#383). No ``apply()``: the operation that asked for it
(``operations/step_proposals.py``) checks it and makes it a draft step; nothing here writes."""

from __future__ import annotations

from pydantic import Field

from latris.ai.proposals._shared import _Base


class ProposedStep(_Base):
    """A step written from a description: the use of a template (``template`` and ``settings``) or a
    function of the project's own (``function`` and ``code``, the whole file)."""

    template: str | None = Field(None, description="A template Latris ships that does the job, by name; null "
                                 "when the step is a function written here.")
    settings: list[str] = Field(default_factory=list, description="The step's settings, each KEY=VALUE, the value "
                                "written as YAML writes it (3, [a, b], 'text').")
    function: str | None = Field(None, description="The function's name, when there is no template.")
    code: str | None = Field(None, description="The whole Python file holding the function, when there is no "
                             "template.")
    inputs: list[str] = Field(default_factory=list, description="Each data argument as ARGUMENT=NAME, NAME a "
                              "dataset or step of the recipe.")
    key: list[str] = Field(default_factory=list, description="Columns that identify a row of the output.")
    rationale: str = Field("", description="Why this step does what was asked, and anything assumed.")
