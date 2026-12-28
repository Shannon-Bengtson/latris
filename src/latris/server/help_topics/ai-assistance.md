---
title: AI Assistance
summary: How Latris uses AI for proposals, review, citations, interpretation, and report drafting.
place: ai
---

## AI role

AI in Latris is a drafting and review assistant. It can propose model structure, citations, challenges, evidence gaps, peer-review comments, interpretation prose, and report sections.

## Review contract

AI output should pass through preview and approval before it changes project state. Accepted AI contributions are recorded so later reviewers can see where AI was involved: everything an approved proposal adds is marked AI-proposed, names the model, and points at the recorded AI call that proposed it. Approving a proposal adds it to the model; it doesn't mark it checked. That is a separate step, and only a person's.

## Bring your own key

The backend uses a provider-agnostic AI layer. API keys are managed outside the project content and are not committed into the model.

## Good use cases

- Draft candidate nodes and edges.
- Suggest missing connections.
- Challenge a relationship.
- Suggest citations for a claim.
- Identify evidence gaps.
- Draft interpretation prose from accepted findings.
- Propose assumptions, decisions and open questions about a factor, a link or a step of a data recipe.
- Propose tests of the model: what it must do if it is right.

## Asking for tests

You can ask the AI for tests of a model type: `latris ai call run ProposeTests` (add `-i model_type=<type>` when the project has several, and `-i focus="..."` to say what the tests should be about). The AI reads the model, the kinds of test that model type can have and the tests already written. It is never shown the model's results, because an expectation written after seeing the result proves little.

Its answer is a numbered list of tests, each with what it changes, what it reads, what must be true and why. Nothing is written until you apply it: `latris ai apply <id>` writes them all, and `--item N` only the ones you choose. A test Latris can't write (it names a factor the model doesn't have, or a kind of test this model type can't have) is skipped, and you are told which and why.

Each test written this way is marked AI-proposed and waits for you to check it: read it, and when it says something the model must do, confirm it with `latris test confirm <id>`. Applying the proposal runs nothing; `latris test run` does.

## Human responsibility

The modeller remains responsible for accepting, editing, or rejecting proposals. Treat AI as a source of candidate work, not as an authority.

## AI agents using the command line

When an AI agent (such as Claude Code) runs `latris` commands, Latris recognises it and records what it adds as AI-proposed. Each change it saves notes the agent. Approvals, reviews, sign-offs and resolved challenges are a person's judgement: the agent records one only when you have reviewed the item yourself and asked it to, and the change history says it was recorded on your instruction. This catches the ordinary case; it can't stop an agent that sets out to hide itself. Approve in the Latris app when you need an approval that only you could have made.
