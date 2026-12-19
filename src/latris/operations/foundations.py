"""The methods-and-foundations registry — one source of truth for what Latris implements.

Every entry names an established method Latris actually implements, the
literature it stands on, what it is used for, and its stated limits. Three
surfaces read this one registry so they cannot drift apart:

- the report's **Methods and foundations** section (:func:`render_methods_section`),
- the capability manifest's ``foundations`` block (``latris capabilities --json``),
- ``latris foundations`` (``latris foundations --json`` for the raw list).

``docs/FOUNDATIONS.md`` is the prose companion; the registry and the code it
describes win where the two disagree.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from functools import cache
from typing import Any

from pydantic import BaseModel, Field

from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import EvidenceLog, ProjectFoundation, ReferenceLibrary


@dataclass(frozen=True)
class Foundation:
    """One implemented method, its citation, and its stated limits.

    ``applies_to`` holds model-type ids from ``schema/model_types.py`` — or
    ``("*",)`` for what spans every model type: the evidence discipline, and
    each scale of probability words (``operations/reader.py``).
    """

    id: str
    applies_to: tuple[str, ...]
    method: str
    citation: str
    used_for: str
    limits: str | None


# The entries as written. ``FOUNDATIONS`` (below) is these with each derived ``applies_to`` filled in: an
# analysis offered to every type that declares something on its formalism names no type here.
_WRITTEN: tuple[Foundation, ...] = (
    Foundation(
        id="cld-loop-analysis",
        applies_to=("cld",),
        method="Qualitative loop analysis (causal loop diagrams)",
        citation="Sterman (2000), *Business Dynamics*, ch. 4; Meadows (2008), *Thinking in Systems*",
        used_for=(
            "detecting feedback loops, classifying them balancing or reinforcing by polarity, "
            "and propagating qualitative effects along paths"
        ),
        limits=(
            "Ambiguous polarity (~) is reported as unknown, not guessed; loop enumeration "
            "is capped and raises beyond it."
        ),
    ),
    Foundation(
        id="dag-identification",
        applies_to=("dag",),
        method="Causal identification on a DAG",
        citation=(
            "Pearl (2009), *Causality*; Hernán & Robins (2020), "
            "*Causal Inference: What If*; d-separation after Shachter (1998)"
        ),
        used_for=(
            "d-separation queries, Markov blankets, path enumeration, and backdoor "
            "adjustment sets by graph surgery"
        ),
        limits=(
            "Identification: says what must be adjusted for, not how big the effect is (that is the separate "
            "effect estimate); no counterfactuals; minimal adjustment sets are enumerated only up to size 3."
        ),
    ),
    Foundation(
        id="dag-estimation",
        applies_to=("dag",),
        method="Effect estimation by backdoor adjustment",
        citation=(
            "Pearl (2009), *Causality*, the back-door adjustment; Hernán & Robins (2020), *Causal Inference: "
            "What If*, ch. 15 (outcome regression); MacKinnon & White (1985), HC3 standard errors; Seabold & "
            "Perktold (2010), statsmodels"
        ),
        used_for=(
            "the average effect of one factor on another from a dataset: the smallest valid backdoor set made "
            "only of measured factors (or a given set, checked against the DAG), linear regression with robust "
            "(HC3) or model-based standard errors, or logistic regression for a yes/no outcome, beside the "
            "unadjusted association; and a brief that hands the estimate to other estimators (IPW, g-formula, "
            "g-estimation) run outside Latris, whose result is recorded back, unverified, beside Latris's own"
        ),
        limits=(
            "Causal only under the DAG's assumptions (no common cause left out), the model's linear, additive "
            "form, and positivity; complete cases only; one numeric or two-valued treatment, no effect "
            "modification; refuses rather than estimates when every valid adjustment set needs an unmeasured "
            "factor."
        ),
    ),
    Foundation(
        id="sd-calibration",
        applies_to=("sd",),
        method="Calibration to data by least squares",
        citation=(
            "Oliva (2003), \"Model calibration as a testing strategy for system dynamics models\", *EJOR* 151(3); "
            "Sterman (2000), *Business Dynamics*, ch. 21; Branch, Coleman & Li (1999), the trust-region "
            "reflective method; Carpenter (2018), the Lotka-Volterra case study in Stan; Virtanen et al. (2020), "
            "SciPy"
        ),
        used_for=(
            "the constants and stocks' starting values that make a system dynamics run match observed series: "
            "least squares on the linear or log scale, each series weighted equally, from the model's own values, "
            "with standard errors and 95% intervals from the Jacobian, and each series' fit"
        ),
        limits=(
            "Fits numbers, not structure: a good fit doesn't show the equations are right. Intervals are local "
            "normal approximations; errors are assumed independent over time; a fitted value keeps its starting "
            "value's sign; values a person elicited or verified are never fitted; one dataset, no weighting "
            "between series, no time-varying parameters or Bayesian priors."
        ),
    ),
    Foundation(
        id="survival-extrapolation",
        applies_to=("markov",),
        method="Survival extrapolation by parametric survival models",
        citation=(
            "Latimer (2011, updated 2013), NICE DSU Technical Support Document 14, \"Survival analysis for economic "
            "evaluations alongside clinical trials\"; Collett (2015), *Modelling Survival Data in Medical Research*, "
            "3rd ed.; Kaplan & Meier (1958), *JASA* 53(282); Akaike (1974); Jackson (2016), \"flexsurv\", *JSS* "
            "70(8); Virtanen et al. (2020), SciPy"
        ),
        used_for=(
            "a Markov transition's hazard from individual time-to-event data: exponential, Weibull and Gompertz "
            "fitted by maximum likelihood with right-censoring, a group's hazard ratio under proportional hazards, "
            "ranked by AIC and compared with each group's Kaplan-Meier curve, with the survival each implies past "
            "the data; applied as the transition's hazard, with PSA ranges from the fit's covariance"
        ),
        limits=(
            "Three distributions, all proportional hazards: no log-logistic, log-normal, generalised gamma, "
            "splines, mixture-cure or accelerated-failure-time covariates; one grouping variable, no continuous "
            "covariates; right-censoring only (no left truncation or interval censoring); standard errors from a "
            "numerical Hessian; nothing checks the extrapolation against external data, which is a judgement."
        ),
    ),
    Foundation(
        id="bn-exact-inference",
        applies_to=("bn",),
        method="Exact inference in discrete Bayesian networks",
        citation=(
            "Pearl (1988), *Probabilistic Reasoning in Intelligent Systems*; "
            "Fenton & Neil (2018), *Risk Assessment and Decision Analysis with "
            "Bayesian Networks* (2nd ed.); Jeffrey (1965), *The Logic of Decision* "
            "(soft evidence)"
        ),
        used_for=(
            "per-node posterior marginals by variable elimination, soft "
            "(likelihood) evidence per node, and MAP/MPE explanations"
        ),
        limits="Variable elimination only — no junction tree or belief propagation; marginals, not joints.",
    ),
    Foundation(
        id="bn-parameter-learning",
        applies_to=("bn",),
        method="CPT parameter learning from data",
        citation=(
            "Fenton & Neil (2018), *Risk Assessment and Decision Analysis with "
            "Bayesian Networks* (2nd ed.)"
        ),
        used_for="MLE and Bayesian-Dirichlet estimators with human-elicited CPT rows protected from overwrite",
        limits="CPT parameters only — structure learning is excluded by design.",
    ),
    Foundation(
        id="fcm-steady-state",
        applies_to=("fcm",),
        method="Fuzzy cognitive map inference",
        citation='Kosko (1986), "Fuzzy Cognitive Maps", *Int. J. Man-Machine Studies* 24(1); the rule with memory '
                 'is Stylios & Groumpos (2000), *J. Intelligent & Fuzzy Systems* 8(2)',
        used_for=(
            "weighted matrix iteration to a steady state with sigmoid, tanh, or step "
            "transfer functions and clamped scenario nodes; optionally each factor keeps its own previous level"
        ),
        limits="Fixed-point only — non-convergence is flagged; limit cycles are not analysed.",
    ),
    Foundation(
        id="fcm-indices",
        applies_to=("fcm",),
        method="Fuzzy cognitive map structural indices",
        citation='Özesmi & Özesmi (2004), "Ecological models based on people\'s knowledge: a multi-step fuzzy '
                 'cognitive mapping approach", *Ecological Modelling* 176(1–2); the hierarchy index is '
                 "MacDonald (1983)",
        used_for=(
            "density, links per factor, each factor's outdegree, indegree and centrality from the absolute "
            "weights, transmitter / receiver / ordinary factors, complexity (receivers per transmitter) and "
            "the hierarchy index"
        ),
        limits="Describes the map's shape only; a link with no weight is counted and adds nothing to a degree.",
    ),
    Foundation(
        id="ft-analysis",
        applies_to=("fault_tree",),
        method="Fault tree analysis",
        citation=(
            "Vesely, Goldberg, Roberts & Haasl (1981), *Fault Tree Handbook* (NUREG-0492); IEC 61025:2006; "
            'Rauzy (1993), "New Algorithms for Fault Trees Analysis", *Reliability Engineering & System '
            'Safety* 40(3); Birnbaum (1969); Fussell (1975)'
        ),
        used_for=(
            "AND, OR and k-out-of-n gates; minimal cut sets and single points of failure; the exact "
            "top-event probability from a binary decision diagram (with the rare-event approximation and "
            "min-cut upper bound beside it); Birnbaum, Fussell–Vesely and risk-achievement-worth importance"
        ),
        limits=(
            "Static and coherent: basic events are assumed independent (no common-cause model), there are "
            "no NOT, priority-AND or sequence gates, and probabilities are point values with no "
            "uncertainty propagation; cut sets are listed up to 20,000."
        ),
    ),
    Foundation(
        id="bt-barriers",
        applies_to=("bow_tie",),
        method="Bow-tie barrier analysis with layer-of-protection estimates",
        citation=(
            "CCPS & Energy Institute (2018), *Bow Ties in Risk Management: A Concept Book for Process Safety*; "
            "CCPS (2001), *Layer of Protection Analysis: Simplified Process Risk Assessment*"
        ),
        used_for=(
            "threat and consequence lines through prevention and mitigation barriers, escalation factors and "
            "their controls, the CCPS barrier types; flags for lines resting on one effective barrier or none, "
            "barriers shared between lines, uncontrolled escalation and barriers with no owner; with threat "
            "frequencies and barrier failure probabilities, the top-event and consequence frequencies and how "
            "much each barrier buys"
        ),
        limits=(
            "Barriers are assumed to fail independently (shared barriers are flagged, and counted once per "
            "threat); frequencies and failure probabilities are point values at the order-of-magnitude "
            "precision of LOPA; escalation factors are not quantified and there is no consequence severity "
            "or risk matrix."
        ),
    ),
    Foundation(
        id="et-analysis",
        applies_to=("event_tree",),
        method="Event tree analysis",
        citation=(
            "IEC 62502:2010, *Event tree analysis (ETA)*; US NRC (1983), *PRA Procedures Guide* (NUREG/CR-2300); "
            "US NRC (1975), *Reactor Safety Study* (WASH-1400)"
        ),
        used_for=(
            "sequences from one initiating event through ordered yes/no headings to end states; a check that the "
            "sequences cover every branch exactly once; sequence probabilities as products of branch "
            "probabilities (conditional on earlier answers where given), end-state totals and, with the "
            "initiating frequency, frequencies per year"
        ),
        limits=(
            "Binary branches only; dependence between headings only as explicitly stated conditional "
            "probabilities; point values with no uncertainty propagation; heading probabilities are entered, "
            "not linked live to fault trees."
        ),
    ),
    Foundation(
        id="equation-model-evaluation",
        applies_to=("equation_model",),
        method="Equation models: sourced formulas with dimensional analysis",
        citation=(
            "Buckingham (1914), \"On Physically Similar Systems\", *Physical Review* 4(4); Bridgman (1922), "
            "*Dimensional Analysis*; Saltelli et al. (2008), *Global Sensitivity Analysis: The Primer*, ch. 1-2; "
            "JCGM 101:2008, *Propagation of distributions using a Monte Carlo method*"
        ),
        used_for=(
            "evaluating formulas in dependency order with every value carrying its units, so a dimensionally "
            "inconsistent formula is refused; comparing named scenarios; one-at-a-time sweeps of an input with the "
            "elasticity at the reference value; and Monte Carlo propagation of the stated ranges through the "
            "formulas, with rank correlations for what drives the spread and the share of the runs that meet "
            "a stated threshold"
        ),
        limits=(
            "Explicit formulas only: a circular set is refused, not solved, and there are no lookup tables or "
            "time-varying inputs. Dimensional consistency does not make a formula right, and an empirical formula "
            "is only as good as its source: values outside a stated valid range are reported, not corrected. "
            "Sweeps move one input at a time and miss interactions; Monte Carlo samples the ranges independently."
        ),
    ),
    Foundation(
        id="mcda-additive-value",
        applies_to=("mcda",),
        method="Multi-criteria decision analysis (additive value model)",
        citation=(
            "Keeney & Raiffa (1976), *Decisions with Multiple Objectives*; Belton & Stewart (2002), "
            "*Multiple Criteria Decision Analysis*; UK DCLG (2009), *Multi-criteria analysis: a manual*"
        ),
        used_for=(
            "options' scores turned into 0–1 values on linear scales, combined by normalised swing weights; the "
            "ranking with each criterion's contribution, dominated options, and for each weight the nearest "
            "values (others keeping their proportions) at which the top choice changes or two lower places swap"
        ),
        limits=(
            "Additive and linear: assumes the criteria are preferentially independent and value is linear "
            "between worst and best; weights are judgements and mean nothing apart from their scales; scales "
            "taken from the options' range change when an option is added; one-way weight sensitivity only, "
            "no probabilistic weights or scores, and no AHP or outranking methods."
        ),
    ),
    Foundation(
        id="ach-heuer",
        applies_to=("ach",),
        method="Analysis of competing hypotheses",
        citation=(
            "Heuer (1999), *Psychology of Intelligence Analysis*, ch. 8; Heuer & Pherson (2015), *Structured "
            "Analytic Techniques for Intelligence Analysis*"
        ),
        used_for=(
            "every evidence item rated against every hypothesis (CC to II) with its reasoning; hypotheses ranked "
            "by credibility- and relevance-weighted inconsistency — the least evidence against, not the most "
            "for; evidence that doesn't discriminate; linchpin items without which the lead changes or ties, with "
            "whether their sources were checked"
        ),
        limits=(
            "Ratings and weights are judgements; the weights (high 1.0, medium 0.7, low 0.4; an inconsistency "
            "1, a strong one 2) are Latris's stated convention, not Heuer's; items are treated as independent "
            "and no probabilities are computed — the ranking orders hypotheses, it doesn't say how likely each is."
        ),
    ),
    Foundation(
        id="dt-expected-value",
        applies_to=("decision_tree",),
        method="Decision trees and the value of information",
        citation=(
            "Raiffa (1968), *Decision Analysis*; Clemen & Reilly (2014), *Making Hard Decisions*, 3rd ed.; "
            "Howard (1966), \"Information Value Theory\", *IEEE Trans. Systems Science and Cybernetics* 2(1)"
        ),
        used_for=(
            "rolling back expected values to the optimal strategy; the expected value of perfect information for "
            "each uncertainty (grouping chance nodes that resolve the same uncertainty under different choices) "
            "and for all of them together; the probabilities at which the best first choice changes"
        ),
        limits=(
            "Risk-neutral (expected value, no utility function); point probabilities and payoffs (ranges on "
            "them go through the probabilistic sensitivity analysis); EVPI needs an uncertainty to have the same "
            "probabilities whatever is chosen, and treats separate uncertainties as independent; no imperfect "
            "information (EVSI); thresholds for two-state uncertainties only."
        ),
    ),
    Foundation(
        id="markov-cohort",
        applies_to=("markov",),
        method="Cohort Markov model and incremental cost-effectiveness analysis",
        citation=(
            "Sonnenberg & Beck (1993), \"Markov Models in Medical Decision Making\", *Medical Decision Making* "
            "13(4); Briggs, Claxton & Sculpher (2006), *Decision Modelling for Health Economic Evaluation*; "
            "Drummond et al. (2015), *Methods for the Economic Evaluation of Health Care Programmes*, 4th ed."
        ),
        used_for=(
            "a cohort moving between states each cycle (per-strategy transition probabilities, the rest staying), "
            "with values that change by cycle, probabilities from survival distributions (exponential, Weibull, "
            "Gompertz; a strategy's own or a hazard ratio on the shared one; several out of one state compete) "
            "and tunnel states (time in the state, "
            "expanded into sub-states); discounted costs and "
            "outcomes with optional half-cycle correction or counting at each cycle's start or end; incremental "
            "analysis — "
            "dominance, extended dominance, ICERs along the frontier — and net monetary benefit at a "
            "willingness to pay"
        ),
        limits=(
            "Survival distributions are stated, or fitted to data by the survival extrapolation analysis; "
            "point estimates otherwise (ranges on them, including values that hold for some cycles only and a "
            "hazard's rate, shape and hazard ratio, go through the probabilistic and global sensitivity "
            "analyses); a cohort expectation, not individual-level simulation."
        ),
    ),
    Foundation(
        id="decision-psa",
        applies_to=("decision_tree", "markov"),
        method="Probabilistic sensitivity analysis, acceptability curves and the value of information",
        citation=(
            "Briggs, Claxton & Sculpher (2006), *Decision Modelling for Health Economic Evaluation*, ch. 4–7; "
            "Fenwick, Claxton & Sculpher (2001), \"Representing uncertainty: the role of cost-effectiveness "
            "acceptability curves\", *Health Economics* 10(8); Claxton (1999), \"The irrelevance of inference\", "
            "*Journal of Health Economics* 18(3); "
            "Strong, Oakley & Brennan (2014), *Medical Decision Making* 34(3); Iman & Conover (1982), "
            "*Communications in Statistics — Simulation and Computation* 11(3); McKay, Beckman & Conover (1979), "
            "*Technometrics* 21(2)"
        ),
        used_for=(
            "sampling every decision-tree payoff, branch value and probability, or Markov transition, cost and "
            "utility given a range (beta and gamma by mean and sd, Dirichlet sets of probabilities), seeded Latin "
            "hypercube; how often each choice is best; Markov acceptability curves and the expected value of "
            "perfect information over a willingness-to-pay grid; the partial EVPI of each input from the same runs "
            "(a cross-fitted regression of net benefit on the input: a spline for one value, a quadratic for a "
            "set); the share of the runs that meet a stated threshold on an option's expected value or a "
            "strategy's cost or outcome, with its binomial standard error; rank correlations between ranges "
            "induced by Iman–Conover reordering; Spearman rank correlation for what drives the decision"
        ),
        limits=(
            "Correlations are rank correlations between single values (not within or with a Dirichlet set); "
            "partial EVPI is estimated from the PSA runs (a little low, and 0 when within the runs' sampling noise "
            "— a small real value needs more runs to show), one input at a time — no sample information (EVSI); "
            "probabilities of leaving a Markov state sampled separately "
            "are scaled down when they sum past 1 (the report counts the runs)."
        ),
    ),
    Foundation(
        id="global-sensitivity",
        applies_to=(),  # derived: every type with an uncertainty problem
        method="Global sensitivity analysis: Sobol indices and Morris screening",
        citation=(
            "Saltelli et al. (2008), *Global Sensitivity Analysis: The Primer*; Sobol (2001), *Mathematics and "
            "Computers in Simulation* 55; Saltelli et al. (2010), *Computer Physics Communications* 181(2); "
            "Jansen (1999), *Computer Physics Communications* 117; Morris (1991), *Technometrics* 33(2); "
            "Campolongo, Cariboni & Saltelli (2007), *Environmental Modelling & Software* 22(10)"
        ),
        used_for=(
            "apportioning the variance of a result among every input with a range, varied together over their "
            "distributions: first-order and total Sobol indices (Saltelli and Jansen estimators on a scrambled "
            "Sobol sequence, bootstrap intervals), or Morris elementary effects (μ*, σ) as a cheaper screen"
        ),
        limits=(
            "Inputs are independent (correlations between ranges are ignored here); a set of probabilities "
            "(a Dirichlet: a chance node's branches, a state's transitions out, a Bayesian-network table) is "
            "one input, indexed as a group; indices are estimates — with heavy-tailed inputs or few samples "
            "they can stray below 0 or above 1 (the intervals say how far to trust them); Morris effects are "
            "per unit of an input's quantile, comparable within one result only."
        ),
    ),
    Foundation(
        id="influence-dependence",
        applies_to=(),  # derived: every type whose model is the whole map
        method="Influence and dependence by a cross-impact matrix (structural analysis, MICMAC)",
        citation="Godet (1994), *From Anticipation to Action: A Handbook of Strategic Prospective* (UNESCO); "
                 "Godet (2006), *Creating Futures*, 2nd ed.",
        used_for=(
            "each factor's direct influence and dependence (how many factors it acts on and is acted on by), "
            "the indirect ones from the map's 0/1 matrix raised to a power (chains of that many links), and "
            "its class from the two: influential, relay, dependent or autonomous"
        ),
        limits=(
            "Every link counts the same: its sign, weight and strength aren't read. The dividing line (the "
            "mean of the factors) and the rule for when the ranking is stable are Latris's; a map with "
            "feedback may never settle, which the result says, and a map without it counts every chain."
        ),
    ),
    Foundation(
        id="network-measures",
        applies_to=(),  # derived: every type whose model is the whole map
        method="Network measures of the map (centrality, reach, communities)",
        citation='Freeman (1979), "Centrality in social networks: conceptual clarification", *Social Networks* '
                 '1(3); Brandes (2001), "A faster algorithm for betweenness centrality", *Journal of '
                 'Mathematical Sociology* 25(2); Wasserman & Faust (1994), *Social Network Analysis*; Bonacich '
                 '(1972), *Journal of Mathematical Sociology* 2(1); Clauset, Newman & Moore (2004), "Finding '
                 'community structure in very large networks", *Physical Review E* 70',
        used_for=(
            "each factor's in- and out-degree, weighted degree where the links carry weights, betweenness, "
            "closeness, eigenvector centrality, the factors and outcomes it reaches, and its community"
        ),
        limits=(
            "Measures of the map's shape, not of how strongly anything acts: a link's sign is never read and "
            "weights enter the weighted degrees alone. Direction is ignored by eigenvector centrality and "
            "the communities, and eigenvector centrality is scaled inside each connected part, so it isn't "
            "compared across parts; the result states each definition as computed."
        ),
    ),
    Foundation(
        id="tornado",
        applies_to=(),  # derived: every type with an uncertainty problem and no tornado of its own
        method="One-at-a-time sensitivity on the ranges (a tornado)",
        citation="Saltelli et al. (2008), *Global Sensitivity Analysis: The Primer*, ch. 1; Howard (1988), "
                 "*Management Science* 34(6)",
        used_for=(
            "swinging each input with a range from its 5th to its 95th percentile, the others at their point "
            "values, and ranking the inputs by how far the result moves, with whether each range was checked"
        ),
        limits=(
            "One input at a time: what inputs do together (interactions, a joint shift) isn't measured; a set "
            "of probabilities moves as a whole and is held at its point."
        ),
    ),
    Foundation(
        id="argument-map",
        applies_to=("argument_map",),
        method="Argument mapping evaluated by grounded labelling",
        citation=(
            "Toulmin (1958), *The Uses of Argument*; Kunz & Rittel (1970), \"Issues as Elements of Information "
            "Systems\" (IBIS); Dung (1995), *Artificial Intelligence* 77(2); Cayrol & Lagasquie-Schiex (2005), "
            "ECSQARU; Pollock (1987), *Cognitive Science* 11(4)"
        ),
        used_for=(
            "a conclusion, the claims for and against it, linked and independent reasons, warrants and "
            "qualifiers; each claim in, out or undecided by grounded labelling with support; open challenges on "
            "links as undercutters; linchpins by leave-one-out; each premise's grounds from its citations"
        ),
        limits=(
            "Qualitative: qualifiers are reported, not weighed — no numeric strengths or probabilities; a "
            "premise not argued further stands unless rejected or contested by its sources, so the report "
            "separates checked, unchecked and unsourced premises; one conclusion per map."
        ),
    ),
    Foundation(
        id="toc-results-chain",
        applies_to=("theory_of_change",),
        method="Theory of change as a results chain",
        citation=(
            'Weiss (1995), "Nothing as Practical as Good Theory", in Connell et al. (eds), *New Approaches '
            'to Evaluating Community Initiatives*; W.K. Kellogg Foundation (2004), *Logic Model Development '
            'Guide*; Mayne (2012), "Contribution Analysis: Coming of Age?", *Evaluation* 18(3)'
        ),
        used_for=(
            "logic-model levels (input, activity, output, short- and long-term outcome, impact), every "
            "pathway from an activity to an impact, and for each link its sources for and against, whether "
            "they were checked, and the assumptions stated for it"
        ),
        limits=(
            "Structural and evidential only — it shows where a results chain is unsupported, not how large "
            "an effect is or how much of an outcome the intervention caused; pathways are enumerated up to 200."
        ),
    ),
    Foundation(
        id="risk-monte-carlo",
        applies_to=(),  # derived: every type whose uncertainty problem is a risk source
        method="Monte Carlo propagation of parameter uncertainty in risk models",
        citation=(
            "US Nuclear Regulatory Commission (1983), *PRA Procedures Guide* (NUREG/CR-2300), ch. 12 (uncertainty, "
            "lognormal error factors); Apostolakis (1990), \"The Concept of Probability in Safety Assessments of "
            "Technological Systems\", *Science* 250; McKay, Beckman & Conover (1979), Latin hypercube sampling; "
            "Helton & Davis (2003), \"Latin hypercube sampling and the propagation of uncertainty in analyses of "
            "complex systems\", *Reliability Engineering & System Safety* 81"
        ),
        used_for=(
            "how sure a fault tree's top-event probability, a bow-tie's frequencies or an event tree's end-state "
            "frequencies are: a distribution (or a lognormal median and error factor) on each uncertain input, "
            "seeded Latin hypercube sampling through the model's own calculation, percentiles and the mean against "
            "the point estimate, the share of the runs that meet a stated threshold, and Spearman rank "
            "correlation for what drives the spread"
        ),
        limits=(
            "Inputs are sampled independently, except that each input takes one value per run wherever it appears "
            "(state-of-knowledge dependence within a model); no correlation between different inputs. Inputs "
            "without a range are treated as exact, so the spread is a lower bound. Rank correlation measures "
            "monotone influence only."
        ),
    ),
    Foundation(
        id="toc-impact",
        applies_to=("theory_of_change",),
        method="Impact estimation: interrupted time series and difference-in-differences",
        citation=(
            "Wagner, Soumerai, Zhang & Ross-Degnan (2002), \"Segmented regression analysis of interrupted time "
            "series studies\", *J Clin Pharm Ther* 27(4); Bernal, Cummins & Gasparrini (2017), \"Interrupted time "
            "series regression for the evaluation of public health interventions\", *Int J Epidemiol* 46(1); "
            "Bhaskaran, Gasparrini, Hajat, Smeeth & Armstrong (2013), \"Time series regression studies in "
            "environmental epidemiology\", *Int J Epidemiol* 42(4), for quasi-Poisson and Fourier terms; "
            "Angrist & Pischke (2009), *Mostly Harmless Econometrics*, ch. 5; Bertrand, Duflo & Mullainathan "
            "(2004), \"How Much Should We Trust Differences-in-Differences Estimates?\", *QJE* 119(1); Prais & "
            "Winsten (1954), AR(1) errors; Seabold & Perktold (2010), statsmodels"
        ),
        used_for=(
            "the change in a theory-of-change outcome when the intervention started: with no comparison group, "
            "segmented regression with the impact model chosen in advance (a step, a change of slope, or both), "
            "linear with AR(1) errors or, for counts, Poisson or quasi-Poisson with a population offset (a rate "
            "ratio), optionally with Fourier seasonal terms, and the effect by the last period against the "
            "projected pre-period trend; with one, difference-in-differences (cluster-robust errors "
            "with 20 or more groups) after comparing the groups' pre-period trends"
        ),
        limits=(
            "Impact only under the design's assumptions — no other change at the same time (ITS), parallel trends "
            "(DiD) — which the data can test only in part; seasonality only as Fourier terms over a stated period; "
            "count models don't model autocorrelation (they caution when the residuals show it); no covariates, "
            "lagged or temporary impact models, staggered starts or synthetic controls; difference-in-differences "
            "is linear only; rows are averaged (counts summed) to one value per period (per group). Each failed or "
            "impossible check is reported as a caution with the result."
        ),
    ),
    Foundation(
        id="toc-process-tracing",
        applies_to=("theory_of_change",),
        method="Bayesian process tracing",
        citation=(
            "Van Evera (1997), *Guide to Methods for Students of Political Science* (hoop, smoking-gun, "
            "doubly-decisive and straw-in-the-wind tests); Bennett (2015), \"Disciplining Our Conjectures\", "
            "in Bennett & Checkel (eds), *Process Tracing*; Befani & Mayne (2014), \"Process Tracing and "
            "Contribution Analysis\", *IDS Bulletin* 45(6); Fairfield & Charman (2017), \"Explicit Bayesian "
            "Analysis for Process Tracing\", *Political Analysis* 25(3)"
        ),
        used_for=(
            "how far the evidence supports each link of a theory of change: a prior per link, each test's "
            "P(evidence | link holds) and P(evidence | it doesn't), odds-form updating for tests passed or "
            "failed, Van Evera's classification of each test, pathway confidence, and which test still to run "
            "would move a link most"
        ),
        limits=(
            "The probabilities are judgements, and the answer is only as good as them; tests on a link are "
            "treated as independent given whether it holds, and pathway confidence multiplies link posteriors "
            "as if the links were independent. It weighs evidence for a causal step; it doesn't estimate how "
            "large the effect is."
        ),
    ),
    Foundation(
        id="sd-simulation",
        applies_to=("sd",),
        method="Stock-and-flow simulation with dimensional analysis",
        citation=(
            "Forrester (1961), *Industrial Dynamics*; Sterman (2000), *Business Dynamics*, "
            "ch. 11 (delays)"
        ),
        used_for=(
            "unit-checked stock-flow integration (fixed-step Euler or adaptive RK23/RK45) "
            "with STEP, RAMP, PULSE and TABLE functions, SMOOTH/SMOOTH3 and DELAY1/DELAY3 "
            "delay structures, and provenance-carrying scenarios"
        ),
        limits=(
            "The adaptive RK option is RK45 under a step cap, not the classical "
            "fixed-step RK4 of Vensim/Stella."
        ),
    ),
    Foundation(
        id="sd-uncertainty",
        applies_to=("sd",),
        method="Uncertainty by Latin-hypercube sampling",
        citation="McKay, Beckman & Conover (1979), *Technometrics* 21(2)",
        used_for="seeded sampling of uncertain constants with percentile bands and Spearman rank correlations, and "
                 "the share of runs that meet a stated threshold with its binomial standard error",
        limits="Capped at 1000 runs; rank correlations only, no variance decomposition.",
    ),
    Foundation(
        id="sd-sensitivity",
        applies_to=("sd",),
        method="One-at-a-time sensitivity",
        citation="Sterman (2000), *Business Dynamics*",
        used_for="tornado-style swings of each parameter's effect on a chosen metric, with a provenance overlay",
        limits="One-at-a-time only — no multi-way or derivative-based analysis.",
    ),
    Foundation(
        id="sd-loop-dominance",
        applies_to=("sd",),
        method="Loop dominance over a run (Loops That Matter)",
        citation=(
            "Schoenberg, Davidsen & Eberlein (2020), *System Dynamics Review*; "
            "revised score Schoenberg, Hayward & Eberlein (2023)"
        ),
        used_for=(
            "scoring every feedback loop at each step and flagging the loop (or fewest "
            "loops) holding half the score"
        ),
        limits=(
            "Enumerated exhaustively up to 500 loops — no strongest-path fallback; "
            "scores are zero whenever stocks stop changing, so the method explains "
            "change, not equilibrium."
        ),
    ),
    Foundation(
        id="bn-psa",
        applies_to=("bn",),
        method="Probabilistic sensitivity analysis by Monte Carlo",
        citation="sampling practice after McKay, Beckman & Conover (1979), *Technometrics* 21(2)",
        used_for=(
            "propagating uncertainty in CPT rows to the target's posterior — the uncertain rows are "
            "marked with how well each is known, then sampled; the share of the draws in which the target "
            "state's probability meets a stated threshold, with its binomial standard error"
        ),
        limits="Monte Carlo over declared uncertain rows only; EVPI deferred.",
    ),
    Foundation(
        id="evidence-source-check",
        applies_to=("*",),
        method="Source-vs-claim checking with a verification audit trail",
        citation=(
            "practice after Bradford Hill (1965) and GRADE (Guyatt et al. 2008); "
            "argumentation vocabulary from Toulmin (1958) — inspiration, not implemented criteria"
        ),
        used_for=(
            "recording whether a cited source supports the claim, who checked, which part "
            "of the source was read, and keeping sources for and against together on "
            "contested links"
        ),
        limits=(
            "Does not score claims against the Bradford Hill criteria and does not assign "
            "GRADE ratings; a check is only as good as the stored source text."
        ),
    ),
)

# Analysis result kinds (latris.operations.analysis_results.KIND_ORDER) mapped to
# the foundation entry they pull in. ``sd-simulation`` is a core entry: any
# genuine use of the SD formalism includes it, so it is deliberately absent here.
_ANALYSIS_KIND_TO_ID = {
    "sd-monte-carlo": "sd-uncertainty",
    "sd-options": "sd-uncertainty",
    "sd-sensitivity": "sd-sensitivity",
    "sd-loops": "sd-loop-dominance",
    "bn-monte-carlo": "bn-psa",
    "bn-options": "bn-psa",
    "dag-estimate": "dag-estimation",
    "dag-external-estimate": "dag-estimation",
    "fcm-inference": "fcm-steady-state",
    "fcm-indices": "fcm-indices",
    "toc-process-trace": "toc-process-tracing",
    "toc-impact": "toc-impact",
    "sd-calibration": "sd-calibration",
    "markov-survival": "survival-extrapolation",
    "dt-psa": "decision-psa",
    "markov-psa": "decision-psa",
}

_DERIVED_APPLIES_TO = {
    "global-sensitivity": lambda: tuple(_gsa_types()),
    "tornado": lambda: tuple(_tornado_types()),
    "influence-dependence": lambda: tuple(_whole_map_types()),
    "network-measures": lambda: tuple(_whole_map_types()),
    "risk-monte-carlo": lambda: tuple(_risk_types()),
}


def _gsa_types() -> list[str]:
    from latris.operations.global_sensitivity import model_types

    return model_types()


def _risk_types() -> list[str]:
    from latris.operations.risk_uncertainty import risk_types

    return risk_types()


def _whole_map_types() -> list[str]:
    from latris.operations.influence import model_types

    return model_types()


def _tornado_types() -> list[str]:
    from latris.operations.tornado import model_types

    return model_types()


SCALE_PREFIX = "probability-words-"

# The result kinds whose words come from a scale, each with how to read out of its recorded payload every
# probability and the word recorded beside it. Every one uses the reader's form's default scale until a
# project can choose its own.
_WORDS_OF_KIND: dict[str, Callable[[dict[str, Any]], list[tuple[Any, Any]]]] = {
    "toc-process-trace": lambda payload: [(lk.get("posterior"), lk.get("verdict"))
                                          for lk in payload.get("links") or []],
}


def _worded_by(scale_id: str, worded: list[tuple[Any, Any]]) -> bool:
    """Whether every recorded word is the one this scale gives its probability. The word alone isn't
    enough: "likely" is a word of ICD 203 and was one of the bands used before it, for other numbers."""
    from latris.operations import reader

    try:
        return bool(worded) and all(said == reader.word(p, scale_id) for p, said in worded)
    except ValueError:  # a recorded probability that isn't one
        return False


def _scale_entries() -> tuple[Foundation, ...]:
    """One entry per scale of probability words, read from the reader's form's registry, so a scale added
    there is listed here with its reference and nothing else to write."""
    from latris.operations import reader

    return tuple(Foundation(id=f"{SCALE_PREFIX}{s.id}", applies_to=("*",),
                            method=f"Probability in words: {s.name}", citation=s.reference,
                            used_for="the word or count a reader is shown beside a probability. " + s.definition,
                            limits=s.edges)
                 for s in reader.SCALES.values())


def _scales_shown(results: Iterable[Any]) -> set[str]:
    """The ids of the scale entries a report showing these results relies on: a scale is cited only when
    a shown result's every word is the one that scale gives the number beside it. A result recorded before
    its kind took its words from a scale still shows the words it was recorded with, and brings no
    citation for them."""
    from latris.operations import reader

    for res in results:
        read = _WORDS_OF_KIND.get(res.run.result_kind)
        if read and isinstance(res.payload, dict) and _worded_by(reader.DEFAULT_SCALE, read(res.payload)):
            return {f"{SCALE_PREFIX}{reader.DEFAULT_SCALE}"}
    return set()


@cache
def _resolved() -> tuple[Foundation, ...]:
    return tuple(replace(f, applies_to=_DERIVED_APPLIES_TO[f.id]()) if f.id in _DERIVED_APPLIES_TO else f
                 for f in _WRITTEN) + _scale_entries()


@cache
def _kind_to_id() -> dict[str, str]:
    """Each analysis result kind's entry, with the kinds generated per type (global sensitivity, the risk
    types' Monte Carlo, the tornado, influence and dependence, network measures)."""
    from latris.operations import global_sensitivity, influence, network_measures, risk_uncertainty, tornado

    return {**_ANALYSIS_KIND_TO_ID,
            **{global_sensitivity.kind(mt): "global-sensitivity" for mt in _gsa_types()},
            **{risk_uncertainty.kind(mt): "risk-monte-carlo" for mt in _risk_types()},
            **{tornado.kind(mt): "tornado" for mt in _tornado_types()},
            **{influence.kind(mt): "influence-dependence" for mt in _whole_map_types()},
            **{network_measures.kind(mt): "network-measures" for mt in _whole_map_types()}}


def __getattr__(name: str):  # noqa: ANN202
    if name == "FOUNDATIONS":
        return _resolved()
    raise AttributeError(name)


def foundation_for_result(result_kind: str, model_type: str) -> Foundation | None:
    """The method a result kind stands on: its own analysis entry where it has one, else its model type's
    core entry — what a surface shows beside the analysis (method, citation, limits)."""
    fid = _kind_to_id().get(result_kind)
    if fid:
        return next(f for f in _resolved() if f.id == fid)
    analysis_ids = set(_kind_to_id().values())
    return next((f for f in _resolved() if f.applies_to == (model_type,) and f.id not in analysis_ids), None)


class _EntriesFile(BaseModel):
    """The shape shared by every view attribute / role YAML file: ``entries:``."""

    entries: list = Field(default_factory=list)


def _has_view_attribute_content(paths: ProjectPaths, model_type: str) -> bool:
    """True if any view-attribute or role file for ``model_type`` holds entries.

    ``latris view set cld <edge> polarity +`` and ``latris sd set-role ...``
    are documented ways a project gains formalism content without ever
    touching the mapping registry, so they count as genuine use.
    """
    candidates = [
        *paths.parameters_dir.glob(f"{model_type}-*.yaml"),
        paths.roles_dir / f"{model_type}-roles.yaml",
    ]
    return any(f.is_file() and load_model(_EntriesFile, f).entries for f in candidates)


def _uses_formalism(paths: ProjectPaths, model_type: str) -> bool:
    """True if the project genuinely uses this formalism: any of

    - the type is selected in project.yaml (``latris project select-models``),
    - the mapping registry has members for it, or
    - it has stored view-attribute content (polarity, weights, roles, ...).
    """
    from latris.exporters._scope import view_member_ids

    foundation = load_model(ProjectFoundation, paths.project_yaml)
    if model_type in (foundation.selected_model_types or ()):
        return True
    if view_member_ids(paths, model_type) is not None:
        return True
    return _has_view_attribute_content(paths, model_type)


def _has_evidence_or_references(paths: ProjectPaths) -> bool:
    references = load_model(ReferenceLibrary, paths.references_yaml).entries
    evidence = load_model(EvidenceLog, paths.evidence_yaml)
    return bool(references) or bool(evidence.entries)


def foundations_for_report(paths: ProjectPaths, *, model_type: str | None = None) -> list[Foundation]:
    """The entries relevant to one rendered report, in ``FOUNDATIONS`` order.

    Core model-type entries: when ``model_type`` is given (a scoped export),
    that type is included outright — the scoped export is itself the request
    for that formalism's report. In the aggregate report (``model_type=None``)
    a core entry is included when the project genuinely uses that formalism:
    it is selected in project.yaml, present in the mapping registry, or holds
    stored view-attribute content. Analysis entries are included only when
    the corresponding result kind is actually shown in the report's Results
    section: the same
    :func:`latris.operations.analysis_results.report_results` selection the
    exporter uses (latest run of each analysis, minus hidden ones, same
    ``model_types`` filter). The evidence entry is included when the project
    holds any references or evidence links, and a scale of probability words
    when the report shows a result worded with it.
    """
    from latris.operations.analysis_results import report_results

    results = report_results(model_types=[model_type] if model_type else None, root=paths.root)
    present_kinds = {res.run.result_kind for res in results}

    out: list[Foundation] = []
    seen: set[str] = set()
    scales = _scales_shown(results)
    for f in _resolved():
        if f.id.startswith(SCALE_PREFIX):
            include = f.id in scales
        elif f.applies_to == ("*",):
            include = _has_evidence_or_references(paths)
        elif f.id in _kind_to_id().values():
            include = any(
                kind in present_kinds for kind, fid in _kind_to_id().items() if fid == f.id
            )
        elif model_type is not None:
            include = f.applies_to == (model_type,)
        else:
            include = any(_uses_formalism(paths, mt) for mt in f.applies_to)
        if include and f.id not in seen:
            seen.add(f.id)
            out.append(f)
    return out


def render_methods_section(paths: ProjectPaths, *, model_type: str | None = None) -> list[str]:
    """Markdown lines for the report's Methods and foundations section.

    Empty list when nothing applies, so an early-stage project renders no
    section at all. No internal IDs — reader packs show this section.
    """
    entries = foundations_for_report(paths, model_type=model_type)
    if not entries:
        return []
    out = ["## Methods and foundations", ""]
    out.append(
        "_Established methods this model relies on, with their sources and stated limits. "
        "Latris cites a method only where it implements it — see the foundations reference "
        "for the full account._"
    )
    out.append("")
    for f in entries:
        limits = f" Limit: {f.limits}" if f.limits else ""
        out.append(f"- **{f.method}** — {f.used_for} ({f.citation}).{limits}")
    out.append("")
    return out
