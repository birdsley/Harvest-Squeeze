"""The outlook must never see the future, and its explanation must add up to the forecast."""
import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

from pipeline import outlook


def test_season_waits_for_july_to_finish():
    assert outlook.season(dt.date(2027, 1, 1)) == (2026, 9)
    assert outlook.season(dt.date(2027, 7, 31)) == (2026, 9)
    assert outlook.season(dt.date(2027, 8, 3)) == (2027, 7)
    assert outlook.season(dt.date(2027, 9, 10)) == (2027, 8)
    assert outlook.season(dt.date(2027, 12, 1)) == (2027, 9)


def test_trend_uses_only_earlier_years():
    us = pd.Series({y: 100.0 + 2 * (y - 1975) for y in range(1975, 2026)})
    y = pd.DataFrame({"fips": "17113", "year": range(2000, 2026), "y": [us[t] for t in range(2000, 2026)]})
    before = outlook.trend(y, us, [2020]).trend.iloc[0]
    assert np.isclose(before, us[2020])                                     # a straight line is continued exactly
    y.loc[y.year >= 2020, "y"] = 0
    us[us.index >= 2020] = 0
    assert outlook.trend(y, us, [2020]).trend.iloc[0] == before


def test_past_mean_leaves_out_this_year_and_later():
    s = pd.Series([1., 2, 3, 4, 5, 100], index=pd.MultiIndex.from_product([["a"], range(6)]))
    m = outlook.past_mean(s)
    assert m.iloc[:5].isna().all() and m.iloc[5] == 3


def test_noaa_codes_become_fips():
    assert list(outlook.noaa_fips(pd.Series(["11113", "02013", "48045"]))) == ["17113", "04013", "56045"]


def test_explanation_adds_up_and_credits_the_right_driver():
    normal = {"heat": {"h": 0}, "rain": {"r": 0}, "drought": {"d": "d_usual"}, "ratings": {"g": 0}, "usda": {"u": 0}}
    rows = pd.DataFrame({"h": [2., 0], "r": [1., 0], "d": [300., 50], "d_usual": [100., 50], "g": [0., 5], "u": [0., 0]})

    def model(x):
        return (-3 * x.h + x.r - 0.01 * x.d + x.h * x.r + 0.5 * x.g + 4).to_numpy()
    why = outlook.explain(model, rows, normal)
    assert np.allclose(why.sum(axis=1), model(rows))
    assert np.allclose(why.loc[0, ["place", "heat", "rain", "drought", "ratings"]].astype(float), [3, -5, 2, -2, 0])   # the shared part is split
    assert np.allclose(why.loc[1, ["heat", "rain", "drought", "ratings"]].astype(float), [0, 0, 0, 2.5])


def rows(crop, cut, n=6):
    """Made-up ingredients with every column features() reads."""
    rng = np.random.default_rng(0)
    cols = [f"{v}{m}" for v in ("hot", "gdd", "rain", "dry_days") for m in range(4, cut + 1)] + [f"{v}{m}_usual" for v in ("hot", "rain") for m in range(6, cut + 1)]
    cols += [f"drought{m}{s}" for m in range(6, min(cut, 8) + 1) for s in ("", "_usual")] + ["rating", "rating_usual", "bad_gap", "turn_gap", "dry_soil_gap", "dry_soil_mean", "nccpi", "prime", "aws", "irr", "usda"]
    return pd.DataFrame(rng.uniform(0, 10, (n, len(cols))), columns=cols)


def test_saved_models_match_the_code_and_their_card():
    """Every month the site may show has a saved model whose inputs are exactly what features() builds."""
    pytest.importorskip("sklearn")
    card, skill = json.loads((outlook.SAVED / "models.json").read_text()), json.loads(outlook.SKILL.read_text())
    assert card["version"] == skill["version"]
    for crop in outlook.CROPS:
        for cut in (7, 8, 9):
            m, p = outlook.load_model(crop, cut), rows(crop, cut)
            assert m["features"] == list(outlook.features(p, crop, cut, m["constants"])) and len(m["features"]) == card["models"][f"{crop}_{cut:02d}"]["features"]
            assert len(m["ridge"]["coef"]) == len(m["features"]) and np.isfinite(outlook.predict(m, p)).all()
            why = outlook.explain(lambda x: outlook.predict(m, x), p, outlook.normal(cut))
            assert np.allclose(why.sum(axis=1), outlook.predict(m, p))


def test_a_normal_season_switches_off_the_interactions():
    p = rows("corn", 8)
    for cols in outlook.normal(8).values():
        for c, usual in cols.items():
            p[c] = p[usual] if usual else 0.0
    x = outlook.features(p, "corn", 8, {"aws_mean": 1.0, "aws_sd": 2.0, "nccpi_mean": 0.5})
    assert (x[["irrigated_x_hot", "irrigated_x_rain", "soil_water_x_hot", "soil_water_x_rain", "nccpi_x_rain", "rating_gap", "usda"]] == 0).all().all()
