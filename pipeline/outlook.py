"""Yield outlook by county, and what is driving it. Evidence: research/RESULTS.md and research/outlook_backtest.py.

Predicts how far each county's yield will land from its own trend, from weather, drought, state crop ratings and soil.
The forecast is the mean of a ridge model and boosted trees, trained on every season since 2000. Features compare a
season with the county's own earlier seasons, so nothing later than the forecast date is used.

The explanation is exact: for each county the model is rerun with heat, rain, drought and crop ratings set to normal in
every combination, and each source gets its average effect (Shapley values). They add up to forecast minus trend.
"""
import argparse
import calendar
import datetime as dt
import io
import itertools
import json
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from . import geo, reference, sources

log = logging.getLogger("outlook")
REF = geo.ROOT / "reference"
MODEL = REF / "model"                                   # weather, drought, conditions and water by county and year
SKILL = geo.ROOT / "data/reference/outlook_skill.json"  # how each month's forecast did in past seasons
FIRST_SEASON = 2000
NOAA_TO_FIPS = ("01 04 05 06 08 09 10 12 13 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 "
                "41 42 44 45 46 47 48 49 50 51 53 54 55 56").split()     # NOAA numbers the lower 48 alphabetically
DRIVERS = ["heat", "rain", "drought", "ratings"]
KEYS = {"weather": ["fips", "year", "month"], "drought": ["fips", "year", "month"],
        "conditions": ["state_fips_code", "year", "week_ending", "crop"]}


# ---- Inputs --------------------------------------------------------------------------------------

def read(name: str) -> pd.DataFrame:
    return pd.read_csv(MODEL / f"{name}.csv.gz", dtype={"fips": str, "state_fips_code": str})


def noaa_fips(code: pd.Series) -> pd.Series:
    state = code.str[:2].astype(int)
    return state.map(lambda k: NOAA_TO_FIPS[k - 1] if k <= 48 else None) + code.str[2:]


def month_weather(year: int, month: int) -> pd.DataFrame:
    """Heat above 29 C, growing degree days, rain (mm) and dry days by county, from NOAA's daily grids."""
    got = {}
    for var in ("tmax", "tmin", "prcp"):
        for kind in ("scaled", "prelim"):
            r = requests.get(f"https://www.ncei.noaa.gov/data/nclimgrid-daily/access/averages/{year}/{var}-{year}{month:02d}-cty-{kind}.csv", timeout=120)
            if r.ok:
                break
        r.raise_for_status()
        t = pd.read_csv(io.StringIO(r.text), header=None, dtype={1: str}).set_index(1)
        v = t.iloc[:, 5:36].apply(pd.to_numeric, errors="coerce")
        got[var] = v.where(v > -900)
    hi, lo, rain = (got[k].reindex(got["tmax"].index).to_numpy() for k in ("tmax", "tmin", "prcp"))
    wave = np.sin(np.linspace(-np.pi / 2, np.pi / 2, 25))[:, None, None]      # the usual sine curve from low to high
    curve = (hi + lo) / 2 + (hi - lo) / 2 * wave
    df = pd.DataFrame({"fips": noaa_fips(got["tmax"].index.to_series().str.zfill(5)).values, "year": year, "month": month,
                       "hot": np.nansum(np.clip(curve - 29, 0, None).mean(0), 1),
                       "gdd": np.nansum(np.clip(np.minimum(curve, 29) - 10, 0, None).mean(0), 1),
                       "rain": np.nansum(rain, 1), "dry_days": np.nansum(rain < 1, 1), "days": (~np.isnan(hi)).sum(1)})
    return df.dropna(subset=["fips"]).round(2)


def month_drought(year: int, month: int, states: list) -> pd.DataFrame:
    """Drought Severity and Coverage Index in the week of the 15th."""
    def one(st):
        r = sources._get("https://usdmdataservices.unl.edu/api/CountyStatistics/GetDSCI",
                         {"aoi": st, "startdate": f"{month}/12/{year}", "enddate": f"{month}/18/{year}", "statisticsType": 1},
                         headers={"Accept": "application/json"})
        t = pd.DataFrame(r.json()).rename(columns=str.lower)
        return pd.DataFrame({"fips": t["fips"].astype(str).str.zfill(5), "year": year, "month": month,
                             "dsci": pd.to_numeric(t["dsci"])}).drop_duplicates("fips")
    with ThreadPoolExecutor(4) as ex:
        return pd.concat(ex.map(one, states))


def year_conditions(year: int) -> pd.DataFrame:
    rows = []
    for crop, name in (("corn", "CORN"), ("soybean", "SOYBEANS")):
        df = reference.nass(commodity_desc=name, statisticcat_desc="CONDITION", agg_level_desc="STATE", year=year)
        df = df[df["unit_desc"].isin(["PCT GOOD", "PCT EXCELLENT"])]
        rows.append(df.groupby(["state_fips_code", "year", "week_ending"])["value"].sum().reset_index().assign(crop=crop))
    return pd.concat(rows)


def seed(study: Path):
    """Start reference/model from the yield test's data."""
    MODEL.mkdir(parents=True, exist_ok=True)
    w = pd.read_csv(study / "weather.csv.gz", dtype={"fips": str})
    w["fips"] = noaa_fips(w["fips"])
    w.dropna(subset=["fips"]).to_csv(MODEL / "weather.csv.gz", index=False)
    for name in ("drought", "conditions", "water"):
        pd.read_csv(study / f"{name}.csv.gz", dtype=str).to_csv(MODEL / f"{name}.csv.gz", index=False)


def season(today: dt.date):
    """(crop year, last complete month that counts). July data is complete in August; nothing after September matters."""
    return (today.year, min(today.month - 1, 9)) if today.month >= 8 else (today.year - 1, 9)


def refresh(year: int, cut: int):
    """Replace the season's rows with the latest published ones."""
    farm = json.loads((geo.ROOT / "data/reference/assumptions.json").read_text())["states"]
    states = [s for s in sources.STATES if reference.ABBR[s] in farm]
    new = {"weather": pd.concat([month_weather(year, m) for m in range(4, cut + 1)]),
           "drought": pd.concat([month_drought(year, m, states) for m in range(6, min(cut, 8) + 1)]),
           "conditions": year_conditions(year)}
    last = new["weather"].query("month == @cut")["days"].median()
    if last < calendar.monthrange(year, cut)[1]:
        raise RuntimeError(f"weather for {year}-{cut:02d} covers only {last:.0f} days so far")
    for name, rows in new.items():
        old = read(name)
        pd.concat([old[old["year"] != year], rows]).drop_duplicates(KEYS[name], keep="last").to_csv(MODEL / f"{name}.csv.gz", index=False)


# ---- Features ------------------------------------------------------------------------------------

def load_yields(crop: str) -> pd.DataFrame:
    rows = [(f, int(y), v) for p in (REF / "history").glob("[0-9][0-9].json")
            for f, c in json.loads(p.read_text()).items() for y, v in c.get(crop, {}).items()]
    return pd.DataFrame(rows, columns=["fips", "year", "y"])


def trend(y: pd.DataFrame, us: dict, years) -> pd.DataFrame:
    """Expected yield from earlier years only: the county's last 10 (at least 5 published) plus the US trend."""
    nat = pd.Series({int(k): v for k, v in us.items()})
    wide, out = y.pivot(index="fips", columns="year", values="y"), []
    for t in years:
        past = nat[(nat.index < t) & (nat.index >= t - 25)]
        slope = np.polyfit(past.index, past.values, 1)[0]
        w = wide.reindex(columns=range(t - 10, t))
        n = w.notna().sum(axis=1)
        middle = (w.notna() * np.arange(t - 10, t)).sum(axis=1) / n
        e = (w.mean(axis=1) + slope * (t - middle))[n >= 5]
        out.append(pd.DataFrame({"fips": e.index, "year": t, "trend": e.values}))
    return pd.concat(out)


def past_mean(s: pd.Series, least: int = 5) -> pd.Series:
    """Mean of earlier seasons for the same place. Index is (place, year)."""
    return s.sort_index().groupby(level=0).transform(lambda v: v.shift().expanding(least).mean())


def table(crop: str, cut: int, last: int) -> tuple[pd.DataFrame, dict]:
    """One row per county and season. Returns it with {driver: {column: its normal, a column name or 0}}."""
    us = json.loads((REF / "history/us.json").read_text())["yield"][crop]
    y = load_yields(crop)
    p = trend(y, us, range(FIRST_SEASON, last + 1)).merge(y, how="left")
    p["gap"] = (p["y"] / p["trend"] - 1) * 100
    p["st"] = p["fips"].str[:2]
    normal = {d: {} for d in DRIVERS}

    w = read("weather").query("month <= @cut").pivot_table(index=["fips", "year"], columns="month", values=["hot", "gdd", "rain", "dry_days"])
    w.columns = [f"{a}{b}" for a, b in w.columns]
    usual = w.apply(past_mean)
    gaps = w - usual
    for c in [c for c in gaps if c.startswith("rain")]:
        gaps[c + "_wet"] = gaps[c].clip(lower=0) ** 2    # too much rain hurts as well
    for c in gaps:
        normal["rain" if c.startswith(("rain", "dry")) else "heat"][c] = 0
    summer = [m for m in range(6, cut + 1)]
    climate = pd.concat([usual[[f"{v}{m}" for m in summer]].add_suffix("_usual") for v in ("hot", "rain")], axis=1)
    told = pd.DataFrame({"hot_now": w[[f"hot{m}" for m in summer]].sum(axis=1), "hot_usual": usual[[f"hot{m}" for m in summer]].sum(axis=1, min_count=1),
                         "rain_now": w[[f"rain{m}" for m in summer]].sum(axis=1), "rain_usual": usual[[f"rain{m}" for m in summer]].sum(axis=1, min_count=1)})

    d = read("drought").query("month <= @cut").pivot_table(index=["fips", "year"], columns="month", values="dsci").add_prefix("drought")
    du = d.apply(past_mean).add_suffix("_usual")
    normal["drought"] = {c: c + "_usual" for c in d}

    g = read("conditions").query("crop == @crop")
    g = g[g["week_ending"].str[5:] <= f"{cut:02d}-31"].sort_values("week_ending").groupby(["state_fips_code", "year"])["value"].last()
    g = pd.DataFrame({"rating": g, "rating_usual": past_mean(g)})
    g["rating_gap"] = g["rating"] - g["rating_usual"]
    normal["ratings"] = {"rating": "rating_usual", "rating_gap": 0}

    s = pd.read_csv(REF / "soil.csv", dtype={"fips": str}).set_index("fips")[[crop, "prime"]].rename(columns={crop: "nccpi"})
    s = s.join(read("water").groupby("fips")["aws"].mean())
    for t in (gaps, climate.add_suffix("_c"), told, d, du):
        p = p.join(t, on=["fips", "year"])
    p = p.merge(g.reset_index().rename(columns={"state_fips_code": "st"}), on=["st", "year"], how="left").join(s, on="fips")
    fixed = list(s.columns) + [c + "_c" for c in climate]
    use = [c for v in normal.values() for c in v] + fixed
    need = use + [c for v in normal.values() for c in v.values() if c]
    p = p.dropna(subset=need).reset_index(drop=True)
    p.attrs["use"] = use
    return p, normal


# ---- Model ---------------------------------------------------------------------------------------

def fit(train: pd.DataFrame, use: list):
    """Mean of ridge and boosted trees. The ridge penalty is the one that did best on held-out training seasons."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    def ridge(t, alpha):
        return make_pipeline(StandardScaler(), Ridge(alpha)).fit(t[use], t["gap"])

    def miss(alpha):
        return sum(((ridge(train[train.year != t], alpha).predict(h[use]) - h["gap"]) ** 2).sum() for t, h in train.groupby("year"))

    a = ridge(train, min((10, 100, 1000, 10000), key=miss))
    b = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=50,
                                      l2_regularization=1.0, random_state=0).fit(train[use], train["gap"])
    return lambda x: (a.predict(x[use]) + b.predict(x[use])) / 2


def explain(model, rows: pd.DataFrame, normal: dict) -> pd.DataFrame:
    """Percent of trend added by each driver, and by the county itself in a normal season ("place")."""
    value = {}
    for k in range(len(DRIVERS) + 1):
        for on in itertools.combinations(DRIVERS, k):
            x = rows.copy()
            for d in DRIVERS:
                if d not in on:
                    for col, usual in normal[d].items():
                        x[col] = rows[usual] if usual else 0.0
            value[frozenset(on)] = model(x)
    n, out = len(DRIVERS), {"place": value[frozenset()]}
    for d in DRIVERS:
        others = [o for o in DRIVERS if o != d]
        out[d] = sum(math.factorial(k) * math.factorial(n - k - 1) / math.factorial(n) * (value[frozenset(c) | {d}] - value[frozenset(c)])
                     for k in range(n) for c in itertools.combinations(others, k))
    return pd.DataFrame(out, index=rows.index)


def outlook(today: dt.date, built: dict | None = None):
    """Write reference/outlook.json, or return None when it is already current."""
    year, cut = season(today)
    skill, path = json.loads(SKILL.read_text()), REF / "outlook.json"
    through = f"{year}-{cut:02d}-{calendar.monthrange(year, cut)[1]}"
    version = [through, (built or {}).get("history"), skill["version"]]
    if path.exists() and json.loads(path.read_text()).get("version") == version:
        return None
    refresh(year, cut)
    out, notes = {"version": version, "year": year, "through": through, "test": skill["test"], "crops": {}}, []
    for crop in ("corn", "soybean"):
        past = skill["crops"][crop][str(cut)]
        if not past["works"]:
            continue
        p, normal = table(crop, cut, year)
        use = p.attrs["use"]
        now = p[p.year == year].reset_index(drop=True)
        model = fit(p[(p.year < year) & p.gap.notna()], use)
        why = explain(model, now, normal)
        pct = why.sum(axis=1)
        assert np.allclose(pct, model(now), atol=1e-6)
        k = now["trend"] / 100
        t = pd.DataFrame({"trend": now.trend, "forecast": now.trend + pct * k, "low": now.trend + (pct + past["low"]) * k,
                          "high": now.trend + (pct + past["high"]) * k, **{c: why[c] * k for c in why},
                          "hot": now.hot_now, "hot_usual": now.hot_usual, "rain_in": now.rain_now / 25.4, "rain_usual": now.rain_usual / 25.4,
                          "dsci": now[f"drought{min(cut, 8)}"], "dsci_usual": now[f"drought{min(cut, 8)}_usual"],
                          "rating": now.rating, "rating_usual": now.rating_usual}).round(1)
        out["crops"][crop] = {"columns": list(t.columns), "counties": dict(zip(now.fips, t.values.tolist())), "past": past}
        notes.append(f"{crop} {len(t)} counties, mean {pct.mean():+.1f}% vs trend, drivers {why.mean().round(1).to_dict()}")
    path.write_text(json.dumps(out, separators=(",", ":"), allow_nan=False))
    return f"{through}: " + "; ".join(notes)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=Path, help="folder with the yield test's data")
    args = ap.parse_args()
    if args.seed:
        seed(args.seed)
        print("model inputs ready:", sorted(p.name for p in MODEL.iterdir()))
