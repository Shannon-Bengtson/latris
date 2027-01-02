"""What a provenance entry can be about: the registry of target kinds.

An entry (evidence, an assumption, a decision, a question, a challenge, a
sign-off) is about a part of the model, addressed by ``target_id`` and
optionally an ``attribute``. This module says which kinds of thing can be
addressed, what each is called for a reader, and which attributes an entry
may name on it. ``operations/targets.py`` is the one resolver that finds one.

Every ID kind is placed here: as a target (``TARGET_KINDS``), as something
that will become one (``NOT_YET_TARGETS``), or as something that never is,
with the reason (``NOT_TARGETS``). ``tests/schema/test_targets.py`` fails when
a new ``IDKind`` is added and not placed. Design:
``docs/engineering/PROVENANCE.md`` → "Targets".
"""

from __future__ import annotations

from dataclasses import dataclass

from latris.schema.ids import IDKind


@dataclass(frozen=True)
class TargetKind:
    """One kind of thing an entry can be about."""

    name: str  # how code names the kind: "factor"
    id_kind: IDKind | None  # the kind of its ID; None for the project itself (``target_id: null``)
    words: str  # for a reader: "a factor"
    # Attributes every thing of this kind has, that an entry may name.
    attributes: tuple[str, ...] = ()
    # It also holds values, named by a model type's own attribute ("polarity", "weight") or written
    # with the model type ("sd:constant", "bn:cpt"), as ranges already write them.
    holds_values: bool = False
    # Attributes it has once for each model type, written "<name>:<model type>": the project's choice
    # of a model type ("model_type:bn") and that type's settings ("settings:bn").
    per_model_type: tuple[str, ...] = ()
    # What a sign-off about it covers (PROVENANCE.md → "What a sign-off covers"). A thing a person made
    # (the default) is covered as it is: its check and its sign-off lapse when it changes, and a change
    # anywhere else leaves them standing. A computed thing is covered with everything it was computed
    # from, and its sign-off lapses when any of that changes. ``operations/maturity.py`` takes the cover.
    computed: bool = False


PROJECT = TargetKind(
    name="project",
    id_kind=None,
    words="the model",
    # The project's own text (``ProjectFoundation``), and its framing as a whole.
    attributes=(
        "framing", "statement", "background", "boundary", "exclusions", "predictions",
        "coverage_dimensions", "granularity_level", "audience",
    ),
    per_model_type=("model_type", "settings"),
    computed=True,  # a sign-off about the whole model covers everything the model says and rests on
)
FACTOR = TargetKind(
    name="factor", id_kind="node", words="a factor",
    attributes=("description", "existence"), holds_values=True,
)
LINK = TargetKind(
    name="link", id_kind="edge", words="a link",
    attributes=("description", "existence", "confidence"), holds_values=True,
)
FINDING = TargetKind(name="finding", id_kind="finding", words="a finding", attributes=("statement",))
MAPPING = TargetKind(name="mapping", id_kind="mapping", words="a mapping")
VERSION = TargetKind(name="version", id_kind="version", words="a version", computed=True)  # the model, there
MILESTONE = TargetKind(name="milestone", id_kind="milestone", words="a milestone")
# A source is named by its citation key; a dataset by its name; a result by the ID of its run.
SOURCE = TargetKind(name="source", id_kind="reference", words="a source")
DATASET = TargetKind(name="dataset", id_kind="dataset", words="a dataset", attributes=("description",))
RESULT = TargetKind(name="result", id_kind="analysis-run", words="a result", computed=True)
# A saved scenario of any model type, named by its name. ``values`` is what it changes.
SCENARIO = TargetKind(name="scenario", id_kind="scenario", words="a scenario", attributes=("description", "values"))

# A test of the model (MODEL_TESTING.md). ``criterion`` is what it holds the model to; ``failure`` is that it
# failed, which a decision about it accepts (a waiver).
TEST = TargetKind(name="test", id_kind="test", words="a test", attributes=("statement", "criterion", "failure"))

# A decision threshold (``schema/thresholds.py``): the number a decision turns on. ``value`` is the number
# and which side of it is meant; ``description`` is what the person says it is.
THRESHOLD = TargetKind(
    name="threshold", id_kind="threshold", words="a decision threshold", attributes=("description", "value"),
)

# A step of a recipe (DATA.md → "Trust"), named ``<recipe>/<step>``. ``definition`` is what the step does: its
# code, settings, docstring, checks and key, which a review of it covers. A recipe's output is not a kind of
# target and a step has no ``output`` attribute (#463): what is said about an output is said about its
# step, and accepting it is a sign-off about its binding to a factor (#368).
STEP = TargetKind(name="step", id_kind="step", words="a step of a recipe", attributes=("definition",))

# A binding (``schema/bindings.py``): the statement that a column of a recipe's output, or of a dataset,
# measures a factor. Accepting an output for a factor is a sign-off about its binding (DATA.md → "Trust").
# ``column`` is which column it reads and ``units`` what it is read in. The statement is a person's, and
# its check follows it alone; what a sign-off about it accepts is the output, which is computed.
BINDING = TargetKind(name="binding", id_kind="binding", words="a binding of data to a factor",
                     attributes=("column", "units"), computed=True)

TARGET_KINDS: tuple[TargetKind, ...] = (
    PROJECT, FACTOR, LINK, FINDING, MAPPING, VERSION, MILESTONE, SOURCE, DATASET, RESULT, SCENARIO, TEST,
    THRESHOLD, STEP, BINDING,
)

# Kinds that have IDs and stores today and become targets one at a time (PROVENANCE.md → "Targets"):
# each needs its provenance shown where the thing is shown before entries may be written about it.
NOT_YET_TARGETS: dict[IDKind, str] = {}

_ENTRY = "an entry: entries are about parts of the model, never about each other"
_ORIGIN = "a record of what produced a thing (a `source_id` points at it), not a part of the model"
_PLUMBING = "plumbing: it asserts nothing about the model"

NOT_TARGETS: dict[IDKind, str] = {
    "evidence": _ENTRY,
    "challenge": _ENTRY,
    "assumption": _ENTRY,
    "decision": _ENTRY,
    "signoff": _ENTRY,
    "question": _ENTRY,
    "exclusion": _ENTRY,
    "contribution": _ENTRY,
    "prediction": "a claim to check against an outcome: it is tested, not annotated (MODEL_TESTING.md)",
    "interaction": _ORIGIN,
    "session": _ORIGIN,
    "activity": "a part of a session: what is said in it is a contribution, about a part of the model",
    "participant": "a person who took part in a session, not a part of the model",
    "person-input": _ORIGIN,
    "review-session": _ORIGIN,
    "import": _ORIGIN,
    "test-run": "one run of a test: the test is the target, and its runs are its history",
    "view": _PLUMBING,
    "recipe": "a file that wires steps together: its steps are what is reviewed and decided about",
    "data-run": "one run of a step: a fact of that run, kept on its record",
    "chart-run": "one drawing of a step's own chart: a fact of that drawing, kept on its record",
    "draft": "a step tried before it joins its recipe: never committed; once kept, the step is the target",
    "interpret-section": "written interpretation: what it claims is a finding, and the finding is the target",
    "missing-var": "a suggestion not yet in the model",
    "story": _PLUMBING,
    "story-beat": _PLUMBING,
    "story-asset": _PLUMBING,
    "explorer": _PLUMBING,
    "telemetry-event": _PLUMBING,
    "chain": _PLUMBING,
}

_BY_NAME = {k.name: k for k in TARGET_KINDS}
_BY_ID_KIND: dict[str, TargetKind] = {k.id_kind: k for k in TARGET_KINDS if k.id_kind is not None}


def target_kind(name: str) -> TargetKind:
    """The kind called ``name`` ("factor"); KeyError if there is none."""
    return _BY_NAME[name]


def kind_of_id(target_id: str | None) -> TargetKind | None:
    """The kind a well-formed ``target_id`` belongs to (None: the project), or None if it names no target kind."""
    if target_id is None:
        return PROJECT
    return _BY_ID_KIND.get(target_id.partition("_")[0])
