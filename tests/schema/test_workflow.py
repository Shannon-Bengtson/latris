"""The workflow structure: one fixed list of stages, steps and tracks (docs/engineering/WORKFLOW_STRUCTURE.md)."""

from __future__ import annotations

import pytest

from latris.schema import workflow as wf


def test_stages_in_order() -> None:
    assert wf.STAGE_IDS == ("frame", "build", "formalise", "analyse", "test", "interpret", "communicate", "use")


def test_the_test_stage_has_five_steps_between_analyse_and_interpret() -> None:
    assert wf.step_ids("test") == (
        "test.verification",
        "test.behaviour",
        "test.data",
        "test.comparison",
        "test.outcomes",
    )


def test_analyse_and_formalise_steps() -> None:
    assert wf.step_ids("analyse") == (
        "analyse.structural",
        "analyse.base_case",
        "analyse.options",
        "analyse.uncertainty",
        "analyse.sensitivity",
        "analyse.estimation",
    )
    assert wf.step_ids("formalise") == (
        "formalise.definitions",
        "formalise.values",
        "formalise.ranges",
        "formalise.scenarios",
    )


def test_tracks() -> None:
    assert wf.TRACK_IDS == ("ai", "references", "data", "review", "checks", "versions", "project")


def test_the_track_for_sources_and_citations_is_references() -> None:
    """Renamed from Evidence (id ``evidence``); the old id is not kept as an alias."""
    track = next(t for t in wf.TRACKS if t.id == "references")
    assert track.name == "References"
    places = [*wf.STAGE_IDS, *wf.TRACK_IDS, *wf.step_ids(), wf.COMPOSITE]
    assert "evidence" not in places
    assert not wf.is_place("evidence")
    assert "Evidence" not in [t.name for t in wf.TRACKS]


def test_ids_are_unique_and_steps_belong_to_their_stage() -> None:
    every = list(wf.STAGE_IDS) + list(wf.TRACK_IDS) + list(wf.step_ids()) + [wf.COMPOSITE]
    assert len(every) == len(set(every))
    for s in wf.stages():
        assert s.steps, f"{s.id} has no steps"
        for st in s.steps:
            assert st.id.startswith(f"{s.id}.")
            assert wf.stage_of(st.id) == s.id


def test_names_and_descriptions_are_written() -> None:
    for item in [*wf.stages(), *wf.TRACKS, *(st for s in wf.stages() for st in s.steps)]:
        assert item.name and item.description.endswith(".")


@pytest.mark.parametrize("place", ["analyse.uncertainty", "analyse", "references", "composite"])
def test_is_place(place: str) -> None:
    assert wf.is_place(place)


@pytest.mark.parametrize("place", ["", "analyse.monte_carlo", "uncertainty", "tracks.references", "Analyse", "evidence"])
def test_is_not_place(place: str) -> None:
    assert not wf.is_place(place)


def test_stage_of() -> None:
    assert wf.stage_of("formalise.ranges") == "formalise"
    assert wf.stage_of("use") == "use"
    assert wf.stage_of("evidence") is None
    assert wf.stage_of(wf.COMPOSITE) is None


def test_require_step_names_the_alternatives() -> None:
    assert wf.require_step("analyse.options", "analyse") == "analyse.options"
    with pytest.raises(ValueError, match="analyse.structural"):
        wf.require_step("formalise.values", "analyse")


def test_unknown_lookups_raise() -> None:
    with pytest.raises(KeyError):
        wf.stage("review")
    with pytest.raises(KeyError):
        wf.step("analyse.evaluation")


def test_structure_round_trips() -> None:
    dumped = wf.structure().model_dump(mode="json")
    assert wf.WorkflowStructure.model_validate(dumped).model_dump(mode="json") == dumped
    assert dumped["composite"] == "composite"
    assert [s["id"] for s in dumped["stages"]] == list(wf.STAGE_IDS)


def test_stages_returns_copies() -> None:
    wf.stages()[0].steps.clear()
    assert wf.step_ids("frame")


def test_a_surface_can_add_a_step_under_a_stage() -> None:
    # A step id no real surface uses: an installed plugin may already have registered its own steps.
    try:
        added = wf.register_step("communicate", "test_poster", "Poster", "A one-page poster of the answer.")
        assert added.id == "communicate.test_poster"
        assert wf.step_ids("communicate")[-1] == "communicate.test_poster"
        assert wf.is_place("communicate.test_poster")
        assert wf.register_step("communicate", "test_poster", "Poster", "A one-page poster of the answer.")
        with pytest.raises(ValueError, match="differently"):
            wf.register_step("communicate", "test_poster", "Posters", "Something else.")
    finally:
        wf._unregister_step("communicate.test_poster")
    assert not wf.is_place("communicate.test_poster")


def test_a_surface_cannot_redefine_latris_steps_or_add_stages() -> None:
    with pytest.raises(ValueError, match="own steps"):
        wf.register_step("analyse", "uncertainty", "Mine", "Mine.")
    with pytest.raises(KeyError):
        wf.register_step("present", "slides", "Slides", "Slides.")


# Areas: named groupings of stages, or of one track (WORKFLOW_STRUCTURE.md → "Areas").


def test_areas_in_order() -> None:
    assert wf.AREA_IDS == ("data", "references", "model", "communicate", "use", "versions")
    assert [a.id for a in wf.structure().areas] == list(wf.AREA_IDS)


def test_every_stage_is_in_exactly_one_area() -> None:
    held = [sid for a in wf.AREAS for sid in a.stages]
    assert sorted(held) == sorted(wf.STAGE_IDS)
    assert len(held) == len(set(held))


def test_no_track_is_in_two_areas_and_the_cross_cutting_ones_are_in_none() -> None:
    held = [tid for a in wf.AREAS for tid in a.tracks]
    assert len(held) == len(set(held))
    assert set(held) <= set(wf.TRACK_IDS)
    assert set(wf.TRACK_IDS) - set(held) == {"ai", "review", "checks", "project"}


def test_an_area_holds_stages_or_one_track_never_both() -> None:
    for a in wf.AREAS:
        assert bool(a.stages) != bool(a.tracks), a.id
        assert len(a.tracks) <= 1, a.id


def test_an_area_keeps_the_stages_own_order() -> None:
    for a in wf.AREAS:
        assert a.stages == [sid for sid in wf.STAGE_IDS if sid in a.stages], a.id
    model = next(a for a in wf.AREAS if a.id == "model")
    assert model.stages == ["frame", "build", "formalise", "analyse", "test", "interpret"]


def test_an_area_of_one_stage_or_track_has_its_name() -> None:
    names = {**{s.id: s.name for s in wf.stages()}, **{t.id: t.name for t in wf.TRACKS}}
    descriptions = {**{s.id: s.description for s in wf.stages()}, **{t.id: t.description for t in wf.TRACKS}}
    for a in wf.AREAS:
        held = a.stages + a.tracks
        if len(held) == 1:
            assert a.name == names[held[0]]
            assert a.description == descriptions[held[0]]
    by_id = {a.id: a.name for a in wf.AREAS}
    assert by_id == {
        "data": "Data",
        "references": "References",
        "model": "Model",
        "communicate": "Communicate",
        "use": "Use",
        "versions": "Versions and history",
    }
    assert all(a.description.endswith(".") for a in wf.AREAS)


def test_structure_round_trips_with_its_areas() -> None:
    dumped = wf.structure().model_dump(mode="json")
    assert [a["id"] for a in dumped["areas"]] == list(wf.AREA_IDS)
    assert dumped["areas"][0] == {
        "id": "data",
        "name": "Data",
        "description": next(t.description for t in wf.TRACKS if t.id == "data"),
        "stages": [],
        "tracks": ["data"],
    }
    again = wf.WorkflowStructure.model_validate(dumped)
    assert again == wf.structure()
    assert again.model_dump(mode="json") == dumped


def test_structure_returns_copies_of_the_areas() -> None:
    wf.structure().areas[2].stages.clear()
    assert next(a for a in wf.AREAS if a.id == "model").stages


@pytest.mark.parametrize(
    ("place", "area"),
    [
        ("analyse.uncertainty", "model"),  # a step
        ("test.data", "model"),  # a step whose name is also a track's
        ("communicate.report", "communicate"),
        ("frame", "model"),  # a stage
        ("use", "use"),
        ("data", "data"),  # a track in an area
        ("references", "references"),
        ("versions", "versions"),
        ("ai", None),  # a track in none
        ("review", None),
        ("checks", None),
        ("project", None),
        (wf.COMPOSITE, None),
    ],
)
def test_area_of(place: str, area: str | None) -> None:
    assert wf.area_of(place) == area


def test_area_of_a_surface_step_follows_its_stage() -> None:
    try:
        wf.register_step("communicate", "test_poster", "Poster", "A one-page poster of the answer.")
        assert wf.area_of("communicate.test_poster") == "communicate"
    finally:
        wf._unregister_step("communicate.test_poster")


@pytest.mark.parametrize("place", ["", "model", "evidence", "analyse.monte_carlo"])
def test_area_of_something_that_is_not_a_place_raises(place: str) -> None:
    with pytest.raises(KeyError):
        wf.area_of(place)
