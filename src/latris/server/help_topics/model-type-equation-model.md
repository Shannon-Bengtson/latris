---
title: Equation Models
summary: Compute with sourced formulas: what a physical law or published relationship gives for your inputs.
place: frame.model_type
---

## What an equation model represents

Quantities joined by formulas, with units and no clock: a physical law, an engineering relationship, a published parameterisation. Each quantity is a factor with one of four roles:

- an **input** is something the model is given (a depth, a dose, a rainfall total): `latris eq input Depth 1.2 m --min 0.2 --max 3`;
- a **parameter** is a coefficient of the method (a roughness, an emission factor): `latris eq parameter Roughness 0.035 "s/m**(1/3)" --source chow-1959 --min 0.025 --max 0.05`;
- a **computed** quantity has a formula over the others: `latris eq formula Velocity "hydraulic_radius ** (2/3) * SQRT(slope) / roughness" m/s --source manning-1891`;
- an **output** is a computed quantity that is a result: add `--output`.

A formula names other quantities by their label in lower case with underscores (Hydraulic radius is `hydraulic_radius`), so work from the inputs up. It can use arithmetic, `**` and `MIN`, `MAX`, `ABS`, `IF_THEN_ELSE`, `EXP`, `LN`, `LOG10`, `SQRT`, `SIN`, `COS`, `TAN` and `MODULO`. Setting a formula adds the links it needs to the map, so the diagram shows what each quantity is computed from.

**Units are checked.** Every value carries its units through the formulas, so a formula that adds metres to seconds, or gives m/s where you declared m, is refused by `latris check structure --type equation_model`. Units that parse but are almost certainly a slip get a warning when a build applies them (`megametre ** 3` is a cube a thousand kilometres a side, not megalitres). The check also names a factor that is linked into the model but has no role, and a scenario or uncertainty range that no longer fits its value. A quantity you leave out of the equation model (`latris mapping leave-out <factor> equation_model`) is no longer computed or listed, and keeps its value or formula for when you put it back; if a formula still uses it, the check says so, naming the quantity, and nothing is calculated until you change the formula or put the quantity back. Changing a value's units converts its uncertainty range with it; a change to units of a different kind is refused until the scenarios and range that depend on it are removed. Where an empirical formula hides units in a coefficient, give the coefficient those units (Manning's roughness is in `s/m**(1/3)`).

**Valid ranges.** `--min` and `--max` state the range a value is good for, usually the range its source covered. Every analysis reports a value outside its range as an extrapolation. Nothing is clamped: you see the number and the warning together.

`latris results show <run> --reader` words each result for someone who has to decide something: outputs rounded with their units, a sweep as how far an output moves across the input's range, and an uncertainty run as a range in words with the input that drives it.

Each analysis below is recorded for the report with a chart, and goes out of date when a value, formula or range changes.

## Base-case analysis

`latris eq evaluate` works the model out: every quantity at the reference values, and under each **scenario** you have saved (`latris eq scenario "Design flood" --set "Depth=2.5 m"`). `latris eq show` and `latris eq scenarios` list them; with `--json`, the reason you gave for a range or a scenario is its `rationale`, the same word `--rationale` sets.

## Uncertainty analysis (Monte Carlo)

`latris analyse uncertainty` answers "how sure is the result?": give inputs and parameters a range (`latris range set Roughness triangular --min 0.025 --mode 0.035 --max 0.05 --rationale "range across the cited channels"`; a beta or gamma also takes `--mean --sd`), and it samples them, recomputes, and reports each output's spread and which values drive it. `--threshold "Discharge > 40 m^3/s"` adds the share of the runs that meet it, with its Monte Carlo standard error. The value is converted to the output's units.

## Sensitivity analysis (one input at a time)

`latris analyse sensitivity --method sweep --input Depth` moves one input across a range (by default its valid range), holding the rest, and gives the output's curve, whether it rises or falls throughout, and how many percent the output changes for a one percent change in the input. With no `--method`, the sweep is what runs.

## Which inputs matter most

Once inputs and parameters have ranges, three methods rank them by how much they move an output (the first output, or `--output`):

- `latris analyse sensitivity --method tornado` takes each value with a range from its 5th to its 95th percentile while the others stay at their values, and ranks them by how far the output moves. Two runs per value, and the plainest to read.
- `latris analyse sensitivity --method sobol` varies them all together and gives the share of the output's variance each explains on its own (S1) and with its interactions (ST), with 95% intervals. It needs at least two values with a range; `-n` sets the base samples (a power of two).
- `latris analyse sensitivity --method morris` ranks them in far fewer runs (`-n` trajectories).

Each is recorded with a chart, and a range nobody has checked is flagged. These need every run: if a range reaches a value a formula can't be worked out at (a negative under a square root), they say so and stop; narrow the range, or use the Monte Carlo, which leaves such runs out and counts them.

## In the app

The model is drawn on the Formalise canvas: inputs and parameters as rounded boxes, formulas as square ones (an output in bold), each with its value, and an arrow for each quantity a formula reads (a `dependency` link: a calculation, not a claimed cause; links drawn as `causal` count too). Double-click the canvas to add a quantity, or add the factors in Build: they don't need linking there, because saving a formula adds the links to what it reads. Select a quantity to set its role, value or formula, units, valid range and uncertainty in the inspector. In Analyse, **Evaluate the model** works it out under the reference values and your scenarios (kept in the same pane), and the input sweep and Monte Carlo are under **More analyses**.

## Practical caution

Passing the units check does not make a formula right, and an empirical relationship is only as good as the study behind it: record the source of every formula and coefficient, and state its valid range. Formulas must be explicit; a set that depends on itself is refused, not solved. Temperatures in formulas must be in kelvin. Sweeps and the tornado move one input at a time; the Monte Carlo and the Sobol and Morris methods sample the ranges independently. Methods: Buckingham (1914) and Bridgman (1922) on dimensional analysis; JCGM 101:2008 on propagating distributions by Monte Carlo.
