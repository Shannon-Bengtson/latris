"""A grid's fingerprint and how two grids compare (#370; docs/engineering/DATA.md → "The identity of data")."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from latris.operations import _grid_identity as identity
from latris.operations._grid_identity import GridTypeError, as_grid, compare, grid_fingerprint


def grid() -> xr.Dataset:
    values = np.arange(4 * 3 * 5, dtype="float32").reshape(4, 3, 5)
    values[1, 2, 3] = np.nan
    return xr.Dataset(
        {"tas": (("time", "lat", "lon"), values, {"units": "K", "valid_range": np.array([0.0, 400.0])}),
         "mask": (("lat", "lon"), np.arange(15).reshape(3, 5) % 2 == 0)},
        coords={"time": pd.date_range("2001-01-01", periods=4), "lat": [-10.0, 0.0, 10.0],
                "lon": [0.0, 72.0, 144.0, 216.0, 288.0], "name": ("lat", ["south", "middle", "north"])},
        attrs={"Conventions": "CF-1.8", "title": "A small field"},
    )


def test_what_holds_a_grid_does_not_change_its_fingerprint(tmp_path) -> None:
    one = grid_fingerprint(grid())
    assert one.startswith("sha256:") and one == grid_fingerprint(grid())
    # Chunked, read in slabs of any size, written to NetCDF or Zarr and read back: the same grid.
    assert grid_fingerprint(grid().chunk({"time": 1, "lon": 2})) == one
    assert {grid_fingerprint(grid(), cells=n) for n in (1, 7, 15, 16, 1000)} == {one}
    grid().to_netcdf(tmp_path / "g.nc", engine="h5netcdf")
    grid().to_zarr(tmp_path / "g.zarr", zarr_format=3, consolidated=False)
    with xr.open_dataset(tmp_path / "g.nc", engine="h5netcdf", chunks={}) as back:
        assert grid_fingerprint(back) == one
    with xr.open_zarr(tmp_path / "g.zarr", consolidated=False, chunks={}) as back:
        assert grid_fingerprint(back) == one


def test_the_order_things_were_added_in_is_not_part_of_it() -> None:
    g = grid()
    other = xr.Dataset({"mask": g["mask"], "tas": g["tas"]}, coords=g.coords, attrs=dict(reversed(g.attrs.items())))
    other["tas"].attrs = dict(reversed(g["tas"].attrs.items()))
    assert list(other.data_vars) != list(g.data_vars)
    assert grid_fingerprint(other) == grid_fingerprint(g)


@pytest.mark.parametrize("change", [
    lambda g: g.assign(tas=g["tas"] + 0.5),  # a value
    lambda g: g.assign(tas=g["tas"].astype("float64")),  # a type
    lambda g: g.rename(tas="temperature"),  # a name
    lambda g: g.rename(lat="latitude"),  # a dimension's name
    lambda g: g.assign_coords(lat=[-10.0, 0.0, 10.5]),  # a coordinate's value
    lambda g: g.assign_attrs(title="Another"),  # an attribute of the grid
    lambda g: g.assign(tas=g["tas"].assign_attrs(units="degC")),  # an attribute of a variable
    lambda g: g.transpose("lon", "lat", "time"),  # the order of a variable's dimensions
    lambda g: g.sortby("lat", ascending=False),  # the order along a coordinate
    lambda g: g.reset_coords("name"),  # a coordinate becomes a variable
    lambda g: g.assign(tas=g["tas"].fillna(0.0)),  # a missing value becomes a number
    lambda g: g.assign_coords(time=g["time"] + np.timedelta64(1, "s")),  # an instant
])
def test_any_change_to_what_it_holds_changes_it(change) -> None:
    assert grid_fingerprint(change(grid())) != grid_fingerprint(grid())


def test_a_missing_number_is_missing_whichever_nan_it_is_and_a_date_is_its_instant() -> None:
    g = grid()
    other = g.copy(deep=True)
    quiet = np.frombuffer(np.array([0x7FC00001], dtype="<u4").tobytes(), dtype="<f4")[0]  # another NaN
    assert np.isnan(quiet)
    other["tas"].values[1, 2, 3] = quiet
    assert other["tas"].values.tobytes() != g["tas"].values.tobytes()
    assert grid_fingerprint(other) == grid_fingerprint(g)
    seconds = g.assign_coords(time=g["time"].values.astype("datetime64[s]"))
    assert seconds["time"].dtype != g["time"].dtype
    assert grid_fingerprint(seconds) == grid_fingerprint(g)


def test_what_is_not_a_grid_is_refused_saying_what_it_was() -> None:
    with pytest.raises(GridTypeError, match="DataArray with no name"):
        as_grid(xr.DataArray(np.ones(3)))
    with pytest.raises(GridTypeError, match="a DataFrame, not a grid"):
        as_grid(pd.DataFrame({"a": [1]}))
    with pytest.raises(GridTypeError, match="no variables, only coordinates"):
        as_grid(xr.Dataset(coords={"x": [1, 2]}))
    assert list(as_grid(xr.DataArray(np.ones(3), dims="x", name="depth")).data_vars) == ["depth"]
    odd = grid().assign(z=("lat", np.array([1 + 2j, 0, 0])))
    with pytest.raises(GridTypeError, match="variable 'z' has type complex128"):
        grid_fingerprint(odd)
    assert identity.is_grid(grid()) and identity.is_grid(grid()["tas"]) and not identity.is_grid(pd.DataFrame())
    assert not identity.is_lazy(grid()) and identity.is_lazy(grid().chunk())


# ── Comparing ──────────────────────────────────────────────────────────────────────────────────────────


def test_the_same_grid_is_identical() -> None:
    said = compare(grid(), grid().chunk({"time": 2}))
    assert said.level == "identical" and said.largest == [] and said.relative_tolerance == 1e-9


def test_coordinates_that_differ_only_in_order_are_equivalent_and_say_so() -> None:
    north_first = grid().sortby("lat", ascending=False)
    assert north_first["lat"].values.tolist() == [10.0, 0.0, -10.0]
    said = compare(grid(), north_first)
    assert said.level == "equivalent" and said.cells_changed == 0 and said.beyond_tolerance == 0
    assert said.cells_compared == 4 * 3 * 5 + 3 * 5
    assert any("coordinate lat holds the same values in another order" in line for line in said.aligned)
    # The labels turned round with the values left where they were is another field: different, and where.
    plain = grid().drop_vars("name")
    relabelled = plain.assign_coords(lat=[10.0, 0.0, -10.0])
    said = compare(plain, relabelled)
    assert said.level == "different" and said.beyond_tolerance > 0
    top = said.largest[0]
    # Row -10 of the first is row 10 of the second: the values differ by two rows of five cells, 10.
    assert (top.variable, abs(top.difference or 0)) == ("tas", 10.0) and set(top.where) == {"time", "lat", "lon"}


def test_values_within_the_tolerance_are_equivalent_and_beyond_it_different_with_the_largest_first() -> None:
    g = grid()
    near = g.assign(tas=g["tas"].astype("float64") * (1 + 1e-12))
    near["tas"].attrs = g["tas"].attrs
    said = compare(g, near)
    assert said.level == "equivalent" and said.cells_changed > 0 and said.beyond_tolerance == 0
    assert any("float32 in the first and float64 in the second" in line for line in said.aligned)

    far = g.copy(deep=True)
    far["tas"].values[3, 0, 4] += 7.0
    far["tas"].values[0, 1, 1] -= 2.0
    far["tas"].values[2, 2, 2] = np.nan
    said = compare(g, far, listed=5, cells=7)  # slabs smaller than the grid: the places are still the grid's
    assert (said.level, said.cells_changed, said.beyond_tolerance, said.other_changes) == ("different", 3, 3, 1)
    assert [(d.where, d.before, d.after, d.difference) for d in said.largest] == [
        ({"time": "2001-01-04", "lat": -10.0, "lon": 288.0}, 49.0, 56.0, 7.0),
        ({"time": "2001-01-01", "lat": 0.0, "lon": 72.0}, 6.0, 4.0, -2.0),
    ]
    assert compare(g, far, absolute_tolerance=10.0).beyond_tolerance == 1  # the value gone missing still counts
    assert "1 of 75 cells differ by more than the tolerance (relative 1e-09, absolute 10)" in compare(
        g, far, absolute_tolerance=10.0).explanation


@pytest.mark.parametrize(("first", "second"), [
    ("int64", "int64"), ("uint64", "uint64"), ("int64", "uint64"), ("uint64", "int64"),
])
def test_whole_numbers_are_compared_exactly_however_large(first, second) -> None:
    """Review of #370, finding 3: as float64, 2**53 and 2**53 + 1 are one number, so a change of one in a
    large integer was counted as no change at all, even with no tolerance."""
    big = 2**53

    def counts(values, dtype):
        return xr.Dataset({"n": (("x",), np.array(values, dtype=dtype))}, coords={"x": [0, 1, 2]})

    a, b = counts([big, 1, big + 2], first), counts([big + 1, 1, big + 2], second)
    said = compare(a, b, relative_tolerance=0.0, absolute_tolerance=0.0)
    assert (said.level, said.cells_changed, said.beyond_tolerance, said.other_changes) == ("different", 1, 1, 0)
    assert said.largest[0].where == {"x": 0} and said.largest[0].difference is not None
    within = compare(a, b, relative_tolerance=0.0, absolute_tolerance=1.0)
    assert (within.level, within.cells_changed, within.beyond_tolerance) == ("equivalent", 1, 0)
    # Far apart, at the ends of the range: the gap is exact, never wrapped around.
    if first == second == "int64":
        lo, hi = counts([-(2**63), 0, 0], "int64"), counts([2**63 - 1, 0, 0], "int64")
        said = compare(lo, hi, relative_tolerance=0.0, absolute_tolerance=1e18)
        assert said.beyond_tolerance == 1 and said.largest[0].difference is not None
    assert compare(a, a.copy(deep=True), relative_tolerance=0.0).level == "identical"


def test_a_change_of_text_or_a_date_is_counted_with_the_changes_that_have_no_size() -> None:
    """Review of #370, finding 7: ``other_changes`` counts text and dates as well as missing values, and the
    view and the command now say so."""
    g = grid().assign(label=(("lat",), np.array(["a", "b", "c"])),
                      when=(("lat",), pd.to_datetime(["2001-01-01", "2001-01-02", "2001-01-03"])))
    other = g.assign(label=(("lat",), np.array(["z", "b", "c"])),
                     when=(("lat",), pd.to_datetime(["2001-01-01", "2001-01-02", "2002-01-01"])))
    said = compare(g, other)
    assert (said.cells_changed, said.other_changes, said.beyond_tolerance) == (2, 2, 2)


def test_grids_of_another_shape_are_different_and_their_values_are_not_compared() -> None:
    g = grid()
    for other, expected in [
        (g.drop_vars("mask"), "only the first has mask"),
        (g.isel(time=slice(0, 2)), "dimension time has 4 values in the first and 2 in the second"),
        (g.assign_coords(lon=g["lon"] + 1.0), "coordinate lon holds other values"),
        (g.assign(mask=g["mask"].isel(lat=0, drop=True)), "mask lies along (lat, lon) in the first and (lon) in the second"),
    ]:
        said = compare(g, other)
        assert said.level == "different" and expected in "; ".join(said.structure), said.structure
        assert said.cells_compared == 0 or "holds other values" in expected
    moved = compare(g, g.transpose("lon", "time", "lat"))
    assert moved.level == "equivalent" and any("dimensions are in another order" in line for line in moved.aligned)


@pytest.mark.parametrize(("before", "after"), [
    ([1.0, 2.0, 3.0], [1.0, np.inf, 3.0]),
    ([1.0, np.inf, 3.0], [1.0, -np.inf, 3.0]),
    ([1.0, -np.inf, 3.0], [1.0, 2.0, 3.0]),
])
def test_an_infinity_against_anything_else_is_beyond_any_tolerance(before, after) -> None:
    """Second review of the batch of 2026-12-24, finding 2: against an infinity the limit (absolute + relative ×
    the larger size) is infinite too, so a finite cell against an infinite one, or +inf against -inf, was
    never beyond it and the two grids were called equivalent."""
    def field(values):
        return xr.Dataset({"v": (("x",), np.array(values))}, coords={"x": [0, 1, 2]})

    for absolute in (0.0, 1e300):
        said = compare(field(before), field(after), absolute_tolerance=absolute)
        assert (said.level, said.cells_changed, said.beyond_tolerance) == ("different", 1, 1), said
    # Whole numbers against an infinity go the same way.
    whole = xr.Dataset({"v": (("x",), np.array([1, 2, 3]))}, coords={"x": [0, 1, 2]})
    assert compare(whole, field([1.0, np.inf, 3.0])).beyond_tolerance == 1
    # The same infinity on both sides is the same value.
    same = compare(field([1.0, np.inf, -np.inf]), field([1.0 + 1e-12, np.inf, -np.inf]))
    assert (same.level, same.cells_changed, same.beyond_tolerance) == ("equivalent", 1, 0)


@pytest.mark.parametrize(("ours", "theirs"), [
    ([0.0, 1.0, 2.0], [0.0, np.inf, 2.0]),
    ([0.0, np.inf, 2.0], [0.0, -np.inf, 2.0]),
])
def test_a_coordinate_with_an_infinity_in_another_place_holds_other_values(ours, theirs) -> None:
    def on(xs):
        return xr.Dataset({"v": (("x",), np.array([1.0, 2.0, 3.0]))}, coords={"x": xs})

    said = compare(on(ours), on(theirs))
    assert said.level == "different" and "coordinate x holds other values" in said.structure
    assert compare(on([0.0, np.inf, 2.0]), on([0.0, np.inf, 2.0])).level == "identical"


def test_dates_durations_and_text_are_read_a_slab_at_a_time_too(monkeypatch) -> None:
    """Second review of the batch of 2026-12-24, finding 3: the task says a grid is fingerprinted in chunks so
    one larger than memory can be, and dates, durations and text were read whole."""
    times = pd.date_range("2001-01-01", periods=6, freq="D").values.reshape(3, 2).copy()
    times[2, 1] = times[2, 1] + np.timedelta64(5, "ms")  # one slab in milliseconds, the rest in whole days
    times[0, 0] = np.datetime64("NaT", "ns")
    g = xr.Dataset({"when": (("a", "b"), times),
                    "lasted": (("a",), np.array([1, 2, 3], dtype="timedelta64[s]")),
                    "label": (("a", "b"), np.array([["x", "yy"], ["", "zzz"], ["ä", "b"]]))},
                   coords={"a": [0, 1, 2], "b": [0, 1]})
    whole = grid_fingerprint(g)
    assert {grid_fingerprint(g, cells=n) for n in (1, 2, 3, 5)} == {whole}

    largest: list[int] = []
    real = identity.slabs

    def watched(variable, cells=identity.SLAB_CELLS):
        for start, block in real(variable, cells):
            if block.dtype.kind in "MmUSO":
                largest.append(block.size)
            yield start, block

    monkeypatch.setattr(identity, "slabs", watched)
    assert grid_fingerprint(g, cells=2) == whole
    assert largest and max(largest) <= 2
    # The coarsest unit is of all the values: without the milliseconds, another fingerprint.
    times[2, 1] = times[2, 1] - np.timedelta64(5, "ms")
    assert grid_fingerprint(g.assign(when=(("a", "b"), times)), cells=2) != whole
