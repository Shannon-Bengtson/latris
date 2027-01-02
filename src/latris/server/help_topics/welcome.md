---
title: Welcome to Latris
summary: What Latris is, what it is for, and the ideas that make the workspace hang together.
place: project
---

## What Latris is

Latris is an evidence-native modelling workbench for building, reviewing, analysing, and reporting on models you have to defend: causal and systems models, and models for evaluation, risk, decisions, arguments and equation-based calculation. It keeps the model, evidence, provenance, AI assistance, version history, and exported outputs in one auditable project.

## Core ideas

- **Inspectability is the boundary.** Latris is for models whose reasoning can be inspected, evidenced, challenged, and defended. The graph is *how* a model is made inspectable — the lens, not the limit. Models you can run but can't explain (black-box predictors) are out of scope by design.
- **Model map first.** The model map is the shared base every model type is drawn from: its factors (the things in the model — quantities, events, options, claims) and the links between them, with their definitions, evidence and review history. On its own the model map is not any model type, and a link is a general one: it says one factor bears on another. A model type gives it meaning: a cause in a causal map, a formula's input in an equation model, a gate input in a fault tree, a reason in an argument map.
- **Formal views second.** Each model type (a causal loop diagram, a Bayesian network, a fault tree, a decision tree and the rest) is a projection from the model map with model-specific rules and attributes.
- **Evidence attaches to claims.** Citations of sources and of datasets attach to attributes such as definitions, confidence, polarity, and weights.
- **AI is reviewable.** AI drafts suggestions, but the user previews, accepts, rejects, and audits what lands in the project.
- **Every change is versioned.** Project state is stored in files and committed through Git-backed history.

## Main workspace

The header's top row is the project's areas: **Data**, **References**, **Model**, **Communicate** and **Use**, with **Versions and history** on the right, reachable from everywhere. **Project Home** is to their left. Go to the area for what you came for: the datasets, the sources, the model, the reports, or the code that calls the model.

**Project Home** is where a project opens. It has one card for each area, in the header's order: what the area is for, where it stands (how many datasets, references and milestones there are, how large the model map is, which model types are chosen and where each still has work left), and a button that opens it. The Model card lists the pipeline's stages by name. Above the cards, **Next step** names the first thing in the way and links to where it is done: Frame while there is no modelling question or no model type is chosen, otherwise the stage before the first traffic light that isn't green. When every light is green it says the model is ready to share and links to Communicate.

Inside **Model**, a second row shows the modelling pipeline, with a traffic light between each stage:

1. **Frame** the question, its audience, and which model types to build.
2. **Build** the model map.
3. **Formalise** each model type: its definitions, values, ranges and scenarios.
4. **Analyse** each model, from structural and base-case analysis to uncertainty and sensitivity.
5. **Test** each model: what it must do, written down, run, and kept with what happened.
6. **Interpret** findings into claims and prose.

**Communicate** (reports, diagrams, review packs, stories and explorers for readers) and **Use** (a contract for code that runs the model) are the last two stages, and each is an area of its own in the top row. **Model** takes you back to the stage you were last at, or Build the first time (Frame while there is no modelling question). Data and References are tracks beside every stage, not stages (see "The Workflow").
