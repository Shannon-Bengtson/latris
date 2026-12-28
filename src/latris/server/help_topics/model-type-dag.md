---
title: Directed Acyclic Graphs
summary: Use DAGs for acyclic causal or dependency structure where direction matters.
place: frame.model_type
---

## What a DAG represents

A Directed Acyclic Graph is a directed graph with no directed cycles. Following arrows from any node can never lead back to the same node.

## Best for

- Causal inference framing.
- Dependency analysis.
- Workflow or process logic where cycles are invalid.
- Foundations for Bayesian networks or causal DAGs.

## Required structure

DAG views require directionality and acyclicity. Feedback loops that are valid in a CLD must be reframed, split, or excluded from a DAG view.

## Structural analysis

DAG analysis supports path enumeration, d-separation, Markov blankets, and adjustment-set reasoning. Each of these runs inside a model type that accepts it and reads that type as its check does, without what you left out of it; the answer says which type it read. In a model with one such type nothing more is needed; with several, name one with `--type`. A Bayesian network accepts all four too; a loop map or a fuzzy cognitive map accepts `paths` but not the other three, which read links as a causal graph.

- **`latris analyse paths <from> <to>`** lists every path between two factors, whichever way its links point, and says of each factor along it whether it is a chain, a fork or a collider there, and whether the path is directed (every link the same way).
- **`latris analyse d-sep <x> <y> --given <factor>`** (`--given` repeatable, or none) says whether the two are d-separated given those factors: whether every path between them is blocked.
- **`latris analyse blanket <factor>`** gives its Markov blanket: its parents, its children and its children's other parents.
- **`latris analyse adjustment-sets <treatment> <outcome>`** lists the minimal sets that block every backdoor path, searching sets of up to 10 factors and saying when it stopped before the end.

In the editor's Analyse pane, **Identification** takes a treatment and an outcome and lists every minimal adjustment set (a set with nothing it could drop and still block every backdoor path; minimal sets can differ in size, so {C} and {D, E} may both be listed). In a very large DAG the search stops at 10 factors and says so. Click one to see it on the canvas. **Effect estimate** (under Analyses) estimates the effect from a dataset.

**`latris analyse network`** — a row per factor: in- and out-degree (what acts on it, what it acts on), betweenness (how many shortest paths between other factors pass through it), closeness (how few steps it is from what it reaches), eigenvector centrality (linked to well-linked factors), how many factors and outcomes it reaches, and its community (a group with more links inside than out). The measures aren't defined the same way on every graph, so the result says how each was computed: degrees, betweenness, closeness and reach follow the direction of the links; eigenvector centrality and communities ignore it; a link's sign is never read; and in a map of several unconnected parts eigenvector centrality is compared within a part, not across. **`latris analyse drivers <factor>`** lists what drives a factor, upstream (`--steps 2` for the factors within two links), and **`latris analyse shortest-path <from> <to>`** gives the shortest chain of links between two.

**`latris analyse influence`** — which factors drive the map and which follow (structural analysis by a cross-impact matrix, Godet's MICMAC). A factor's influence is how much it acts on and its dependence how much acts on it: directly, counted from its own links, and indirectly, from chains of links (the map's matrix raised to a power; `--power 3` counts chains of three links). Against the mean of the factors, each factor is **influential** (acts on much, acted on by little), a **relay** (both: a change there is passed on and comes back), **dependent** (acted on by much) or **autonomous** (little of either), and the result marks the factors whose class changes once indirect links count. With no `--power`, the power is raised until the ranking is stable; a map with feedback may never settle, and the result says so. A map without feedback counts every chain, of any length. Every link counts the same: its sign, weight or strength is not read. Recorded for the report. Like `latris analyse network`, it reads the type it is run for without what you left out of that type.

## Estimation from data

With a dataset (`latris data add survey.csv`, or the data workspace), `latris analyse estimate Exercise "Heart health" --dataset survey` estimates how big the effect is. Factors map to columns by name (or `--column "Exercise=exercise_hours"`). Latris adjusts for the smallest valid backdoor set the dataset measures — or a set you give with `--adjust`, which it checks against the DAG — and fits linear regression for a numeric outcome (robust standard errors by default; `--se model` for the classical model-based ones most textbooks report), or logistic regression for a yes/no one (`--model auto`, the default, chooses by the outcome; `--model linear` or `--model logistic` chooses for it). `--no-adjust` adjusts for nothing, and is refused unless no backdoor path is open. The unadjusted association is shown beside it, so you can see what adjustment changed. If every valid adjustment set needs a factor the data doesn't have, Latris names what to measure and estimates nothing.

The estimate is the effect only if the DAG leaves out no common cause, the model's form is right, and every kind of unit could receive every level of the treatment; the output and the report say so each time. The result is recorded and goes out of date when the DAG or the data changes.

## Estimating it elsewhere

Latris fits outcome regression only. For inverse-probability weighting, the g-formula, g-estimation or a doubly robust estimator, hand the job to R, Python or an analysis agent: `latris --json analyse brief Exercise "Heart health" --dataset survey > brief.json` writes a brief with the estimand, the adjustment set and the backdoor path each member blocks, the other valid sets, what not to adjust for and why (mediators, colliders), the column mapping, the links with their sources, and the model's commit. In the JSON, each "why" (a factor left out, a link's written reason) is a `rationale`, as everywhere in Latris. A link's written reason is the one set with its polarity (`latris view set cld "Age -> Exercise" polarity - --rationale "..."`). Without `--json` it prints the brief for a person.

`latris results show <run> --reader` gives an estimate worded for a reader: how much the outcome changes, what it allows for, and its 95% interval; an estimate made outside Latris says when it disagrees with Latris's own. The network measures and influence read by factor name.

Bring the answer back with `latris analyse record-estimate Exercise "Heart health" --estimate 2.1 --ci-low 1.8 --ci-high 2.4 --estimator IPW --software "R 4.4" --brief brief.json`. It is recorded as made outside Latris and not yet checked, and the report shows it beside Latris's own regression estimate, never in its place. If the DAG changes after the brief was written, the estimate is marked out of date. When you have checked how it was made, `latris mature review <run-id>` records your check of the result.
