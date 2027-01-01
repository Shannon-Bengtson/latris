---
title: Replications: Checking Latris Against Textbook Models
summary: Textbook models rebuilt in Latris, each with the results it must reproduce, so you can check the engines for yourself.
place: project
---

## What they are

A replication is a well-known model from the literature, rebuilt in Latris from a build spec that cites the original, together with the numbers it must reproduce. They ship with Latris, so anyone can rerun them:

- **Asia chest clinic** (Bayesian network, Lauritzen & Spiegelhalter 1988): every probability the paper prints as it works the example through, before and after evidence.
- **Bass diffusion** (system dynamics, Bass 1969): the peak Bass's Table 2 predicts for clothes dryers, and the adoption curve against the model's exact solution.
- **SIR epidemic** (system dynamics, Kermack & McKendrick 1927): the threshold at which the epidemic turns, and its final size and peak from the paper's relation.
- **Lotka-Volterra predator and prey** (system dynamics, Lotka 1924 and Volterra 1926, as in Gatto 2009 and Baigent 2010): the quantity that stays constant around the cycle, and Volterra's principle that each population averages its equilibrium value over a cycle.
- **Kosko's Kissinger cognitive map** (fuzzy cognitive map, Kosko 1986): the signs of indirect effects, including the one his rule makes indeterminate, and each concept's centrality.
- **The tank process** (fuzzy cognitive map, Papageorgiou & Groumpos 2004, on Stylios & Groumpos's map of two tanks and three valves): the steady state the paper prints, under the rule in which each concept remembers its own level.
- **Bacterial growth with an uncertain rate** (system dynamics, uncertainty; Soetaert & Petzoldt 2010): the mean, range and quartiles of the bacteria as the respiration rate varies, as the FME package's vignette prints them.
- **Loop dominance in the Bass model** (system dynamics, Schoenberg, Davidsen & Eberlein 2020): each loop's share of the behaviour through the inflection point, and the step at which saturation takes over from word of mouth.
- **DAGitty's example diagrams** (DAG, from published studies via DAGitty): every minimal sufficient adjustment set, including sets of four, six and eight variables.
- **Pearl's back-door example** (DAG, Pearl 2009): which adjustment sets are sufficient, and every minimal one.
- **Pearl's front-door example** (Bayesian network, Pearl 2009): whether smoking causes cancer when a hidden genotype might drive both; intervening on smoking must give Pearl's 45.25% and 49.75%.
- **Pearl's sprinkler network** (DAG, Pearl 2009): the independences he reads off it with d-separation.
- **Pearl's 1985 examples** (Bayesian network and DAG, Pearl 1985): Mr Holmes's burglar alarm, with testimony entered as likelihood ratios; a four-state hypothesis seen by two detectors; and which sets block a path.
- **ALARM** (Bayesian network learned from data, Beinlich et al. 1989): every probability table of the 37-node network learned from 20,000 cases drawn from it, recovering the network's own probabilities to within sampling error.
- **Korb & Nicholson's networks** (Bayesian network, Korb & Nicholson 2011): every belief in their cancer network's Table 2.2 at two smoking rates, and likelihood (virtual) evidence in the earthquake network.
- **Briggs's hip replacement** (Markov cohort with a Weibull revision hazard, Briggs et al. 2006, section 3.5): the costs, QALYs and ICER of the standard and NP1 prostheses, to every printed digit.
- **Breast cancer recurrence** (survival extrapolation into a Markov cohort, Jackson 2016): flexsurv's Weibull fit to the German Breast Cancer Study Group data, with censoring, to every printed digit, carried into a Markov model as the recurrence hazard with each prognostic group's hazard ratio. The data come from flexsurv, whose licence doesn't let Latris ship them, so the first run downloads them (checked against a fixed checksum and kept for next time); offline, `replicate check` skips it.
- **Chancellor's HIV model** (Markov cohort, Chancellor et al. 1997, the Briggs et al. teaching model): Briggs's cohort, year by year, and his totals (7.991 life years at £44,663 on monotherapy; an ICER of £6,276), with combination therapy given for its first two years only.
- **The Sick-Sicker model** (Markov cohort, Alarid-Escudero et al. 2023, the DARTH group's introductory tutorial): four strategies in one cost-effectiveness table, with the published cohort trace and efficient frontier (strategy A dominated; B, then A and B together). Latris counts each cycle with the half-cycle correction, not the paper's Simpson's rule, so its totals are checked as exact values of its own counting, near the paper's.
- **The Sicilian smoking ban** (interrupted time series on a theory of change, Bernal, Cummins & Gasparrini 2017): the tutorial's three rate ratios, from a Poisson model with a population offset, allowing for over-dispersion and for season.
- **Texaco-Pennzoil** (decision tree, Clemen): Hugh Liedtke's settlement decision, rolled back.
- **Dung's grounded semantics** (argument map, Dung 1995): reinstatement, the Nixon diamond and an odd cycle.
- **Heuer's ACH matrix** (analysis of competing hypotheses, Heuer 1999): the Iraqi retaliation example, its least-inconsistent hypothesis and the evidence that doesn't discriminate.
- **The pressure tank** (fault tree, NUREG-0492; reprinted in NASA's 2002 handbook): the minimal cut sets, each one's probability, the top event's, and each single failure's share of it.
- **The three-motor system** (fault tree, NUREG-0492): the seven minimal cut sets for a motor overrunning, with events shared between gates.
- **A heat exchanger leak** (event tree, Idaho National Laboratory 2011): thirteen sequences after a tube break in a gas-cooled reactor module, each frequency to the digit the report prints, and the three its own arithmetic gets wrong.
- **A smoldering wire in a lunar base** (event tree, NASA's PRA Procedures Guide 2011): thirteen sequences after a wire smolders in a crewed base, and how often the crew are lost, against the guide's cut sets.
- **A blocked drain in a containment laboratory** (bow-tie, Harsono et al. 2025): a layers of protection analysis with four causes, three protection layers and the chance of infection, giving the paper's 1.4 × 10⁻⁵ a year.
- **Overfilling a fuel storage tank** (bow-tie, HSE Research Report RR716, 2009): one of the layers of protection analyses reviewed after Buncefield, with four initiating events, three protection layers and four conditional modifiers, giving the review's 1.92 × 10⁻³ a year. The review criticises the analysis; the notes say how.
- **Three treatments for colorectal cancer** (MCDA, Angelis et al. 2017): the overall values and ranking of a decision-conference model with nine criteria, and the weights at which the ranking changes.
- **The Jones family's toaster** (MCDA, the UK government's *Multi-criteria analysis: a manual*, 2009): seven toasters on six criteria, scaled from their prices and features, with the manual's totals and the toaster it says is dominated.
- **Quitting smoking and weight gain** (DAG effect estimate, Hernán & Robins's *What If*): their 3.5 kg from the NHEFS data, which ships with the replication, and its 95% interval with the book's model-based standard errors.
- **The Ishigami function** (global sensitivity, Ishigami & Homma 1990): Sobol indices against their exact values.
- **Lynx and hares** (system dynamics calibration, Carpenter 2018): the Lotka-Volterra model fitted to the Hudson's Bay pelts of 1900-1920, landing within the Stan case study's posterior.
- **Manning's formula** (equation model, Manning 1891): open-channel velocity and discharge, with units checked.
- **Van Evera's four tests** (theory of change, Van Evera 1997; Bennett 2015): each test type, and the posterior it gives.
- **Senge's system archetypes** (causal loop diagram, Senge 1990, rev. 2006): all nine, each loop found and classified as his diagrams mark it.

## Running them

```bash
latris replicate list                    # what ships
latris replicate check                   # build each, run its analyses, compare
latris replicate check asia --keep out/  # one, keeping the project it builds
latris replicate build asia asia-model   # a project of your own to inspect or report on
```

They work outside a project. Each build commits to git, so a git identity must be set. `check` exits 1 if any result differs from what is expected. A project `build` (or `check --keep`) makes starts with its sources unread and its values unverified, like one started from the library.

To start a project of your own from one, see **The Library**: `latris init <folder> --from <id>`, or **New project › Start from** in the app.

## Reading the results

Each check shows the expected value, what Latris computed, and its **basis**: where the expected value comes from.

- **published**: a number or answer printed in the original work (the check names the table, figure or section).
- **closed form**: a formula the model satisfies exactly, such as the Bass model's solution.
- **exact**: an exact calculation from the published inputs, done without Latris (the test suite repeats it independently).

A check also records who has compared its expected value with the original: nobody yet, an AI, or a person. `replicate check` prints the count under each model. Until a person has, treat the value as you would any source an AI read for you.
