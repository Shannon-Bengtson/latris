"""Impact estimation on a theory of change: interrupted time series and difference-in-differences."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from latris.operations import edges as edge_ops
from latris.operations import impact, toc
from latris.operations import nodes as node_ops
from latris.operations.datasets import upload_dataset
from latris.operations.init import init_project

LEVEL, SLOPE = 5.0, 0.5  # true step and change of slope at the start


def _series(n_pre=24, n_post=24, seed=3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    k = np.arange(n_pre + n_post)
    post = k >= n_pre
    y = 50 + 0.2 * k + LEVEL * post + SLOPE * np.where(post, k - n_pre, 0) + rng.normal(0, 1, len(k))
    months = pd.date_range("2022-01-01", periods=len(k), freq="MS")
    return pd.DataFrame({"month": months.strftime("%Y-%m-%d"), "attendance_rate": y})


def _panel(seed=5, parallel=True) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for school in range(30):
        treated = school < 15
        for year in range(2018, 2024):
            post = year >= 2021
            trend = 1.0 * (year - 2018) + (0.0 if parallel or not treated else 3.0 * (year - 2018))
            y = 60 + 4 * treated + trend + 3.0 * (treated and post) + rng.normal(0, 1)
            rows.append({"school": f"s{school:02d}", "arm": "mentoring" if treated else "control",
                         "year": year, "Attendance": y})
    return pd.DataFrame(rows)


def _build_project(base: Path):
    root = base / "mentoring"
    init_project(root, statement="Did mentoring raise attendance?")
    for label in ("Mentoring", "Attendance"):
        node_ops.add_node(label, kind="variable", root=root)
    edge_ops.add_edge("Mentoring", "Attendance", kind="causal", root=root)
    toc.set_level("Mentoring", "activity", root=root)
    toc.set_level("Attendance", "impact", root=root)
    for name, df in (("monthly", _series()), ("short", _series(4, 4)), ("panel", _panel()),
                     ("diverging", _panel(parallel=False))):
        csv = base / f"{name}.csv"
        df.to_csv(csv, index=False)
        upload_dataset(csv, name=name, root=root)
    return root


@pytest.fixture
def project(built_once, monkeypatch):
    root = built_once(_build_project)
    monkeypatch.chdir(root)
    return root


def test_its_recovers_step_and_slope(project):
    p = impact.estimate("Attendance", "monthly", time="month", at="2024-01-01", column="attendance_rate",
                        root=project)
    assert p["method"] == "its" and p["time_is_date"]
    assert p["periods_before"] == 24 and p["periods_after"] == 24
    lv, sl = p["level_change"], p["slope_change"]
    assert lv["ci_low"] < LEVEL < lv["ci_high"] and sl["ci_low"] < SLOPE < sl["ci_high"]
    true_end = LEVEL + SLOPE * 23
    assert p["effect"]["ci_low"] < true_end < p["effect"]["ci_high"]
    assert p["se_type"].startswith("GLS with AR(1) errors")
    assert not any("period(s) before" in w for w in p["warnings"])
    # the projected counterfactual is the pre-trend carried on
    last = p["series"][-1]
    assert last["fitted"] - last["counterfactual"] == pytest.approx(p["effect"]["estimate"])
    assert "Interrupted time series for Attendance" in impact.describe(p)


def _ar1_frame(seed: int, rho: float, n_pre=24, n_post=12) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    n = n_pre + n_post
    e = np.zeros(n)
    e[0] = rng.normal(0, 0.6 / np.sqrt(1 - rho**2))
    for i in range(1, n):
        e[i] = rho * e[i - 1] + rng.normal(0, 0.6)
    k = np.arange(n, dtype=float)
    frame = pd.DataFrame({"t": k, "y": 82 + 0.05 * k + 2.5 * (k >= n_pre) + e})
    frame.attrs["at"] = float(n_pre)
    return frame


def test_its_interval_keeps_near_nominal_coverage_under_autocorrelation():
    # Newey–West errors covered the true step only ~75% of the time here; AR(1) GLS stays near 90%.
    hits = sum(
        (r := impact._its(_ar1_frame(seed, 0.6), []))["level_change"]["ci_low"] < 2.5 < r["level_change"]["ci_high"]
        for seed in range(200)
    )
    assert hits / 200 >= 0.85
    warnings: list[str] = []
    impact._its(_ar1_frame(1, 0.8), warnings)
    assert any("autocorrelated" in w for w in warnings)


def test_its_short_series_warns_and_too_short_refuses(project):
    p = impact.estimate("Attendance", "short", time="month", at="2022-05-01", column="attendance_rate",
                        root=project)
    assert any("only 4 period(s) before" in w for w in p["warnings"])
    with pytest.raises(impact.ImpactError, match="at least 3 periods"):
        impact.estimate("Attendance", "short", time="month", at="2022-07-01", column="attendance_rate",
                        root=project)


def test_did_recovers_effect_and_clusters(project):
    p = impact.estimate("Attendance", "panel", time="year", at=2021, group="school",
                        treated=[f"s{i:02d}" for i in range(15)], root=project)
    assert p["method"] == "did"
    assert p["effect"]["ci_low"] < 3.0 < p["effect"]["ci_high"]
    assert p["se_type"].startswith("cluster-robust") and p["groups"] == 30
    assert p["pre_trend_difference"]["testable"] and p["pre_trend_difference"]["p"] > 0.1
    assert not p["warnings"]


def test_did_two_arms_and_diverging_pre_trends_warn(project):
    p = impact.estimate("Attendance", "diverging", time="year", at=2021, group="arm", treated=["mentoring"],
                        root=project)
    assert any("too few to cluster" in w for w in p["warnings"])
    assert any("trends already differ" in w for w in p["warnings"])


def test_refusals(project):
    with pytest.raises(impact.ImpactError, match="no column for Attendance"):
        impact.estimate("Attendance", "monthly", time="month", at="2024-01-01", root=project)
    with pytest.raises(impact.ImpactError, match="--treated"):
        impact.estimate("Attendance", "panel", time="year", at=2021, group="arm", root=project)
    with pytest.raises(impact.ImpactError, match="no row's group"):
        impact.estimate("Attendance", "panel", time="year", at=2021, group="arm", treated=["nope"], root=project)
    with pytest.raises(impact.ImpactError, match="isn't a date"):
        impact.estimate("Attendance", "monthly", time="month", at="soon", column="attendance_rate", root=project)
    node_ops.add_node("Weather", kind="variable", root=project)
    with pytest.raises(impact.ImpactError, match="no theory-of-change level"):
        impact.estimate("Weather", "panel", time="year", at=2021, root=project)


def test_record(project):
    from latris.operations.analysis_results import report_results

    p = impact.estimate("Attendance", "panel", time="year", at=2021, group="arm", treated=["mentoring"],
                        root=project)
    sha, run_id = impact.record(p, root=project)
    assert sha and run_id
    assert any(r.run.result_kind == "toc-impact" for r in report_results(root=project))


def test_build_spec_report_share_link_cli_and_route(project):
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.exporters.markdown import render
    from latris.operations.formalisms import for_analysis
    from latris.operations.interpret import extract_claims
    from latris.operations.share_link import export_spec
    from latris.repo.layout import ProjectPaths
    from latris.schema.build_spec import make_analysis

    a = make_analysis(kind="toc_impact", outcome="Attendance", dataset="monthly", time="month", at="2024-01-01",
                     columns={"Attendance": "attendance_rate"})
    assert for_analysis("toc_impact").run(a, project)
    md = render(ProjectPaths(project), model_type="theory_of_change", ai=False)
    assert "Theory of change: impact estimate" in md and "Step at the start" in md
    assert "Impact estimation: interrupted time series" in md  # foundations
    answer = extract_claims("answer_to_question", "theory_of_change", root=project)
    assert any(c.startswith("Interrupted time series for Attendance") for c in answer)
    _, spec = export_spec(model_type="theory_of_change", root=project)
    assert not [x for x in spec.analyses if x.kind == "toc_impact"]  # reads a dataset: carried instead
    (carried,) = [c for c in spec.carried_results if c.kind == "toc-impact"]
    assert carried.datasets[0]["name"] == "monthly" and "Interrupted time series" in carried.summary

    r = CliRunner().invoke(app, ["toc", "impact", "Attendance", "--dataset", "diverging", "--time", "year",
                                 "--at", "2021", "--group", "arm", "--treated", "mentoring", "--no-record"])
    assert r.exit_code == 0, r.output
    assert "Difference-in-differences" in r.output and "caution" in r.output



# ── Count outcomes, impact models and seasonality (Bernal, Cummins & Gasparrini 2017) ─────────────────────────

RATE_RATIO = 0.85  # true step in the rate at the start


def _counts(seed=7, overdispersed=False, seasonal=False, n_pre=36, n_post=24) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    k = np.arange(n_pre + n_post)
    population = 100_000 + 150 * k + rng.normal(0, 300, len(k))
    season = 0.15 * np.sin(2 * np.pi * k / 12) if seasonal else 0.0
    rate = np.exp(np.log(0.004) + 0.002 * k + np.log(RATE_RATIO) * (k >= n_pre) + season)
    mu = rate * population
    counts = rng.negative_binomial(5, 5 / (5 + mu)) if overdispersed else rng.poisson(mu)
    return pd.DataFrame({"month": k + 1, "admissions": counts, "population": population.round(1)})


@pytest.fixture
def counts(project, tmp_path):
    for name, df in (("counts", _counts()), ("noisy", _counts(overdispersed=True)),
                     ("seasonal", _counts(seasonal=True))):
        csv = tmp_path / f"{name}.csv"
        df.to_csv(csv, index=False)
        upload_dataset(csv, name=name, root=project)
    return project


def _its(root, dataset, **kw):
    return impact.estimate("Attendance", dataset, time="month", at=37, column="admissions", root=root, **kw)


def test_poisson_recovers_rate_ratio_with_offset(counts):
    p = _its(counts, "counts", family="poisson", offset="population", impact_model="level")
    assert p["scale"] == "ratio" and p["family"] == "poisson" and p["offset"] == "population"
    assert p["effect"]["ci_low"] < RATE_RATIO < p["effect"]["ci_high"]
    # With a step only, the effect is the step. The two are worked out separately, and on macOS the
    # p-values part in the fifteenth figure.
    assert p["effect"] == pytest.approx(p["level_change"])
    assert p["slope_change"] is None and p["pre_trend"]["ci_low"] < math.exp(0.002) < p["pre_trend"]["ci_high"]
    assert not any("vary more" in w for w in p["warnings"])
    assert p["se_type"] == "Poisson maximum likelihood"
    assert p["relative"] == pytest.approx(p["effect"]["estimate"] - 1)
    last = p["series"][-1]  # the counterfactual is the fitted count without the step
    assert last["fitted"] / last["counterfactual"] == pytest.approx(p["effect"]["estimate"])
    assert "a rate ratio of" in impact.describe(p) and "Poisson with offset population" in impact.describe(p)
    assert [name for name, _ in impact.its_rows(p)] == [
        "Trend before (ratio per period)", "Step at the start (ratio)", "Effect by the last period (rate ratio)"]
    assert any("log of the rate" in a for a in p["assumptions"])
    assert any("a step at the start, with no change of slope" in a for a in p["assumptions"])


def test_overdispersion_warns_and_quasi_poisson_widens(counts):
    plain = _its(counts, "noisy", family="poisson", offset="population", impact_model="level")
    quasi = _its(counts, "noisy", family="quasi_poisson", offset="population", impact_model="level")
    assert any("vary more than a Poisson model allows" in w for w in plain["warnings"])
    assert not any("vary more" in w for w in quasi["warnings"])
    assert quasi["effect"]["estimate"] == pytest.approx(plain["effect"]["estimate"])
    d = quasi["fit"]["dispersion"]
    assert d > 1.5 and quasi["effect"]["se"] == pytest.approx(plain["effect"]["se"] * math.sqrt(d))
    assert quasi["effect"]["ci_low"] < RATE_RATIO < quasi["effect"]["ci_high"]
    assert "quasi-Poisson" in quasi["se_type"]


def test_seasonal_terms_absorb_seasonality(counts):
    without = _its(counts, "seasonal", family="quasi_poisson", offset="population", impact_model="level")
    with_ = _its(counts, "seasonal", family="quasi_poisson", offset="population", impact_model="level",
                 seasons=1, period=12)
    assert with_["fit"]["dispersion"] < without["fit"]["dispersion"]
    assert with_["effect"]["ci_low"] < RATE_RATIO < with_["effect"]["ci_high"]
    assert any("1 sine-cosine pair(s) over a period of 12" in a for a in with_["assumptions"])
    assert any("no seasonal terms" in a for a in without["assumptions"])
    # The counterfactual keeps the seasons: only the intervention's terms are removed.
    s = with_["series"]
    assert all(r["fitted"] == pytest.approx(r["counterfactual"]) for r in s if not r["post"])


def test_linear_impact_models_and_seasons(project):
    level = impact.estimate("Attendance", "monthly", time="month", at="2024-01-01", column="attendance_rate",
                            impact_model="level", root=project)
    slope = impact.estimate("Attendance", "monthly", time="month", at="2024-01-01", column="attendance_rate",
                            impact_model="slope", root=project)
    assert level["slope_change"] is None and level["effect"]["estimate"] == pytest.approx(
        level["level_change"]["estimate"])
    assert slope["level_change"] is None
    assert slope["effect"]["estimate"] == pytest.approx(slope["slope_change"]["estimate"] * 23)
    assert level["scale"] == "difference" and "Step at the start" in dict(impact.its_rows(level))
    seasonal = impact.estimate("Attendance", "monthly", time="month", at="2024-01-01", column="attendance_rate",
                               seasons=2, period=12, root=project)
    assert seasonal["seasons"] == 2 and seasonal["se_type"].startswith("GLS with AR(1) errors")


def test_default_is_unchanged(project):
    p = impact.estimate("Attendance", "monthly", time="month", at="2024-01-01", column="attendance_rate",
                        root=project)
    assert (p["family"], p["impact_model"], p["seasons"], p["offset"]) == ("linear", "level_and_slope", 0, None)
    assert p["level_change"] and p["slope_change"] and p["scale"] == "difference"
    assert p["assumptions"][:3] == list(impact.ITS_ASSUMPTIONS[:3])


def test_count_and_season_refusals(counts):
    for kw, match in (
        ({"family": "negative_binomial"}, "family"),
        ({"impact_model": "lagged"}, "impact model"),
        ({"offset": "population"}, "an offset is for a count model"),
        ({"family": "poisson", "offset": "nope"}, "no column 'nope'"),
        ({"family": "poisson", "offset": "month", "seasons": 1}, "seasonal terms need a period"),
        ({"seasons": 7, "period": 12}, "no more than period / 2"),
    ):
        with pytest.raises(impact.ImpactError, match=match):
            _its(counts, "counts", **kw)
    with pytest.raises(impact.ImpactError, match="linear model only"):
        impact.estimate("Attendance", "panel", time="year", at=2021, group="arm", treated=["mentoring"],
                        family="poisson", root=counts)
    bad = _counts()
    bad.loc[3, "population"] = 0
    bad.loc[5, "admissions"] = -1
    csv = counts / "bad.csv"
    bad.to_csv(csv, index=False)
    upload_dataset(csv, name="bad", root=counts)
    with pytest.raises(impact.ImpactError, match="positive numbers"):
        _its(counts, "bad", family="poisson", offset="population")
    with pytest.raises(impact.ImpactError, match="negative values"):
        _its(counts, "bad", family="poisson")


def test_count_models_record_as_their_own_analysis(counts):
    from latris.operations.analysis_results import report_results

    impact.record(_its(counts, "counts"), root=counts)
    impact.record(_its(counts, "counts", family="poisson", offset="population"), root=counts)
    impact.record(_its(counts, "counts", family="poisson", offset="population"), root=counts)  # a rerun replaces
    shown = [r for r in report_results(root=counts) if r.run.result_kind == "toc-impact"]
    assert len(shown) == 2
    keys = sorted(r.run.analysis_key for r in shown)
    assert keys[0].endswith("|its")  # the default model keeps the key it always had
    assert '"family": "poisson"' in keys[1]


def test_count_model_spec_report_and_cli(counts):
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.exporters.markdown import render
    from latris.operations.formalisms import for_analysis
    from latris.repo.layout import ProjectPaths
    from latris.schema.build_spec import make_analysis

    a = make_analysis(kind="toc_impact", outcome="Attendance", dataset="seasonal", time="month", at=37,
                      columns={"Attendance": "admissions"}, family="quasi_poisson", offset="population",
                      impact_model="level", seasons=1, period=12)
    assert for_analysis("toc_impact").run(a, counts)
    md = render(ProjectPaths(counts), model_type="theory_of_change", ai=False)
    assert "Step at the start (ratio)" in md and "rate ratio" in md and "expected count" in md
    (run,) = [r for r in __import__("latris.operations.analysis_results", fromlist=["x"]).report_results(
        root=counts) if r.run.result_kind == "toc-impact"]
    back = for_analysis("toc_impact").definition(run.payload)
    assert (back.family, back.offset, back.impact_model, back.seasons, back.period) == (
        "quasi_poisson", "population", "level", 1, 12)
    assert make_analysis(kind="toc_impact", outcome="A", dataset="d", time="t", at=1).family is None
    with pytest.raises(ValueError):
        make_analysis(kind="toc_impact", outcome="A", dataset="d", time="t", at=1, family="gamma")

    r = CliRunner().invoke(app, ["toc", "impact", "Attendance", "--dataset", "noisy", "--time", "month",
                                 "--at", "37", "--column", "admissions", "--family", "poisson", "--offset",
                                 "population", "--impact-model", "level", "--no-record"])
    assert r.exit_code == 0, r.output
    assert "rate ratio" in r.output and "Step at the start (ratio)" in r.output and "vary more" in r.output
    assert "Change of slope" not in r.output


def test_quasi_poisson_keeps_coverage_where_poisson_loses_it():
    def frame(seed: int) -> pd.DataFrame:
        d = _counts(seed, overdispersed=True)
        f = pd.DataFrame({"t": d["month"].astype(float), "y": d["admissions"].astype(float),
                          "off": d["population"]})
        f.attrs["at"] = 37.0
        return f

    def covered(family: str) -> float:
        hits = 0
        for seed in range(200):
            e = impact._its(frame(seed), [], family=family, impact_model="level")["effect"]
            hits += e["ci_low"] < RATE_RATIO < e["ci_high"]
        return hits / 200

    # The counts are negative binomial (variance grows with the mean squared, not in proportion, as quasi-Poisson
    # assumes), so quasi-Poisson falls a little short of 95%: 90.5% here. Plain Poisson covers 18.5%.
    assert covered("quasi_poisson") >= 0.88
    assert covered("poisson") < 0.5


# ── Edge cases found in review (#109) ─────────────────────────────────────────────────────────────────────────


def test_a_start_after_the_last_period_is_refused_with_the_counts(counts):
    with pytest.raises(impact.ImpactError, match="there are 60 before and 0 after"):
        impact.estimate("Attendance", "counts", time="month", at=100, column="admissions", root=counts)
    with pytest.raises(impact.ImpactError, match="there are 0 before and 60 after"):
        impact.estimate("Attendance", "counts", time="month", at=-5, column="admissions", root=counts)


def test_all_zero_counts_are_refused_in_words(counts):
    zeros = _counts()
    zeros["admissions"] = 0
    csv = counts / "zeros.csv"
    zeros.to_csv(csv, index=False)
    upload_dataset(csv, name="zeros", root=counts)
    for family in ("poisson", "quasi_poisson"):
        with pytest.raises(impact.ImpactError, match="every count is zero"):
            _its(counts, "zeros", family=family)


def test_seasons_at_half_the_period_drop_the_sine_that_is_always_zero(counts):
    """Six pairs for monthly data: the sixth sine is sin(πk) = 0, so only its cosine is a term and the design
    keeps full rank."""
    six = _its(counts, "seasonal", family="poisson", offset="population", seasons=6, period=12)
    five = _its(counts, "seasonal", family="poisson", offset="population", seasons=5, period=12)
    assert all(math.isfinite(six["effect"][k]) for k in ("estimate", "se", "ci_low", "ci_high"))
    assert six["effect"]["estimate"] == pytest.approx(five["effect"]["estimate"], rel=0.05)
    assert six["effect"]["se"] == pytest.approx(five["effect"]["se"], rel=0.2)
    linear = impact.estimate("Attendance", "monthly", time="month", at="2024-01-01", seasons=1, period=2,
                             column="attendance_rate", root=counts)
    assert math.isfinite(linear["effect"]["se"]) and linear["effect"]["se"] < 5


def test_did_averages_rows_to_one_value_per_group_period(project, tmp_path):
    """Several rows per group per period (pupils in a school-year) are averaged first, as the docs say: the
    estimate and its standard error are those of the fit to the group-period means (#197)."""
    rng = np.random.default_rng(11)
    panel = _panel()
    pupils = panel.loc[panel.index.repeat(rng.integers(1, 8, len(panel)))].copy()  # 1 to 7 rows each, unbalanced
    pupils["Attendance"] += rng.normal(0, 2, len(pupils))
    means = pupils.groupby(["school", "arm", "year"], as_index=False)["Attendance"].mean()
    for name, df in (("pupils", pupils), ("means", means)):
        df.to_csv(tmp_path / f"{name}.csv", index=False)
        upload_dataset(tmp_path / f"{name}.csv", name=name, root=project)
    kw = {"time": "year", "at": 2021, "group": "school", "treated": [f"s{i:02d}" for i in range(15)],
          "root": project}
    rows, agg = impact.estimate("Attendance", "pupils", **kw), impact.estimate("Attendance", "means", **kw)
    for key in ("estimate", "se", "ci_low", "ci_high"):
        assert rows["effect"][key] == pytest.approx(agg["effect"][key], rel=1e-9)
    assert rows["means"] == pytest.approx(agg["means"])
    assert rows["group_periods"] == agg["group_periods"] == len(means) and rows["n"] == len(pupils)
    assert f"{len(pupils)} rows averaged to {len(means)} group-periods" in impact.describe(rows)
    assert "averaged" not in impact.describe(agg) and rows["warnings"] == agg["warnings"] == []
