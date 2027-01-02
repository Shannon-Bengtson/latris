"""Building a whole model from one spec, as one commit (``latris build``, ``POST /api/build``).

The spec comes as data (``spec``) or as written in a file (``text``: YAML or JSON); the CLI reads its
``--spec`` file (or stdin) into ``text`` (``cli/build_cmd.py``), because a route has no file to read.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any, Literal

from pydantic import BaseModel, field_validator, model_validator

from latris.operations.build import BuildPreview, BuildResult
from latris.operations.checkpoints import Checkpoint
from latris.operations.spec import Done, OpContext, Opt, operation
from latris.schema.build_spec import BuildSpec

# What a spec can carry out (operations/places.py, composite_places).
CARRIES = ("frame.question", "frame.model_type", "build.structure", "formalise", "analyse", "references")


@dataclass
class AskedBuild(BuildResult):
    """A build an AI agent ran from the CLI, with the checkpoint to ask the person about next (never on the
    server: the app is used by a person)."""

    checkpoint: Checkpoint | None = None


class BuildInput(BaseModel):
    spec: BuildSpec | None = Opt(None, "--spec-json", hidden=True, help="The spec as data (JSON).")
    text: str | None = Opt(None, "--spec-text", hidden=True,
                           help="The spec as written in a file: YAML or JSON, read as --spec reads it.")
    verified_by: Literal["human", "ai"] | None = Opt(
        None, "--verified-by",
        help="human | ai — who verified the citations in the spec apply (default: human; ai when an AI agent runs "
             "this).")
    reuse: bool = Opt(False, "--reuse",
                      help="Use factors, links and sources the project already has as they are (the spec fills "
                           "only what they lack) instead of refusing the spec.")
    dry_run: bool = Opt(False, "--dry-run",
                        help="Say what the build would add, reuse and change, or why it can't; change nothing.")

    @field_validator("spec", mode="before")
    @classmethod
    def _json(cls, value: Any) -> Any:
        if isinstance(value, str):
            from latris.operations.build import load_spec

            return load_spec(value)
        return value

    @model_validator(mode="after")
    def _one(self) -> BuildInput:
        if (self.spec is None) == (self.text is None):
            raise ValueError("give the spec as spec (data) or text (YAML or JSON), not both or neither")
        return self

    def parsed(self) -> BuildSpec:
        from latris.operations.build import load_spec

        return self.spec if self.spec is not None else load_spec(self.text or "")


def _fails(result: Any) -> int:
    """1 when a preview can't build, or analyses the spec asked for didn't run: that mustn't look like success."""
    if isinstance(result, BuildPreview):
        return int(not result.ok)
    return int(bool(result.missing_extras))


_EXAMPLE = """\
factors:
  - label: Training
  - label: Retention
links:
  - from: Training
    to: Retention
    polarity: "+"
    rationale: People who are trained stay longer.
"""


@operation("build", cli="build", route=("POST", "/api/build"), step="composite", mutates=True, person=True,
           output=BuildResult | BuildPreview, fails_when=_fails,
           examples=[{"text": _EXAMPLE, "dry_run": True}, {"text": _EXAMPLE, "verified_by": "ai"}])
def build(inp: BuildInput, ctx: OpContext) -> Done[BuildResult | BuildPreview]:
    """Add a whole model from one spec, as one commit.

    The spec is checked in full first; if anything doesn't resolve, nothing
    is changed. `latris docs` has a worked example. Keys:

    - ``context``: background, audience, boundary, intuition (what the
      person expects the answer to be) — the top of the report
    - ``factors``: label, kind, description, sources, contradicts
    - ``links``: from, to, polarity (+ or -), reason, confidence
      (low | medium | high | quantitative-pending | by-definition),
      sources, contradicts
    - ``sources``: key, title, authors, year, container, doi, url, notes,
      extract (the text you read), extract_url, extract_kind, cited_via (the source it was read in)
    - ``assumptions``: text, or text + target + rationale
    - ``questions``: text
    - ``findings``: statement, category (structure | dynamics |
      sensitivity | inference | diagnostics | recommendations), detail,
      targets — recorded as proposed; a person approves them
    - ``challenges``: argument, target
    - ``decisions``: statement, rationale, target
    - ``thresholds``: factor, direction (above | below), value, units,
      time, description, sources — the numbers the decision turns on; an
      assumption or a decision names one by its place (``thresholds[1]``)
    - ``tests``: kind, statement, observe (target, cell, metric, state),
      changes (target, to | by, mode), sweep (target, low, high), expect,
      min, max, equals, tolerance, rank + than, rationale — recorded, then
      run on the model as built (`latris test kinds` lists the kinds)
    - ``interpretation``: section, prose, by (ai | human)
    - ``outcome``: the factor the model explains (in a theory of change, the
      impact; in a fault tree or bow-tie, the top event)
    - ``fcm``: settings (transfer_function: sigmoid | tanh | step,
      lambda_steepness, memory, convergence_threshold, max_iterations) —
      the inference settings the map runs with; a link's weight is on the
      link
    - ``sd``: roles, stocks, constants, equations, tables, uncertainty
      (node, distribution, params, reason), scenarios (name, set:
      ["Variable=value units"], extends, description, reason)
    - ``bn``: states, tables (node, parents, probabilities), noisy_or,
      learn (dataset, estimator: bayesian | mle, prior: BDeu | K2,
      equivalent_sample_size, nodes; the dataset registered first),
      uncertainty, scenarios (name, extends, observe / set: {node: state},
      soft / likelihood: {node: {state: value}}, tables:
      ["Node[Parent=state]=p1,p2"], description, reason)
    - ``toc``: levels (node, level: input | activity | output |
      short_term_outcome | long_term_outcome | impact)
    - ``ft``: events (node, type: top_event | intermediate_event |
      basic_event | undeveloped_event), gates (node, gate: and | or | vote,
      k), probabilities (node, probability, source, origin, verified, notes)
    - ``bowtie``: elements (node, type: hazard | top_event | threat |
      consequence | barrier | escalation_factor), barriers (node, type,
      status, owner, pfd, source, origin, verified, notes), frequencies
      (node, frequency per year, source, origin, verified, notes)
    - ``event_tree``: elements (node, type: initiating_event |
      functional_event | end_state), order (heading labels, left to right),
      sequences (answers: {heading: yes|no}, end_state), probabilities
      (node, p_yes, given: {heading: yes|no}, source, origin, verified),
      frequency (node, frequency per year, …)
    - ``mcda``: elements (node, type: option | criterion), criteria (node,
      weight, direction: higher | lower, worst, best, units, source, …),
      scores (option, criterion, value, source, origin, verified, notes)
    - ``ach``: elements (node, type: hypothesis | evidence_item), items
      (node, credibility, relevance: high | medium | low, source, …),
      ratings (item, hypothesis, rating: CC | C | N | I | II, rationale)
    - ``decision_tree``: objective (maximise | minimise), units, nodes (node,
      type: decision | chance | terminal), branches (link "Parent -> Child",
      label, probability, value, source, …), payoffs (node, value, source,
      …), uncertainties (node, uncertainty), ranges (target, quantity,
      distribution, params, reason, …), correlations (target, other, rho, …)
    - ``markov``: elements (node, type: state | strategy), settings
      (cycle_length, num_cycles, time_units, discount_rate,
      outcome_discount_rate, half_cycle_correction, count_at: start | end,
      state_time_limit, wtp, cost_units, outcome_units), transitions (link
      "From -> To", probability, strategy, from_cycle, to_cycle, clock:
      model | state, source, …), hazards (link, distribution: exponential |
      weibull | gompertz, rate, shape, clock, strategy, source, …), rewards
      (state, strategy, from_cycle, to_cycle, clock, cost, utility, source,
      …), start
      (state, proportion), ranges (target, quantity, strategy, distribution,
      params, …), correlations (target, other, rho, quantity, strategy, …)
    - ``argument_map``: elements (node, type: conclusion | claim | question),
      links (link "Premise -> Claim", relation: supports | attacks, reason,
      warrant, qualifier: certainly | probably | possibly, source, …), claims
      (node, assessment: accepted | rejected, rationale)
    - ``equation_model``: values (node, role: input | parameter, value,
      units, valid_min, valid_max, source, origin, verified, notes), formulas
      (node, role: computed | output, expression, units, source, …),
      uncertainty (node, distribution, params, reason), scenarios (name, set:
      ["Quantity=value units"], description, reason)
    - ``analyses``: kind (simulate | monte_carlo | sensitivity | loops |
      bn_query | bn_explain | bn_monte_carlo | bn_compare | bn_sensitivity | toc_check |
      ft_analyse | bowtie_analyse | et_analyse | dag_estimate: treatment,
      outcome, dataset, adjust, columns, estimator | mcda_analyse |
      ach_analyse | dt_analyse | markov_analyse | dt_psa | markov_psa |
      argument_analyse | ft_gsa | bt_gsa | et_gsa | dt_gsa | markov_gsa |
      sd_gsa | bn_gsa | eq_gsa | eq_evaluate | eq_sweep: input, target, low, high,
      steps | eq_monte_carlo)
      + its options — run and recorded after building, so the report shows them

    Targets are factor labels or links written "From -> To". Quote YAML
    values that contain a colon. With ``dry_run``, nothing changes: the
    result is what the build would add, reuse and change, or why it can't.
    """
    from latris.operations import build as build_ops
    from latris.operations import checkpoints

    existing: Literal["refuse", "reuse"] = "reuse" if inp.reuse else "refuse"
    if inp.dry_run:
        return Done(build_ops.preview_build(inp.parsed(), existing=existing, root=ctx.root), None)
    verified_by = ctx.by(inp.verified_by)
    if verified_by == "human":
        ctx.require_person("--verified-by human")
    result = build_ops.build_from_spec(inp.parsed(), verified_by=verified_by, existing=existing, root=ctx.root)
    checkpoint = checkpoints.open_for_agent(ctx.agent, root=ctx.root)  # an agent built this: what to ask next
    if checkpoint is not None:
        result = AskedBuild(**{f.name: getattr(result, f.name) for f in fields(result) if f.init},
                            checkpoint=checkpoint)
    return Done(result, result.commit_sha)
