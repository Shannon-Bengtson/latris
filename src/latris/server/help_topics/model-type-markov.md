---
title: Markov Cohort Models
category: model-types
summary: Follow a cohort between states over time, and compare what strategies cost and achieve.
place: frame.model_type
---

## What a Markov model represents

A group of people (a cohort) spread over **states** — Healthy, Sick, Dead — moving between them each **cycle**. Give each factor its element (`latris markov element <factor> state|strategy`); a transition is an ordinary link between two states with a probability per cycle (`latris markov transition "Healthy -> Sick" 0.10 --source registry-2024`). Whatever doesn't leave a state stays in it. Say where the cohort starts (`latris markov start Healthy 1`).

Each state can have a **cost** per cycle and a **utility** — a quality-of-life weight per year, 1 for full health and 0 for dead (`latris markov reward Sick --cost 2500 --utility 0.6`). **Strategies** being compared (Standard care, New drug) use the same model and differ where you override a transition or reward for one of them (`--strategy "New drug"`). Settings set the horizon and cycle length, discounting for costs and outcomes, how each cycle is counted, the willingness to pay per unit of outcome and the units (`latris markov settings --cycles 40 --discount 0.035 --wtp 20000 --cost-units £ --outcome-units QALY`). Half-cycle correction (the default) counts the average of each cycle's start and end; with `--no-half-cycle`, `--count-at start` counts each cycle's start (from the first day) and `--count-at end` its end (after each transition, as many textbook models do).

**Values that change over time.** A transition, cost or utility can hold for some cycles only: `--from-cycle` and `--to-cycle` (1 is the first). A drug given for two years, with its effect and its cost for those years only: `latris markov transition "Healthy -> Sick" 0.06 --strategy "New drug" --to-cycle 2` and `latris markov reward Healthy --cost 1500 --strategy "New drug" --to-cycle 2`; after cycle 2 the values for every cycle hold. In a cycle the most specific value holds: the strategy's own for that cycle, then its own for every cycle, then the shared one for that cycle, then the shared one. Two values for the same thing and cycles can't overlap, and the probabilities of leaving a state are checked in every cycle. Values for some cycles only stay fixed in the uncertainty analyses below.

**Probabilities from a survival distribution.** A transition's probability can follow a hazard instead of being typed in for each cycle: `latris markov hazard "Successful primary -> Revision" weibull --rate 0.0018 --shape 1.45` (also `exponential --rate`, and `gompertz --rate --shape`). Each cycle's probability is 1 − exp(−(H(t) − H(t − 1))) for the distribution's cumulative hazard H: λt, λt^γ or (λ/γ)(e^(γt) − 1), time in the model's time units. A hazard takes the place of the link's value for every cycle; a value for some cycles only still holds in those cycles. `--strategy` gives one strategy its own (a new implant's lower rate); `--remove` takes it away.

**Time in the state (tunnel states).** By default every time counts from the start of the run. `--clock state` counts from entering the state instead, for a transition (`--from-cycle`/`--to-cycle`, or a hazard) or a cost or utility: mortality that is high in the first year after surgery, `latris markov transition "Revision -> Death" 0.08 --to-cycle 1 --clock state`, or a follow-up cost in the first cycle after diagnosis. Latris then splits the state, behind the scenes, into one sub-state per cycle spent in it, and reports the state as one. A hazard by time in the state needs as many sub-states as the run has cycles; `markov settings --state-time-limit 20` stops at 20, after which the 20th cycle's values repeat. One value can't mix the two clocks.

## Option comparison

`latris markov analyse` runs the cohort for each strategy and gives its discounted cost and outcome (e.g. QALYs) per person and the expected time in each state. With two or more strategies it does the standard **incremental analysis**: cheapest first; strategies that cost more and achieve no more are **dominated**; those a mix of their neighbours would beat are **extendedly dominated**; the rest have an **ICER** — the extra cost per extra unit of outcome — against the previous one. Each ICER is the willingness to pay at which the choice changes; with a willingness to pay set, the strategy with the highest net monetary benefit is named.

The result is recorded for the report and goes out of date when any value changes.

## Uncertainty analysis (probabilistic sensitivity analysis)

Every probability, cost and utility is an estimate. Give one a range with `latris markov range`: a transition (`latris markov range "Healthy -> Sick" beta --mean 0.10 --sd 0.02`), a state's cost or utility (`latris markov range Sick gamma --quantity cost --mean 3000 --sd 600`), or all of a state's transitions out as a Dirichlet worth n observations (`--quantity leaving dirichlet --n 200`), so they can't sum past 1. `--strategy "New drug"` puts the range on that strategy's own value. The usual families are beta for probabilities and utilities and gamma for costs, each by the mean and standard error a study reports.

`latris markov psa` samples every range together (seeded Latin hypercube) and reruns the cohort for each sample. It gives each strategy's cost and outcome across the runs (mean, 5th–95th percentile), the incremental analysis on the means (probabilistic ICERs), the **cost-effectiveness acceptability curve** — at each willingness to pay, the probability each strategy is the most cost-effective — and the **expected value of perfect information** per person (the most further research could be worth), with the **partial EVPI** of each input — which single study would be worth most. With a willingness to pay set, it names the strategy to choose, how often it is cost-effective, and which inputs drive its net benefit over the runner-up. Recorded with a chart; it goes out of date when a value or range changes.

## Sensitivity analysis (global)

`latris analyse global-sensitivity markov` varies every input that has a range together and gives each one's share of the variance in the result, alone (S1) and through its interactions (ST), from Sobol indices; `--method morris` is a cheaper screen. An input with ST near zero could be fixed anywhere in its range. It needs two or more ranges, and the result is recorded for the report (see the Analyse Canvas topic).

## Calling it from a script (contract and predict)

A complete model can have a contract (see **Using a Model Elsewhere**). `latris contract init markov` drafts one: costs and utilities go in, and each strategy's discounted cost and outcome come out, with its ICER and, given a willingness to pay, the best strategy. Transition probabilities, starting shares, time in each state and the cohort's share in each state cycle by cycle (a series) can be added from `latris contract available markov`. Settings that belong to the whole model are named `model` with their cell: `latris contract input markov model --cell markov:discount_rate`. The same goes for the number of cycles and the willingness to pay. A strategy with no ICER, because it is the reference or is dominated, returns nothing and a warning saying why.

## Practical caution

The model is memoryless: the chance of moving depends only on the current state, not on how long someone has been in it. Ranges are sampled independently unless you correlate two of them (`latris markov correlate "Healthy -> Sick" "Healthy -> Sick" 0.8 --other-strategy "New drug"` for two rates from one cohort; `--quantity` / `--other-quantity` for a state's cost or utility); separately sampled probabilities of leaving a state that sum past 1 are scaled down (the report counts the runs — use a Dirichlet to avoid it). The partial EVPI is estimated from the same runs (slightly low; an input whose value can't be told from sampling noise shows as 0 — more runs can reveal a small one); there is no value of sample information (EVSI). Methods: Sonnenberg & Beck (1993), Briggs, Claxton & Sculpher (2006), Drummond et al. (2015), Fenwick, Claxton & Sculpher (2001).
