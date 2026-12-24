---
title: Decision Trees
summary: Find the best choice under uncertainty, and what finding out more first would be worth.
place: frame.model_type
---

## What a decision tree represents

**Decision** nodes where someone chooses, **chance** nodes where the world does, and **terminal** nodes with a payoff. Give each factor its type (`latris dt element <factor> decision|chance|terminal`) and link each node to its children with ordinary links; each node has one parent, so repeat an outcome under each branch rather than sharing it. Then set each branch's label and, from a chance node, its probability (`latris dt branch "Demand if launched -> High demand, launched" --label High -p 0.4`), any value along a branch such as the cost of a test (`--value -20`), each terminal's payoff (`latris dt payoff <terminal> 500 --source forecast`), and whether you're maximising (profit) or minimising (cost) (`latris dt settings --objective maximise --units "$k"`).

When the same uncertainty appears under several choices — demand if you launch, demand if you license — give those chance nodes one name (`latris dt share-chance <chance node> Demand`) with the same states and probabilities, so the tree can price knowing it.

## Option comparison

`latris dt analyse` rolls the tree back — a chance node is worth the probability-weighted value of its branches, a decision node the best of its options — and gives:

- the **best strategy** and the expected value of each first choice;
- the **expected value of perfect information** for each uncertainty — the most it's worth paying to know it before choosing (market research costing more isn't worth it) — and for all of them together;
- for each two-state uncertainty, the **probability at which the best choice changes**;
- the values on the best path nobody has verified.

The result is recorded for the report and goes out of date when the tree or a value changes.

## Uncertainty analysis (probabilistic sensitivity analysis)

Give uncertain inputs a range with `latris range set`: a terminal's payoff (`latris range set "Launched, high demand" normal --mean 500 --sd 100`), a branch's value (`--quantity value`), the probability of one branch of a two-branch chance node (`latris range set "Demand if launched -> Launched, high demand" beta --mean 0.4 --sd 0.1` — the other branch takes the rest), or every branch probability of a chance node as a Dirichlet worth n observations (`latris range set "Demand if launched" dirichlet --n 50`). A beta (probabilities) or gamma (costs) takes the mean and standard error a study reports; uniform, triangular, normal and lognormal take their own parameters. Each range keeps its reason, source and whether a person checked it, and must include the current value. Chance nodes named as one uncertainty take the same sampled probabilities.

`latris analyse uncertainty` (a probabilistic sensitivity analysis) then samples every range together (seeded Latin hypercube) and rolls the tree back for each sample: each first choice's expected value across the runs (mean, 5th–95th percentile), **how often each option is best**, the **expected value of perfect information on the parameters** — the most it's worth to remove all of this uncertainty before choosing — the **partial EVPI** of each input on its own (what one study of it could at most be worth), and which inputs drive the advantage of the best option over the runner-up (rank correlation). `--threshold "Launch < 0"` (or >, <=, >=; units after the number) asks the chance directly: the share of the runs in which that option's expected value meets it, with its Monte Carlo error. Inputs without a range are held fixed and listed. Two values from the same source can be sampled together: `latris range correlate "Launched, high demand" "Launched, low demand" 0.6 --rationale "one finance model"` (a rank correlation, -0.99 to 0.99; each keeps its own range). It is recorded with a chart, and goes out of date when a value or range changes. `latris results show <run> --reader` words the analysis or this one for someone who has to decide something: the best choice and what it comes to on average, rounded; how often it comes out best, as a count with its percentage and a word ("about 56 in 100 runs (56%, likely)"); and inputs named in words ("the chance that Demand is High"), never `P(…)`.

## Sensitivity analysis (global)

`latris analyse sensitivity --method sobol` (or `--method morris`) varies every input that has a range together and gives each one's share of the variance in the result, alone (S1) and through its interactions (ST), from Sobol indices; `--method morris` is a cheaper screen. An input with ST near zero could be fixed anywhere in its range. It needs two or more ranges, and the result is recorded for the report (see the Analyse Canvas topic). `latris analyse sensitivity --method tornado` is the one-at-a-time view: each input with a range swung over its 5th–95th percentile while the others stay put, ranked by how far the result moves.

## Calling it from a script (contract and predict)

A complete tree can have a contract (see **Using a Model Elsewhere**). `latris contract init decision_tree` drafts one: the payoffs and the chance probabilities go in, and each option's expected value and the best option come out. The best option is a *choice*: the option's name. A chance node with two branches takes one probability, and the other branch gets the rest. With more branches each one is an input, and the branches must still sum to 1. An uncertainty that recurs under several options (the same Demand after launching or licensing) is one input. A value along a branch, such as the cost of a test, and the EVPI can be added too (`latris contract available decision_tree` lists them). Payoffs stay in the tree's units. A unit with no conversion, such as $k, refuses a value given in another currency.

## Practical caution

Expected value is risk-neutral: a strategy with a small chance of ruin can still come out best. Probabilities and payoffs are point values unless given a range, and ranges are sampled independently. Perfect information is an upper bound — real research is imperfect and worth less. Methods: Raiffa (1968), Clemen & Reilly (2014), Howard (1966).
