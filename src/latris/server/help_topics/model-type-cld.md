---
title: Causal Loop Diagrams
summary: Use CLDs for feedback structure, polarity, and reinforcing or balancing loops.
place: frame.model_type
---

## What a CLD represents

A Causal Loop Diagram is a directed graph where edges carry polarity. A positive edge means the source and target move in the same direction, all else equal. A negative edge means they move in opposite directions.

## Best for

- Feedback-rich systems.
- Policy and systems thinking.
- Explaining reinforcing and balancing loops.
- Early-stage system dynamics work.

## Required structure

A CLD must contain at least one feedback loop. Loops are the defining feature of the formalism — an acyclic directed graph is a causal map or DAG, not a CLD. Readiness for a CLD will not pass until at least one loop closes.

## Required attributes

CLD analysis depends on edge polarity. Missing polarity weakens readiness and prevents useful loop classification.

A link's polarity is one of three: `+` (the two move the same way), `-` (opposite ways) or `~` (ambiguous: it depends, or isn't known). Set it with `latris view set cld "Cars -> Exhaust" polarity + --rationale "more cars, more exhaust"`; in the app, in the link's inspector. An ambiguous link carries no sign: a loop through it isn't classed, and an effect isn't traced through it.

A polarity can carry its reason — the causal story for the sign ("more cars, more exhaust"). In the app it sits under the link's polarity in the inspector, where you can edit or remove it. If you change a link's sign and leave a written reason as it was, Latris opens a question on the link: the reason was written for the other sign and may now argue against it. Editing the reason or removing it answers the question, and Latris closes it for you; until then it shows with the link's other open questions and in the report. Undo takes the sign change and its question back together.

## Structural analysis

`latris analyse loops`, `propagate`, `drivers` and `paths` read a model's directed links. Each of these runs inside a model type that accepts it and reads that type as its check does, without what you left out of it; the answer says which type it read. In a model with one such type nothing more is needed; with several, name one with `--type`.

**`latris analyse loops`** lists the feedback loops, each with its factors and links and its class: **R** (reinforcing: an even number of `-` links, none at all included), **B** (balancing: an odd number) or unknown (a link in it has no polarity, or `~`). It stops at 1,000 loops, since their number grows fast in a densely linked map, and says whether the list is complete.

**`latris analyse propagate <factor>`** traces what a rise in that factor does downstream: for each factor it reaches, the net effect (`+`, `-` or ambiguous when routes disagree), how many routes carry a `+` and how many a `-`, and the effect along the shortest route, the first-order one before feedback brings it back round. Links with no polarity, or `~`, carry nothing.

**`latris analyse network`** — a row per factor: in- and out-degree (what acts on it, what it acts on), betweenness (how many shortest paths between other factors pass through it), closeness (how few steps it is from what it reaches), eigenvector centrality (linked to well-linked factors), how many factors and outcomes it reaches, and its community (a group with more links inside than out). The measures aren't defined the same way on every graph, so the result says how each was computed: degrees, betweenness, closeness and reach follow the direction of the links; eigenvector centrality and communities ignore it; a link's sign is never read; and in a map of several unconnected parts eigenvector centrality is compared within a part, not across. **`latris analyse drivers <factor>`** lists what drives a factor, upstream (`--steps 2` for the factors within two links), and **`latris analyse shortest-path <from> <to>`** gives the shortest chain of links between two.

`latris results show <run> --reader` words the network measures and the influence analysis by factor name (which factors drive the map, which routes most links pass through), with no measure named.

**`latris analyse influence`** — which factors drive the map and which follow (structural analysis by a cross-impact matrix, Godet's MICMAC). A factor's influence is how much it acts on and its dependence how much acts on it: directly, counted from its own links, and indirectly, from chains of links (the map's matrix raised to a power; `--power 3` counts chains of three links). Against the mean of the factors, each factor is **influential** (acts on much, acted on by little), a **relay** (both: a change there is passed on and comes back), **dependent** (acted on by much) or **autonomous** (little of either), and the result marks the factors whose class changes once indirect links count. With no `--power`, the power is raised until the ranking is stable; a map with feedback may never settle, and the result says so. A map without feedback counts every chain, of any length. Every link counts the same: its sign, weight or strength is not read. Recorded for the report. Like `latris analyse network`, it reads the type it is run for without what you left out of that type.
