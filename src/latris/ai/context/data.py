"""Data prompts' context: a recipe's step written from a description (ProposeStep, #383)."""

from __future__ import annotations

from typing import Any

from latris.ai.context._shared import SYSTEM_PREAMBLE, ContextPack, _foundation_summary, _load_foundation
from latris.repo.layout import ProjectPaths


def _build_propose_step(paths: ProjectPaths, inputs: dict[str, Any]) -> ContextPack:
    """Context for ProposeStep: the project, the step contract and the templates (in the prompt), what the
    recipe can read with its columns where they are known, and the inputs the person fixed. Reads tables and
    run records; runs nothing."""
    from latris.ai import prompts as prompt_mod
    from latris.operations import recipes, step_proposals

    recipe = recipes.get_recipe(str(inputs["recipe"]), paths.root)
    fixed = inputs.get("inputs") or {}
    template = prompt_mod.get("ProposeStep").template.format(
        name=inputs["name"], recipe=recipe.name, description=inputs["description"])
    # What the recipe can read and the templates are worked out here, not given as inputs, so they go into the
    # message beside the template rather than through a placeholder.
    blocks = [
        "Templates Latris ships:\n" + ("\n".join(step_proposals.templates()) or "(none)"),
        "What the recipe can read:\n" + ("\n".join(step_proposals.sources(paths, recipe))
                                         or "(nothing yet: the recipe reads no dataset)"),
        "Inputs the person fixed (argument = what it reads):\n"
        + ("\n".join(f"- {a} = {s}" for a, s in fixed.items()) or "(none: choose them)"),
    ]
    user = _foundation_summary(_load_foundation(paths)) + "\n\n".join(blocks) + "\n\n" + template
    return ContextPack(system=SYSTEM_PREAMBLE, user=user, target_ids=[recipe.id])
