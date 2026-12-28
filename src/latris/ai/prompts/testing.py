"""The prompt that proposes tests of the model (docs/engineering/MODEL_TESTING.md)."""

from __future__ import annotations

from latris.ai.prompts._spec import PromptIntent, PromptScope, PromptSpec
from latris.ai.prompts.inputs import ProposeTestsInputs

PROMPTS: dict[str, PromptSpec] = {
    "ProposeTests": PromptSpec(
        name="ProposeTests",
        title="Propose tests",
        description="Propose tests of one model type: what the model must do if it is right.",
        inputs=ProposeTestsInputs,
        template=(
            "You are proposing TESTS of a model: expectations the model must meet if it is right. A test says "
            "what to change in the model, what to read from it, and what must then be true (its criterion), "
            "with a rationale: why a model that is right must behave this way. The rationale comes from the "
            "subject (a mechanism, a conservation, a limit, a published finding), never from the model itself: "
            "'because the link says so' tests nothing.\n\n"
            "YOU ARE NOT SHOWN THE MODEL'S RESULTS, on purpose: an expectation set after seeing the result "
            "proves little. Don't ask for them, don't guess what the model currently gives, and don't write a "
            "criterion to fit what you think it gives. Write what must be true, and let the run decide. A test "
            "the model fails is as useful as one it passes.\n\n"
            "RULES.\n"
            "- Use only the kinds of test listed for this model type, and give each test only the options its "
            "kind takes, with every option it needs.\n"
            "- Name factors exactly as the model lists them (the label in quotes, without the quotes). Never "
            "invent a factor, a state, a dataset or a scenario.\n"
            "- Prefer what the subject settles without a number: the direction of a response, an extreme "
            "condition, a limiting case, an ordering. Give bounds or a value only where the subject gives "
            "them, and say where from in the rationale.\n"
            "- A kind that cites a source takes `source` only as a key from the references listed. Never "
            "invent a reference; when none fits, don't propose that kind.\n"
            "- Don't repeat a test already written, or one a person rejected.\n"
            "- Propose 3 to 8 tests that would each tell a reader something different if it failed. Fewer, "
            "when the model is small, is better than padding.\n\n"
            "Every test you propose is recorded as proposed by an AI and waits for a person to confirm it; "
            "nothing is run. Return a TestsProposal."
        ),
        output_hint="A TestsProposal with model_type and a list of tests in the fields `latris test add` takes.",
        scope=PromptScope.model,
        intent=PromptIntent.action,
    ),
}
