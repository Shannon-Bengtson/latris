---
title: Create and Open Projects
summary: How projects are created, what a project contains, and what must be configured first.
place: project
---

## Project foundations

Every project starts with a modelling question or decision statement. This foundation tells the app, the AI prompts, readiness checks, and exports what the model is meant to answer.

## Requirements

Latris uses Git under the hood for version history and human accountability. You do not need to understand Git commands or workflows; the app presents history as versions, milestones, alternatives, compare, and undo. Undo (Ctrl+Z) takes back your last change and can be repeated to step further back; Redo (Ctrl+Shift+Z or Ctrl+Y) puts a change back. Deleting several selected factors and links is one change, so one undo puts them all back. Both add to the history rather than erasing it, so nothing is ever lost.

## Project contents

A Latris project contains:

- `project.yaml` for the foundation and selected model types.
- `research-base/` for references and notes.
- `substrate/` for the model map: its factors, links, attributes, mappings, and evidence links.
- `views/` for each model type you use: its view, roles and values. Empty until you choose a type; the model map is not any type by default.
- `data/` for registered datasets (their bytes are in the data store, outside git), recipes and their steps, and the record of each step's run.
- `provenance/` for assumptions, decisions, questions, sign-offs, sessions, predictions, and exclusions.
- `ai/` for AI interactions and challenge records.
- `reports/` for draft reports and generated report content.

## First practical path

1. Create or open a project from the landing page.
2. Set the modelling question in Frame (or on Project Home).
3. Build the model map.
4. Move through the stages: Frame, Build, Formalise, Analyse, Interpret, Communicate and Use. Data and References are always available as the evidence basis.
