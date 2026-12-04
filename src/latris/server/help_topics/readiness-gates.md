---
title: Readiness Gates
category: workflow
summary: What the red, yellow, and green phase indicators mean.
place: checks
---

## What readiness checks do

Readiness checks look for the minimum material needed to move from one phase to the next. They are guardrails, not a judgement that the model is complete.

## Traffic lights

- **Red** means the next phase is blocked until required items exist.
- **Yellow** means the phase can be entered, but some important evidence, attributes, or review items are thin.
- **Green** means the project has the expected inputs for the transition.

## Typical blockers

- Frame -> Build: no modelling question defined.
- Build -> Formalise: fewer than 3 nodes, or the graph is not a single connected network (orphan nodes or separate sub-graphs). A factor that has a role in a formal type (an MCDA option, a system-dynamics stock or flow) still joins the factors on either side of it; a group made only of such factors is not counted as an orphan.
- Formalise -> Analyse: no model type selected, a selected model is structurally incomplete (e.g. CLD without loops, DAG with a cycle), or required attributes (e.g. polarity for CLD, weights for FCM) are missing.
- Analyse -> Test: never blocks; yellow when nothing from the analysis has been kept yet (no recorded finding or analysis result).
- Test -> Interpret: never blocks; yellow when no tests are recorded, when a test failed and nobody has accepted the failure, or when tests have not run on the model as it is. The report says the same.
- Interpret -> Communicate: red with no structural summary with claims; yellow while the handover check still lists something to do before the model is ready to share.

## How to resolve issues

Use the phase tools instead of working around the gate. Set the modelling question in Frame, add evidence anytime via the Data and References buttons, create entities and edges in Build, select and parameterise model types in Formalise, and generate prose in Interpret before using those sections in reports.
