---
title: When the AI asks you
summary: Six checkpoints where an AI building a model stops and asks the person, and how skips show in the report.
place: ai
---

## Why it asks

An AI building a model for you — in a chat with the Latris connector, or running `latris` commands — knows the sources but not your situation. So at each phase of the workflow it stops at a **checkpoint** and asks you a few specific questions, built from the model it has so far:

1. **Framing** (Frame → Build) — what's happening and the decision the model informs, who will read it, what you expect the answer to be, and whether there is a number the decision turns on (recorded as a decision threshold once the factor it is about is on the map).
2. **Structure** (Build → Formalise) — the factors it has mapped: is anything missing, which of them can you change, and is its least-supported link right?
3. **Values** (Formalise → Analyse) — the few estimates the answer depends on most (found by sensitivity analysis): are they right? While the model has no test, it also asks what the model must do if it is right, so your answer can be recorded as a test before you see a result.
4. **Surprise** (Analyse → Test) — the result next to what you expected: does it match what you see?
5. **Testing** (Test → Interpret) — each test that failed: is the model wrong, or do you accept it, and why? And the tests the AI wrote itself: is each something the model must do?
6. **Audience** (Interpret → Communicate) — the reader the report is for, and what they'll push back on.

At most three questions at a time, except at framing, which asks everything it needs once (up to four). Nothing is blocked: the AI can carry on without you, but only by saying so.

## What gets recorded

Your answers are recorded in your words, with the agent that relayed them (`latris checkpoint record`). If you tell the AI to carry on alone, it records the skip and why (`latris checkpoint skip`), or — if you say "just build" — stops asking for the rest of the model (`latris checkpoint pace just-build`). Answers are not a sign-off; approving the model is a separate step.

The report's **What the person reviewed** section lists each checkpoint: what you said, what was skipped and why, and what was never asked. The client report names the checkpoints you answered or had skipped and counts the rest, with the full list in its Technical appendix. A reader can tell a model you shaped from one the AI built alone.

## When it applies

Only to models an AI built: when most factors were added by a person, no checkpoint opens. A person at a terminal isn't prompted; `latris checkpoint show` lists the checkpoints and the one open now. A reviewed structure opens again if the AI later grows the map a lot, and the testing checkpoint opens again for a failure or an AI-written test you haven't seen.

The testing checkpoint asks about tests an AI agent wrote while building. Tests you ask for yourself (`latris ai call run ProposeTests`, see AI Assistance) wait the same way: each stays AI-proposed until you confirm it.
