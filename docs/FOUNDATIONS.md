# Methods and foundations

Latris implements established methods and cites them. It does not invent a new
causal calculus, a new simulation algorithm, or a new theory of evidence — it
implements well-known ones, records which were used in each project, and states
their limits next to their results. This page is the map: for each formalism,
the literature it stands on, what Latris actually implements (with the command
or module that implements it), and what it deliberately does not do.

**The citation rule.** A work is cited only where Latris implements the method
it describes — not the whole book, and never a method that is only planned.
Where Latris borrows an idea as inspiration rather than implementation, the
text says so. If you find a citation here that overclaims, that is a bug:
please report it.

**One model map, several formalisms.** Every model type in Latris is drawn
from the same model map — the factors and the links between them — under the
same evidence discipline: links are claims, claims carry sources, sources
are checked against what they are claimed to support, and disagreement is
recorded rather than resolved silently. The formalisms below differ in what
kind of reasoning they support; the evidence discipline does not.

**Choosing between them.** The guide by question — "how does this work?"
(CLD), "can it be estimated?" (DAG), "how likely?" (BN), "which forces
dominate?" (FCM), "how does it behave over time?" (SD) — lives at
<https://latris.app/formalisms/>, mirrored for agents in the repo's
[`llms.txt`](../llms.txt) and the server help topic `model-types-overview`.

## Causal loop diagrams (qualitative)

- **Lineage.** Sterman (2000), *Business Dynamics*, ch. 4 — the canonical
  treatment of causal loop diagrams and loop polarity. Meadows (2008),
  *Thinking in Systems* — the accessible statement of the same tradition.
- **Implemented.** Loop detection by Johnson's (1975) elementary-circuits
  algorithm (`latris analyse loops`); polarity classification (an odd count of
  `−` edges makes a balancing loop); qualitative effect propagation along
  paths (`operations/graph_analysis.py`).
- **Limits.** A polarity of `~` (ambiguous) is reported as "unknown", not
  guessed. Loop enumeration is capped (`LOOP_CAP` in
  `operations/graph_analysis.py`): beyond the cap the list stops and says so
  (`latris analyse loops` gives `complete: false`, and the report and claims
  say "more than N") rather than silently sampling; system-dynamics loop
  dominance refuses a model with more loops than it can score. Whether a map
  has any loop at all (the structure check) is a linear search, not a
  listing. Decision-rule, governance and
  definitional edges are excluded from loop and centrality analysis — they
  are policy or identity links, not feedback mechanisms.

## Causal DAGs — identification, then estimation under stated assumptions

- **Lineage.** Pearl (2009), *Causality*; Pearl & Mackenzie (2018), *The Book
  of Why*; Hernán & Robins (2020), *Causal Inference: What If*. The
  d-separation test follows Shachter (1998), "Bayes-Ball".
- **Implemented.** d-separation queries, Markov blankets, path enumeration
  (with chain/fork/collider classification), and backdoor adjustment sets by
  graph surgery — the exposure's outgoing edges removed, then testing which
  sets d-separate exposure from outcome (`latris analyse`, DAG-scoped).
- **Effect estimation** (`latris analyse estimate`). With a dataset, the
  average effect of one factor on another by back-door adjustment (Pearl
  2009): the smallest valid back-door set made only of measured factors (or
  a set you give, checked against the DAG), then outcome regression
  (Hernán & Robins 2020, ch. 15) — ordinary least squares for a numeric
  outcome, with HC3 robust standard errors (MacKinnon & White 1985) by
  default or the classical model-based ones on request (`--se model`, a t
  interval, as most textbooks report), logistic regression (odds ratio and
  average marginal effect) for a two-valued one, via statsmodels (Seabold &
  Perktold 2010). The unadjusted association is reported beside it. If every
  valid set needs a factor the dataset doesn't measure, Latris names what to
  measure and estimates nothing.
- **Estimates made elsewhere** (`latris analyse brief`, `record-estimate`).
  Other estimators (inverse-probability weighting, the parametric g-formula,
  g-estimation, doubly robust ones) run outside Latris. The brief hands them
  the step only Latris has: the estimand, the adjustment set the DAG
  identifies and the backdoor path each member blocks, the alternatives, what
  not to adjust for (mediators, other descendants of the treatment, colliders
  that would open a path), the column mapping and the links with their
  sources. When the search for a set stops at its limit, the treatment's
  parents, which are always a valid set (Pearl 2009, sec. 3.3). The estimate
  that comes back is recorded as external and unverified until a person
  reviews it, shown beside Latris's own regression estimate, and out of date
  once the DAG differs from the one its brief described. Latris records it;
  it doesn't check the computation.
- **Limits — read this before citing Pearl.** An estimate is causal only if
  the DAG leaves out no common cause of treatment and outcome, the model's
  form is right (linear or logistic, additive in the adjustment variables,
  no effect modification), and positivity holds; the report states these
  every time. Complete cases only. One numeric or two-valued treatment at a
  time. No g-computation, inverse-probability weighting, instrumental
  variables or front-door estimation inside Latris (they run elsewhere, from a
  brief, and are recorded back), and no counterfactual computation anywhere
  in the package. Every minimal adjustment set is enumerated, of any
  size, among the ancestors of treatment and outcome (Tian, Paz & Pearl 1998,
  Theorem 2), up to 10 factors or 50,000 d-separation tests; past that the
  result says the search was incomplete. The search for a measured set goes to
  size 6. Analyses run on the
  causal-edge subgraph only.

## Bayesian networks

- **Lineage.** Pearl (1988), *Probabilistic Reasoning in Intelligent Systems*
  — the founding text. Fenton & Neil (2018), *Risk Assessment and Decision
  Analysis with Bayesian Networks* (2nd ed.) — the closest in spirit to
  Latris: expert-elicited structure, defensible numbers, argued cases. Soft
  (likelihood) evidence follows Jeffrey (1965), *The Logic of Decision*.
- **Implemented.** Exact inference by variable elimination (pgmpy), per-node
  posterior marginals; soft (likelihood) evidence per node — weights need not
  sum to one (`--likelihood`); `bn explain` for the most probable joint
  states (MAP, or MPE when all variables are queried) with margins; Noisy-OR
  canonical models (binary nodes); CPT parameter
  learning from data (MLE / Bayesian-Dirichlet estimators) with
  human-elicited rows protected from overwrite and learned rows marked
  `data-derived`; one-way (tornado) sensitivity of a target node over CPT
  cells, with a provenance overlay; probabilistic sensitivity analysis by
  Monte Carlo over uncertain CPT rows (`range set <node> --n` with
  `analyse uncertainty`; `--threshold "Flood < 0.3"` gives the share of the
  draws in which the target state's probability meets it, with its binomial
  standard error); interventions (`--set`): setting a factor to a state
  by Pearl's (2009) do-operator — its table becomes certainty in that state,
  cutting the links from its causes — taken by query, explanation,
  sensitivity and Monte Carlo; saved scenarios (changed table rows,
  observations and set factors, leaving the model's own tables untouched),
  compared as options on the same Monte Carlo draws (`latris bn …`).
- **Limits.** Variable elimination only — no junction tree or belief
  propagation. Marginals, not joints. Noisy-OR requires binary nodes and
  parents. Tornado sensitivity is one-way; probabilistic sensitivity analysis
  ships separately by Monte Carlo, as above; EVPI is deferred. Structure
  learning is excluded by design — see `latris capabilities`,
  `excluded_by_design`.

## Fuzzy cognitive maps

- **Lineage.** Kosko (1986), "Fuzzy Cognitive Maps", *International Journal
  of Man-Machine Studies* 24(1) — weighted matrix iteration to a steady state.
- **Implemented.** `A ← f(A·W)` iterated to convergence with sigmoid (default),
  tanh-rescaled, or step transfer functions; clamped scenario nodes; weights
  validated to [−1, +1] (`latris fcm …`). With `--memory`, each factor's own
  previous activation is added, `A ← f(A + A·W)`: the rule of Stylios &
  Groumpos (2000, 2004) that most applied FCM work uses. The two rules settle
  at different levels; the `tank-process-fcm` replication reproduces
  Papageorgiou & Groumpos's (2004) equilibrium with the second. The rule,
  the transfer function and its steepness are the model's settings
  (`latris fcm set-settings`), stored with it, so inference, `latris predict`
  and the tests of the model run the same rule; a run can override one.
- **A scenario is change from the baseline.** Activations are relative, so
  what a study with the method reports is how far a scenario moves each
  factor, not its level. With a clamp, `latris fcm infer` also runs the
  baseline (nothing held, the same rule, settings and starting values) and
  gives each factor's change: its level in the scenario less its level in
  the baseline, each as the run left it. A run stops once no activation
  moves by more than the convergence threshold in a step, so a change
  smaller than the threshold is not told apart from none: the report gives
  the number and doesn't call it a rise or a fall. When either run doesn't
  settle, the result says which, and the changes are between snapshots. The
  result keeps the scenario's run step by step (thinned, for a long run, to
  the number of points a test's series keeps).
- **Structural indices.** `latris fcm indices` gives the indices of Özesmi &
  Özesmi (2004), "Ecological models based on people's knowledge: a multi-step
  fuzzy cognitive mapping approach", *Ecological Modelling* 176(1–2). With
  `a_ij` the weight from factor i to factor j and N factors: outdegree
  `od(i) = Σ_j |a_ij|`, indegree `id(i) = Σ_j |a_ji|`, centrality `od + id`;
  a transmitter has `od > 0, id = 0`, a receiver the reverse, an ordinary
  factor both; density `C / (N(N − 1))` with C the number of links (the
  source's other form, `C / N²`, is for maps where a factor acts on itself,
  which Latris doesn't draw); complexity `R / T`, receivers per transmitter;
  and MacDonald's (1983) hierarchy index
  `h = 12 / ((N − 1)N(N + 1)) · Σ_i (od(i) − mean od)²`, 0 for a fully
  democratic map and 1 for a fully hierarchical one. The formulas were read as
  U. Özesmi restates them in "Ecosystems in the Mind: Fuzzy Cognitive Maps of
  the Kizilirmak Delta Wetlands in Turkey" (arXiv q-bio/0603022), not in the
  2004 paper itself, and no published map's indices have been reproduced yet.
  A factor with no weighted link is none of the three roles, complexity has
  no value with no transmitter, and a link with no weight is counted in C and
  adds nothing to a degree: the sources don't say, so these are Latris's.
- **Limits.** Fixed-point analysis only. A run that does not converge is
  flagged `converged=False`; limit cycles are not detected or classified.

## System dynamics

- **Lineage.** Forrester (1961), *Industrial Dynamics*; Sterman (2000),
  *Business Dynamics*; Meadows (2008). Loop dominance follows the Loops That
  Matter method — Schoenberg, Davidsen & Eberlein (2020), *System Dynamics
  Review* — with the revised flow-to-stock link score of Schoenberg, Hayward &
  Eberlein (2023), the approach Stella and pysimlin ship.
- **Implemented.** Stock-and-flow simulation with dimensional analysis (pint;
  custom base dimensions for person, dollar, item): fixed-step forward Euler,
  or adaptive RK23/RK45; STEP, RAMP, PULSE, TABLE and arithmetic builtins;
  SMOOTH/SMOOTH3 information smoothing and DELAY1/DELAY3 material delays,
  expanded into stock-and-flow structure (Sterman 2000, ch. 11);
  unit-checked scenario overrides with provenance (`latris sd …`); uncertainty
  by seeded Latin-hypercube sampling (McKay, Beckman & Conover 1979) with
  percentile bands and Spearman rank correlations, and for a stated
  threshold the share of the runs that meet it with its binomial standard
  error √(p(1−p)/n) (an upper bound under Latin-hypercube sampling, which
  only lowers it), and, when options are compared on the same draws, each
  option's share and its paired difference from its reference's, whose
  standard error is that of the mean of the per-draw differences
  (each −1, 0 or 1); one-at-a-time sensitivity;
  per-step loop dominance scores with dominant loops flagged
  (`latris sd loops`). Calibration to data (`latris sd calibrate`): least
  squares (trust-region reflective; Branch, Coleman & Li 1999) on the linear
  or log scale fits named constants and stocks' starting values to a
  dataset's series, with Jacobian standard errors; values a person elicited
  or verified are never fitted, and applied estimates are marked
  data-derived, citing the fit (Oliva 2003 on calibration as a test). The
  `lynx-hare-calibration` replication reproduces Carpenter's (2018) Stan fit
  of the Lotka-Volterra model to the Hudson's Bay pelts.
- **Limits.** The adaptive RK option is `solve_ivp` RK45 with a step cap — not
  the classical fixed-step RK4 of Vensim/Stella. Loop dominance enumerates
  loops exhaustively (Johnson's algorithm) up to a cap of 500; larger models
  would need the strongest-path search, which is not implemented. Scores are
  zero whenever stocks stop changing — the method explains change, not
  equilibrium. Monte Carlo is capped at 1000 runs and reports rank
  correlations only. Calibration fits numbers, not structure; its intervals
  are local approximations, errors are assumed independent over time, and
  there are no priors or time-varying parameters.

## Fault trees

- **Lineage.** Vesely, Goldberg, Roberts & Haasl (1981), *Fault Tree
  Handbook* (NUREG-0492, US Nuclear Regulatory Commission), and IEC
  61025:2006. Minimal cut sets by MOCUS-style expansion (Fussell & Vesely
  1972); the exact top-event probability from a binary decision diagram
  (Rauzy 1993); importance after Birnbaum (1969) and Fussell (1975).
- **Implemented.** Event types as view roles (top, intermediate, basic,
  undeveloped); AND, OR and k-out-of-n (vote) gates stored on their events.
  Minimal cut sets with superset elimination at every gate, so an event that
  feeds several gates is handled correctly; single points of failure (cut
  sets of one). When every leaf has a probability: the exact top-event
  probability from a reduced ordered BDD, with the rare-event approximation
  and the min-cut upper bound beside it; Birnbaum importance
  (P(top | e) − P(top | not e)), Fussell–Vesely importance
  ((P(top) − P(top | not e)) / P(top)) and risk achievement worth
  (P(top | e) / P(top)), each computed exactly on the diagram. Every
  probability keeps its origin, its source and whether a person has checked
  it, and important values nobody has checked are flagged (`latris ft …`).
- **Limits.** Static, coherent trees only: no NOT, priority-AND, sequence or
  other dynamic gates. Basic events are assumed independent — there is no
  common-cause failure model (beta factor, MGL), so redundancy can look
  stronger than it is. Uncertainty is propagated by Monte Carlo (below),
  but there is no conversion from failure rates and exposure times
  (enter the probability for the period the tree is about). Cut sets are
  listed up to 20,000; past that, limit the order.

## Bow-ties

- **Lineage.** CCPS & Energy Institute (2018), *Bow Ties in Risk
  Management: A Concept Book for Process Safety* — the elements, the barrier
  types and the rules for drawing lines; the quantification is layer of
  protection analysis, CCPS (2001).
- **Implemented.** Hazard, top event, threats, consequences, barriers and
  escalation factors as view roles; lines as ordinary links, checked against
  the bow-tie pattern. Per barrier: CCPS type, status (in place, degraded,
  not in place), owner and probability of failure on demand, with
  provenance. The analysis lists every line with its effective barriers
  (degraded or missing ones don't count) and flags lines with none or one,
  barriers on more than one line, escalation factors with no control and
  barriers with no owner. With every threat's frequency and every barrier's
  PFD: the top-event frequency (Σ over threats of frequency × probability
  that some route gets through; a degraded or missing barrier gets no
  credit here either: it fails every time, PFD 1, whatever PFD it was
  given, so the line count and the frequency read it the same way), each consequence's frequency, and risk
  achievement worth per barrier. A threat's routes are combined exactly with
  the fault-tree decision diagram, so a barrier on two routes counts once.
  Each threat's own contribution to the top event and to each consequence
  is reported (they sum to the totals), and so are the frequencies with no
  credit for the prevention barriers (the mitigation barriers still
  counted). A consequence can carry a target frequency: the result is
  compared with it, and when it is over, the probability of failure on
  demand one further independent layer would need is target ÷ result.
- **Limits.** Barriers are assumed to fail independently — shared barriers
  are flagged, but common-cause failure isn't modelled; LOPA is an
  order-of-magnitude method; its values are points unless given ranges for
  Monte Carlo (below). A degraded barrier is all or nothing: it gets no
  partial credit (there is no reduced PFD for the degraded state), which
  overstates the frequency when a degraded barrier still works some of the
  time. Escalation factors
  are drawn and checked but not quantified, and there is no consequence
  severity or risk matrix. A target is a frequency someone enters with its
  source: Latris doesn't derive one from risk criteria, and doesn't name a
  safety integrity level for the failure probability still needed.

## Event trees

- **Lineage.** IEC 62502:2010, *Event tree analysis*; the US NRC *PRA
  Procedures Guide* (NUREG/CR-2300, 1983), descending from the *Reactor
  Safety Study* (WASH-1400, 1975).
- **Implemented.** Initiating event, headings (functional events) and end
  states as view roles; the heading order and the sequences stored as data.
  A check that the sequences form a complete tree: at every branch point all
  sequences ask the same next heading, both answers are covered, and none
  stops while a sibling continues. P(yes) per heading, in general or given
  earlier answers (the most specific match applies; two equally specific
  values that disagree are reported, not guessed). Each sequence's
  probability is the product of its branch probabilities; with the
  initiating frequency, its frequency per year; totals per end state with
  the dominant sequence behind each. Every value keeps its provenance.
- **Limits.** Binary branches only; dependence between headings exists only
  as the conditional probabilities you state; uncertainty only by Monte
  Carlo over stated ranges (below); heading probabilities are entered (they can cite a fault-tree
  run) rather than computed from linked fault trees.

## Uncertainty in the risk models (Monte Carlo)

- **Lineage.** Probabilistic risk assessment propagates parameter
  uncertainty by sampling (NUREG/CR-2300, ch. 12), with each input's
  state-of-knowledge distribution usually a lognormal stated by its median
  and *error factor* (95th percentile over the median); the epistemic
  reading of those distributions is Apostolakis (1990). Latin hypercube
  sampling follows McKay, Beckman & Conover (1979) and Helton & Davis
  (2003).
- **Implemented.** `latris range set` gives a basic event's
  probability, a barrier's PFD, a threat's or initiator's frequency, or a
  heading's (conditional) P(yes) a distribution — lognormal by median and
  error factor, or uniform, triangular, normal, beta, gamma — kept within
  [0, 1] for probabilities, with provenance and a reason; the range must
  include the current value. `analyse uncertainty` samples them (seeded Latin
  hypercube by default) through the type's own calculation — the fault
  tree's exact decision diagram, the bow-tie's line combination, the event
  tree's sequence products — and reports each result's 5th, 50th and 95th
  percentiles and mean beside the point estimate, for a stated threshold
  (`--threshold "Loss of cooling < 1e-4"`) the share of the runs that meet
  it with its binomial standard error, and Spearman rank
  correlations for what drives the spread. Each input takes one value per
  run wherever it appears, so a barrier on two lines or an event under two
  gates is not treated as two independent copies.
- **Limits.** Different inputs are sampled independently: no correlation
  between, say, two pumps' failure probabilities beyond what a shared event
  expresses. Inputs without a range are held exact, so the spread is a lower
  bound. Rank correlation captures monotone influence only; global
  sensitivity indices are not computed.

## Multi-criteria decision analysis

- **Lineage.** The additive value model of multi-attribute value theory
  (Keeney & Raiffa 1976), as set out for practice by Belton & Stewart
  (2002) and for public-sector appraisal in the UK government's
  *Multi-criteria analysis: a manual* (DCLG 2009). Weights are swing
  weights: how much moving from the worst to the best of each criterion's
  scale matters, relative to the other criteria's swings.
- **Implemented.** Options and criteria as view roles. Each score becomes a
  value from 0 to 1 on a linear scale between the criterion's worst and best
  (stated, or the options' range, flagged); values are combined by
  normalised weights into a total out of 100. The analysis gives the
  ranking with each criterion's contribution, dominated options (with every
  option that dominates each), and for
  each weight the nearest values — the others keeping their proportions —
  at which the top choice changes, and at which two neighbours below first
  place swap (exact, since totals are linear in one
  weight). It names the scores the winning margin rests on that nobody has
  verified. Every weight and score keeps its provenance.
  A criterion whose worst and best are reference levels, not limits (as in
  MACBETH; Bana e Costa & Vansnick), can extend its line past them
  (`--extend`), so a score can fall below 0 or above 100; the
  `angelis-colorectal-mcda` replication reproduces Angelis et al.'s (2017)
  totals and switching weights that way. `dclg-toaster-mcda` reproduces
  the manual's own worked example (DCLG 2009, chapter 6) from its prices
  and features.
- **Limits.** Assumes preferential independence and linear value between
  worst and best; scores outside a stated scale are clipped (and flagged)
  unless the criterion extends it.
  Weights mean nothing apart from their scales, and scales taken from the
  options' range shift when an option is added. One-way weight sensitivity
  only; no probabilistic weights or scores; no AHP, outranking (ELECTRE,
  PROMETHEE) or TOPSIS.

## Analysis of competing hypotheses

- **Lineage.** Heuer (1999), *Psychology of Intelligence Analysis*, ch. 8;
  Heuer & Pherson (2015), *Structured Analytic Techniques for Intelligence
  Analysis*. The method's core: judge hypotheses by the evidence *against*
  them, because evidence consistent with every hypothesis proves nothing.
- **Implemented.** Hypotheses and evidence items as view roles; every item
  rated against every hypothesis (CC very consistent, C, N neutral or not
  applicable, I, II very inconsistent) with its reasoning and provenance;
  each item's credibility and relevance. Hypotheses ranked by weighted
  inconsistency; items that count equally against every hypothesis, or
  against none, flagged as non-diagnostic (they can't move a ranking made
  from inconsistency, whatever their consistent ratings); linchpins — items
  without which the lead changes or ties — found by leaving each out in turn, with whether their own sources (the
  item's citations) were checked.
- **Limits.** Ratings and weights are judgements. The weights — high 1.0,
  medium 0.7, low 0.4 (credibility × relevance), an inconsistency 1 and a
  strong one 2 — are Latris's stated convention, not Heuer's. Items are
  treated as independent, and no probabilities are computed: the ranking
  orders hypotheses, it doesn't say how likely each is.

## Decision trees and the value of information

- **Lineage.** Raiffa (1968), *Decision Analysis*; Clemen & Reilly (2014),
  *Making Hard Decisions*; the value of information after Howard (1966).
- **Implemented.** Decision, chance and terminal nodes as view roles;
  branches as links, each with a label, a probability (from chance nodes)
  and an optional value along it; payoffs at terminals; maximise or
  minimise. Rollback by expected value to the optimal strategy and each
  first choice's value. The expected value of perfect information for each
  uncertainty — chance nodes that resolve the same uncertainty under
  different choices are grouped by name and must agree on its states and
  probabilities — and for all of them together (treated as independent).
  For each two-state uncertainty, the probabilities at which the best first
  choice changes, found by scanning and bisection. Every value keeps its
  provenance; unverified values on the best path are named.
- **Limits.** Risk-neutral (no utility function). Probabilities and payoffs
  are point values unless given a range for the probabilistic sensitivity
  analysis (below). EVPI is undefined for
  an uncertainty whose probabilities depend on the choice (it is reported
  as not priced), and is an upper bound — imperfect information (EVSI) is
  not computed. A node has one parent; shared subtrees are repeated.

## Markov cohort models and cost-effectiveness

- **Lineage.** Sonnenberg & Beck (1993), "Markov Models in Medical Decision
  Making"; Briggs, Claxton & Sculpher (2006), *Decision Modelling for Health
  Economic Evaluation*; incremental analysis after Drummond et al. (2015).
- **Implemented.** States and strategies as view roles; per-cycle transition
  probabilities on links (for every strategy, or overridden for one), the
  rest staying; per-state cost per cycle and utility per year (likewise);
  the starting cohort. Any of these values can hold for a range of cycles
  only (a drug's effect and cost in the first two years), piecewise in time
  since the start; in each cycle the most specific value holds (the
  strategy's for that cycle, then its own, then the shared one for that
  cycle, then the shared one). A transition's probability can instead come
  from a survival distribution's cumulative hazard (exponential, Weibull,
  Gompertz), cycle by cycle, 1 − exp(−(H(t) − H(t−1))); a strategy can have
  its own, or a hazard ratio on the shared one (proportional hazards).
  Several hazards out of one state compete: the probability of leaving is
  1 − exp(−ΣΔH), shared between the ways out in proportion to each hazard's
  ΔH over the cycle (exact while the hazards keep their ratio within the
  cycle); a probability typed in beside them is taken as given. The
  hazard can be fitted to individual time-to-event data (`latris markov
  fit-survival`): exponential, Weibull and Gompertz by maximum likelihood
  with right-censoring, a grouping variable's hazard ratios, AIC and BIC, each
  fit against the Kaplan-Meier curve and its survival past the data (Latimer
  2011, NICE DSU TSD 14; Collett 2015), written onto a transition with PSA
  ranges from the fit's covariance (lognormal on the rate, a Weibull shape and
  each hazard ratio; Spearman correlations from the normal approximation).
  The `flexsurv-bc` replication reproduces flexsurv's Weibull fit to the
  breast cancer data (Jackson 2016) to every printed digit. Times count since the
  start, or since entering the state: a tunnel state, which Latris expands
  into one sub-state per cycle in the state (Sonnenberg & Beck 1993), up to
  a stated limit after which the last cycle's values repeat (a value that
  starts or stops after the limit is refused, not dropped). The
  `briggs-thr` replication reproduces Briggs et al.'s total hip replacement
  model (a Weibull revision hazard, mortality by age band) to the published
  digit. The cohort trace; discounted costs and
  outcomes (separate rates allowed) with optional half-cycle correction —
  the trapezoid rule, discounting at mid-cycle — or, without it, the cohort
  counted at the start or the end of each cycle (Briggs et al.'s exercises
  count at the end); expected time in each state.
  Incremental analysis: dominated and extendedly dominated strategies,
  ICERs along the frontier, and net monetary benefit at a willingness to
  pay. Every value keeps its provenance. Any of the values can take a range
  for the probabilistic and global sensitivity analyses: a transition, a
  cost or a utility, for every cycle or for the cycles it holds for; a
  state's ways out together as a Dirichlet (for every cycle, or for those
  cycles); a hazard's rate, shape and hazard ratio.
- **Limits.** A sampled value a hazard
  can't take (a rate or Weibull shape of 0 or less) stops the run with a
  message rather than being clipped. Survival fitting has three proportional-hazards
  distributions only (no log-logistic, log-normal, generalised gamma, splines
  or cure models), one grouping variable and no continuous covariates, and
  right-censoring only; standard errors come from a numerical Hessian.
  Choosing an extrapolation stays a judgement Latris doesn't make: AIC ranks
  the fits within the data, not beyond it. A hazard's rate is the same for
  everyone in the cohort (no individual characteristics). Values are
  point estimates unless given a range for the probabilistic sensitivity
  analysis (below). A cohort expectation, not individual simulation; MDPs
  (choosing actions in each state) are not implemented.

## Argument maps

- **Lineage.** Toulmin (1958), *The Uses of Argument* (claim, grounds,
  warrant, qualifier, rebuttal); IBIS, Kunz & Rittel (1970); abstract
  argumentation and grounded semantics, Dung (1995); support relations
  (bipolar argumentation), Cayrol & Lagasquie-Schiex (2005); undercutting
  defeaters, Pollock (1987).
- **Implemented.** A conclusion, claims and an optional question as view
  roles; a link from a premise to a claim supports or attacks it, belongs to
  a named reason (premises in one reason work only together) and can carry a
  warrant and qualifier. Grounded labelling with support, to a fixed point:
  a claim is in when every attack on it fails and a reason for it holds (all
  its premises in, its inference unchallenged) or it is a premise taken as
  given (not argued further, not rejected, its sources not against it); out
  when an attack succeeds, a person rejected it, or every reason fails;
  otherwise undecided. An open challenge on a link suspends that inference.
  Objections and answers are told apart by side (attacks on claims that help
  the conclusion are objections). Linchpins by leave-one-out; the premises
  the conclusion rests on classified as checked, cited, accepted or
  unsourced from their citations.
- **Limits.** Qualitative: qualifiers are reported, not weighed, and one
  reason that holds is enough — no numeric strengths, probabilities or
  preference orderings between arguments (no value-based or structured
  argumentation such as ASPIC+). A premise not argued further stands by
  default; the report lists those without a checked source. One conclusion
  per map.

## Equation models

- **Lineage.** Dimensional analysis after Buckingham (1914) and Bridgman
  (1922): a physical equation must balance in its units. Propagating
  distributions through a model by Monte Carlo after JCGM 101:2008
  (Supplement 1 to the *Guide to the expression of uncertainty in
  measurement*). One-at-a-time sensitivity and its limits after Saltelli et
  al. (2008).
- **Implemented.** Inputs, parameters, computed quantities and outputs as
  view roles; each input and parameter a value with units, a source and an
  optional valid range; each computed quantity a formula with declared units
  and a source. Formulas are evaluated in dependency order with every value
  carrying its units (`pint`), so a formula that is dimensionally
  inconsistent, or gives other units than it declares, is refused. Named
  scenarios; a sweep of one input across a range with the output's shape and
  its elasticity at the reference value; a tornado and global sensitivity
  (Sobol indices, Morris screening) over the stated ranges, which rank the
  inputs and parameters (their own sections below); Monte Carlo over the
  stated ranges
  with Spearman rank correlations for what drives the spread, and for a
  stated threshold on an output (`--threshold "Discharge < 40 m^3/s"`) the
  share of the runs that meet it with its binomial standard error. A value
  outside its stated valid range is reported in every result and never
  clamped.
- **Limits.** Explicit formulas only: a circular set is refused, not solved,
  and there are no lookup tables or time-varying inputs (system dynamics has
  both). Dimensional consistency is necessary, not sufficient: it does not
  make a formula right, and an empirical relationship is only as good as the
  study behind it, inside the range that study covered. The sweep and the
  tornado move one input at a time and miss interactions, which the Sobol
  indices measure; every analysis of the ranges samples them independently.
  The tornado, Sobol and Morris need every run, so a range that reaches a
  value the formulas can't be worked out at (a negative under a square
  root) is refused there, where the Monte Carlo leaves the run out and
  counts it. Units with an offset (°C, °F) can't be used in arithmetic.

## Probabilistic sensitivity analysis (decision trees and Markov models)

- **Lineage.** Briggs, Claxton & Sculpher (2006), *Decision Modelling for
  Health Economic Evaluation*, ch. 4–7; acceptability curves after Fenwick,
  Claxton & Sculpher (2001); the expected value of perfect information over
  the parameters after Claxton (1999); partial EVPI after Strong, Oakley &
  Brennan (2014); correlated draws after Iman & Conover (1982); Latin
  hypercube sampling after McKay, Beckman & Conover (1979).
- **Implemented.** Ranges on a decision tree's payoffs, branch values and
  probabilities (one branch of a two-branch chance node, or every branch as
  a Dirichlet worth n observations; chance nodes resolving the same
  uncertainty take the same sampled probabilities), and on a Markov model's
  transition probabilities, costs and utilities (each for every strategy or
  one; a state's transitions out as a Dirichlet). Beta and gamma by mean
  and standard deviation (method of moments), or any of uniform,
  triangular, normal and lognormal; each range keeps its reason, its source
  and its check, and must include the current value. Seeded Latin hypercube
  sampling through each model's own calculation. Decision trees: each first
  choice's expected value across the runs, how often each is best, and the
  EVPI over the parameters. Markov: each strategy's cost and outcome across
  the runs, the incremental analysis on the means, the cost-effectiveness
  acceptability curve and EVPI over a willingness-to-pay grid, and the
  probability the chosen strategy is cost-effective at the stated
  willingness to pay. For a stated threshold (`--threshold "Launch < 0"`,
  `--threshold "New drug cost < 5000"`), the share of the runs in which an
  option's expected value, or a strategy's cost or outcome, meets it, with
  its binomial standard error. Spearman rank correlation names the inputs driving
  the decision (the best option's advantage, or its net monetary benefit,
  over the runner-up). The partial EVPI of each input — what knowing it
  alone before choosing is worth — comes from the same runs, without
  rerunning the model: each option's net benefit is regressed on the input
  (Strong, Oakley & Brennan 2014) — a cubic spline in its rank for a single
  value, a quadratic in its components for a set of probabilities. The
  estimate is cross-fitted: the option to choose at each run's value comes
  from a regression on the other four fifths of the runs and is paid that
  run's own net benefit, so the regression's noise can't pass for value.
  An estimate within sampling noise of zero (under 1.6 standard errors) is
  reported as zero. Two ranged values can be given a rank
  correlation (two estimates from one study): Iman–Conover reordering pairs
  their draws to it while each keeps exactly its own distribution and
  Latin hypercube strata; a set of correlations that can't hold together
  is refused.
- **Limits.** Correlations join single values, not Dirichlet sets. The
  partial EVPI is an estimate from the PSA runs — a little low, since the
  rule for choosing is learnt from a finite number of them, and zero for
  an input whose value can't be told from noise at that number of runs
  (more runs can show a small one) — and prices one input at a time; sample
  information (EVSI) is not computed. Separately sampled probabilities of
  leaving a Markov state that sum past 1 are scaled down to 1, and the
  report counts how often; a Dirichlet over the state avoids it.

## Global sensitivity analysis (Sobol indices, Morris screening)

- **Lineage.** Saltelli et al. (2008), *Global Sensitivity Analysis: The
  Primer*; variance-based indices after Sobol (2001), estimated as in
  Saltelli et al. (2010) (first order) and Jansen (1999) (total); elementary
  effects after Morris (1991), with μ* after Campolongo, Cariboni & Saltelli
  (2007).
- **Implemented.** For fault trees, bow-ties, event trees, decision trees,
  Markov models, system dynamics, Bayesian networks and equation models, every input with a range (the same
  distributions their Monte Carlo or PSA samples) is varied together on the
  unit hypercube and mapped through its quantile function. Sobol: a
  scrambled Sobol sequence, n·(k + 2) runs, first-order and total indices
  for every output with bootstrap 95% intervals. Morris: r trajectories on a
  four-level grid over each input's central 95%, r·(k + 1) runs, μ*, μ and σ
  with a bootstrap interval on μ*. The headline output is the model's main
  result (the top event, the best option's advantage over the runner-up,
  the net monetary benefit at the willingness to pay, an SD variable's
  metric, a Bayesian network's posterior, an equation model's first output). A set of probabilities — a
  chance node's branches, a state's transitions out, a Bayesian-network
  table worth n observations — is one input spanning several columns,
  decoded into an exact Dirichlet draw (each component a gamma quantile,
  normalised) and indexed as a group (Jacques, Lavergne & Devictor 2006).
  Implemented on numpy and scipy rather than SALib; checked
  against the Ishigami function's analytic indices and closed forms.
- **Limits.** Inputs must be independent (correlations between ranges are
  ignored by this analysis); a group's index covers the whole set, not each
  of its rows. Index
  estimates carry sampling error — with heavy-tailed inputs or small n they
  can stray outside [0, 1]; the intervals say how far to trust them. Morris
  effects are per unit of an input's quantile and comparable only within
  one result.

## One-at-a-time sensitivity on the ranges (a tornado)

- **Lineage.** The tornado diagram of decision analysis (Howard 1988,
  *Management Science* 34(6)); one-at-a-time sensitivity as Saltelli et al.
  (2008), *Global Sensitivity Analysis: The Primer*, ch. 1, describe it.
- **Implemented.** For fault trees, bow-ties, event trees, decision trees,
  Markov models and equation models (every type with ranges and no tornado
  of its own;
  system dynamics and Bayesian networks have theirs), each input with a
  range is set to its 5th and then its 95th percentile while every other
  input stays at its point value, and the headline result is recomputed:
  two runs per input. Inputs are ranked by how far the result moves, and
  one whose range nobody has checked, or that is contested, is flagged.
- **Limits.** One input at a time: what inputs do together (interactions,
  a joint shift) isn't measured; the global sensitivity analysis above
  measures it. A set of probabilities (a chance node's branches, a state's
  transitions out) moves as a whole and is held at its point.

## Network measures of the map

- **Lineage.** The centrality measures of social network analysis (Freeman
  1979; Wasserman & Faust 1994), eigenvector centrality (Bonacich 1972),
  Brandes' (2001) algorithm for betweenness, and community detection by
  modularity (Clauset, Newman & Moore 2004).
- **Implemented.** `latris analyse network`, for a model that is the whole
  map, gives a row per factor. These measures aren't defined the same way on
  every graph, so each is given as computed and the result carries the same
  sentences:
  - *Degree.* In-degree is the number of factors that act on it, out-degree
    the number it acts on. Direction followed.
  - *Weighted degree.* The summed sizes of the weights on the links in and
    out (a weight of −0.6 adds 0.6); only where the links carry numbers (a
    fuzzy cognitive map). A link with no weight adds nothing and is listed.
  - *Betweenness.* The share of shortest directed paths between other pairs
    of factors that pass through it, divided by (N − 1)(N − 2). A pair with
    no directed path adds nothing.
  - *Closeness.* Outward along directed links, Wasserman & Faust's form:
    with r factors reachable and S the summed steps to them,
    (r / (N − 1)) × (r / S). A factor that reaches little of the map scores
    low however near that little is; one that reaches nothing scores 0.
  - *Eigenvector centrality.* Direction ignored: a factor scores high when
    its neighbours do. It is worked out inside each connected part and
    scaled so the part's highest is 1. Followed along direction it would
    give 0 to every factor nothing reaches, which in a map without feedback
    is most of them.
  - *Reach.* The factors a chain of directed links leads to, the factors
    with a chain to it, and how many of the model's outcomes are in its
    reach.
  - *Communities.* Greedy modularity: each factor starts alone and the two
    linked groups whose union raises modularity most are joined until no
    union raises it; ties go to the pair that comes first, so the same map
    gives the same groups. Direction ignored.
  `latris analyse drivers` lists what drives a factor (every factor with a
  chain of directed links to it, nearest first) and `latris analyse
  shortest-path` the shortest chain between two.
- **Limits.** These describe the map's shape, not how strongly anything
  acts. A link's sign is never read, and weights enter the weighted degrees
  alone: betweenness and closeness count steps, not strength. In a map of
  several unconnected parts, eigenvector centrality is compared within a
  part and not across parts, and a community never spans parts. Eigenvector
  centrality is found by repeated steps; a long, thin part can need more
  than the limit on that work allows, and the result then says its values
  there are approximate. Greedy
  modularity finds a good grouping, not the best one, and a different
  method can group the same map differently.

## Influence and dependence (structural analysis by a cross-impact matrix)

- **Lineage.** Godet's structural analysis and its MICMAC method (*Matrice
  d'Impacts Croisés, Multiplication Appliquée à un Classement*): the factors
  of a system are entered in a square matrix of direct influence, each
  factor's influence is its row and its dependence its column, the matrix is
  multiplied by itself to bring out the influence that runs through chains of
  factors, and the factors are placed on an influence–dependence plane whose
  four corners are the influential, relay, dependent and autonomous
  (excluded) variables (Godet 1994; Godet 2006).
- **Implemented.** `latris analyse influence`, for a model that is the whole
  map (a causal loop diagram, a causal DAG, a fuzzy cognitive map). The
  matrix has a 1 where a link runs from one factor to another and 0
  elsewhere. Direct influence and dependence are its row and column sums.
  Indirect influence and dependence are the row and column sums of the
  matrix at a power `k` (`--power`, 50 at most): the number of chains of exactly `k`
  links that leave and reach the factor, shown as shares of all such chains.
  A factor above the mean of the factors on influence alone is influential,
  on both a relay, on dependence alone dependent, on neither autonomous;
  the result gives the class from the direct figures and from the indirect
  ones, and marks each factor whose class changes.
- **Latris's reading, not the source's.** Four choices are ours and are
  stated as such: the matrix is 0/1, read from the links drawn (the method
  also takes intensities of 0 to 3, which a map doesn't hold); the dividing
  line is the mean; and with no `--power`, the matrix is multiplied until
  the order of the factors by influence and by dependence is the same at two
  powers running, to a cap of 20, and in a map without feedback every
  chain is counted, of any length (the sum of the powers). We read the definitions of the plane and
  its classes in studies that apply the method, not in Godet's text, and
  found neither a dividing line nor a stability rule written out there.
- **Limits.** Every link counts the same: sign, weight and strength aren't
  read, so this describes the map's shape, not how strongly anything acts.
  A map with feedback may never settle (round a single loop the order
  repeats for ever); the result then says so and gives the figures at the
  cap, so name a `--power`. A map without feedback has no chain longer than
  its longest path, so there the default counts every chain and a power it
  has no chain of is refused. Cross-impact balance analysis is a different method and isn't
  implemented.

## Theory of change

- **Lineage.** Weiss (1995), "Nothing as Practical as Good Theory" — a theory
  of change states how an intervention is expected to work, step by step,
  with its assumptions made explicit; the logic-model levels follow the W.K.
  Kellogg Foundation (2004), *Logic Model Development Guide*; reading the
  chain link by link against the evidence follows contribution analysis
  (Mayne 2012, *Evaluation* 18(3)).
- **Implemented.** Six levels as view roles — input, activity, output,
  short-term outcome, long-term outcome, impact (the outcome of interest).
  Readiness requires a level on every factor, no link back to an earlier
  level, an activity and an impact, every impact reached from an activity and
  no dead ends. `latris toc analyse` enumerates every simple pathway from an
  activity to an impact (up to 200) and gives each link an evidence status —
  *checked* (a source read and found to support it), *cited* (a source not yet
  checked), *untested* (none) or *contested* (a source against it) — with its
  count of stated assumptions; a pathway takes its weakest link's status.
  Links that skip two or more levels are flagged as leaps. The result is
  recorded and goes out of date when sources, checks or assumptions change.
- **Process tracing.** Bayesian process tracing (Bennett 2015; Befani &
  Mayne 2014; Fairfield & Charman 2017) weighs how far the evidence supports
  each link. A link has a prior (default 0.5) and evidence *tests*, each with
  P(E | link holds) — its certainty — and P(E | it doesn't), whose complement
  is its uniqueness. `latris toc trace` multiplies the link's odds by
  P(E|H)/P(E|¬H) for each test passed and (1−P(E|H))/(1−P(E|¬H)) for each
  failed, classifies each test by Van Evera's (1997) four types (hoop: certain,
  P(E|H) ≥ 0.8; smoking gun: unique, P(E|¬H) ≤ 0.2; doubly decisive: both;
  straw in the wind: neither), gives each pathway the product of its links'
  posteriors, and ranks tests still to run by how far they could move their
  link. Probabilities are kept open (strictly between 0 and 1), so no single
  test settles a link outright. Each posterior carries a word from a
  published scale of probability words, the project's (ICD 203's unless it
  chose another; below, "Numbers worded for a reader"), in place of the five
  bands of Latris's own it used before.
- **Impact.** `latris toc impact` estimates the change in an outcome from a
  registered dataset. Without a comparison group it is an interrupted time
  series: segmented regression (Wagner et al. 2002; Bernal, Cummins &
  Gasparrini 2017) with the impact model chosen in advance: a step at the
  start, a change of slope after it, or both (their Figure 2). A linear
  model has AR(1) errors by iterated GLS (Prais & Winsten 1954) — in
  simulation, Newey–West errors covered well under 95% on series this short.
  For counts, a Poisson or quasi-Poisson model with the log of the population
  at risk as an offset gives a rate ratio; quasi-Poisson scales the errors by
  the Pearson dispersion, and plain Poisson warns when the counts are
  over-dispersed (Bhaskaran et al. 2013). Seasonality can be modelled with
  Fourier terms, pairs of sine and cosine over a stated period. The effect is
  read at the last period against the projected pre-period trend. The
  `bernal-its` replication reproduces the tutorial's three published rate
  ratios. With one it is
  difference-in-differences (Angrist & Pischke 2009): the interaction of group
  and period, cluster-robust by group when there are 20 or more groups
  (Bertrand, Duflo & Mullainathan 2004), after a test of whether the groups'
  pre-period trends differ. Each check that fails or can't be made — fewer
  than 8 periods a side, strong autocorrelation in a short series, diverging pre-trends, too few groups
  to cluster, uneven spacing — is reported as a caution.
- **Limits.** The check and process tracing are structural and evidential:
  they show where a results chain rests on untested or contested steps, not
  how large an effect is. The impact estimate attributes a change to the
  intervention only under its design's assumptions (no other change at the
  same time; parallel trends), which the data test only in part; it has no
  covariates, staggered starts or synthetic controls.
  Process tracing is only as good as its probability judgements; it treats
  tests on a link as independent given the link, and links on a pathway as
  independent of each other. Feedback within a programme (a ToC is kept
  acyclic) belongs in a CLD on the same model map.

## Model testing

- **Lineage.** The kinds of test are the ones the modelling fields already
  separate: verification, face validity, cross validity, external validity
  and predictive validity in health modelling (Eddy et al. 2012, the
  ISPOR-SMDM task force), and tests of structure and of behaviour in system
  dynamics (Forrester & Senge 1980; Sterman 2000, ch. 21). Testing a causal
  DAG's implied independences against data follows DAGitty (Textor et al.
  2016).
- **Implemented** (`latris test …`; the Test stage). A test is written down
  with its criterion, run on the model, and held to every later version;
  a failure stays on the record until the model changes or a person accepts
  it with a reason.
  - *Behaviour tests*, for the model types with a forward calculation
    (equation model, system dynamics, Bayesian network, fault tree, bow-tie,
    event tree, decision tree, Markov, MCDA, fuzzy cognitive map):
    `direction`, `magnitude`, `monotonic`, `response-size`,
    `extreme-condition`, `limiting-case` and `ordering`. A causal loop
    diagram has `direction`, read from the signs its links carry.
  - *Tests against data* (`held-out-fit`). Rows are held out by time, as a
    share, k-fold, leave-one-out or by group; fitting for the test sees the
    training rows only. System dynamics: RMSE, mean absolute error, bias,
    out-of-sample R² and the coverage of the model's 90% interval, with
    Theil's split of the squared error into bias, unequal variation and
    unequal covariation (Sterman 1984). Bayesian networks: log loss, the
    Brier score and accuracy for a factor predicted from the others. Markov:
    a strategy's share still in a state against the Kaplan–Meier curve of a
    dataset. Each measure is reported beside a naive forecast.
  - *A causal DAG against data.* `implied-independence` measures the partial
    correlation (linear or rank) of two factors the graph says are
    independent given others, with its 95% interval; `latris test implied`
    lists every such independence and which are tested. `refutation`
    estimates an effect again under a placebo treatment or a
    negative-control outcome (the estimate must vanish), or with a random
    common cause or a random subset of rows (it must not move).
  - *Verification, comparison and outcomes*: units, conservation and
    integration checks Latris makes itself; a result held to someone else's
    (a library model's first tests are the results its source reports); and
    claims written before the outcome is known, scored when it arrives.
- **Limits.** Latris ships no thresholds: the criterion is the person's, and
  a data test with none asks only that the model beat the naive forecast,
  and says so. A passed test is not a proof, and an estimate that survives
  its refuters is not proved. No AUROC, reliability diagram or calibration
  slope; no PIT histogram or CRPS; a survival model is tested as it stands
  (no split, no concordance). The independence test can miss a dependence
  that rises and then falls. Causal DAGs, theories of change, competing
  hypotheses and argument maps have no behaviour tests.

## The evidence discipline

- **Lineage.** The evidence layer's vocabulary — claims, warrants, rebuttals — is
  Toulmin's (1958), *The Uses of Argument*. The wider tradition of marshalling
  evidence for and against a claim includes Wigmore (1937) and Schum (1994).
  The practice of recording *which part of a source was read* and *whether it
  supports the claim* follows the evidence-assessment tradition of Bradford
  Hill (1965) and the grading of evidence quality in GRADE (Guyatt et al.
  2008). These are inspirations for the audit trail, not implemented
  criteria: Latris does not score a link against the Bradford Hill checklist,
  and it does not assign GRADE ratings.
- **Implemented.** Source-vs-claim checks with verdicts
  (`latris evidence check`: supports / contradicts / orthogonal /
  insufficient extract); an AI's check must quote the source and the quote is
  looked up in the text Latris holds (`latris ref snapshot`) — a paraphrase
  is refused; every check records who made it and the source's access tier
  (title, abstract, extract, full text). Before sharing, the gate into
  Communicate flags, without refusing anything, a high confidence resting on
  news or web sources alone, a cited source with no year or author, and a
  quote under eight words. Contested links keep sources for and
  against on the same link and report both. Challenges are an adversarial
  review log with a conversation and a terminal state.
- **Limits.** The evidence layer borrows Toulmin's vocabulary for every
  link; it does not make every model an argument map (that is its own model
  type, above). Checks are only as good as
  the stored source text — a check against an abstract cannot speak for the
  full text.

## Numbers worded for a reader

A result is first written for someone checking the analysis. What a reader
who has to decide something is shown comes from one module of deterministic
code (`latris.operations.reader`), never from a prompt, so prose written from
a result can only repeat what the result supports. Process tracing's word
beside a posterior and a result's reader's form (`latris results show
--reader`) use it, on the scale the project chose; a report words process
tracing with it, and doesn't yet show the reader's form of other results.

- **Counts beside percentages.** A probability is given as a count out of a
  round number of cases with the group named, beside the percentage ("about
  84 in 100 patients with both signs (84%)"), following the work on natural
  frequencies (Gigerenzer & Hoffrage 1995; Gigerenzer et al. 2007): people
  reason more accurately from counts of a named group than from a
  probability alone. A change is given as an absolute, with the relative
  figure only beside it ("from 2 in 100 to 4 in 100 (twice as likely)"),
  since a relative change alone says nothing about how common the thing is.
- **Rounding.** Two significant figures, or as many as it takes to tell the
  ends of an interval apart, never more than six.
- **Words from a published scale, always with the number.** The scales are
  data in one registry, each listed by `latris foundations` with its
  reference:
  - *ICD 203* (the default): almost no chance (1–5%), very unlikely (5–20%), unlikely (20–45%), roughly even chance (45–55%), likely (55–80%), very likely (80–95%), almost certain (95–99%)
    (Office of the Director of National Intelligence 2015, section
    D.6.e(2)(a)). Neighbouring bands share an edge in the source; a number on
    one takes the word nearer an even chance, so a probability and its
    complement get matching words. Below 1% and above 99% the outermost
    word is kept and the number says how far.
  - *IPCC*: virtually certain (99–100%), extremely likely (95–100%), very
    likely (90–100%), likely (66–100%), more likely than not (over 50%),
    about as likely as not (33–66%), unlikely (0–33%), very unlikely
    (0–10%), extremely unlikely (0–5%), exceptionally unlikely (0–1%)
    (Mastrandrea et al. 2010, Table 1). The bands overlap, so a number takes
    the word of the narrowest band it falls in (the nearer an even chance
    where two are equally narrow); read that way, *more likely than not* is
    never chosen.
  - *Counts*: no word at all, only the count and the percentage.

  A project uses one scale for everything it words for a reader, never
  mixed (`latris project set probability_scale <id>`). The words are given
  when a result is read, so changing the scale changes them and not the
  numbers.
- **Limits.** A word is that of the whole percentage shown, so 80.4% is
  worded as 80% is. The words are a convention for communicating a number,
  not a judgement about it: the IPCC pairs its likelihood terms with a
  separate statement of confidence in the evidence, and ICD 203 with
  analytic confidence levels; Latris words the number and leaves how far to
  trust it to the model's provenance and tests.

## Where each formalism sits on the ladder of causation

Pearl & Mackenzie (2018) order causal questions as association → intervention
→ counterfactual. Honest placement:

| Formalism | Position |
|---|---|
| CLD | Mechanism claims — qualitative structure only; arrows are argued, not estimated |
| FCM | Semi-quantitative simulation of the claimed mechanism |
| SD | Quantitative mechanism simulation; scenario analysis intervenes *on the model* |
| Theory of Change | Mechanism claims laid out as a results chain, each step read against its evidence — with process tracing, weighed by Bayes' rule; with data, an interrupted-time-series or difference-in-differences impact estimate, valid only under that design's assumptions |
| Fault Tree | Logical decomposition of how a failure can occur; probabilities assume independent basic events, optionally with Monte Carlo over their uncertainty — no causal estimation |
| Bow-Tie | Barrier structure around one event; LOPA frequencies are order-of-magnitude, barriers assumed independent |
| Event Tree | Forward sequences from one event; probabilities are as conditional as you state them — no causal estimation |
| MCDA | Not causal: a structured comparison of options under stated weights |
| ACH | Weighs explanations against evidence; orders hypotheses, gives no probabilities |
| Decision tree | Choices under stated probabilities; the value of knowing them first — not causal estimation |
| Markov model | Expected costs and outcomes under stated transition probabilities — not causal estimation |
| Argument map | Whether a conclusion stands given the reasons and objections stated, and what it rests on — qualitative, not a probability |
| Equation model | Quantitative mechanism, computed from stated formulas; changing an input intervenes *on the model*, and the answer is only as causal as the formulas' sources make it |
| DAG / BN | Observational queries and identification — what to measure; with data, an average effect by back-door adjusted regression, valid only under the DAG's assumptions. A BN can also be asked what follows from *setting* a factor (the do-operator): that intervenes *on the model*, computed from its tables, and is causal only if its arrows are. No counterfactuals |

A CLD arrow is not a structural equation and carries no do-semantics; a
successful scenario run says what the model does under an assumed change, not
what the world would do. Reports should be quoted with that in mind — and
Latris reports say it themselves in the Methods section.

## Deliberately not implemented

Black-box machine learning and opaque structure learning (they fail the
inspectability test — `latris capabilities`, `excluded_by_design`);
counterfactual estimation, and interventional estimation beyond back-door
adjusted regression on a DAG and the two quasi-experimental impact designs on
a theory of change (interrupted time series, difference-in-differences).
XMILE/Vensim import is no longer excluded — it joined the roadmap on
2026-11-25 (see [ROADMAP.md](engineering/ROADMAP.md)); it had never been an
inspectability objection. See the capability manifest for the living list.

## Replications: checked against the literature

Each engine is also checked against textbook models with known results:
`latris replicate check` rebuilds them (`src/latris/replications/`) and
compares what Latris computes with the expected values, each marked as
published, closed form or exact, and with who has compared it with the
original. Today: the Asia network (every probability Lauritzen & Spiegelhalter
1988 print), Bass diffusion (the peak in Bass 1969, Table 2), the SIR epidemic
(Kermack & McKendrick 1927: the threshold, final size and peak), Pearl's
worked examples (the back-door and front-door criteria and d-separation in
Causality, 2009; the burglar alarm, multi-valued hypotheses and blocking in his
1985 report), the Lotka-Volterra predator-prey cycle (its conserved quantity and Volterra's
principle), Kosko's (1986) Kissinger cognitive map, the steady state of Stylios & Groumpos's tank-process cognitive map (Papageorgiou & Groumpos 2004), the FME package's bacterial growth model with an uncertain rate (Soetaert & Petzoldt 2010), loop dominance in the Bass diffusion model (Schoenberg, Davidsen & Eberlein 2020), Bernal et al.'s (2017) interrupted time series of the Sicilian smoking ban, the ALARM network (Beinlich et al. 1989) learned from data, the Lotka-Volterra model calibrated to the Hudson's Bay pelts (Carpenter 2018), Briggs et al.'s (2006) hip replacement model with its Weibull revision hazard, Chancellor et al.'s (1997) HIV Markov
model, the DARTH group's Sick-Sicker model with four strategies in one cost-effectiveness table (Alarid-Escudero et al. 2023), flexsurv's Weibull fit to the German breast cancer data (Jackson 2016), Clemen's Texaco-Pennzoil decision tree, Heuer's (1999) ACH matrix, Dung's (1995) grounded semantics,
the NRC Fault Tree Handbook's pressure tank and three-motor system, the Idaho National Laboratory's example event tree for a heat exchanger leak (2011), the smoldering-wire event tree of NASA's PRA Procedures Guide (Stamatelatos & Dezfuli 2011), Harsono et al.'s (2025) layers of protection analysis as a bow-tie, a tank overfill LOPA from HSE's post-Buncefield review (Chambers, Wilday & Turner 2009), Angelis et al.'s (2017) MCDA of three cancer treatments, the toaster example of the UK government's MCA manual (DCLG 2009), Hernán & Robins's NHEFS effect estimate, the Ishigami function (exact Sobol
indices), Manning's (1891) formula, Van Evera's (1997) process-tracing tests,
three of DAGitty's published example
diagrams (every minimal adjustment set), Korb & Nicholson's (2011)
cancer and earthquake networks (every
belief in their Table 2.2, and likelihood evidence) and all nine of Senge's
(1990) system archetypes. The
test suite
runs them all and recomputes every value without Latris.

## Machine-readable source of truth

The report's **Methods and foundations** section and the capability manifest's
`foundations` block are generated from the same registry,
`latris.operations.foundations` (`latris foundations --json` for the raw
list). This page is the prose companion; if the two disagree, the registry and
the code it describes win, and this page is wrong.

## References

- Alarid-Escudero, F., Krijkamp, E., Enns, E. A., Yang, A., Hunink, M. G. M.,
  Pechlivanoglou, P., & Jalal, H. (2023). "An Introductory Tutorial on Cohort
  State-Transition Models in R Using a Cost-Effectiveness Analysis Example."
  *Medical Decision Making*, 43(1), 3-20.
- Angelis, A., Montibeller, G., Hochhauser, D., & Kanavos, P. (2017).
  "Multiple criteria decision analysis in the context of health technology
  assessment: a simulation exercise on metastatic colorectal cancer with
  multiple stakeholders in the English setting." *BMC Medical Informatics
  and Decision Making*, 17(1), 149.
- Angrist, J. D., & Pischke, J.-S. (2009). *Mostly Harmless Econometrics:
  An Empiricist's Companion*. Princeton University Press.
- Apostolakis, G. (1990). "The Concept of Probability in Safety Assessments
  of Technological Systems." *Science*, 250(4986), 1359–1364.
- Bana e Costa, C. A., & Vansnick, J.-C. (1994). "MACBETH — an interactive
  path towards the construction of cardinal value functions."
  *International Transactions in Operational Research*, 1(4), 489–500.
- Befani, B., & Mayne, J. (2014). "Process Tracing and Contribution
  Analysis: A Combined Approach to Generative Causal Inference for Impact
  Evaluation." *IDS Bulletin*, 45(6), 17–36.
- Beinlich, I. A., Suermondt, H. J., Chavez, R. M., & Cooper, G. F. (1989).
  "The ALARM monitoring system: a case study with two probabilistic
  inference techniques for belief networks." *Proceedings of the Second
  European Conference on Artificial Intelligence in Medicine*, 247–256.
- Belton, V., & Stewart, T. J. (2002). *Multiple Criteria Decision Analysis:
  An Integrated Approach*. Kluwer.
- Bennett, A. (2015). "Disciplining Our Conjectures: Systematizing Process
  Tracing with Bayesian Analysis." In A. Bennett & J. T. Checkel (Eds.),
  *Process Tracing: From Metaphor to Analytic Tool*. Cambridge University
  Press.
- Bernal, J. L., Cummins, S., & Gasparrini, A. (2017). "Interrupted time
  series regression for the evaluation of public health interventions: a
  tutorial." *International Journal of Epidemiology*, 46(1), 348–355.
- Bertrand, M., Duflo, E., & Mullainathan, S. (2004). "How Much Should We
  Trust Differences-in-Differences Estimates?" *Quarterly Journal of
  Economics*, 119(1), 249–275.
- Bhaskaran, K., Gasparrini, A., Hajat, S., Smeeth, L., & Armstrong, B.
  (2013). "Time series regression studies in environmental epidemiology."
  *International Journal of Epidemiology*, 42(4), 1187–1195.
- Birnbaum, Z. W. (1969). "On the Importance of Different Components in a
  Multicomponent System." In P. R. Krishnaiah (Ed.), *Multivariate Analysis
  II*. Academic Press.
- Bonacich, P. (1972). "Factoring and weighting approaches to status scores
  and clique identification." *Journal of Mathematical Sociology*, 2(1),
  113–120.
- Bradford Hill, A. (1965). "The Environment and Disease: Association or
  Causation?" *Proceedings of the Royal Society of Medicine*, 58(5), 295–300.
- Branch, M. A., Coleman, T. F., & Li, Y. (1999). "A subspace, interior,
  and conjugate gradient method for large-scale bound-constrained
  minimization problems." *SIAM Journal on Scientific Computing*, 21(1), 1–23.
- Brandes, U. (2001). "A faster algorithm for betweenness centrality."
  *Journal of Mathematical Sociology*, 25(2), 163–177.
- Briggs, A., Claxton, K., & Sculpher, M. (2006). *Decision Modelling for
  Health Economic Evaluation*. Oxford University Press.
- Bridgman, P. W. (1922). *Dimensional Analysis*. Yale University Press.
- Buckingham, E. (1914). "On Physically Similar Systems; Illustrations of
  the Use of Dimensional Equations." *Physical Review*, 4(4), 345–376.
- Campolongo, F., Cariboni, J., & Saltelli, A. (2007). "An effective screening
  design for sensitivity analysis of large models." *Environmental Modelling
  & Software*, 22(10), 1509–1518.
- Carpenter, B. (2018). "Predator-Prey Population Dynamics: the
  Lotka-Volterra model in Stan." Stan case studies.
- Cayrol, C., & Lagasquie-Schiex, M.-C. (2005). "On the acceptability of
  arguments in bipolar argumentation frameworks." In *Symbolic and
  Quantitative Approaches to Reasoning with Uncertainty (ECSQARU)*, LNCS
  3571, 378–389. Springer.
- CCPS & Energy Institute (2018). *Bow Ties in Risk Management: A Concept
  Book for Process Safety*. AIChE / Wiley.
- CCPS — Center for Chemical Process Safety (2001). *Layer of Protection
  Analysis: Simplified Process Risk Assessment*. AIChE.
- Chambers, C., Wilday, J., & Turner, S. (2009). *A review of Layers of
  Protection Analysis (LOPA) analyses of overfill of fuel storage tanks*
  (Research Report RR716). Health and Safety Executive.
- Clauset, A., Newman, M. E. J., & Moore, C. (2004). "Finding community
  structure in very large networks." *Physical Review E*, 70, 066111.
- Claxton, K. (1999). "The irrelevance of inference: a decision-making
  approach to the stochastic evaluation of health care technologies."
  *Journal of Health Economics*, 18(3), 341–364.
- Clemen, R. T., & Reilly, T. (2014). *Making Hard Decisions with
  DecisionTools* (3rd ed.). Cengage.
- Department for Communities and Local Government (2009). *Multi-criteria
  analysis: a manual*. London: DCLG.
- Drummond, M. F., Sculpher, M. J., Claxton, K., Stoddart, G. L., &
  Torrance, G. W. (2015). *Methods for the Economic Evaluation of Health
  Care Programmes* (4th ed.). Oxford University Press.
- Dung, P. M. (1995). "On the acceptability of arguments and its
  fundamental role in nonmonotonic reasoning, logic programming and n-person
  games." *Artificial Intelligence*, 77(2), 321–357.
- Fairfield, T., & Charman, A. E. (2017). "Explicit Bayesian Analysis for
  Process Tracing: Guidelines, Opportunities, and Caveats." *Political
  Analysis*, 25(3), 363–380.
- Fenton, N., & Neil, M. (2018). *Risk Assessment and Decision Analysis with
  Bayesian Networks* (2nd ed.). CRC Press.
- Eddy, D. M., Hollingworth, W., Caro, J. J., Tsevat, J., McDonald, K. M., &
  Wong, J. B. (2012). "Model transparency and validation: a report of the
  ISPOR-SMDM Modeling Good Research Practices Task Force-7." *Value in
  Health*, 15(6), 843–850.
- Fenwick, E., Claxton, K., & Sculpher, M. (2001). "Representing
  uncertainty: the role of cost-effectiveness acceptability curves."
  *Health Economics*, 10(8), 779–787.
- Forrester, J. W. (1961). *Industrial Dynamics*. MIT Press.
- Forrester, J. W., & Senge, P. M. (1980). "Tests for building confidence in
  system dynamics models." *TIMS Studies in the Management Sciences*, 14,
  209–228.
- Freeman, L. C. (1979). "Centrality in social networks: conceptual
  clarification." *Social Networks*, 1(3), 215–239.
- Fussell, J. B. (1975). "How to Hand-Calculate System Reliability and
  Safety Characteristics." *IEEE Transactions on Reliability*, R-24(3),
  169–174.
- Fussell, J. B., & Vesely, W. E. (1972). "A New Methodology for Obtaining
  Cut Sets for Fault Trees." *Transactions of the American Nuclear
  Society*, 15, 262–263.
- Godet, M. (1994). *From Anticipation to Action: A Handbook of Strategic
  Prospective*. UNESCO Publishing.
- Godet, M. (2006). *Creating Futures: Scenario Planning as a Strategic
  Management Tool* (2nd ed.). Economica.
- Gigerenzer, G., Gaissmaier, W., Kurz-Milcke, E., Schwartz, L. M., &
  Woloshin, S. (2007). "Helping Doctors and Patients Make Sense of Health
  Statistics." *Psychological Science in the Public Interest*, 8(2), 53–96.
- Gigerenzer, G., & Hoffrage, U. (1995). "How to Improve Bayesian Reasoning
  Without Instruction: Frequency Formats." *Psychological Review*, 102(4),
  684–704.
- Guyatt, G., et al. (2008). "GRADE: an emerging consensus on rating quality
  of evidence and strength of recommendations." *BMJ*, 336, 924–926.
- Harsono, A., Waters, R., Tearle, J., & Harkess, G. (2025). "Applying the
  layers of protection analysis (LOPA) method to high containment level
  biological facilities." *Scientific Reports*, 15(1), 4428.
- Helton, J. C., & Davis, F. J. (2003). "Latin hypercube sampling and the
  propagation of uncertainty in analyses of complex systems." *Reliability
  Engineering & System Safety*, 81(1), 23–69.
- Hernán, M., & Robins, J. (2020). *Causal Inference: What If*. Chapman &
  Hall/CRC. <https://hsph.harvard.edu/causalinference/>
- Heuer, R. J. (1999). *Psychology of Intelligence Analysis*. Center for the
  Study of Intelligence, Central Intelligence Agency.
- Heuer, R. J., & Pherson, R. H. (2015). *Structured Analytic Techniques for
  Intelligence Analysis* (2nd ed.). CQ Press.
- Howard, R. A. (1966). "Information Value Theory." *IEEE Transactions on
  Systems Science and Cybernetics*, 2(1), 22–26.
- IEC 61025:2006. *Fault tree analysis (FTA)*. International
  Electrotechnical Commission.
- IEC 62502:2010. *Analysis techniques for dependability — Event tree
  analysis (ETA)*. International Electrotechnical Commission.
- Idaho National Laboratory (2011). *Next Generation Nuclear Plant
  Probabilistic Risk Assessment White Paper* (INL/EXT-11-21270).
- Iman, R. L., & Conover, W. J. (1982). "A distribution-free approach to
  inducing rank correlation among input variables." *Communications in
  Statistics — Simulation and Computation*, 11(3), 311–334.
- Jacques, J., Lavergne, C., & Devictor, N. (2006). "Sensitivity analysis
  in presence of model uncertainty and correlated inputs." *Reliability
  Engineering & System Safety*, 91(10–11), 1126–1134.
- Jansen, M. J. W. (1999). "Analysis of variance designs for model output."
  *Computer Physics Communications*, 117(1–2), 35–43.
- JCGM 101:2008. *Evaluation of measurement data — Supplement 1 to the
  "Guide to the expression of uncertainty in measurement" — Propagation of
  distributions using a Monte Carlo method*. Joint Committee for Guides in
  Metrology.
- Jeffrey, R. (1965). *The Logic of Decision*. McGraw-Hill.
- Johnson, D. B. (1975). "Finding all the elementary circuits of a directed
  graph." *SIAM Journal on Computing*, 4(1), 77–84.
- Keeney, R. L., & Raiffa, H. (1976). *Decisions with Multiple Objectives:
  Preferences and Value Tradeoffs*. Wiley.
- Kellogg Foundation, W.K. (2004). *Logic Model Development Guide*. W.K.
  Kellogg Foundation.
- Kosko, B. (1986). "Fuzzy Cognitive Maps." *International Journal of
  Man-Machine Studies*, 24(1), 65–75.
- Kunz, W., & Rittel, H. W. J. (1970). *Issues as Elements of Information
  Systems*. Working Paper 131, Institute of Urban and Regional Development,
  University of California, Berkeley.
- MacKinnon, J. G., & White, H. (1985). "Some heteroskedasticity-consistent
  covariance matrix estimators with improved finite sample properties."
  *Journal of Econometrics*, 29(3), 305–325.
- Mayne, J. (2012). "Contribution analysis: Coming of age?" *Evaluation*,
  18(3), 270–280.
- Mastrandrea, M. D., Field, C. B., Stocker, T. F., et al. (2010). *Guidance
  Note for Lead Authors of the IPCC Fifth Assessment Report on Consistent
  Treatment of Uncertainties*. Intergovernmental Panel on Climate Change.
- McKay, M. D., Beckman, R. J., & Conover, W. J. (1979). "A Comparison of
  Three Methods for Selecting Values of Input Variables in the Analysis of
  Output from a Computer Code." *Technometrics*, 21(2), 239–245.
- Meadows, D. H. (2008). *Thinking in Systems: A Primer*. Chelsea Green.
- Morris, M. D. (1991). "Factorial sampling plans for preliminary
  computational experiments." *Technometrics*, 33(2), 161–174.
- Office of the Director of National Intelligence (2015). *Intelligence
  Community Directive 203: Analytic Standards*. 2 January 2015.
- Oliva, R. (2003). "Model calibration as a testing strategy for system
  dynamics models." *European Journal of Operational Research*, 151(3),
  552–568.
- Pearl, J. (1988). *Probabilistic Reasoning in Intelligent Systems: Networks
  of Plausible Inference*. Morgan Kaufmann.
- Pearl, J. (2009). *Causality: Models, Reasoning and Inference* (2nd ed.).
  Cambridge University Press.
- Pearl, J., & Mackenzie, D. (2018). *The Book of Why: The New Science of
  Cause and Effect*. Basic Books.
- Pollock, J. L. (1987). "Defeasible reasoning." *Cognitive Science*, 11(4),
  481–518.
- Prais, S. J., & Winsten, C. B. (1954). *Trend Estimators and Serial
  Correlation*. Cowles Commission Discussion Paper No. 383.
- Raiffa, H. (1968). *Decision Analysis: Introductory Lectures on Choices
  under Uncertainty*. Addison-Wesley.
- Papageorgiou, E. I., & Groumpos, P. P. (2004). "A Weight Adaptation Method
  for Fuzzy Cognitive Maps to a Process Control Problem." *Computational
  Science — ICCS 2004*, LNCS 3037, 515–522. Springer.
- Rauzy, A. (1993). "New Algorithms for Fault Trees Analysis."
  *Reliability Engineering & System Safety*, 40(3), 203–211.
- Saltelli, A., Annoni, P., Azzini, I., Campolongo, F., Ratto, M., &
  Tarantola, S. (2010). "Variance based sensitivity analysis of model
  output." *Computer Physics Communications*, 181(2), 259–270.
- Saltelli, A., Ratto, M., Andres, T., Campolongo, F., Cariboni, J.,
  Gatelli, D., Saisana, M., & Tarantola, S. (2008). *Global Sensitivity
  Analysis: The Primer*. Wiley.
- Schoenberg, W., Davidsen, P., & Eberlein, R. (2020). "Loops That Matter."
  *System Dynamics Review*.
- Schoenberg, W., Hayward, J., & Eberlein, R. (2023). Revised flow-to-stock
  link score for Loops That Matter. *System Dynamics Review*.
- Schum, D. A. (1994). *Evidential Foundations of Probabilistic Reasoning*.
  Wiley.
- Seabold, S., & Perktold, J. (2010). "statsmodels: Econometric and
  Statistical Modeling with Python." *Proceedings of the 9th Python in
  Science Conference*.
- Shachter, R. D. (1998). "Bayes-Ball: The Rational Pastime." *Proceedings of
  the 14th Conference on Uncertainty in Artificial Intelligence (UAI)*.
- Sobol, I. M. (2001). "Global sensitivity indices for nonlinear
  mathematical models and their Monte Carlo estimates." *Mathematics and
  Computers in Simulation*, 55(1–3), 271–280.
- Soetaert, K., & Petzoldt, T. (2010). "Inverse Modelling, Sensitivity and
  Monte Carlo Analysis in R Using Package FME." *Journal of Statistical
  Software*, 33(3), 1–28.
- Sonnenberg, F. A., & Beck, J. R. (1993). "Markov Models in Medical
  Decision Making: A Practical Guide." *Medical Decision Making*, 13(4),
  322–338.
- Stamatelatos, M., & Dezfuli, H. (eds.) (2011). *Probabilistic Risk
  Assessment Procedures Guide for NASA Managers and Practitioners* (2nd
  ed., NASA/SP-2011-3421). National Aeronautics and Space Administration.
- Sterman, J. D. (1984). "Appropriate summary statistics for evaluating the
  historical fit of system dynamics models." *Dynamica*, 10(2), 51–66.
- Sterman, J. D. (2000). *Business Dynamics: Systems Thinking and Modeling
  for a Complex World*. Irwin/McGraw-Hill.
- Strong, M., Oakley, J. E., & Brennan, A. (2014). "Estimating
  multiparameter partial expected value of perfect information from a
  probabilistic sensitivity analysis sample: a nonparametric regression
  approach." *Medical Decision Making*, 34(3), 311–326.
- Stylios, C. D., & Groumpos, P. P. (2000). "Fuzzy Cognitive Maps in Modeling
  Supervisory Control Systems." *Journal of Intelligent & Fuzzy Systems*,
  8(2), 83–98.
- Textor, J., van der Zander, B., Gilthorpe, M. S., Liśkiewicz, M., &
  Ellison, G. T. H. (2016). "Robust causal inference using directed acyclic
  graphs: the R package 'dagitty'." *International Journal of Epidemiology*,
  45(6), 1887–1894.
- Tian, J., Paz, A., & Pearl, J. (1998). "Finding Minimal D-separators."
  Technical Report R-254, Cognitive Systems Laboratory, UCLA, February 1998.
- Toulmin, S. E. (1958). *The Uses of Argument*. Cambridge University Press.
- US Nuclear Regulatory Commission (1975). *Reactor Safety Study*
  (WASH-1400, NUREG-75/014).
- US Nuclear Regulatory Commission (1983). *PRA Procedures Guide*
  (NUREG/CR-2300).
- Van Evera, S. (1997). *Guide to Methods for Students of Political
  Science*. Cornell University Press.
- Vesely, W. E., Goldberg, F. F., Roberts, N. H., & Haasl, D. F. (1981).
  *Fault Tree Handbook* (NUREG-0492). U.S. Nuclear Regulatory Commission.
- Wagner, A. K., Soumerai, S. B., Zhang, F., & Ross-Degnan, D. (2002).
  "Segmented regression analysis of interrupted time series studies in
  medication use research." *Journal of Clinical Pharmacy and Therapeutics*,
  27(4), 299–309.
- Wasserman, S., & Faust, K. (1994). *Social Network Analysis: Methods and
  Applications*. Cambridge University Press.
- Weiss, C. H. (1995). "Nothing as Practical as Good Theory: Exploring
  Theory-Based Evaluation for Comprehensive Community Initiatives for
  Children and Families." In J. P. Connell, A. C. Kubisch, L. B. Schorr & C.
  H. Weiss (Eds.), *New Approaches to Evaluating Community Initiatives*.
  Aspen Institute.
- Wigmore, J. H. (1937). *The Science of Judicial Proof* (3rd ed.). Little,
  Brown.
