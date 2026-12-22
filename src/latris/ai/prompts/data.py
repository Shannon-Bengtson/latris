"""Data prompts: a step of a recipe written from a description (docs/engineering/DATA.md → "Who it is for
first"; AI_LAYER.md → "Writing a data step")."""

from __future__ import annotations

from latris.ai.prompts._spec import PromptIntent, PromptScope, PromptSpec
from latris.ai.prompts.inputs import ProposeStepInputs

PROMPTS: dict[str, PromptSpec] = {
    "ProposeStep": PromptSpec(
        name="ProposeStep",
        title="Propose a data step",
        description="Write one step of a data recipe from a person's description: the use of a template Latris "
        "ships, with its settings, when one does the job; otherwise a plain Python function. The answer becomes "
        "a draft step, ai-proposed, that nothing runs until a person tries it.",
        inputs=ProposeStepInputs,
        template=(
            "You are writing ONE step of a data recipe, named {name!r}, in the recipe {recipe!r}.\n\n"
            "What the person wants the step to do:\n{description}\n\n"
            "THE STEP CONTRACT. A step is a plain Python function in its own file. Its ordinary parameters are "
            "its data inputs: each is handed a table (a pandas DataFrame) read from a dataset of the recipe or "
            "from another step's output. Its keyword-only parameters (after `*`) are its settings, each with a "
            "default where one makes sense. It returns one table and changes none of its inputs. It reads "
            "nothing it isn't handed: no files, no network, no other process. It imports nothing of Latris. "
            "Its docstring says, for a person who doesn't read Python, what it does and every choice it makes "
            "(how it treats missing values, ties, duplicates). Keep it short and plain.\n\n"
            "PREFER A TEMPLATE. When one of the templates below does what is asked, answer with its name in "
            "`template` and its settings in `settings` (each `KEY=VALUE`, the value written as YAML writes it), "
            "and leave `function` and `code` empty. Only when none does, write the function: its name in "
            "`function` and the whole file in `code`. The templates Latris ships, what the recipe can read "
            "(its datasets, and the steps it already has, with their columns where they are known) and the "
            "inputs the person fixed are listed above.\n\n"
            "In `inputs`, give every data argument of the function as `ARGUMENT=NAME`, NAME being one of the "
            "datasets or steps above, keeping the ones the person fixed. In `key`, the columns that identify a "
            "row of the step's output, when there are such. In `rationale`, one or two sentences a person can "
            "check: why this step does what was asked, and anything you assumed. Never invent a column the "
            "sources don't have; when the description needs one, say so in the rationale. "
            "Return a ProposedStep."
        ),
        output_hint="A ProposedStep: a template with its settings, or a function's name and file.",
        scope=PromptScope.model,
        intent=PromptIntent.action,
    ),
}
