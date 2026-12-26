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

Use the process stepper across the top of the app:

1. **Frame** the question, its audience, and which model types to build.
2. **Build** the model map.
3. **Formalise** each model type: its definitions, values, ranges and scenarios.
4. **Analyse** each model, from structural and base-case analysis to uncertainty and sensitivity.
5. **Test** each model: what it must do, written down, run, and kept with what happened.
6. **Interpret** findings into claims and prose.
7. **Communicate**: reports, diagrams, review packs, stories and explorers for readers.
8. **Use**: a contract for code that runs the model.

Data and References are always available alongside the stepper: they are tracks beside every stage, not stages (see "The Workflow").
