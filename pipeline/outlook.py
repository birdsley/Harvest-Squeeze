"""Yield outlook by county, and what is driving it. Evidence: research/RESULTS_2.md. Saved models: models/README.md.

Predicts how far each county's yield will land from its own trend, from weather, drought, crop ratings, irrigation, soil and
USDA's state forecast. The forecast is the mean of a ridge model and boosted trees, both trained once by train.py and loaded
from models/. Features compare a season with the county's own earlier seasons, so nothing later than the forecast date is used.

The explanation is exact: for each county the model is rerun with temperature, rain, drought, ratings and USDA's forecast set
to normal in every combination, and each source gets its average effect (Shapley values). They add up to forecast minus trend.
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
MODEL = REF / "model"                                   # model inputs by county or state and year, kept up to date by refresh()
SAVED = geo.ROOT / "models"                             # frozen models, one file per crop and month
SKILL = geo.ROOT / "data/reference/outlook_skill.json"  # how each month's forecast did in past seasons
NOAA_TO_FIPS = ("01 04 05 06 08 09 10 12 13 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 "
                "41 42 44 45 46 47 48 49 50 51 53 54 55 56").split()     # NOAA numbers the lower 48 alphabetically
DRIVERS = ["heat", "rain", "drought", "ratings", "usda"]
CROPS = {"corn": "CORN", "soybean": "SOYBEANS"}
SURVEY = {8: "AUG", 9: "SEP"}                           # USDA's newest state forecast when ours is made
TYPICAL_DROUGHT = 60
KEYS = {"weather": ["fips", "year", "month"], "drought": ["fips", "year", "month"], "ratings": ["crop", "st", "year", "week_ending"],
        "moisture": ["st", "year", "week_ending"], "state_yields": ["crop", "st", "year"]}


# ---- Inputs --------------------------------------------------------------------------------------

def read(name: str) -> pd.DataFrame:
    return pd.read_csv(MODEL / f"{name}.csv.gz", dtype={"fips": str, "st": str})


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


def weekly(d: pd.DataFrame, words: dict) -> pd.DataFrame:
    """Sum weekly state percentages into named columns: {"rating": ["PCT GOOD", ...]}."""
    d = d.assign(st=d["state_fips_code"].astype(str).str.zfill(2))
    d = d[d["week_ending"].astype(str).str.len() == 10]
    keys = ["st", "year", "week_ending"]
    full = d.groupby(keys)["value"].size().index
    return pd.DataFrame({k: d[d["unit_desc"].isin(v)].groupby(keys)["value"].sum().reindex(full, fill_value=0) for k, v in words.items()}).reset_index()


RATING = {"rating": ["PCT GOOD", "PCT EXCELLENT"], "bad": ["PCT POOR", "PCT VERY POOR"]}
DRY = {"dry_soil": ["PCT SHORT", "PCT VERY SHORT"]}


def year_ratings(year: int) -> pd.DataFrame:
    return pd.concat([weekly(reference.nass(commodity_desc=name, statisticcat_desc="CONDITION", agg_level_desc="STATE", year=year), RATING).assign(crop=crop)
                      for crop, name in CROPS.items()])


def year_moisture(year: int) -> pd.DataFrame:
    d = reference.nass(commodity_desc="SOIL", statisticcat_desc="MOISTURE", agg_level_desc="STATE", year=year)
    return weekly(d[d["short_desc"].str.contains("TOPSOIL") & ~d["short_desc"].str.contains("PREVIOUS|AVG")], DRY)


def tidy_yields(d: pd.DataFrame) -> pd.DataFrame:
    """Final yields and USDA's monthly forecasts, one row per crop, state (or US) and year."""
    d = d[d["unit_desc"].eq("BU / ACRE") & d["prodn_practice_desc"].eq("ALL PRODUCTION PRACTICES") & d["domain_desc"].eq("TOTAL")]
    d = d[d["crop"].eq("soybean") | d["util_practice_desc"].eq("GRAIN")]
    code = d["state_fips_code"].fillna("").astype(str).str.replace(".0", "", regex=False).str.zfill(2)
    d = d.assign(st=np.where(d["level"].eq("NATIONAL"), "US", code))
    d = d[~d["st"].isin(["98", "99", "00"])]
    when = d["reference_period_desc"].str.extract(r"YEAR - (\w{3}) FORECAST")[0]
    d["when"] = when.where(when.notna(), np.where(d["reference_period_desc"].eq("YEAR"), "FINAL", None))
    t = d.dropna(subset=["when"]).pivot_table(index=["crop", "st", "year"], columns="when", values="value", aggfunc="mean")
    return t.reindex(columns=["FINAL", "AUG", "SEP", "OCT", "NOV"]).reset_index()


def recent_state_yields(years: list) -> pd.DataFrame:
    return tidy_yields(pd.concat([reference.nass(commodity_desc=name, statisticcat_desc="YIELD", agg_level_desc=level, freq_desc="ANNUAL", year=years)
                                  .assign(crop=crop, level=level) for crop, name in CROPS.items() for level in ("STATE", "NATIONAL")]))


def seed(study: Path):
    """Start reference/model from the data pulled for research/PLAN_2.md. Drought and soil water are already there."""
    MODEL.mkdir(parents=True, exist_ok=True)
    raw = lambda name: pd.read_csv(study / f"{name}.csv.gz", dtype={"fips": str, "state_fips_code": str}, low_memory=False)
    save = lambda d, name: d.to_csv(MODEL / f"{name}.csv.gz", index=False)
    w = pd.read_parquet(study / "weather.parquet")
    w["month"] = w["dekad"] // 3 + 4
    w = w.astype({c: "float64" for c in ("hot", "gdd", "rain", "dry")}).rename(columns={"dry": "dry_days"})
    save(w.groupby(["fips", "year", "month"])[["hot", "gdd", "rain", "dry_days", "days"]].sum().round(1).reset_index(), "weather")
    r = raw("ratings")
    save(pd.concat([weekly(g, RATING).assign(crop=c) for c, g in r.groupby("crop")]), "ratings")
    save(weekly(raw("moisture"), DRY), "moisture")
    save(tidy_yields(raw("state_yields")), "state_yields")
    i = raw("irrigation").pivot_table(index=["crop", "fips", "year"], columns="prodn_practice_desc", values="value")
    save((i["IRRIGATED"].fillna(0) / i["ALL PRODUCTION PRACTICES"]).clip(0, 1).dropna().round(4).rename("share").reset_index(), "irrigation")
    save(raw("county_area").query("year >= 1995").rename(columns={"value": "acres"}), "acres")
    (MODEL / "conditions.csv.gz").unlink(missing_ok=True)                # replaced by ratings


def season(today: dt.date):
    """(crop year, last complete month that counts). July data is complete in August; nothing after September matters."""
    return (today.year, min(today.month - 1, 9)) if today.month >= 8 else (today.year - 1, 9)


def refresh(year: int, cut: int):
    """Replace the season's rows with the latest published ones."""
    farm = json.loads((geo.ROOT / "data/reference/assumptions.json").read_text())["states"]
    states = [s for s in sources.STATES if reference.ABBR[s] in farm]
    new = {"weather": pd.concat([month_weather(year, m) for m in range(4, cut + 1)]),
           "drought": pd.concat([month_drought(year, m, states) for m in range(6, min(cut, 8) + 1)]),
           "ratings": year_ratings(year), "moisture": year_moisture(year), "state_yields": recent_state_yields([year - 1, year])}
    last = new["weather"].query("month == @cut")["days"].median()
    if last < calendar.monthrange(year, cut)[1]:
        raise RuntimeError(f"weather for {year}-{cut:02d} covers only {last:.0f} days so far")
    if cut in SURVEY and new["state_yields"].query("year == @year")[SURVEY[cut]].notna().sum() < 20:
        raise RuntimeError(f"USDA's {SURVEY[cut]} forecasts for {year} are not out yet")
    for name, rows in new.items():
        old = read(name)
        pd.concat([old[~old["year"].isin(rows["year"].unique())], rows]).drop_duplicates(KEYS[name], keep="last").to_csv(MODEL / f"{name}.csv.gz", index=False)


# ---- Features ------------------------------------------------------------------------------------

def load_yields(crop: str) -> pd.DataFrame:
    rows = [(f, int(y), v) for p in (REF / "history").glob("[0-9][0-9].json")
            for f, c in json.loads(p.read_text()).items() for y, v in c.get(crop, {}).items()]
    return pd.DataFrame(rows, columns=["fips", "year", "y"])


def line(s: pd.Series, t: int):
    """Straight line through the 25 seasons before t, or None with fewer than 10."""
    p = s[(s.index < t) & (s.index >= t - 25)].dropna()
    return np.polyfit(p.index, p.values, 1) if len(p) >= 10 else None


def trend(y: pd.DataFrame, us: pd.Series, years) -> pd.DataFrame:
    """Expected yield from earlier years only: the county's last 10 (at least 5 published) plus the US trend."""
    wide, out = y.pivot(index="fips", columns="year", values="y"), []
    for t in years:
        slope = line(us, t)[0]
        w = wide.reindex(columns=range(t - 10, t))
        n = w.notna().sum(axis=1)
        middle = (w.notna() * np.arange(t - 10, t)).sum(axis=1) / n
        e = (w.mean(axis=1) + slope * (t - middle))[n >= 5]
        out.append(pd.DataFrame({"fips": e.index, "year": t, "trend": e.values}))
    return pd.concat(out)


def past_mean(s: pd.Series, least: int = 5) -> pd.Series:
    """Mean of earlier seasons for the same place. Index is (place, year)."""
    return s.sort_index().groupby(level=0).transform(lambda v: v.shift().expanding(least).mean())


def latest(d: pd.DataFrame, value: str, cut: int) -> pd.Series:
    """Last weekly reading by the end of the month, by state and year."""
    d = d[d["week_ending"].str[5:] <= f"{cut:02d}-31"].sort_values("week_ending")
    return d.groupby(["st", "year"])[value].last()


def table(crop: str, cut: int, last: int, first: int = 2005) -> pd.DataFrame:
    """One row per county and season with every ingredient of the features, known by the end of month `cut`."""
    final = read("state_yields").query("crop == @crop").set_index(["st", "year"])
    gap = lambda s: s - past_mean(s)
    y = load_yields(crop)
    p = trend(y, final.loc["US"]["FINAL"], range(first, last + 1)).merge(y, how="left")
    p["gap"], p["st"] = (p["y"] / p["trend"] - 1) * 100, p["fips"].str[:2]

    w = read("weather").query("month <= @cut").pivot_table(index=["fips", "year"], columns="month", values=["hot", "gdd", "rain", "dry_days"])
    w.columns = [f"{a}{b}" for a, b in w.columns]
    usual = w.apply(past_mean)
    summer = range(6, cut + 1)
    p = p.join(w - usual, on=["fips", "year"]).join(usual[[f"{v}{m}" for v in ("hot", "rain") for m in summer]].add_suffix("_usual"), on=["fips", "year"])

    d = read("drought").query("month <= @cut").pivot_table(index=["fips", "year"], columns="month", values="dsci").add_prefix("drought")
    p = p.join(d, on=["fips", "year"]).join(d.apply(past_mean).add_suffix("_usual"), on=["fips", "year"])
    for m in range(6, min(cut, 8) + 1):
        p[f"drought{m}"] = p[f"drought{m}"].fillna(TYPICAL_DROUGHT)
        p[f"drought{m}_usual"] = p[f"drought{m}_usual"].fillna(TYPICAL_DROUGHT)

    r, s = read("ratings").query("crop == @crop"), read("moisture")
    now = latest(r, "rating", cut)
    june_on = s[s["week_ending"].str[5:].between("06-01", f"{cut:02d}-31")]
    p = p.join(pd.DataFrame({"rating": now, "rating_usual": past_mean(now), "bad_gap": gap(latest(r, "bad", cut)), "turn_gap": gap(now - latest(r, "rating", 6))}), on=["st", "year"])
    p = p.join(pd.DataFrame({"dry_soil_gap": gap(latest(s, "dry_soil", cut)), "dry_soil_mean": gap(june_on.groupby(["st", "year"])["dry_soil"].mean())}), on=["st", "year"])
    extra = ["bad_gap", "turn_gap", "dry_soil_gap", "dry_soil_mean"]
    p[extra] = p[extra].fillna(0)

    soil = pd.read_csv(REF / "soil.csv", dtype={"fips": str}).set_index("fips")[[crop, "prime"]].rename(columns={crop: "nccpi"})
    p = p.join(soil.join(read("water").groupby("fips")["aws"].mean()), on="fips")
    c = read("irrigation").query("crop == @crop").pivot(index="fips", columns="year", values="share")
    census = {t: max([k for k in c if k + 2 <= t], default=min(c)) for t in range(first, last + 1)}       # published about two years later
    c = c.ffill(axis=1)
    p["irr"] = [c.at[f, census[t]] if f in c.index else 0.0 for f, t in zip(p["fips"], p["year"])]
    p["irr"] = p["irr"].fillna(0)

    # USDA's newest state forecast as percent of the state's own trend; the US figure where a state has none
    p["usda_bu"], p["usda"] = np.nan, 0.0
    if cut in SURVEY:
        level, pct = {}, {}
        for st, q in final.groupby(level=0):
            q = q.droplevel(0)
            for t in range(first, last + 1):
                l = line(q["FINAL"], t)
                if l is not None and t in q.index and q.at[t, SURVEY[cut]] > 0:
                    level[st, t], pct[st, t] = q.at[t, SURVEY[cut]], (q.at[t, SURVEY[cut]] / np.polyval(l, t) - 1) * 100
        p["usda_bu"] = [level.get(k, np.nan) for k in zip(p["st"], p["year"])]
        p["usda"] = [pct.get(k, pct.get(("US", k[1]), 0.0)) for k in zip(p["st"], p["year"])]

    a = read("acres").query("crop == @crop").pivot(index="fips", columns="year", values="acres")
    a = a.reindex(columns=range(1995, last + 1)).T.rolling(5, min_periods=1).mean().shift(1).ffill().T
    p["bu"] = [a.at[f, t] * v if f in a.index else 0.0 for f, t, v in zip(p["fips"], p["year"], p["trend"])]
    p["bu"] = p["bu"].fillna(0)
    need = list(w) + [f"{v}{m}_usual" for v in ("hot", "rain") for m in summer] + ["rating", "rating_usual", "nccpi", "prime", "aws"]
    return p.dropna(subset=need).reset_index(drop=True)


# What each driver is made of, and its value in a normal season (a column name or 0).
def normal(cut: int) -> dict:
    months = range(4, cut + 1)
    return {"heat": {f"{v}{m}": 0 for v in ("hot", "gdd") for m in months},
            "rain": {f"{v}{m}": 0 for v in ("rain", "dry_days") for m in months},
            "drought": {**{f"drought{m}": f"drought{m}_usual" for m in range(6, min(cut, 8) + 1)}, "dry_soil_gap": 0, "dry_soil_mean": 0},
            "ratings": {"rating": "rating_usual", "bad_gap": 0, "turn_gap": 0}, "usda": {"usda": 0}}


def constants(p: pd.DataFrame) -> dict:
    """Averages that the soil terms are measured from. Saved with the model."""
    return {"aws_mean": float(p["aws"].mean()), "aws_sd": float(p["aws"].std()), "nccpi_mean": float(p["nccpi"].mean())}


def features(p: pd.DataFrame, crop: str, cut: int, k: dict) -> pd.DataFrame:
    """The model's inputs, built from the ingredients. Interactions are made here so an explanation can rebuild them."""
    months, summer = range(4, cut + 1), range(6, cut + 1)
    x = {f"{v}{m}": p[f"{v}{m}"] for v in ("hot", "gdd") for m in months}
    for m in months:
        x[f"rain{m}"], x[f"dry_days{m}"], x[f"rain{m}_wet"] = p[f"rain{m}"], p[f"dry_days{m}"], p[f"rain{m}"].clip(lower=0) ** 2     # too much rain hurts as well
    x.update({f"drought{m}": p[f"drought{m}"] for m in range(6, min(cut, 8) + 1)})
    x["rating"], x["rating_gap"] = p["rating"], p["rating"] - p["rating_usual"]
    x.update({c: p[c] for c in ("nccpi", "prime", "aws")} | {f"{v}{m}_usual": p[f"{v}{m}_usual"] for v in ("hot", "rain") for m in summer})
    hot, rain = sum(p[f"hot{m}"] for m in summer), sum(p[f"rain{m}"] for m in summer)
    x["irrigated"], x["irrigated_x_hot"], x["irrigated_x_rain"] = p["irr"], p["irr"] * hot, p["irr"] * rain
    x["irrigated_x_drought"] = p["irr"] * (p[f"drought{min(cut, 8)}"] - TYPICAL_DROUGHT)
    water = (p["aws"] - k["aws_mean"]) / k["aws_sd"]
    x["soil_water_x_hot"], x["soil_water_x_rain"], x["nccpi_x_rain"] = water * hot, water * rain, (p["nccpi"] - k["nccpi_mean"]) * rain
    if crop == "corn":                                       # these helped corn and hurt soybeans
        x.update({c: p[c] for c in ("bad_gap", "turn_gap", "dry_soil_gap", "dry_soil_mean")})
    if cut in SURVEY:
        x["usda"] = p["usda"]
    return pd.DataFrame(x, index=p.index).astype("float64")


# ---- Model ---------------------------------------------------------------------------------------

def load_model(crop: str, cut: int) -> dict:
    """A frozen model. joblib files can run code when opened: load only the ones in this repository."""
    import joblib
    return joblib.load(SAVED / f"{crop}_{cut:02d}.joblib")


def predict(m: dict, p: pd.DataFrame, part: str = "both") -> np.ndarray:
    """Forecast in percent of trend for rows made by table(). part: "ridge", "trees" or "both" (their mean)."""
    x = features(p, m["crop"], m["month"], m["constants"])[m["features"]]
    r = m["ridge"]
    a = r["intercept"] + (x.to_numpy() - r["mean"]) / r["sd"] @ r["coef"] if part != "trees" else 0
    b = m["trees"].predict(x) if part != "ridge" else 0
    return (a + b) / 2 if part == "both" else a if part == "ridge" else b


def explain(model, rows: pd.DataFrame, usual: dict) -> pd.DataFrame:
    """Percent of trend added by each driver, and by the county itself in a normal season ("place")."""
    names, value = list(usual), {}
    for k in range(len(names) + 1):
        for on in itertools.combinations(names, k):
            x = rows.copy()
            for d in names:
                if d not in on:
                    for col, v in usual[d].items():
                        x[col] = rows[v] if v else 0.0
            value[frozenset(on)] = model(x)
    n, out = len(names), {"place": value[frozenset()]}
    for d in names:
        others = [o for o in names if o != d]
        out[d] = sum(math.factorial(k) * math.factorial(n - k - 1) / math.factorial(n) * (value[frozenset(c) | {d}] - value[frozenset(c)])
                     for k in range(n) for c in itertools.combinations(others, k))
    return pd.DataFrame(out, index=rows.index)


def state_forecasts(p: pd.DataFrame, pct, crop: str, cut: int, weight: float | None) -> pd.DataFrame:
    """State yields from the county forecasts (weighted by bushels), USDA's forecast, and the mix of the two."""
    final = read("state_yields").query("crop == @crop").set_index(["st", "year"])["FINAL"]
    q = p.assign(pct=pct)[p["bu"] > 0]
    rows = []
    for (st, t), g in q.groupby(["st", "year"]):
        l = line(final[st], t) if st in final.index.levels[0] and len(g) >= 5 else None
        if l is not None:
            model, usda = np.polyval(l, t) * (1 + np.average(g["pct"], weights=g["bu"]) / 100), g["usda_bu"].iloc[0]
            rows.append({"st": st, "year": t, "trend": np.polyval(l, t), "model": model, "usda": usda, "final": final.get((st, t), np.nan), "bu": g["bu"].sum(),
                         "mix": weight * model + (1 - weight) * usda if weight is not None else np.nan})
    return pd.DataFrame(rows)


def outlook(today: dt.date, built: dict | None = None):
    """Write reference/outlook.json with the saved models, or return None when it is already current. Nothing is trained here."""
    year, cut = season(today)
    skill, path = json.loads(SKILL.read_text()), REF / "outlook.json"
    through = f"{year}-{cut:02d}-{calendar.monthrange(year, cut)[1]}"
    version = [through, (built or {}).get("history"), skill["version"]]
    if path.exists() and json.loads(path.read_text()).get("version") == version:
        return None
    if path.exists() and year <= skill["through"]:           # the saved models already know how this season ended
        return None
    refresh(year, cut)
    out, notes = {"version": version, "year": year, "through": through, "test": skill["test"], "trained": skill["trained"],
                  "survey": {"AUG": "August", "SEP": "September"}.get(SURVEY.get(cut)), "crops": {}}, []
    for crop in CROPS:
        past = skill["crops"][crop][str(cut)]
        if not past["works"]:
            continue
        m, now = load_model(crop, cut), table(crop, cut, year, first=year)
        why = explain(lambda x: predict(m, x), now, {d: v for d, v in normal(cut).items() if d != "usda" or cut in SURVEY})
        pct = why.sum(axis=1)
        assert np.allclose(pct, predict(m, now), atol=1e-6)
        k, summer, wet = now["trend"] / 100, range(6, cut + 1), f"drought{min(cut, 8)}"
        total = lambda v, usual: sum(now[f"{v}{i}_usual"] + (0 if usual else now[f"{v}{i}"]) for i in summer)
        t = pd.DataFrame({"trend": now.trend, "forecast": now.trend + pct * k, "low": now.trend + (pct + past["low"]) * k, "high": now.trend + (pct + past["high"]) * k,
                          **{c: why[c] * k for c in why}, "hot": total("hot", False), "hot_usual": total("hot", True),
                          "rain_in": total("rain", False) / 25.4, "rain_usual": total("rain", True) / 25.4, "dsci": now[wet], "dsci_usual": now[f"{wet}_usual"],
                          "rating": now.rating, "rating_usual": now.rating_usual, "usda_bu": now.usda_bu, "usda_trend": now.usda_bu / (1 + now.usda / 100)}).round(1)
        st = state_forecasts(now, pct, crop, cut, past["mix"]).set_index("st")[["model", "usda", "mix"]].round(1)
        clean = lambda d: d.astype(object).where(d.notna(), None).values.tolist()
        out["crops"][crop] = {"columns": list(t.columns), "counties": dict(zip(now.fips, clean(t))), "states": dict(zip(st.index, clean(st))), "past": past}
        notes.append(f"{crop} {len(t)} counties, mean {pct.mean():+.1f}% vs trend, drivers {why.mean().round(1).to_dict()}")
    path.write_text(json.dumps(out, separators=(",", ":"), allow_nan=False))
    return f"{through}: " + "; ".join(notes)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=Path, help="folder with the data pulled for PLAN_2")
    args = ap.parse_args()
    if args.seed:
        seed(args.seed)
        print("model inputs ready:", sorted(p.name for p in MODEL.iterdir()))
