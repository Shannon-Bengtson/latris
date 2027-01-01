# Replications

A replication is a seminal model from the literature, rebuilt in Latris, together with the results
the original reports. `latris replicate check` builds each model, runs its analyses and compares what
Latris computes with those results. Replications validate the engines against known answers, and
they show users that the numbers match the textbooks. They ship in the wheel, so anyone can run
them: `latris replicate list`, then `check` or `build ID DIR`.

This document records how replications are made, which source each was checked against and how,
the errors the sources turned out to contain, and the gaps in Latris the replications exposed. Keep
it current: `tests/operations/test_replications.py::test_replications_doc_lists_every_replication`
fails when a replication folder is missing from the table below.

They are also the library: `latris init <folder> --from <id>` (and `/api/library`, the app's
New project › Start from) starts a project of your own from one (`operations/library.py`). The library
lists every folder here, so a new replication is in it with no further change, unless it runs a kind of
analysis no library model ran before: then say which optional extras that kind needs in
`ANALYSIS_EXTRAS` (`operations/library.py`; a test fails until you do). The catalogue lists each model's
extras and downloads, and a load checks them before it writes anything.

The work started with
[latris-app#49](https://github.com/Shannon-Bengtson/latris-app/issues/49): a standard test model for
each formalism.

## How one is made

A replication is a folder in `src/latris/replications/<id>/`:

- `spec.json` — a build spec (`latris build --spec`) holding the model and the analyses to run.
- `replication.yaml` — the `Replication` schema (`schema/replication.py`): the source, and each
  check's measure, expected value, tolerance, `basis`, `where` and `checked`.
- `data/*.csv` or `data/*.csv.gz` (optional) — published data an analysis reads. Each file is registered as a dataset
  under its file name before the spec is built (`operations/replications.py::data_files`).
- `external_data` in `replication.yaml` (optional) — data whose licence doesn't let Latris ship them
  (`flexsurv-bc`'s, from a GPL package). Each names its URL, pinned to a fixed version, and the SHA-256
  of the file. The first build fetches it, checks the checksum, converts it to CSV (an R `.rda` file is
  read without R, `operations/_rdata.py`) and caches it (`repo/layout.py::replication_cache_dir`). A
  fetch that fails in a way that passes (an answer of 5xx or 429, a timeout, a dropped connection) is
  tried again a few times, waiting longer each time, and the error after the last says how many times;
  any other failure (404, a checksum that differs) is final at once (`replications._download`).
  Offline, `latris replicate check` skips the replication rather than failing it, and so do its tests.

Each check states where its expected value comes from, in `basis`:

| `basis` | Meaning | `where` gives |
|---|---|---|
| `published` | A number printed in the original | The table, figure or page |
| `closed_form` | A formula the model satisfies exactly | The formula |
| `exact` | An exact calculation from the published inputs, done without Latris | How it was calculated |

It also states who has compared the value with the original, in `checked`:

- `no`: nobody has.
- `ai`: an AI has read a copy of the source.
- `person`: a person has.

This follows Latris's rule that evidence stays unverified until someone reads it, and that an AI's
reading is recorded as an AI's. A person who checks a value against its source changes it to `person`;
"Spot-checks by a person" below is how that happens, two values a week, and lists the values checked
so far.

Every expected value is recomputed in `tests/operations/test_replications.py` without Latris. The
test suite uses joint-distribution enumeration, cohort arithmetic, roll-back, grounded labelling,
cut-set enumeration, least squares or closed forms. So a typo in a manifest fails, not just a
regression in an engine. `test_every_replication_is_recomputed_here` names any replication that
has no recomputation.

Where Latris departs from the original (a convention, a missing feature, a rounding), the
manifest's `notes` say so, and the published value that can't be matched isn't checked. A gap in
Latris that stops a check gets an issue, and the notes link to it.

### Adding one

1. Read the source. Record the page or table of each number in `where`.
2. Write `spec.json`. Run `latris replicate build ID DIR` and look at the recorded results to find
   each value's path (`result_value` reads any value in a result by path).
3. Write `replication.yaml`: published values first, then exact values for full precision.
4. Add a recomputation to `tests/operations/test_replications.py`, add the id to
   `test_every_replication_is_recomputed_here`, and add the replication to the table below.
   Regenerate the link-sourcing table (`python scripts/gen_link_sourcing.py`).
5. Add it to the lists in `CLAUDE.md`, `docs/FOUNDATIONS.md` and the `replications` help topic.

## Sources and how each was checked

"Copy read" means an AI read a full copy of the work: a scan, the publisher's PDF or an open-access
copy. "Reproduction" means the numbers come from a later work that reprints the original's, and
the original itself hasn't been read.

| Replication | Model type | Checked against |
|---|---|---|
| `alarm-learning` | Bayesian network, parameter learning | Beinlich et al. (1989) not read; the network as bnlearn's repository distributes it (`alarm.bif`, which pgmpy bundles). 20,000 cases drawn from it with a fixed seed; the test suite draws them again |
| `angelis-colorectal-mcda` | MCDA | Angelis et al. (2017), *BMC Med Inform Decis Mak* 17:149: the full text PubMed Central serves read (CC BY 4.0), without its figures or appendix; Table 6's value scores, totals and ranking, and seven of the switching weights in the sensitivity analysis |
| `asia` | Bayesian network | Lauritzen & Spiegelhalter (1988): copy read; every printed probability |
| `bass-diffusion` | System dynamics | Bass (1969): copy read; Table 2's peak |
| `bernal-its` | Theory of change, interrupted time series | Bernal, Cummins & Gasparrini (2017): copy read (open access, CC BY 4.0); its three rate ratios. Data from its Supplementary Appendix 1 |
| `briggs-thr` | Markov cohort, time-varying (Weibull) | Reproduction: Briggs, Claxton & Sculpher (2006), section 3.5, as heemod's vignette 'Reproducing Exact Results from DMHEE' reproduces it (Filipović-Pierucci et al., CRAN). The book not read |
| `chancellor-hiv` | Markov cohort | Reproduction: Briggs, Claxton & Sculpher (2006), Exercise 2.5 (the cohort, the totals and the ICER), as printed in the rdecision vignette (Sims 2021, CRAN). Chancellor et al. (1997) not read |
| `dclg-toaster-mcda` | MCDA | DCLG (2009), *Multi-criteria analysis: a manual*, chapter 6: copy read (the UK government's publishing site), Tables 6.2 to 6.4 and the text of section 6.2; all seven totals, the dominated toaster, and what the text says of its two sensitivity graphs |
| `dagitty-examples` | DAG | DAGitty's example library (Textor et al. 2016): the published diagrams of Shrier & Platt 2008, Schipf et al. 2010 and Polzer et al. 2012 |
| `darth-sick-sicker` | Markov cohort, four strategies | Alarid-Escudero et al. (2023), *Med Decis Making* 43(1): the open arXiv copy (2001.07824) read, and the authors' R code (DARTH-git/cohort-modeling-tutorial-intro v0.3.2, MIT); the journal version not read. Table 3's cohort trace and Table 5's efficient frontier (A dominated; B against standard of care, AB against B). Tables 4 and 5's totals and ICERs aren't checked: they count with Simpson's rule, which Latris lacks ([#573](https://github.com/Shannon-Bengtson/latris/issues/573)); the test suite reproduces them by hand, and the authors' corrected ones |
| `dung-grounded`, `dung-nixon-diamond` | Argument map | Not yet read: built from Dung (1995) as commonly cited; values exact |
| `flexsurv-bc` | Markov cohort, survival extrapolation | Jackson (2016), flexsurv's worked example in *JSS* 70(8): copy read (open access, the package vignette); every number printed for its Weibull. The bc data as flexsurv distributes them (the German Breast Cancer Study Group trial), fetched from flexsurv's repository, not shipped: flexsurv is GPL |
| `fme-bacterial-growth` | System dynamics, uncertainty | Soetaert & Petzoldt (2010), the FME package's vignette 'FMEdyna': copy read (open access); the first five printed rows of its sensitivity-range table (mean, range, quartiles). The model is Soetaert & Herman's (2009), which wasn't read |
| `harsono-lopa-drainage` | Bow-tie | Harsono et al. (2025), *Scientific Reports* 15:4428: the full text PubMed Central serves read; Table 4, its worked LOPA, each cause's mitigated frequency and the failure probability needed for its target |
| `hernan-nhefs` | DAG, effect estimation | Hernán & Robins (2025), *What If*: copy read; sections 12.1 and 15.1. NHEFS data as distributed with the book |
| `heuer-ach` | ACH | Heuer (1999), Figure 15: copy read (open access) |
| `hse-tank-overfill-lopa` | Bow-tie (LOPA) | Chambers, Wilday & Turner (2009), HSE Research Report RR716: copy read (a PDF a person supplied from the National Archives' copy of HSE's site), chapter 8 and Appendix A, Tables 24 to 27; the mitigated and unmitigated frequencies of its row 8 |
| `ishigami` | SD, global sensitivity | Not yet read: Ishigami & Homma (1990) as commonly cited; values closed-form |
| `kn-cancer`, `kn-earthquake` | Bayesian network | Korb & Nicholson (2011): copy read; every belief in Table 2.2 |
| `kosko-kissinger` | FCM | Kosko (1986): copy read |
| `lotka-volterra` | System dynamics | Gatto (2009) and Baigent (2010): copies read |
| `ltm-bass` | System dynamics, loop dominance | Schoenberg, Davidsen & Eberlein (2020): the authors' arXiv copy read (v2), not the journal's typeset one; Table 3's relative loop scores and the moment of the shift. Its equations and time step aren't printed: see the notes |
| `lynx-hare-calibration` | System dynamics, calibration | Carpenter (2018), the Stan case study: copy read (open access); its posterior means and sds. Howard's data as the case study distributes them |
| `manning-channel` | Equation model | Not yet read: Manning (1891) and Chow (1959) as commonly cited; values closed-form |
| `nasa-lunar-base-smoldering` | Event tree | Stamatelatos & Dezfuli (2011), NASA/SP-2011-3421, Appendix D.1: copy read (NASA's Technical Reports Server), Figure D-9 as an image, Tables D-5, D-7, D-8 and D-10; the loss-of-crew cut sets |
| `ngnp-hx-leak` | Event tree | Idaho National Laboratory (2011), INL/EXT-11-21270: copy read (from a public code repository, not the laboratory's site), Figures 3-8 and 3-9 as images; every sequence frequency, to the one digit printed |
| `nureg-pressure-tank` | Fault tree | NUREG-0492 (1981), chapter VIII: copy read; also NASA's 2002 handbook, which reprints it |
| `nureg-three-motor` | Fault tree | NUREG-0492 (1981), chapter IX: copy read |
| `pearl-1985-blocking`, `pearl-1985-detectors`, `pearl-1985-holmes` | DAG, Bayesian network | Pearl (1985), report CSD-850023: copy read |
| `pearl-backdoor`, `pearl-front-door`, `pearl-sprinkler` | DAG, Bayesian network | Pearl (2009), *Causality*: copy read |
| `sir-epidemic` | System dynamics | Kermack & McKendrick (1927): copy read |
| `system-archetypes` | CLD | Senge (2006), Appendix 2: copy read |
| `tank-process-fcm` | FCM, steady state | Papageorgiou & Groumpos (2004), *ICCS 2004*, LNCS 3037, pp. 515-522: a text extraction read, not the typeset paper; the equilibrium printed on p. 521. The map is Stylios & Groumpos's (2000), which wasn't read |
| `texaco-pennzoil` | Decision tree | Not yet read: Clemen & Reilly's case as commonly cited; values exact |
| `van-evera-tests` | Theory of change | Not yet read: Van Evera (1997) and Bennett (2015) as commonly cited; values exact |

### The risk and safety replications

The evidence base for the risk types (ROADMAP.md → "The shape of it"): fault trees `nureg-pressure-tank`
and `nureg-three-motor`; event trees `ngnp-hx-leak` and `nasa-lunar-base-smoldering`; bow-ties with LOPA
`harsono-lopa-drainage` and `hse-tank-overfill-lopa`. The gaps they exposed are under "Gaps in Latris
the replications exposed".

## How well the links are sourced

The checks above test a model's results. Its links are sourced one by one: each can cite a source,
the citation can carry a check that quotes the passage supporting it, and a person can check the link
against the source. The table counts these in each model's `spec.json` (`operations/replications.py::link_sourcing`):

- **Cite a source**: links with at least one citation.
- **Quote checked**: links with a citation whose check (`SpecCheck`) says the source supports it and
  quotes the passage. The check doesn't say who made it.
- **Checked by a person**: links carrying `checked` (`by`, `at`), a person's check
  (PROVENANCE.md → "One ladder": only a person checks).

A build looks each quote up again in the source's `extract` and drops a check it can't find there, and
it keeps a check only when a person builds it. A model with no links (MCDA, ACH, an event tree) has
nothing to count here. Don't edit the table: run `python scripts/gen_link_sourcing.py`;
`test_link_sourcing_table_is_current` fails when it is stale.

<!-- link-sourcing:start (generated: python scripts/gen_link_sourcing.py) -->

| Replication | Links | Cite a source | Quote checked | Checked by a person |
|---|---|---|---|---|
| `alarm-learning` | 46 | 46 | 0 | 0 |
| `angelis-colorectal-mcda` | 0 | 0 | 0 | 0 |
| `asia` | 8 | 8 | 0 | 0 |
| `bass-diffusion` | 7 | 5 | 0 | 0 |
| `bernal-its` | 1 | 1 | 0 | 0 |
| `briggs-thr` | 8 | 8 | 0 | 0 |
| `chancellor-hiv` | 6 | 6 | 0 | 0 |
| `dagitty-examples` | 102 | 102 | 0 | 0 |
| `darth-sick-sicker` | 6 | 6 | 0 | 0 |
| `dclg-toaster-mcda` | 0 | 0 | 0 | 0 |
| `dung-grounded` | 3 | 3 | 0 | 0 |
| `dung-nixon-diamond` | 7 | 7 | 0 | 0 |
| `flexsurv-bc` | 1 | 1 | 0 | 0 |
| `fme-bacterial-growth` | 15 | 10 | 0 | 0 |
| `harsono-lopa-drainage` | 10 | 10 | 0 | 0 |
| `hernan-nhefs` | 37 | 37 | 0 | 0 |
| `heuer-ach` | 0 | 0 | 0 | 0 |
| `hse-tank-overfill-lopa` | 13 | 13 | 0 | 0 |
| `ishigami` | 4 | 3 | 0 | 0 |
| `kn-cancer` | 4 | 4 | 0 | 0 |
| `kn-earthquake` | 4 | 4 | 0 | 0 |
| `kosko-kissinger` | 7 | 7 | 0 | 0 |
| `lotka-volterra` | 23 | 15 | 0 | 0 |
| `ltm-bass` | 11 | 9 | 0 | 0 |
| `lynx-hare-calibration` | 14 | 10 | 0 | 0 |
| `manning-channel` | 10 | 10 | 0 | 0 |
| `nasa-lunar-base-smoldering` | 0 | 0 | 0 | 0 |
| `ngnp-hx-leak` | 0 | 0 | 0 | 0 |
| `nureg-pressure-tank` | 10 | 10 | 0 | 0 |
| `nureg-three-motor` | 17 | 17 | 0 | 0 |
| `pearl-1985-blocking` | 7 | 7 | 0 | 0 |
| `pearl-1985-detectors` | 2 | 2 | 0 | 0 |
| `pearl-1985-holmes` | 2 | 2 | 0 | 0 |
| `pearl-backdoor` | 10 | 10 | 0 | 0 |
| `pearl-front-door` | 4 | 4 | 0 | 0 |
| `pearl-sprinkler` | 5 | 5 | 0 | 0 |
| `sir-epidemic` | 10 | 6 | 0 | 0 |
| `system-archetypes` | 54 | 54 | 0 | 0 |
| `tank-process-fcm` | 13 | 13 | 0 | 0 |
| `texaco-pennzoil` | 13 | 13 | 0 | 0 |
| `van-evera-tests` | 4 | 4 | 0 | 0 |
| **All** | 498 | 472 | 0 | 0 |

<!-- link-sourcing:end -->

### Which to bring up to "every link has a source a person checked"

In batches, each one issue, ordered by how little reading each needs. A check needs a person reading
the source; each batch's issue says what done looks like.

1. [#283](https://github.com/Shannon-Bengtson/latris/issues/283): the Bayesian networks and DAGs
   whose sources have been read (`asia`, `kn-cancer`, `kn-earthquake`, the `pearl-*` models,
   `hernan-nhefs`): a few sources cover them all.
2. [#285](https://github.com/Shannon-Bengtson/latris/issues/285): the risk and safety models
   (`nureg-pressure-tank`, `nureg-three-motor`, `harsono-lopa-drainage`, `hse-tank-overfill-lopa`):
   each is one document, already read.
3. [#286](https://github.com/Shannon-Bengtson/latris/issues/286): the health-economics and
   time-series models (`briggs-thr`, `chancellor-hiv`, `flexsurv-bc`, `bernal-its`).
4. [#284](https://github.com/Shannon-Bengtson/latris/issues/284): the system dynamics models and
   FCMs, the only ones with links citing no source.

The rest come later, in [#296](https://github.com/Shannon-Bengtson/latris/issues/296). Their sources
haven't been read, or their links are drawn from a diagram or a data file, with no passage to quote. A
project started from the library keeps none of these checks until
[#114](https://github.com/Shannon-Bengtson/latris/issues/114) carries what was checked upstream.

## Errors found in the sources

Comparing Latris with the printed numbers turned up these. Each is recorded in its replication's
notes and `where`, and the check uses the value the source's own inputs give.

- **Korb & Nicholson (2011), Table 2.2** has three misprints:
  - P(cancer) printed .174 for .0175, a dropped zero;
  - the X-ray and dyspnoea values swapped in one column.
- **Pearl (1985):**
  - the complement of .2686 is printed .7394 where it should be .7314 (it is given correctly
    elsewhere);
  - the text on p. 21 refers to Figure 3 as "Figure 1".
- **Baigent (2010)** prints the Lotka-Volterra equilibrium with its coordinates in the wrong
  order.
- **NUREG-0492 (1981), p. VIII-14** prints P(top) ≅ 3.4×10⁻⁵, where the sum of its own cut sets is
  3.5×10⁻⁵, and its 14% and 86% importances use 3.5×10⁻⁵. NASA's 2002 reprint copies the slip.
- **The CC0 ALARM sample** on Zenodo (record 14793281, 20,000 cases "generated for bnlearn")
  disagrees with the network it is published with. Given VENTALV = ZERO, ARTCO2 is 89% LOW in the
  sample, where the network says 98% HIGH, and the NORMAL column differs too. Every other table
  agrees. `alarm-learning` draws its own sample from the network instead.
- **Papageorgiou & Groumpos (2004), p. 521** prints the first concept's equilibrium as 0.6256. The
  paper's own matrix, rule and starting values give 0.6279 after its ten iterations, and its other
  seven values to the digits printed.
- **The FME vignette** ('FMEdyna', section 3) says the model is run 100 times; the code beside it,
  which made the printed table, runs it 50 times (`num = 50`).
- **INL/EXT-11-21270 (2011), Figure 3-8:**
  - the tree prints "~1" on each success branch and multiplies as if it were 1, beside a failure branch
    of 10%. Its sequences sum to 0.0886 per reactor-year, more than the 0.08 of the initiating event,
    and three printed frequencies (8×10⁻², 8×10⁻⁸, 6×10⁻³) are one digit off what complements give
    (7.2×10⁻², 6.8×10⁻⁸, 5.3×10⁻³);
  - one failure branch of the filtration is labelled 1×10⁻² where the others are 5×10⁻²;
  - Figure 3-9 prints 8×10⁻⁴ for eight modules, eight times the rounded 1×10⁻⁴, not eight times 1.2×10⁻⁴.
- **DCLG (2009), Table 6.3** prints the Tefal's price score as 84. The straight line it describes, from
  £30 (0) to £18 (100), gives 83.3 for £20. Its check of consistency (p. 62) rests on the 84: the two
  £5 gaps it calls equal at 42 points are 41.7 each. No total changes.
- **NASA/SP-2011-3421 (2011), Table D-7** gives event sequence 4 of the smoldering-wire tree as
  1.2×10⁻³ a year, the product of its failures. The sequence also needs the toxics to have been removed
  (0.9), so it is 1.08×10⁻³; the rest of the 1.2×10⁻³ belongs to sequences 8 and 12. That is how cut
  sets are reported, not a slip, and the end state's total agrees to 0.05%.
- **RR716 (2009)** numbers its cases differently in the chapters and the appendix: chapter 8's
  "LOPA ID 7" is row 8 of Tables 24 to 27. The review itself lists what is wrong with that LOPA
  (double counting, layers that aren't independent, modifiers that aren't valid); the replication
  repeats its arithmetic and records the criticisms.
- **Angelis et al. (2017), Table 6** prints its weights as whole numbers, which give totals of 14.5, 45.8
  and 42.7, not the 14.4, 45.7 and 42.3 printed beside them. The one-decimal weights in the text's
  sensitivity analysis give 14.3, 45.7 and 42.3.
- **Harsono et al. (2025)** refers to its worked example as Table 3; it is Table 4.
- **Alarid-Escudero et al. (2023)**, as the authors' repository records: Table 2 prints treatment B's cost
  as $12,000, where the text, the code and the results use $13,000; and the within-cycle correction gives
  Simpson's weights by position in the vector (1/3, 2/3, 4/3, …) rather than by time (1/3, 4/3, 2/3, …),
  so Tables 4 and 5 are slightly off (about 0.32 QALYs a strategy, the ICERs by about 0.4%) though the
  conclusions hold. Recomputed by hand, the misindexed weights give Tables 4 and 5 exactly, and the
  corrected ones the authors' corrected figures.
- **Lauritzen & Spiegelhalter (1988)** and **Bass (1969)** round by hand in places. The notes give
  the tolerance this needs.

## Gaps in Latris the replications exposed

- [#84](https://github.com/Shannon-Bengtson/latris/issues/84) (fixed): the adjustment-set search
  stopped at three variables and at the first size that worked. It missed DAGitty's sets of four,
  six and eight.
- [#38](https://github.com/Shannon-Bengtson/latris/issues/38) (fixed) and
  [#89](https://github.com/Shannon-Bengtson/latris/issues/89) (fixed): Markov values couldn't change
  over time, and runs counted from cycle 0 where Briggs counts from cycle 1. So Chancellor's
  combination therapy, given for two years only, couldn't match Briggs's totals. Values can now hold
  for a range of cycles, and `count_at: end` counts after each transition. `chancellor-hiv` now
  checks Briggs's totals: monotherapy 7.991 life years at £44,663, and the ICER of £6,276.
- [#97](https://github.com/Shannon-Bengtson/latris/issues/97) (fixed): Markov probabilities couldn't come
  from a survival distribution, and couldn't depend on time in a state. Transitions now take
  exponential, Weibull and Gompertz hazards, and any timed value can count time in the state (tunnel
  states, expanded into sub-states). `briggs-thr` reproduces Briggs's hip replacement model (Weibull
  revision, mortality by age band) to every printed digit. No published example of a tunnel state
  was found to replicate, so tunnels are checked against sub-states written out by hand in the
  test suite.
- [#91](https://github.com/Shannon-Bengtson/latris/issues/91) (fixed): interrupted time series had only
  a linear model, with both level and slope terms and no seasonality. So it couldn't reproduce
  Bernal, Cummins & Gasparrini (2017), the tutorial it cites. It now fits Poisson and quasi-Poisson
  models with an offset, a level-only or slope-only impact model, and Fourier seasonal terms.
  `bernal-its` checks all three of the tutorial's results.
- [#92](https://github.com/Shannon-Bengtson/latris/issues/92) (fixed): a build spec couldn't learn
  a Bayesian network's tables from data. It now can, with `bn.learn`, and `alarm-learning` learns all
  37 of ALARM's. Building it turned up two more bugs, both fixed:
  - Learning refused TRUE / FALSE columns, because pandas reads them as booleans. States now match
    the data ignoring case.
  - A build that failed partway left behind the files it had created (a new state-space store,
    pointing at factors the rollback removed). `batch()` now removes them.
- [#35](https://github.com/Shannon-Bengtson/latris/issues/35) (fixed): system dynamics had no
  calibration to data. `latris sd calibrate` now fits constants and starting values by least squares.
  `lynx-hare-calibration` reproduces the Stan case study's fit of the Lotka-Volterra model to the
  Hudson's Bay pelts: every estimate is within the posterior's central 80%, and every standard error
  is within 20% of the posterior's spread.
- [#51](https://github.com/Shannon-Bengtson/latris/issues/51) (fixed): a Markov hazard could only be
  stated, not fitted to time-to-event data, and its rate, shape and hazard ratio stayed fixed in the PSA.
  `latris markov fit-survival` now fits exponential, Weibull and Gompertz models with censoring,
  ranked by AIC and compared with Kaplan-Meier, and writes the chosen one onto a transition, with a
  hazard ratio per group and PSA ranges (correlated, from the fit's covariance). A strategy's hazard
  can now be a hazard ratio on the shared one (proportional hazards), as Briggs's NP1 is. `flexsurv-bc`
  reproduces flexsurv's Weibull fit to every printed digit and carries it into a Markov model.
- [#103](https://github.com/Shannon-Bengtson/latris/issues/103) (fixed): the effect estimate reported HC3
  robust standard errors only. Hernán & Robins's interval uses model-based errors, so `hernan-nhefs` checked
  their estimate but not their interval. `latris analyse estimate --se model` now gives the model-based
  errors, and `hernan-nhefs` checks the book's (2.6, 4.3) and the unadjusted difference's (1.7, 3.4).
- [#104](https://github.com/Shannon-Bengtson/latris/issues/104) (fixed): the book's other estimates of the
  same effect (IP weighting, standardization, g-estimation) use methods Latris doesn't build. Rather than
  build them, Latris now hands the estimate off: `latris analyse brief` writes the estimand, the adjustment
  set and why it is valid, and the column mapping, and `latris analyse record-estimate` records what comes
  back, unverified, beside Latris's own. The test suite checks the round trip on NHEFS: IP weighting run from
  the brief alone gives the book's 3.4. Building it turned up a limit: the adjustment-set search stops at 10
  factors, below Hernán & Robins's 18, so the brief falls back to the treatment's parents, always a valid set.
- [#105](https://github.com/Shannon-Bengtson/latris/issues/105) (fixed): three analyses had no replication.
  Building them turned up one gap and three limits:
  - FCM inference had only Kosko's rule, `A ← f(A·W)`. Papageorgiou & Groumpos, like most of the applied
    FCM literature after Stylios & Groumpos, add each concept's own previous value, `A ← f(A + A·W)`, which
    settles somewhere else. `latris fcm infer --memory` (`memory: true` in a build spec) now runs that rule,
    and `--threshold` sets how still the map must be to count as settled. `tank-process-fcm` checks both
    rules.
  - Monte Carlo on a system dynamics model reports the mean, range and seven percentiles, but not the
    standard deviation or the 5th and 95th percentiles. `fme-bacterial-growth` checks the mean, range and
    quartiles of the FME table and leaves its other three columns unchecked.
  - Loop dominance keeps at most 200 points of each loop's score, so a long run drops steps.
    `ltm-bass` runs the model a second time over a shorter horizon to check every step around the shift.
  - Loop dominance reports each loop's share of the total (the relative loop score), not the raw loop
    scores the paper also prints.
- [#106](https://github.com/Shannon-Bengtson/latris/issues/106) (fixed): event trees, bow-ties and MCDA
  had no replication. Building them turned up one gap and four limits:
  - MCDA held a score beyond a criterion's scale at the end of the scale. Angelis et al.'s scales run
    between two reference levels, not limits, and one option scores -117.9. A criterion can now say so
    (`latris mcda criterion --extend`, `extend: true` in a build spec): its line carries on below 0 and
    above 100. `angelis-colorectal-mcda` checks the paper's totals and switching weights with it.
  - MCDA values are straight lines between worst and best. The paper's value functions mostly aren't,
    so the replication enters its printed value scores, not its raw measures.
  - MCDA reported, for each weight, only the nearest change of the top option. It now also gives the
    weight at which two neighbours below first place swap, and `tests/operations/test_mcda.py` holds
    the paper's switching weights between its second and third options against it.
  - A bow-tie reported the frequency of the top event and of each consequence, not each threat's own
    contribution, and had no target frequency to compare with (the LOPA's last step).
  - An event tree's branches are complements, so it can't reproduce a figure that multiplies by "~1".
    That is the source's inconsistency, not a gap; `ngnp-hx-leak` records it.
  - Two classic sources followed: `dclg-toaster-mcda` (the UK government's manual, with scores scaled
    by Latris from the prices and features) and `nasa-lunar-base-smoldering` (NASA's PRA Procedures
    Guide). They turned up two more limits. MCDA named one option that dominates a dominated one, not
    all of them (the manual names another); it now lists every one. An event tree takes each heading's probability as a
    number: it doesn't link a heading to a fault tree, as the guide's SAPHIRE model does, so the
    replication enters the sum of each heading's cut sets.
  - `hse-tank-overfill-lopa` followed, from one of the tank overfill LOPAs HSE's laboratory reviewed
    after Buncefield (RR716). It needed nothing new, and showed the same two limits as the first
    bow-tie: no frequency without the protection layers (the review's "unmitigated" figure) and no
    target to compare with.
  - The bow-tie limits are fixed ([#138](https://github.com/Shannon-Bengtson/latris/issues/138),
    [#139](https://github.com/Shannon-Bengtson/latris/issues/139)): the analysis gives each threat's
    contribution and the frequencies with no credit for the prevention barriers, and a consequence can
    carry a target (`latris bowtie target`). `harsono-lopa-drainage` now checks the paper's four
    mitigated frequencies and the failure probability its new safety function needs, and
    `hse-tank-overfill-lopa` the review's unmitigated frequency.
  - The other limits are issues: MCDA value functions that aren't straight
    ([#140](https://github.com/Shannon-Bengtson/latris/issues/140)), its other switching weights and dominators ([#141](https://github.com/Shannon-Bengtson/latris/issues/141)), and an event tree
    heading taken from a fault tree ([#142](https://github.com/Shannon-Bengtson/latris/issues/142)).
- [#573](https://github.com/Shannon-Bengtson/latris/issues/573): a Markov model counts each cycle at its
  start, at its end or by the trapezoid (half-cycle correction), and has no Simpson's-rule correction, the
  DARTH tutorials' default. So `darth-sick-sicker` checks its published trace and frontier, and its totals
  only as exact values of Latris's own counting, which land within about $400 and 0.01 QALYs of the
  authors' corrected figures.

## Spot-checks by a person

The expected values were transcribed from their sources and compared with them by an AI, and the
recomputations in the test suite were written by an AI too. A value a person has read in the source
makes the library's claim stronger, so each week a person is asked about two.

**The question.** `python scripts/library_spot_check.py open` opens one issue labelled `decision`. The
scheduled agent that runs the weekly health report runs it right after the report, and the health
workflow (`.github/workflows/health.yml`, started by hand) does the same as the fallback (the founder's
answer to [#442](https://github.com/Shannon-Bengtson/latris/issues/442)). It names two
values: published ones (`basis: published`) that are not `checked: person`, from the model types with the
fewest person-checked values first, a value nobody has read (`no`) before one an AI has, and never one
that an open spot-check already names. A value named in an open spot-check counts for its model type as
though it were checked, so the model types take turns. For each value the issue gives the library model
and its id, the check's id and claim, the expected value and tolerance, the source's citation and link,
and where in the source to look. A model's `source` records its DOI (`doi`) or a stable public page from
its publisher or holding institution (`url`) whenever the source has one, added only once it has been
opened and shows the cited work. A source with neither, a book for the most part, is asked about all the
same, and the issue says none is recorded; `python scripts/library_spot_check.py unlinked` lists those
models, each with how many published values it holds. A run within six days of the last spot-check opens nothing (six, not
seven, so a weekly run that starts a little early still opens the week's), and so does a run with
nothing left to ask. An unanswered spot-check can simply be closed: its values are offered again later.
`--dry-run` prints the issue and opens nothing. An issue an agent opens ends with the agent's line, since
agents post from the owner's account (AGENTS.md → "Sign what you post"); the workflow's own doesn't. The values `exact` and `closed_form` are never asked
about: there is no printed number to compare.

**The answer.** The person replies in a comment, in plain words: "matches", or what the source says.

**What a builder does with it.** An answered spot-check is an answered decision (CLAUDE.md → "An
answered decision is work"), built as a piece like any other:

1. For a value that **matches**, set `checked: person` on that check in the model's `replication.yaml`.
2. For a value that **differs**, set `expected` to what the person says the source prints, and correct
   the independent recomputation in `tests/operations/test_replications.py` where it holds the old
   number. Then run `latris replicate check <id>` and that model's tests there.
   - **Both pass**: keep the change with `checked: person`, and say what was wrong under "Errors found
     in the sources" above (here the error was in the transcription).
   - **Latris fails the check**, or the recomputation can't reach the source's number: the engine, the
     recomputation or the model's inputs disagree with the source, and that isn't settled here. Undo
     both edits, so the manifest's value, its `checked` and the recomputation are exactly as they were
     and still agree with each other; add a line to the model's `notes` giving the number the person
     read and the spot-check's link; reproduce the failure and open a bug that links the spot-check
     (`issue_gate.py propose`, `bug`, `agent:found`). The bug's fix changes the manifest, the
     recomputation and `checked: person` together, and takes the note out.
3. An answer that is neither (the person couldn't open the source, or isn't sure) changes nothing in the
   manifest: say so on the issue.
4. Run `python scripts/library_spot_check.py table` to rewrite the table below (it refuses, and writes
   nothing, when the table's two markers aren't each there once, the start first), and
   `pytest tests/test_library_spot_check.py tests/operations/test_replications.py`.
5. Close the spot-check with a comment saying where the change is.

Only the person's own words in the answer change a value; nothing is marked `person` on an AI's reading.

The health report's "Library coverage" section counts, per model type, how many expected values are
`person`, `ai` and `no`. The values a person has checked:

<!-- person-checked:start (generated: python scripts/library_spot_check.py table) -->

No value has been checked by a person yet.

<!-- person-checked:end -->

## Not yet covered

What the library checks of what Latris can do is measured each week, not kept here: the health report's
"Library coverage" section (`scripts/library_coverage.py`; TESTING.md → "Weekly") lists, for each model
type, every analysis it records and the library models that check it against a published result (a check
whose `basis` is `published`; an `exact` or `closed_form` one doesn't count), or
"never checked", how much of the formalism code the library runs by itself, and who has compared the
expected values with their sources. Run it with
`python scripts/library_coverage.py`. The list below is the reasoning that measure can't give: what is
left out on purpose, and what a replication would need.

These have no seminal replication yet.

- **Analyses:**
  - IP weighting, standardization and g-estimation: Latris estimates effects by outcome
    regression only. These run outside Latris instead, from an estimation brief (`latris analyse
    brief`), and the estimate is recorded back beside Latris's own (`latris analyse record-estimate`,
    [#104](https://github.com/Shannon-Bengtson/latris/issues/104)). A replication checks Latris's part, not
    the external estimator;
  - structure learning, which Latris leaves out by design.
