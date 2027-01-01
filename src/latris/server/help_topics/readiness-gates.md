---
title: Checks and Gates
summary: What the structure check says, and what the red, yellow, and green stage gates mean.
place: checks
---

## Checks and gates

A **check** is a fact about the model, at any stage: is each model type's structure complete (its problems, and a score out of 100), does every reference between the project's files resolve, do two stores contradict each other. A **gate** is what a stage asks before the model moves on: it puts the checks together with what the stage before should have left (a question, a connected map, link values, recorded results, tests, an interpretation), and lists what is left, each with what to do. Gates are guardrails, not a judgement that the model is complete.

From the command line: `latris check structure` (each type's problems; `--type` for one), `latris check integrity`, `latris check coherence`, and `latris gate` (every gate) or `latris gate <stage>` (the gate into that stage).

## Traffic lights

- **Red** means an item blocks the next stage until it is put right (and every gate after a red one is red too).
- **Yellow** means the stage can be entered, but something is left: evidence, values, tests or review items are thin.
- **Green** means nothing is left for that gate.

## Where the app shows them

Inside Model, the lights are drawn between the pipeline's stages, each with its gate's summary. Communicate and Use are areas of their own, outside that row, so they say it in words: under the row where the model type is chosen, one line gives the summary of the gate into Communicate whenever it isn't green, with a link to the stage in Model that puts it right. When that gate is red only because an earlier one is, the line gives the earlier gate's summary and stage. Green shows nothing. Communicate's **Ready to share?** lists the same gate item by item.

## Typical blockers

- Frame -> Build: no modelling question defined.
- Build -> Formalise: fewer than 3 nodes, or the graph is not a single connected network (orphan nodes or separate sub-graphs). A factor that has a role in a formal type (an MCDA option, a system-dynamics stock or flow) still joins the factors on either side of it; a group made only of such factors is not counted as an orphan.
- Formalise -> Analyse: no model type selected, a selected model is structurally incomplete (e.g. CLD without loops, DAG with a cycle), or required attributes (e.g. polarity for CLD, weights for FCM) are missing.
- Analyse -> Test: never blocks; yellow when nothing from the analysis has been kept yet (no recorded finding or analysis result).
- Test -> Interpret: yellow when no tests are recorded, when a test failed and nobody has accepted the failure, or when tests have not run on the model as it is (the report says the same), and while variables the completeness check found the question needs are missing. Those block (red) only where the project sets `completeness_gate_blocking`; while they do, AI prose for Interpret is refused. The gate is also yellow, and never red, while a decision threshold has no source, assumption or decision about it.
- Interpret -> Communicate: red with no structural summary with claims; yellow while the handover list (`latris gate communicate`) still has something to do before the model is ready to share.

## How to resolve issues

Use the phase tools instead of working around the gate. Set the modelling question in Frame, add evidence anytime via the Data and References buttons, create entities and edges in Build, select and parameterise model types in Formalise, and generate prose in Interpret before using those sections in reports.
