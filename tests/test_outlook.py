"""The outlook must never see the future, and its explanation must add up to the forecast."""
import datetime as dt

import numpy as np
import pandas as pd

from pipeline import outlook


def test_season_waits_for_july_to_finish():
    assert outlook.season(dt.date(2027, 1, 1)) == (2026, 9)
    assert outlook.season(dt.date(2027, 7, 31)) == (2026, 9)
    assert outlook.season(dt.date(2027, 8, 3)) == (2027, 7)
    assert outlook.season(dt.date(2027, 9, 10)) == (2027, 8)
    assert outlook.season(dt.date(2027, 12, 1)) == (2027, 9)


def test_trend_uses_only_earlier_years():
    us = {str(y): 100 + 2 * (y - 1975) for y in range(1975, 2026)}
    y = pd.DataFrame({"fips": "17113", "year": range(2000, 2026), "y": [float(us[str(t)]) for t in range(2000, 2026)]})
    before = outlook.trend(y, us, [2020]).trend.iloc[0]
    assert np.isclose(before, us["2020"])                                   # a straight line is continued exactly
    y.loc[y.year >= 2020, "y"] = 0
    assert outlook.trend(y, {**us, **{str(t): 0 for t in range(2020, 2026)}}, [2020]).trend.iloc[0] == before


def test_past_mean_leaves_out_this_year_and_later():
    s = pd.Series([1., 2, 3, 4, 5, 100], index=pd.MultiIndex.from_product([["a"], range(6)]))
    m = outlook.past_mean(s)
    assert m.iloc[:5].isna().all() and m.iloc[5] == 3


def test_noaa_codes_become_fips():
    assert list(outlook.noaa_fips(pd.Series(["11113", "02013", "48045"]))) == ["17113", "04013", "56045"]


def test_explanation_adds_up_and_credits_the_right_driver():
    normal = {"heat": {"h": 0}, "rain": {"r": 0}, "drought": {"d": "d_usual"}, "ratings": {"g": 0}}
    rows = pd.DataFrame({"h": [2., 0], "r": [1., 0], "d": [300., 50], "d_usual": [100., 50], "g": [0., 5]})

    def model(x):
        return (-3 * x.h + x.r - 0.01 * x.d + x.h * x.r + 0.5 * x.g + 4).to_numpy()
    why = outlook.explain(model, rows, normal)
    assert np.allclose(why.sum(axis=1), model(rows))
    assert np.allclose(why.loc[0, ["place", "heat", "rain", "drought", "ratings"]].astype(float), [3, -5, 2, -2, 0])   # the shared part is split
    assert np.allclose(why.loc[1, ["heat", "rain", "drought", "ratings"]].astype(float), [0, 0, 0, 2.5])
