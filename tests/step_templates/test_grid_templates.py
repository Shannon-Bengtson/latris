"""The grid templates: a daily climatology by month and day, and the anomaly of a field from it (#498;
docs/engineering/DATA.md → "Templates", "A recorded step that was wrong").

Every expected value here is worked out with numpy alone, date by date, never with the templates' own
grouping. Their tests in a project (``_tests.yaml``) wait on how a step test is handed a grid (latris#507).
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from latris.operations import _grids, recipe_edit, recipes
from latris.step_templates.anomaly import anomaly
from latris.step_templates.climatology import climatology

FOLDER = Path(__file__).parents[2] / "src" / "latris" / "step_templates"
GRID_TEMPLATES = ["anomaly", "area_weighted_mean", "climatology"]


def calendar_field(first: str = "2000-01-01", last: str = "2005-12-31") -> xr.Dataset:
    """Daily temperature that depends only on the calendar day (month and day), on two by three cells, each
    cell offset by its own amount: the series of DATA.md → "A recorded step that was wrong"."""
    times = pd.date_range(first, last, freq="D")
    by_day = 280.0 + 10.0 * np.sin(2 * np.pi * (times.month.values * 31 + times.day.values) / 400.0)
    offsets = np.arange(6, dtype=float).reshape(2, 3)
    values = by_day[:, None, None] + offsets[None, :, :]
    return xr.Dataset(
        {"tas": (("time", "lat", "lon"), values, {"units": "K", "standard_name": "air_temperature"})},
        coords={"time": times, "lat": ("lat", [-10.0, 10.0], {"units": "degrees_north"}),
                "lon": ("lon", [0.0, 90.0, 180.0], {"units": "degrees_east"})},
        attrs={"Conventions": "CF-1.8"},
    )


def noisy_field() -> xr.Dataset:
    """Three years of daily values that differ from year to year (2000 is a leap year), one missing."""
    times = pd.date_range("2000-01-01", "2002-12-31", freq="D")
    rng = np.random.default_rng(498)
    values = rng.normal(285.0, 5.0, size=(len(times), 2))
    values[10, 0] = np.nan
    return xr.Dataset({"tas": (("time", "lat"), values, {"units": "K"})},
                      coords={"time": times, "lat": [-10.0, 10.0]})


def by_hand(field: xr.Dataset, first: int, last: int, leap_day: str) -> dict[int, np.ndarray]:
    """The climatology worked out date by date: each month-day's values over the baseline, averaged."""
    groups: dict[int, list[np.ndarray]] = {}
    for i, t in enumerate(pd.DatetimeIndex(field.time.values)):
        if not first <= t.year <= last:
            continue
        key = t.month * 100 + t.day
        if key == 229 and leap_day == "remove":
            continue
        if key == 229 and leap_day == "with-28-february":
            key = 228
        groups.setdefault(key, []).append(field["tas"].values[i])
    return {k: np.nanmean(np.stack(v), axis=0) for k, v in groups.items()}


# ── climatology ──


@pytest.mark.parametrize("leap_day", ["own", "with-28-february", "remove"])
def test_the_climatology_is_the_mean_of_each_month_and_day_over_the_baseline(leap_day: str) -> None:
    field = noisy_field()
    out = climatology(field, first_year=2000, last_year=2001, leap_day=leap_day)
    expected = by_hand(field, 2000, 2001, leap_day)
    assert out["tas"].dims == ("month_day", "lat")
    assert sorted(expected) == [int(k) for k in out["month_day"].values]
    assert (229 in expected) is (leap_day == "own")
    for key, values in expected.items():
        np.testing.assert_allclose(out["tas"].sel(month_day=key).values, values, rtol=0, atol=1e-12)
    np.testing.assert_array_equal(out["month"].values, out["month_day"].values // 100)
    np.testing.assert_array_equal(out["day"].values, out["month_day"].values % 100)
    assert out["tas"].attrs == {"units": "K"}
    assert "2000 to 2001" in out.attrs["climatology"] and leap_day in out.attrs["climatology"]


def test_a_missing_value_is_left_out_of_its_cell_s_mean() -> None:
    field = noisy_field()  # 11 January 2000 is missing in the first cell
    out = climatology(field, first_year=2000, last_year=2002)
    np.testing.assert_allclose(out["tas"].sel(month_day=111).values[0],
                               np.mean(field["tas"].values[[376, 741], 0]), atol=1e-12)
    alone = climatology(field, first_year=2000, last_year=2000)
    assert np.isnan(alone["tas"].sel(month_day=111).values[0])  # every baseline value of that day missing


def test_the_field_is_not_changed_and_a_lazy_field_gives_a_lazy_climatology() -> None:
    field = calendar_field().chunk({"time": 400})
    before = field.copy(deep=True)
    out = climatology(field, first_year=2001, last_year=2004)
    assert out["tas"].chunks is not None and len(out["tas"].chunks[0]) == 1  # nothing computed, one piece
    xr.testing.assert_identical(field, before)


@pytest.mark.parametrize(("settings", "phrase"), [
    ({}, "Give first_year:"),
    ({"first_year": 2000}, "Give last_year:"),
    ({"first_year": 2001.0, "last_year": 2002}, "as a whole number"),
    ({"first_year": True, "last_year": 2002}, "as a whole number"),
    ({"first_year": 2002, "last_year": 2001}, "can't be after"),
    ({"first_year": 1999, "last_year": 2001}, "no date in the baseline year(s) [1999]"),
    ({"first_year": 2001, "last_year": 2002}, "no 29 February to make its own day from"),
    ({"first_year": 2000, "last_year": 2001, "leap_day": "skip"}, "Give leap_day as own"),
    ({"first_year": 2000, "last_year": 2001, "variables": ["pr"]}, "no variable 'pr'"),
    ({"first_year": 2000, "last_year": 2001, "variables": "tas"}, "Give variables as a list"),
    ({"first_year": 2000, "last_year": 2001, "time": "day"}, "no time dimension 'day'"),
])
def test_the_climatology_refuses_what_it_cannot_do(settings: dict, phrase: str) -> None:
    with pytest.raises(ValueError, match=re.escape(phrase)):
        climatology(noisy_field(), **settings)


def test_a_calendar_other_than_the_standard_one_is_refused_not_converted() -> None:
    field = noisy_field()
    numbers = field.assign_coords(time=("time", np.arange(field.sizes["time"]),
                                        {"units": "days since 2000-01-01", "calendar": "noleap"}))
    with pytest.raises(ValueError, match="calendar: noleap"):
        climatology(numbers, first_year=2000, last_year=2001)
    with pytest.raises(ValueError, match="calendar: 360_day"):
        field["time"].encoding["calendar"] = "360_day"
        climatology(field, first_year=2000, last_year=2001)


def test_a_date_held_twice_is_refused() -> None:
    field = noisy_field()
    twice = xr.concat([field, field.isel(time=[0])], "time")
    with pytest.raises(ValueError, match="more than once"):
        climatology(twice, first_year=2000, last_year=2001)


# ── anomaly ──


def test_a_temperature_that_depends_only_on_the_calendar_day_has_no_anomaly() -> None:
    """The limiting case of DATA.md → "A recorded step that was wrong": zero on every day and every cell,
    with a climatology over the whole series. The step written there, by day of the year, isn't."""
    field = calendar_field()
    assert field.sizes["time"] == 2192
    out = anomaly(field, climatology(field, first_year=2000, last_year=2005))
    assert float(abs(out["tas"]).max()) <= 1e-9
    # The day-of-year step, as recorded: wrong from March on in every year that isn't a leap year.
    by_doy = field.groupby("time.dayofyear").mean()
    wrong = field["tas"] - by_doy["tas"].sel(dayofyear=field.time.dt.dayofyear)
    days_wrong = int((abs(wrong).max(["lat", "lon"]) > 1e-9).sum())
    assert days_wrong > 1500 and abs(float(wrong.mean())) < 0.05  # its mean still looks right


def test_the_anomaly_is_each_value_minus_its_month_and_day() -> None:
    field = noisy_field()
    normal = by_hand(field, 2000, 2002, "own")
    out = anomaly(field, climatology(field, first_year=2000, last_year=2002))
    for i, t in enumerate(pd.DatetimeIndex(field.time.values)):
        expected = field["tas"].values[i] - normal[t.month * 100 + t.day]
        np.testing.assert_allclose(out["tas"].values[i], expected, atol=1e-12, equal_nan=True)
    assert out["tas"].dims == field["tas"].dims and out["tas"].attrs == {"units": "K"}
    assert list(out.coords) == list(field.coords)


def test_what_a_29_february_is_matched_to_is_the_setting() -> None:
    field = noisy_field()
    leap = int(np.flatnonzero(pd.DatetimeIndex(field.time.values).strftime("%m-%d") == "02-29")[0])
    own = climatology(field, first_year=2000, last_year=2002)
    pooled = climatology(field, first_year=2000, last_year=2002, leap_day="with-28-february")
    value = field["tas"].values[leap]
    np.testing.assert_allclose(anomaly(field, own)["tas"].values[leap], value - own["tas"].sel(month_day=229))
    on_28 = anomaly(field, pooled, leap_day="28-february")["tas"].values[leap]
    np.testing.assert_allclose(on_28, value - pooled["tas"].sel(month_day=228))
    missing = anomaly(field, own, leap_day="missing")["tas"]
    assert np.isnan(missing.values[leap]).all() and int(missing.isnull().sum()) == 2 + 1  # and the one missing
    with pytest.raises(ValueError, match="the climatology none: give leap_day=28-february"):
        anomaly(field, pooled)


def test_a_29_february_left_missing_needs_no_day_of_the_climatology() -> None:
    """With ``missing`` a 29 February is masked, so neither it nor the 28 February it would otherwise be
    matched to has to be in the climatology (the batch's second review, latris#511 finding 4)."""
    whole = noisy_field()
    own = climatology(whole, first_year=2000, last_year=2002, leap_day="remove")
    days = pd.DatetimeIndex(whole.time.values).strftime("%m-%d")
    field = whole.isel(time=np.flatnonzero(days != "02-28"))  # a 29 February, and no 28 February
    normal = own.drop_sel(month_day=[228])                    # neither 28 nor 29 February
    assert 229 not in normal["month_day"].values
    out = anomaly(field, normal, leap_day="missing")["tas"]
    by_day = {int(k): normal["tas"].sel(month_day=k).values for k in normal["month_day"].values}
    for i, t in enumerate(pd.DatetimeIndex(field.time.values)):
        if (t.month, t.day) == (2, 29):
            assert np.isnan(out.values[i]).all()
        else:
            expected = field["tas"].values[i] - by_day[t.month * 100 + t.day]
            np.testing.assert_allclose(out.values[i], expected, atol=1e-12, equal_nan=True)
    # The other settings still need the day they match a 29 February to, and any other day is still refused.
    with pytest.raises(ValueError, match="no day for 1 calendar day.*02-28"):
        anomaly(field, normal, leap_day="28-february")
    with pytest.raises(ValueError, match="no day for 1 calendar day.*07-04"):
        anomaly(field, normal.drop_sel(month_day=[704]), leap_day="missing")
    with pytest.raises(ValueError, match="holds no day"):
        anomaly(field.sel(time=["2000-02-29"]), normal.isel(month_day=[]), leap_day="missing")


def test_the_anomaly_stays_lazy_and_leaves_its_inputs_unchanged() -> None:
    field = calendar_field().chunk({"time": 400})
    normal = climatology(field, first_year=2000, last_year=2005)
    before, normal_before = field.copy(deep=True), normal.copy(deep=True)
    out = anomaly(field, normal)
    assert out["tas"].chunks is not None
    xr.testing.assert_identical(field, before)
    xr.testing.assert_identical(normal, normal_before)


def test_the_anomaly_refuses_what_it_cannot_match() -> None:
    field = noisy_field()
    normal = climatology(field, first_year=2000, last_year=2002)
    with pytest.raises(ValueError, match="no dimension month_day"):
        anomaly(field, field)
    with pytest.raises(ValueError, match="differ along 'lat'"):
        anomaly(field, normal.assign_coords(lat=[-10.0, 11.0]))
    with pytest.raises(ValueError, match="differ along 'lat'"):
        anomaly(field, normal.isel(lat=[0]))
    with pytest.raises(ValueError, match="no day for 1 calendar day"):
        anomaly(field, normal.drop_sel(month_day=[704]))
    with pytest.raises(ValueError, match="no variable 'tas'"):
        anomaly(field, normal.rename({"tas": "pr"}))
    with pytest.raises(ValueError, match="Give leap_day as 29-february"):
        anomaly(field, normal, leap_day="own")
    with pytest.raises(ValueError, match="as a grid"):
        anomaly(field, normal.to_dataframe())


# ── the convention, for grids ──


def _shared(name: str) -> str:
    text = (FOLDER / f"{name}.py").read_text(encoding="utf-8")
    found = re.search(r"# --- shared:.*?# --- end shared ---", text, re.S)
    assert found, f"{name}: no shared block"
    return found.group(0)


def test_the_shared_helpers_are_the_same_in_every_grid_template() -> None:
    for name in ("anomaly", "area_weighted_mean"):
        assert _shared(name) == _shared("climatology"), f"copy the shared block of climatology.py into {name}.py"


def test_the_grid_templates_are_listed_with_the_others() -> None:
    listed = {t.name: t for t in recipe_edit.list_templates()}
    assert set(GRID_TEMPLATES) <= set(listed)
    assert listed["climatology"].inputs == ["field"]
    assert listed["anomaly"].inputs == ["field", "climatology"]
    settings = {s.name: s for s in listed["climatology"].settings}
    assert (settings["first_year"].type, settings["first_year"].required) == ("integer", True)
    assert settings["leap_day"].choices == ["own", "with-28-february", "remove"]


# ── in a recipe ──


def _project(base: Path) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="How unusual is each day's temperature?")
    calendar_field("2000-01-01", "2003-12-31").to_netcdf(base / "tas.nc", engine="h5netcdf")
    datasets.add_dataset(base / "tas.nc", name="tas", root=root)
    return root


def test_both_templates_are_added_to_a_recipe_and_run_on_a_grid(built_once) -> None:
    root = built_once(_project)
    recipes.create_recipe("anomalies", datasets={"tas": "tas"}, outputs=[], root=root, steps=[])
    recipe_edit.add_step("anomalies", "normal", template="climatology", inputs={"field": "tas"},
                         params={"first_year": 2000, "last_year": 2003}, root=root)
    recipe_edit.add_step("anomalies", "departure", template="anomaly",
                         inputs={"field": "tas", "climatology": "normal"}, root=root)
    recipe_edit.set_output("anomalies", "departure", root=root)
    outcome, sha = recipes.run("anomalies", root=root)
    assert outcome.succeeded and sha, [r.error for r in outcome.runs]
    assert [(r.output_type, r.lazy) for r in outcome.runs] == [("grid", True), ("grid", False)]
    stored = outcome.runs[-1].stored_as
    assert stored is not None
    with _grids.from_store(root, stored) as (back, _):
        assert back["tas"].dims == ("time", "lat", "lon") and back.sizes["time"] == 1461
        assert float(abs(back["tas"]).max()) <= 1e-9
    for name in ("normal", "departure"):
        _, step, origin = recipe_edit.show_step("anomalies", name, root=root)
        assert origin.status == "unmodified", (name, origin.words)
