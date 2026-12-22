"""The reader's form (operations/reader.py): numbers worded for a reader, and the scales of probability words.

The band edges below are written out from each scale's published source, not read from the module:
ICD 203 (2015), section D.6.e(2)(a), and the IPCC's guidance note on uncertainties (Mastrandrea et al. 2010),
Table 1 with its additional terms. The properties hold the rule the module exists for: what a reader is
shown never contradicts the exact number. Settings: ``tests/properties.py``.
"""

from __future__ import annotations

import re
from decimal import Decimal

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from latris.operations import reader
from tests.properties import PROPERTY

# ── the scales, against their sources ────────────────────────────────
# Read against the primary documents on 2026-12-20 (#417), every word and every edge, and matched:
# ICD 203 (ODNI, signed 2 January 2015, as amended; https://www.dni.gov/files/documents/ICD/ICD-203.pdf),
# section D.6.e(2)(a), the table on page 5 of the PDF; it also gives a second row of synonyms (remote ... nearly
# certain), which Latris doesn't use. Mastrandrea et al. (2010), the AR5 guidance note
# (https://www.ipcc.ch/site/assets/uploads/2017/08/AR5_Uncertainty_Guidance_Note.pdf), Table 1 "Likelihood
# Scale" and its footnote on the additional terms, page 3. The section was D.6.a(2) before that reading; no
# band or word changed. The two Gigerenzer papers cited for the counts scale were not read (no reachable copy).

ICD203 = [  # ICD 203, D.6.e(2)(a): the seven expressions and their percentages
    ("almost no chance", 1, 5), ("very unlikely", 5, 20), ("unlikely", 20, 45), ("roughly even chance", 45, 55),
    ("likely", 55, 80), ("very likely", 80, 95), ("almost certain", 95, 99),
]
IPCC = [  # Mastrandrea et al. (2010), Table 1, and the three additional terms named beneath it
    ("virtually certain", 99, 100), ("extremely likely", 95, 100), ("very likely", 90, 100), ("likely", 66, 100),
    ("more likely than not", 51, 100),  # ">50–100%": from the first whole percent above 50
    ("about as likely as not", 33, 66), ("unlikely", 0, 33), ("very unlikely", 0, 10),
    ("extremely unlikely", 0, 5), ("exceptionally unlikely", 0, 1),
]


@pytest.mark.parametrize(("scale_id", "published"), [("icd203", ICD203), ("ipcc", IPCC)])
def test_a_scales_bands_are_the_published_ones(scale_id, published):
    assert sorted((b.word, b.low, b.high) for b in reader.scale(scale_id).bands) == sorted(published)


def test_the_three_scales_and_the_default():
    assert list(reader.SCALES) == ["icd203", "ipcc", "counts"]
    assert reader.DEFAULT_SCALE == "icd203"
    for s in reader.SCALES.values():
        assert s.name.strip() and s.definition.strip() and s.reference.strip() and s.edges.strip()
    assert reader.scale("counts").bands == ()


def test_an_unknown_scale_names_the_known_ones():
    with pytest.raises(ValueError, match="icd203, ipcc, counts"):
        reader.scale("nato")


@pytest.mark.parametrize(("percent", "said"), [
    # inside each band
    (3, "almost no chance"), (12, "very unlikely"), (30, "unlikely"), (50, "roughly even chance"),
    (70, "likely"), (90, "very likely"), (97, "almost certain"),
    # the ends of the scale
    (1, "almost no chance"), (99, "almost certain"),
    # every shared edge takes the word nearer an even chance
    (5, "very unlikely"), (20, "unlikely"), (45, "roughly even chance"), (55, "roughly even chance"),
    (80, "likely"), (95, "very likely"),
    # one percent either side of each edge
    (4, "almost no chance"), (6, "very unlikely"), (19, "very unlikely"), (21, "unlikely"), (44, "unlikely"),
    (46, "roughly even chance"), (54, "roughly even chance"), (56, "likely"), (79, "likely"), (81, "very likely"),
    (94, "very likely"), (96, "almost certain"),
    # outside every band: the outermost word
    (0, "almost no chance"), (100, "almost certain"),
])
def test_icd203_words(percent, said):
    assert reader.word(percent / 100, "icd203") == said


@pytest.mark.parametrize(("percent", "said"), [
    (0, "exceptionally unlikely"), (1, "exceptionally unlikely"),
    (2, "extremely unlikely"), (5, "extremely unlikely"),
    (6, "very unlikely"), (10, "very unlikely"),
    (11, "unlikely"), (32, "unlikely"),
    (33, "about as likely as not"),  # as narrow as "unlikely": the one nearer an even chance
    (34, "about as likely as not"), (50, "about as likely as not"), (51, "about as likely as not"),
    (66, "about as likely as not"),  # 33 wide, against "likely" at 34
    (67, "likely"), (89, "likely"),
    (90, "very likely"), (94, "very likely"),
    (95, "extremely likely"), (98, "extremely likely"),
    (99, "virtually certain"), (100, "virtually certain"),
])
def test_ipcc_takes_the_narrowest_band(percent, said):
    assert reader.word(percent / 100, "ipcc") == said


def test_ipcc_never_chooses_more_likely_than_not_and_chooses_every_other_term():
    chosen = {reader.word(i / 100, "ipcc") for i in range(101)}
    assert chosen == {b.word for b in reader.scale("ipcc").bands} - {"more likely than not"}


def test_icd203_chooses_every_word():
    assert {reader.word(i / 100) for i in range(101)} == {word for word, _, _ in ICD203}


def test_the_word_is_that_of_the_percentage_shown():
    # 80.4% is shown as 80%, so it is worded as 80% is; 80.6% is shown and worded as 81%.
    assert reader.worded(0.804) == "likely (80%)"
    assert reader.worded(0.806) == "very likely (81%)"
    assert reader.worded(0.8) == "likely (80%)"


def test_a_word_always_comes_with_its_number():
    assert reader.worded(0.5) == "roughly even chance (50%)"
    assert reader.worded(0.97, "ipcc") == "extremely likely (97%)"
    assert reader.worded(0.002) == "almost no chance (less than 1%)"
    assert reader.worded(0.999) == "almost certain (more than 99%)"
    assert reader.worded(0.0) == "almost no chance (0%)"
    assert reader.worded(1.0) == "almost certain (100%)"


def test_counts_gives_no_word():
    assert reader.word(0.84, "counts") is None
    assert reader.worded(0.84, "counts") == "84 in 100 (84%)"
    assert reader.worded(0.84, "counts", group="patients") == "84 in 100 patients (84%)"


# ── a probability as a count ─────────────────────────────────────────


def test_a_count_names_its_group_beside_the_percentage():
    assert reader.count(0.8449, "patients with both signs") == "about 84 in 100 patients with both signs (84%)"
    assert reader.count(0.84) == "84 in 100 (84%)"


@pytest.mark.parametrize(("p", "said"), [
    (0.5, "50 in 100 (50%)"),
    (1 / 3, "about 33 in 100 (33%)"),
    (0.012, "12 in 1,000 (1.2%)"),  # never "1 in 100"
    (0.988, "988 in 1,000 (98.8%)"),  # nor "99 in 100": the 1.2% who don't are the point
    (0.055, "55 in 1,000 (5.5%)"),
    (0.0004, "4 in 10,000 (0.04%)"),
    (0.0, "0 in 100 (0%)"),
    (1.0, "100 in 100 (100%)"),
    (1e-9, "fewer than 1 in 1,000,000 (less than 0.0001%)"),
    (1 - 1e-9, "more than 999,999 in 1,000,000 (more than 99.9999%)"),
])
def test_counts(p, said):
    assert reader.count(p) == said


@pytest.mark.parametrize("bad", [-0.1, 1.1, float("nan"), float("inf"), True, "0.5", None])
def test_a_probability_must_be_one(bad):
    for form in (reader.count, reader.worded, reader.word, reader.percent):
        with pytest.raises(ValueError):
            form(bad)


# ── a change ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(("before", "after", "said"), [
    (0.02, 0.04, "from 2 in 100 to 4 in 100 (twice as likely)"),
    (0.024, 0.036, "from 24 in 1,000 to 36 in 1,000 (1.5 times as likely)"),
    # 2 in 100 to 4 in 100 would read as twice, and it is 1.9 times: more places, so the sentence agrees
    (0.0204, 0.0396, "from 204 in 10,000 to 396 in 10,000 (about 1.9 times as likely)"),
    (0.4, 0.2, "from 40 in 100 to 20 in 100 (half as likely)"),
    (0.9, 0.3, "from 90 in 100 to 30 in 100 (a third as likely)"),
    (0.3, 0.3, "from 30 in 100 to 30 in 100 (no change)"),
    (0.0, 0.2, "from 0 in 100 to 20 in 100"),  # no ratio from nothing
    (0.2, 0.0, "from 20 in 100 to 0 in 100"),
    (0.1, 0.7, "from 10 in 100 to 70 in 100 (7 times as likely)"),
    (0.0002, 0.9, "from 2 in 10,000 to 9,000 in 10,000 (more than 1,000 times as likely)"),
    (0.9, 0.0002, "from 9,000 in 10,000 to 2 in 10,000 (less than a 1,000th as likely)"),
])
def test_a_change_is_an_absolute_with_the_relative_beside_it(before, after, said):
    assert reader.change(before, after) == said


def test_a_change_never_states_a_ratio_its_counts_do_not_bear_out():
    """A few in a million, where no count in the ladder can show the ratio: the counts, and no ratio."""
    assert reader.change(0.000001, 0.0000014) == "from 1 in 1,000,000 to about 1 in 1,000,000"
    assert reader.change(0.0000014, 0.0000026) == "from about 1 in 1,000,000 to about 3 in 1,000,000"
    # where the counts out of a million do bear it out, it is said
    assert reader.change(0.000001, 0.000002) == "from 1 in 1,000,000 to 2 in 1,000,000 (twice as likely)"
    # below a count of one in a million both are bounds, which contradict no ratio
    assert (reader.change(1e-9, 2e-9)
            == "from fewer than 1 in 1,000,000 to fewer than 1 in 1,000,000 (twice as likely)")


def test_a_change_names_its_group():
    assert reader.change(0.02, 0.04, "patients") == "from 2 in 100 to 4 in 100 patients (twice as likely)"


# ── rounding and ranges ──────────────────────────────────────────────


@pytest.mark.parametrize(("value", "kwargs", "said"), [
    (41.27, {}, "41"),
    (41.27, {"units": "kt"}, "41 kt"),
    (0.2676, {}, "0.27"),
    (123456, {}, "120,000"),
    (1234567.0, {"units": "m**3/s"}, "1,200,000 m³/s"),
    (0, {}, "0"),
    (-0.0, {}, "0"),
    (-2.449, {}, "-2.4"),
    (3.0, {"units": "dimensionless"}, "3.0"),
    # a narrow interval justifies more figures: at two, 41.1 and 41.4 would both read 41
    (41.27, {"low": 41.1, "high": 41.4}, "41.3"),
    (41.27, {"low": 28.4, "high": 55.1}, "41"),
    # never more than six figures, however narrow
    (1.00000001, {"low": 1.000000001, "high": 1.00000002}, "1.00000"),
])
def test_rounded(value, kwargs, said):
    assert reader.rounded(value, **kwargs) == said


def test_rounded_refuses_what_it_cannot_say():
    with pytest.raises(ValueError, match="both ends"):
        reader.rounded(1.0, low=0.5)
    with pytest.raises(ValueError, match="outside its interval"):
        reader.rounded(9.0, low=1.0, high=2.0)
    with pytest.raises(ValueError, match="above the high end"):
        reader.rounded(1.5, low=2.0, high=1.0)
    with pytest.raises(ValueError, match="finite"):
        reader.rounded(float("nan"))


def test_a_range_in_words():
    assert reader.spread(41.2, 28.4, 55.1, units="kt") == "most likely about 41 kt; 95 in 100 runs fall between 28 and 55"
    assert reader.spread(41.0, 28.0, 55.0) == "most likely 41; 95 in 100 runs fall between 28 and 55"
    assert (reader.spread(0.5, 0.25, 0.75, level=0.5, draws="draws")
            == "most likely 0.50; 50 in 100 draws fall between 0.25 and 0.75")
    assert (reader.spread(41.27, 41.1, 41.4, level=0.995)
            == "most likely about 41.3; 995 in 1,000 runs fall between 41.1 and 41.4")
    # a level that isn't a whole count is "about", like any other count
    assert reader.spread(41.0, 28.0, 55.0, level=0.951) == "most likely 41; about 95 in 100 runs fall between 28 and 55"
    assert (reader.spread(41.0, 28.0, 55.0, level=2 / 3, draws="draws")
            == "most likely 41; about 67 in 100 draws fall between 28 and 55")


def test_a_range_refuses_what_it_cannot_say():
    with pytest.raises(ValueError, match="outside its interval"):
        reader.spread(60, 28, 55)
    with pytest.raises(ValueError, match="level"):
        reader.spread(41, 28, 55, level=1.0)


# ── properties: a reader's number never contradicts the exact one ────

probabilities = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)
numbers = st.floats(min_value=-1e12, max_value=1e12, allow_nan=False, allow_infinity=False)


def _number(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def _parts(counted: str) -> tuple[Decimal, Decimal, str]:
    """(count, denominator, percentage text) of a "… N in D (P%)" sentence."""
    found = re.fullmatch(r"(?:about )?([\d,]+) in ([\d,]+) \(([\d.,]+)%\)", counted)
    assert found, counted
    return _number(found[1]), _number(found[2]), found[3]


@PROPERTY
@given(probabilities)
@example(0.845)
@example(0.005)
@example(0.995)
@example(0.055)
def test_property_the_count_and_the_percentage_agree_and_stay_by_the_probability(p):
    said = reader.count(p)
    exact = Decimal(repr(p))
    if "than" in said:  # past a count in a million: said as a bound, and the bound is true
        assert (exact < Decimal("0.0000005")) if said.startswith("fewer") else (exact > 1 - Decimal("0.0000005"))
        return
    counted, out_of, pct = _parts(said)
    assert _number(pct) == counted * 100 / out_of  # the percentage is the count's own
    assert abs(counted / out_of - exact) <= Decimal("0.5") / out_of  # the count is the nearest one
    assert ("about" in said) == (counted != exact * out_of)  # "about" exactly when it was rounded
    if 0 < exact < 1:
        assert 0 < counted < out_of  # never "0 in" or "all of" for what can happen and can fail
        if out_of < reader.DENOMINATORS[-1]:
            assert abs(counted / out_of - exact) <= reader.COUNT_TOLERANCE * min(exact, 1 - exact)


@PROPERTY
@given(probabilities, st.sampled_from(["icd203", "ipcc"]))
def test_property_the_word_is_a_band_the_shown_percentage_falls_in(p, scale_id):
    shown = reader.whole_percent(p)
    assert shown == int(f"{p:.0%}"[:-1])  # the percentage every table prints
    said = reader.word(p, scale_id)
    bands = [b for b in reader.scale(scale_id).bands if b.word == said]
    assert len(bands) == 1
    inside = [b for b in reader.scale(scale_id).bands if b.low <= shown <= b.high]
    if inside:
        assert bands[0] in inside
        if scale_id == "ipcc":  # none it falls in is narrower
            assert bands[0].high - bands[0].low == min(b.high - b.low for b in inside)
    else:
        assert scale_id == "icd203" and shown in (0, 100)
    text = reader.worded(p, scale_id)
    assert text.startswith(f"{said} (") and text.endswith("%)")  # a word never without its number
    if 0 < p < 1:
        assert "(0%)" not in text and "(100%)" not in text


@PROPERTY
@given(probabilities)
def test_property_icd203_words_a_probability_and_its_complement_alike(p):
    """What is "likely" to happen is "unlikely" not to: the shared edges go the same way on both sides."""
    mirror = {"almost no chance": "almost certain", "very unlikely": "very likely", "unlikely": "likely",
              "roughly even chance": "roughly even chance"}
    mirror |= {v: k for k, v in mirror.items()}
    shown = reader.whole_percent(p)
    assert reader.word((100 - shown) / 100) == mirror[reader.word(shown / 100)]


@PROPERTY
@given(st.floats(min_value=0.0, max_value=1.0, exclude_min=True, exclude_max=True))
@example(0.95)
@example(0.951)
@example(0.9999999)
def test_property_a_ranges_level_is_said_as_its_count_is(level):
    """The share of runs an interval holds is a count like any other: "about" when it was rounded, and
    the same words :func:`count` gives, so a 95.1% interval is never passed off as 95 in 100 exactly."""
    said = reader.spread(41.0, 28.0, 55.0, level=level)
    held = said.removeprefix("most likely 41; ").removesuffix(" runs fall between 28 and 55")
    assert reader.count(level).startswith(f"{held} (")
    exact = Decimal(repr(level))
    if "than" not in held:
        counted, out_of = (_number(x) for x in re.fullmatch(r"(?:about )?([\d,]+) in ([\d,]+)", held).groups())
        assert ("about" in held) == (counted != exact * out_of)


@PROPERTY
@given(st.lists(numbers, min_size=3, max_size=3).map(sorted), st.sampled_from([None, "kt"]))
@example([41.1, 41.27, 41.4], None)
@example([0.0, 0.0, 0.0], None)
@example([-1e-9, 0.0, 1e-9], "kt")
def test_property_the_rounded_value_lies_within_the_stated_range(triple, units):
    low, value, high = triple
    said = reader.spread(value, low, high, units=units)
    found = re.fullmatch(r"most likely (about )?(-?[\d.,]+)(?: kt)?; 95 in 100 runs fall between (-?[\d.,]+) and "
                         r"(-?[\d.,]+)", said)
    assert found, said
    shown_low, shown, shown_high = _number(found[3]), _number(found[2]), _number(found[4])
    assert shown_low <= shown <= shown_high
    assert (found[1] is None) == (shown == Decimal(repr(value)))  # "about" exactly when it was rounded
    assert _number(reader.rounded(value, low=low, high=high)) == shown  # one rounding, wherever it is said
    if low != high and abs(Decimal(repr(high)) - Decimal(repr(low))) >= abs(Decimal(repr(high))) / 10 ** 4:
        assert shown_low < shown_high  # ends that differ within six figures still differ when shown


@PROPERTY
@given(numbers)
def test_property_rounding_keeps_two_figures_of_the_number(value):
    exact = Decimal(repr(value))
    shown = _number(reader.rounded(value))
    assert abs(shown - exact) <= abs(exact) * Decimal("0.05")  # half a unit in the second figure, at most
    assert (shown > 0) == (exact > 0) or shown == 0 == exact or (shown < 0) == (exact < 0)


@PROPERTY
@given(probabilities, probabilities)
@example(0.0204, 0.0396)
@example(0.5, 0.5001)
@example(0.000001, 0.0000014)
@example(0.0000014, 0.0000026)
def test_property_a_change_agrees_with_itself_and_with_the_numbers(before, after):
    said = reader.change(before, after)
    b, a = Decimal(repr(before)), Decimal(repr(after))
    found = re.fullmatch(r"from (.+?) in ([\d,]+) to (.+?) in ([\d,]+)(?: \((.+)\))?", said)
    assert found, said
    assert found[2] == found[4]  # both counts out of the same number
    relative = found[5]
    if b == 0 or a == 0:
        assert relative is None
    if relative is None:
        return
    assert relative == reader.relative(before, after)
    counts = [re.fullmatch(r"(about )?([\d,]+)", shown) for shown in (found[1], found[3])]
    if all(counts):  # two counts, not bounds: they bear the relative figure out
        cb, ca = (_number(c[2]) for c in counts)
        assert cb > 0 and ca > 0
        assert reader._to_figures(ca / cb, reader.FIGURES) == reader._to_figures(a / b, reader.FIGURES)  # noqa: SLF001
        assert (cb == ca) == (a == b)
    assert (relative == "no change") == (a == b)
    if "than" in relative:  # past a thousand times: said as a bound, and the bound is true
        assert a / b > reader.MOST_TIMES if relative.startswith("more") else a / b * reader.MOST_TIMES < 1
    elif "times" in relative or "twice" in relative:
        times = Decimal(2) if "twice" in relative else _number(re.search(r"([\d.,]+) times", relative)[1])
        assert abs(times - a / b) <= (a / b) * Decimal("0.05")  # two figures of the exact ratio
        assert ("about" in relative) == (times != a / b)


# ── chance and points (#407) ─────────────────────────────────────────


@pytest.mark.parametrize(("p", "group", "said"), [
    (0.27, "cases", "27 in 100 cases (27%, unlikely)"),
    (0.73, None, "73 in 100 (73%, likely)"),
    (0.1252, "cases", "about 13 in 100 cases (13%, very unlikely)"),
    (0.012, "patients", "12 in 1,000 patients (1.2%, almost no chance)"),
    (1.0, "cases", "100 in 100 cases (100%, almost certain)"),
])
def test_chance_gives_the_count_its_percentage_and_the_word(p: float, group: str | None, said: str) -> None:
    assert reader.chance(p, group) == said


def test_chance_on_the_counts_scale_is_the_count_alone() -> None:
    assert reader.chance(0.27, "cases", "counts") == reader.count(0.27, "cases") == "27 in 100 cases (27%)"


def test_chance_words_the_percentage_it_shows() -> None:
    # 0.5549 is "55 in 100 (55%)": the word is 55%'s on the ICD 203 scale, not 55.49%'s.
    assert reader.chance(0.5549) == f"about 55 in 100 (55%, {reader.word(0.55)})"


@pytest.mark.parametrize(("difference", "said"), [
    (0.0824, "8.2 percentage points"), (-0.018, "1.8 percentage points"), (0.01, "1.0 percentage points"),
    (0.0, "no difference"), (0.5, "50 percentage points"),
])
def test_points_gives_a_difference_in_percentage_points(difference: float, said: str) -> None:
    assert reader.points(difference) == said


def test_points_refuses_what_isnt_a_difference_of_probabilities() -> None:
    with pytest.raises(ValueError, match="between -1 and 1"):
        reader.points(1.5)


# ── frequencies, denominators and numbers given (#435) ───────────────


@pytest.mark.parametrize(("per", "said"), [
    (0.048, "about 5 times in 100 years"),
    (0.0012, "12 times in 10,000 years"),
    (0.0001, "once in 10,000 years"),
    (0.000125, "about 12 times in 100,000 years"),
    (3e-8, "less than once in 1,000,000 years"),
    (0.5, "50 times in 100 years"),
    (1, "once a year"),
    (1.04, "about once a year"),
    (2.5, "2.5 times a year"),
    (2.57, "about 2.6 times a year"),
    (0, "never, at the rates given (0 times a year)"),
])
def test_a_frequency_is_a_count_over_a_round_number_of_years(per: float, said: str) -> None:
    assert reader.frequency(per) == said


def test_a_frequency_says_its_unit_and_refuses_a_negative() -> None:
    assert reader.frequency(0.02, "demand") == "2 times in 100 demands"
    with pytest.raises(ValueError, match="negative"):
        reader.frequency(-0.1)


def test_out_of_is_the_number_a_count_uses() -> None:
    for p in (0.5, 0.012, 3.5e-5, 1e-9, 0.0):
        assert reader.count(p).split(" in ", 1)[1].startswith(f"{reader.out_of(p):,}")


def test_a_number_given_is_shown_as_given() -> None:
    assert reader.given(1250.0, "USD") == "1,250 USD"
    assert reader.given(0.0025) == "0.0025"
    assert reader.given(3.0) == "3"
