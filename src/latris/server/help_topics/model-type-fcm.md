---
title: Fuzzy Cognitive Maps
summary: Use FCMs for weighted causal influence and semi-quantitative scenario reasoning.
place: frame.model_type
---

## What an FCM represents

A Fuzzy Cognitive Map is a weighted directed graph. Each edge has a causal strength, commonly in the range -1 to +1. Positive values reinforce; negative values counteract.

## Best for

- Participatory modelling.
- Expert-driven scenario exploration.
- Semi-quantitative causal influence.
- Systems where feedback exists but full equations are not available.

## Required attributes

FCM analysis depends on edge weights and, for simulation, node activation settings. Missing weights reduce readiness. `latris fcm weights` lists the weights set so far.

## Building the map (the `fcm` commands)

- **`latris fcm set-weight <edge> <weight>`** — a link's influence, from -1 (strongly opposes) to +1 (strongly drives).
- **`latris fcm weights`** — every weight.
- **`latris import <file> --format matrix-csv`** — a map kept as an adjacency matrix in a spreadsheet or another FCM tool: factors down the side and along the top, each cell the weight from the row's factor to the column's. `latris export model --format matrix-csv` writes one.
- **`latris fcm set-settings`** — the inference settings the map runs with, stored with the model: the transfer function (`--transfer sigmoid | tanh | step`) and its steepness (`--steepness`), the update rule (`--memory` for Stylios & Groumpos's, where each factor keeps its own previous level; `--no-memory` for Kosko's), and when a run stops (`--threshold`, `--max-iterations`). `latris fcm settings` shows them. Inference, `latris predict` and the tests of the model all run with these, so they give the same answer. The two rules settle at different levels, so a map's results are only comparable under one rule: store the one the map is meant to run with. In the editor, they are under Formalise → **Definitions** with nothing selected (the model): pick the transfer function and the update rule, and type the steepness, the settling threshold and the most steps; each change is saved on its own.

## Structural analysis

- **`latris analyse loops`**, **`propagate`**, **`drivers`** and **`paths`** read the map's directed links: its feedback loops, what a change reaches, what drives a factor, the paths between two. Each runs inside a model type that accepts it and reads that type without what you left out of it; with several such types in one model, name this one with `--type fcm`.
- **`latris analyse network`** — a row per factor: in- and out-degree (what acts on it, what it acts on), weighted degree (the summed sizes of the weights in and out), betweenness (how many shortest paths between other factors pass through it), closeness (how few steps it is from what it reaches), eigenvector centrality (linked to well-linked factors), how many factors and outcomes it reaches, and its community (a group with more links inside than out). The measures aren't defined the same way on every graph, so the result says how each was computed: degrees, betweenness, closeness and reach follow the direction of the links; eigenvector centrality and communities ignore it; a link's sign is never read; and in a map of several unconnected parts eigenvector centrality is compared within a part, not across. **`latris analyse drivers <factor>`** lists what drives a factor, upstream (`--steps 2` for the factors within two links), and **`latris analyse shortest-path <from> <to>`** gives the shortest chain of links between two.
- **`latris analyse influence`** — which factors drive the map and which follow (structural analysis by a cross-impact matrix, Godet's MICMAC). A factor's influence is how much it acts on and its dependence how much acts on it: directly, counted from its own links, and indirectly, from chains of links (the map's matrix raised to a power; `--power 3` counts chains of three links). Against the mean of the factors, each factor is **influential** (acts on much, acted on by little), a **relay** (both: a change there is passed on and comes back), **dependent** (acted on by much) or **autonomous** (little of either), and the result marks the factors whose class changes once indirect links count. With no `--power`, the power is raised until the ranking is stable; a map with feedback may never settle, and the result says so. A map without feedback counts every chain, of any length. Every link counts the same: its sign, weight or strength is not read. Recorded for the report. Like `latris analyse network`, it reads the type it is run for without what you left out of that type.

## Base-case analysis

- **`latris fcm indices`** — the map's structural indices, as FCM studies report them (Özesmi & Özesmi 2004): density (links out of those possible), the hierarchy index (0 when every factor sends as much as every other, 1 for a strict hierarchy), complexity (receivers per transmitter), and for each factor its outdegree and indegree (the summed sizes of the weights it sends and receives), its centrality (their sum) and whether it is a transmitter (only sends), a receiver (only receives) or ordinary. A link with no weight is counted as a link and adds nothing to a degree. Recorded for the report.
- **`latris fcm infer`** — run the map to its steady state (which factors end up high or low); `--clamp 'Factor=1.0'` holds a factor at a value as a scenario, and `--initial 'Factor=0.8'` starts one there and lets it move. A scenario is read against the **baseline**: the same map, settings and starting values with nothing held. Latris runs both, and gives each factor's baseline level, its level in the scenario and the **change** between them (positive for a rise), in the answer, the report and the reader's summary, so you don't subtract by hand. When the baseline doesn't settle, the result says so, and the changes are measured from where it stopped. A change smaller than the threshold the runs stop at is given as a number and not called a rise or a fall. The answer also keeps the run step by step (`trajectory` in `--json`: each factor's activation at each step, thinned to at most 200 steps for a long run), so it can be drawn. It runs with the map's stored settings. `--memory` (or `--no-memory`) and `--threshold` change the rule or how still the map must be to count as settled for that run only; the result records what it ran with. Each run is recorded (one result per scenario) and shows in the report and under **Recorded results**; `--no-record` only shows it. In the editor, Analyse → **Steady state** runs it, with the factors to hold picked from the map.

`latris results show <run> --reader` words a steady state (for a run with nothing held, which factors end highest and lowest on the map's relative 0 to 1 scale; for a scenario, which factors it moves most from the baseline, up and down, and to what level; and for either, that a run never settled), the structure, the network measures and the influence by factor name.

## How the map is drawn

In the hosted report, Word and the explorer, the map's figure carries its weights. Each link is labelled with its weight, signed, to two decimals (a weight that rounds to zero reads 0.00). A link is drawn thicker the larger its weight, and coloured by its sign: the same colours as a causal loop diagram's same and opposite directions. A link with no weight yet is dashed and unlabelled, so on this figure a dash means "no weight yet", not "no source yet". When the map's stored inference settings differ from the defaults, the caption under the figure lists them.

## Calling it from a script (contract and predict)

A weighted map can have a contract (see **Using a Model Elsewhere**). `latris contract init fcm` drafts one: factors that nothing drives become inputs a caller holds at an activation (a scenario), and factors that drive nothing (or the marked outcome) become outputs, as their activation at steady state. `latris predict -m fcm --set transport_policy_held_at=1` runs the scenario. A starting activation can be an input too. Activations are relative, from 0 to 1, so compare scenarios rather than reading the levels as amounts (`latris fcm infer --clamp` gives each factor's change from the baseline; `predict`'s outputs are levels). A map that doesn't settle returns where it stopped, with a warning.

## Practical caution

FCM weights are judgement-rich. Link weights to elicitation, evidence, or rationale so they are not mistaken for measured parameters.
