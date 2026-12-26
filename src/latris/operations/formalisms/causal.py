"""The causal types — causal loop diagram, causal DAG and fuzzy cognitive map — as formalism plugins.

They are made of the substrate itself (factors, links, polarity, weights on links), so they have no
build-spec block (FCM's holds only its inference settings), and CLD and DAG no command group of their own
(FCM has ``latris fcm``); the shared interpretation, readiness and diagram code is written for them. What
sets each apart is declared here, so shared code reads a field instead of testing the type's name: loop
claims and polarity labels for the loop maps, acyclicity claims and a top-to-bottom diagram for the DAG,
how a link's polarity or weight is stored and read (``LinkStore``), and an outcome that is an ordinary role
(``latris view role <type> <factor> outcome``). DAG's effect estimation is an analysis layer on it
(``dag_estimation.py``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, get_args

from latris.operations.checks.problem import Problem
from latris.operations.formalisms import GRAPH_ANALYSES, ChatOp, Formalism, LinkStore, register
from latris.schema import FloatEntry, FloatSet, Polarity, PolarityEntry, PolaritySet


def _outcome_ids(model_type: str):  # noqa: ANN202
    def ids(paths: Any) -> set[str]:
        from latris.repo.yaml_io import load_model
        from latris.schema.roles import RoleSet

        path = paths.role_path(model_type)
        if not path.exists():
            return set()
        return {e.target_id for e in load_model(RoleSet, path).entries if e.value == "outcome"}

    return ids


def _set_outcome(model_type: str):  # noqa: ANN202
    def set_outcome(target: str, root: Path) -> Any:
        from latris.operations.view_roles import assign_role

        return assign_role(target, model_type, "outcome", root=root)

    return set_outcome


def _problems(model_type: str):  # noqa: ANN202
    def problems(root: Path) -> list[Problem]:
        """The structure check's gaps for this view; an empty model is one problem (it isn't a complete one)."""
        from latris.operations.checks.structure import structure
        from latris.repo.layout import ProjectPaths
        from latris.repo.yaml_io import load_model
        from latris.schema import Substrate

        if not load_model(Substrate, ProjectPaths(root).conceptual_yaml).entities:
            return [Problem(None, "empty_model", "The model has no factors yet.")]
        return structure(model_type, root=root).gaps

    return problems


def _polarity(raw: str) -> str:
    if raw not in get_args(Polarity):
        raise ValueError(f"polarity must be '+', '-', or '~' (ambiguous), got {raw!r}")
    return raw


def _weight(raw: str) -> float:
    try:
        val = float(raw)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"FCM weight must be a number, got {raw!r}") from exc
    if not (-1.0 <= val <= 1.0):
        raise ValueError(f"FCM weight must be in [-1, +1], got {val}")
    return val


_POLARITY = LinkStore(PolaritySet, _polarity, lambda target_id, value: PolarityEntry(target_id=target_id, value=value))
_WEIGHT = LinkStore(FloatSet, _weight,
                    lambda target_id, value: FloatEntry(target_id=target_id, attribute="weight", value=value))


def _causal(model_type: str, **declared: Any) -> Formalism:
    return Formalism(
        model_type=model_type,
        outcome_role="outcome",  # an ordinary role, set through the hook so it isn't refused as a plugin's
        outcome_refusal="",
        outcome_ids=_outcome_ids(model_type),
        set_outcome=_set_outcome(model_type),
        structure_problems=_problems(model_type),
        whole_map=True,  # made of the substrate itself
        **declared,
    )


# What a map of directed links is read for whatever its links mean: its loops, what a change reaches, what
# drives a factor, the paths between two. The DAG adds the three that read its links as a causal graph.
_ALONG_LINKS = ("loops", "propagate", "drivers", "paths")

register(_causal("cld", graph_analyses=_ALONG_LINKS, loop_claims=True, polarity_labels=True, signs_propagate=True,
                 source_label="Loop map",
                 link_attribute=("polarity", "polarity (+/-)"), link_attribute_step="build.structure",
                 link_store=_POLARITY))
register(_causal("dag", graph_analyses=GRAPH_ANALYSES, acyclicity_claims=True, implies_independences=True,
                 diagram_direction="TB",
                 source_label="Causal DAG"))
def _fcm_apply(block, _verified_by: str, root: Path) -> int:  # noqa: ANN001
    from latris.operations import fcm

    given = block.settings.model_dump(exclude_none=True) if block.settings else {}
    if not given:
        return 0
    fcm.set_settings(root=root, **given)
    return 1


def _fcm_export(paths, _labels: dict[str, str]):  # noqa: ANN001, ANN202
    """The block, when the map runs with anything but the defaults: a spec without it means the defaults."""
    from latris.operations import fcm
    from latris.schema.build_spec import SpecFcm, SpecFcmSettings

    given = fcm.differing(fcm.get_settings(root=paths))
    return SpecFcm(settings=SpecFcmSettings(**given)) if given else None


def _fcm_held_values(paths: Any, factor_id: str) -> frozenset[str]:
    """Which FCM values a factor holds: a factor on the weighted map can be held at an activation or
    started from one; a weight is a link's and the settings are the map's, so no factor holds either."""
    from latris.operations.predictors.fcm import FCMPredictor

    return frozenset({"clamp", "initial"}) if factor_id in FCMPredictor(paths).on_map else frozenset()


register(_causal("fcm", spec_field="fcm", spec_check=lambda block, known, outcome: [], spec_apply=_fcm_apply,
                 spec_export=_fcm_export, graph_analyses=_ALONG_LINKS, loop_claims=True,
                 chat_ops=(ChatOp("formalise.definitions", "set_fcm_settings", ("settings",),
                                  "The inference settings the map runs with: the transfer function and its "
                                  "steepness, whether a factor keeps its own previous level (memory), and when "
                                  "a run stops. Inference, predictions and tests all read them."),),
                 source_label="FCM", link_attribute=("weight", "weight (float in [-1, +1])"),
                 link_attribute_step="formalise.values", link_store=_WEIGHT, cli=("latris.cli.fcm_cmd", "fcm"),
                 routes="latris.server.routes.fcm", predictor="latris.operations.predictors.fcm",
                 held_values=_fcm_held_values))
