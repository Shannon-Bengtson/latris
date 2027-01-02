"""Canonical on-disk layout for a latris project.

Single source of truth for every known path inside a project. Every other
module imports paths from here — never hardcodes directory names.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

# A filename component that is safe on every platform and cannot escape
# its directory. Anything else is stored under a hashed name instead.
_SAFE_FILENAME_STEM = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._+-]{0,150}$")
_MODEL_TYPE_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")  # a model type's id, as it appears in a file name


def safe_filename_stem(name: str) -> str:
    """Return *name* if it is a safe filename stem, else a stable hashed stand-in."""
    if _SAFE_FILENAME_STEM.match(name) and ".." not in name:
        return name
    return "_key-" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:24]


def contained_path(base: Path, candidate: Path) -> Path:
    """Return *candidate* if it resolves inside *base*, else raise ``ValueError``."""
    resolved_base = base.resolve()
    resolved = candidate.resolve()
    if resolved != resolved_base and resolved_base not in resolved.parents:
        raise ValueError(f"path {candidate} escapes {base}")
    return candidate

STATE_DIR_NAME = ".graph-tooling"
# The lineage node's path inside a project, as git names it (for reading it at another commit or branch).
LINEAGE_NODE_REL = f"{STATE_DIR_NAME}/lineage-node.yaml"
VERSION_FILE_NAME = "version"
# The store's folder as a .gitignore line: `latris init` writes it, and the store's first write adds it.
STORE_GITIGNORE_LINE = f"{STATE_DIR_NAME}/store/"


@dataclass(frozen=True)
class ProjectPaths:
    """All paths inside an initialised project, rooted at ``root``."""

    root: Path

    # Top-level
    @property
    def project_yaml(self) -> Path:
        return self.root / "project.yaml"

    @property
    def state_dir(self) -> Path:
        return self.root / STATE_DIR_NAME

    @property
    def telemetry_jsonl(self) -> Path:
        """Local telemetry mirror (docs/engineering/TELEMETRY.md).

        Gitignored: behavioural events are not model content and must never
        land in shared project history. See ``operations/init.py``'s
        gitignore template.
        """
        return self.state_dir / "telemetry.jsonl"

    @property
    def gitignore(self) -> Path:
        return self.root / ".gitignore"

    # The store (docs/engineering/DATA.md → "No data in git"): content-addressed objects beside the
    # project, never in git. Only ``repo/store.py`` reads or writes it.
    @property
    def store_dir(self) -> Path:
        return self.state_dir / "store"

    @property
    def store_objects_dir(self) -> Path:
        return self.store_dir / "objects"

    @property
    def store_tmp_dir(self) -> Path:
        """Where a write is spelled out before it is renamed into ``objects/``."""
        return self.store_dir / "tmp"

    def store_object(self, hexdigest: str) -> Path:
        """An object's path: ``objects/<first 2 hex>/<remaining 62 hex>``."""
        return self.store_objects_dir / hexdigest[:2] / hexdigest[2:]

    @property
    def version_file(self) -> Path:
        return self.state_dir / VERSION_FILE_NAME

    @property
    def lineage_node_yaml(self) -> Path:
        return self.state_dir / "lineage-node.yaml"

    @property
    def milestones_yaml(self) -> Path:
        return self.state_dir / "milestones.yaml"

    @property
    def preferred_version_file(self) -> Path:
        return self.state_dir / "preferred-version"

    # Research base
    @property
    def research_base_dir(self) -> Path:
        return self.root / "research-base"

    @property
    def references_bib(self) -> Path:
        return self.research_base_dir / "references.bib"

    @property
    def references_yaml(self) -> Path:
        """Structured sidecar to references.bib — used until BibTeX I/O lands."""
        return self.research_base_dir / "references.yaml"

    @property
    def research_notes_md(self) -> Path:
        return self.research_base_dir / "notes.md"

    # Substrate (Layer 2)
    @property
    def substrate_dir(self) -> Path:
        return self.root / "substrate"

    @property
    def conceptual_yaml(self) -> Path:
        return self.substrate_dir / "conceptual.yaml"

    @property
    def mappings_yaml(self) -> Path:
        return self.substrate_dir / "mappings.yaml"

    @property
    def attributes_dir(self) -> Path:
        return self.substrate_dir / "attributes"

    @property
    def descriptions_yaml(self) -> Path:
        return self.attributes_dir / "descriptions.yaml"

    @property
    def confidence_yaml(self) -> Path:
        return self.attributes_dir / "confidence.yaml"

    @property
    def polarity_yaml(self) -> Path:
        return self.attributes_dir / "polarity.yaml"

    @property
    def parameter_uncertainty_yaml(self) -> Path:
        """Uncertainty distributions on quantitative parameters (any model type)."""
        return self.attributes_dir / "parameter-uncertainty.yaml"

    # Views (Layer 3)
    @property
    def views_dir(self) -> Path:
        return self.root / "views"

    def view_yaml(self, kind: str) -> Path:
        """Return path for a view's YAML file: ``views/{kind}.yaml``.

        The single source of truth for view file paths. Adding a new
        model type does not require touching this class.
        """
        return self.views_dir / f"{kind}.yaml"

    # View roles (formalism-specific entity classifications)
    @property
    def roles_dir(self) -> Path:
        return self.views_dir / "roles"

    def role_path(self, model_type: str) -> Path:
        """Return path for a model-type role file."""
        return self.roles_dir / f"{model_type}-roles.yaml"

    # View parameters (model-specific attributes)
    @property
    def parameters_dir(self) -> Path:
        return self.views_dir / "parameters"

    def view_attribute_path(self, model_type: str, attribute: str) -> Path:
        """Return path for a model-specific attribute file."""
        return self.parameters_dir / f"{model_type}-{attribute}.yaml"

    # Contracts (what a caller may give a model and what it returns — ``schema/contract.py``)
    @property
    def contracts_dir(self) -> Path:
        return self.views_dir / "contracts"

    def contract_path(self, model_type: str) -> Path:
        """Return path for a model type's contract.

        ``model_type`` reaches here from a caller (a query parameter, a CLI option), so anything that is not
        a plain identifier is refused: it must never name a file outside ``contracts_dir``.
        """
        if not isinstance(model_type, str) or not _MODEL_TYPE_NAME.fullmatch(model_type):
            raise ValueError(f"{model_type!r} is not a model type")
        return self.contracts_dir / f"{model_type}.yaml"

    # Layout (coordinates, colours — git-ignored by default)
    @property
    def layout_dir(self) -> Path:
        return self.root / "layout"

    @property
    def canvas_layout_yaml(self) -> Path:
        return self.layout_dir / "canvas.layout.yaml"

    # Provenance
    @property
    def provenance_dir(self) -> Path:
        return self.root / "provenance"

    @property
    def assumptions_yaml(self) -> Path:
        return self.provenance_dir / "assumptions.yaml"

    @property
    def decisions_yaml(self) -> Path:
        return self.provenance_dir / "decisions.yaml"

    @property
    def imports_yaml(self) -> Path:
        """The models brought into the project: a library model, a share link, a spec from another
        project (``operations/imports``)."""
        return self.provenance_dir / "imports.yaml"

    @property
    def signoffs_yaml(self) -> Path:
        return self.provenance_dir / "signoffs.yaml"

    @property
    def evidence_yaml(self) -> Path:
        """Citations: evidence on a claim, for or against it (an entry kind; schema/provenance.py)."""
        return self.provenance_dir / "evidence.yaml"

    @property
    def challenges_yaml(self) -> Path:
        return self.provenance_dir / "challenges.yaml"

    @property
    def sessions_yaml(self) -> Path:
        return self.provenance_dir / "sessions.yaml"

    @property
    def old_session_records(self) -> tuple[Path, ...]:
        """Where Latris kept elicitation sessions before the session record replaced them
        (docs/engineering/SESSIONS.md). Nothing reads or writes them; ``latris check`` says when they are there."""
        return (self.provenance_dir / "elicitations.yaml", self.provenance_dir / "elicitations")

    @property
    def contributions_yaml(self) -> Path:
        """What was said in the sessions: one entry per answer (docs/engineering/SESSIONS.md)."""
        return self.provenance_dir / "contributions.yaml"

    @property
    def questions_yaml(self) -> Path:
        return self.provenance_dir / "questions.yaml"

    @property
    def person_input_yaml(self) -> Path:
        """What the person said at each checkpoint (schema/person_input.py)."""
        return self.provenance_dir / "person-input.yaml"

    @property
    def exclusions_yaml(self) -> Path:
        return self.provenance_dir / "exclusions.yaml"

    @property
    def predictions_yaml(self) -> Path:
        return self.provenance_dir / "predictions.yaml"

    @property
    def review_sessions_yaml(self) -> Path:
        return self.provenance_dir / "review-sessions.yaml"

    @property
    def members_yaml(self) -> Path:
        """Advisory governance mirror of project membership (sync feature)."""
        return self.provenance_dir / "members.yaml"

    # AI
    @property
    def ai_dir(self) -> Path:
        return self.root / "ai"

    @property
    def interactions_jsonl(self) -> Path:
        return self.ai_dir / "interactions.jsonl"

    @property
    def ai_project_context_md(self) -> Path:
        return self.ai_dir / "project-context.md"

    @property
    def references_extracts_dir(self) -> Path:
        """Directory for per-bibkey full-text artefacts (Phase 4b).

        Gitignored: extracts are derived (fetched) content, not authored.
        Each Reference's full text lives at
        ``references_extracts_dir / f"{bibkey}.txt"`` and is loaded on
        demand by the verification context builder.
        """
        return self.ai_dir / "reference-extracts"

    def references_extract_path(self, bibkey: str) -> Path:
        """Path to the per-bibkey extract artefact (Phase 4b).

        Bibkeys are user data: an unsafe one (path separators, ``..``,
        characters some filesystems reject) maps to a hashed filename, so
        the artefact can never land outside ``references_extracts_dir``.
        """
        return self.references_extracts_dir / f"{safe_filename_stem(bibkey)}.txt"

    # Data
    @property
    def data_dir(self) -> Path:
        return self.root / "data"

    @property
    def data_datasets_yaml(self) -> Path:
        return self.data_dir / "datasets.yaml"

    @property
    def data_remote_yaml(self) -> Path:
        """Where the data store's remote is named (a place, never a credential): committed."""
        return self.data_dir / "remote.yaml"

    @property
    def data_bindings_yaml(self) -> Path:
        """Which data measures which factor (``schema/bindings.py``): committed."""
        return self.data_dir / "bindings.yaml"

    # Recipes (docs/engineering/DATA.md → "The recipe"): one file per recipe, the step code beside them,
    # and the record of every step's run.
    @property
    def data_recipes_dir(self) -> Path:
        return self.data_dir / "recipes"

    def data_recipe(self, name: str) -> Path:
        """A recipe's file, named for the recipe."""
        return self.data_recipes_dir / f"{safe_filename_stem(name)}.yaml"

    @property
    def data_steps_dir(self) -> Path:
        """Where a project's step code lives: plain Python files a recipe's steps name."""
        return self.data_dir / "steps"

    @property
    def data_runs_jsonl(self) -> Path:
        """The record of every step's run, appended to and never edited (``operations/recipes.py``)."""
        return self.data_dir / "runs.jsonl"

    @property
    def data_charts_jsonl(self) -> Path:
        """The record of every drawing of a step's own chart, appended to and never edited
        (``operations/step_charts.py``)."""
        return self.data_dir / "charts.jsonl"

    @property
    def data_drafts_dir(self) -> Path:
        """Draft steps (``operations/recipe_drafts.py``): a step tried before it joins its recipe. Local to this
        machine and never committed: the folder ignores itself."""
        return self.state_dir / "drafts"

    def data_draft(self, draft_id: str) -> Path:
        """A draft step's file, named for its ID."""
        return self.data_drafts_dir / f"{safe_filename_stem(draft_id)}.yaml"

    @property
    def data_submitted_runs_dir(self) -> Path:
        """The server's notes of the runs it handed to a host's runner (``operations/recipe_runner.py``). Local
        to this machine and never committed: the folder ignores itself."""
        return self.state_dir / "runs"

    def data_submitted_run(self, run_id: str) -> Path:
        """The note of one handed-over run, named for the id its runner gave it."""
        return self.data_submitted_runs_dir / f"{safe_filename_stem(run_id)}.yaml"

    # Analysis
    @property
    def tests_dir(self) -> Path:
        """The tests of the model and the record of their runs (``operations/model_tests``)."""
        return self.root / "tests"

    @property
    def tests_yaml(self) -> Path:
        return self.tests_dir / "tests.yaml"

    @property
    def test_runs_jsonl(self) -> Path:
        """Every run of every test, appended and never rewritten."""
        return self.tests_dir / "runs.jsonl"

    @property
    def analysis_dir(self) -> Path:
        return self.root / "analysis"

    @property
    def analysis_runs_jsonl(self) -> Path:
        return self.analysis_dir / "runs.jsonl"

    @property
    def findings_jsonl(self) -> Path:
        return self.analysis_dir / "findings.jsonl"

    @property
    def interpretation_yaml(self) -> Path:
        return self.analysis_dir / "interpretation.yaml"

    def completeness_report_yaml(self, model_type: str) -> Path:
        """Per-model-type CompletenessGate report (AI interrogation Phase 2c)."""
        return self.views_dir / model_type / "completeness-report.yaml"

    @property
    def analysis_outputs_dir(self) -> Path:
        return self.analysis_dir / "outputs"

    @property
    def analysis_report_yaml(self) -> Path:
        """Which recorded results the reports hide."""
        return self.analysis_dir / "report.yaml"

    # Reports
    @property
    def reports_dir(self) -> Path:
        return self.root / "reports"

    @property
    def reports_draft_md(self) -> Path:
        return self.reports_dir / "draft.md"

    @property
    def reports_exports_dir(self) -> Path:
        return self.reports_dir / "exports"

    # Communicate (report config + story artifacts)
    @property
    def communicate_dir(self) -> Path:
        return self.root / "communicate"

    @property
    def report_config_yaml(self) -> Path:
        return self.communicate_dir / "report_config.yaml"

    @property
    def story_yaml(self) -> Path:
        return self.communicate_dir / "story.yaml"

    @property
    def story_assets_dir(self) -> Path:
        return self.communicate_dir / "assets"

    @property
    def explorers_yaml(self) -> Path:
        return self.communicate_dir / "explorers.yaml"


ALL_DIRS_TO_CREATE = (
    "state_dir",
    "research_base_dir",
    "substrate_dir",
    "attributes_dir",
    "views_dir",
    "roles_dir",
    "parameters_dir",
    "layout_dir",
    "provenance_dir",
    "ai_dir",
    "reports_dir",
    "reports_exports_dir",
    "communicate_dir",
    "data_dir",
    "analysis_dir",
    "analysis_outputs_dir",
)
"""Directories created during `latris init` (M2)."""


def _cache_base() -> Path:
    """Latris's cache folder: ``LATRIS_CACHE_DIR``, or the user's cache folder's ``latris``."""
    import os
    import sys

    override = os.environ.get("LATRIS_CACHE_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "latris"


def pinned_cache_dir() -> Path:
    """Where exported copies of pinned versions are kept, one folder per commit (``operations/predict``).

    ``LATRIS_CACHE_DIR`` overrides it; otherwise the user's cache folder. A commit never changes, so a
    folder here is never stale — it can be deleted at any time and is rebuilt on the next use.
    """
    return _cache_base() / "pinned"


def replication_cache_dir(rep_id: str) -> Path:
    """Where the data a replication fetches rather than ships are kept (``operations/replications.py``).
    Each file is checked against its checksum when fetched, so the folder can be deleted at any time."""
    return _cache_base() / "replications" / rep_id


def chain_session_path(project_root: Path, session_id: str) -> Path:
    """Where a prompt chain in progress on the project at ``project_root`` is kept between steps
    (``operations/ai_chains.py``), so any surface (the CLI, the server after a restart) can carry it on. A
    finished chain's file can go."""
    import hashlib

    project = hashlib.sha256(str(project_root.resolve()).encode()).hexdigest()[:16]
    return _cache_base() / "chains" / project / f"{session_id}.json"
