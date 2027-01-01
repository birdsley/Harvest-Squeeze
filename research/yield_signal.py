"""The yield test set out in PLAN.md. Needs reference/ and study/ (see pull_yield_data.py); pip install scikit-learn.

    python research/yield_signal.py
"""
import glob
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent if "__file__" in globals() else Path("/home/claude/harvest-squeeze")
NOAA_TO_FIPS = ("01 04 05 06 08 09 10 12 13 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 "
                "41 42 44 45 46 47 48 49 50 51 53 54 55 56").split()     # NOAA numbers the lower 48 alphabetically
CUTS = {"30 June": 6, "31 July": 7, "31 August": 8}
TEST = range(2018, 2026)
SATELLITE_FROM = 2014


def read(name, **kw):
    return pd.read_csv(ROOT / f"study/{name}.csv.gz", dtype={"fips": str, "dekad": str, "state_fips_code": str}, **kw)


def load_yields():
    rows = []
    for p in glob.glob(str(ROOT / "reference/history/[0-9][0-9].json")):
        for f, c in json.load(open(p)).items():
            rows += [(f, crop, int(y), v) for crop in ("corn", "soybean") for y, v in c.get(crop, {}).items()]
    return pd.DataFrame(rows, columns=["fips", "crop", "year", "y"])


def expected(y: pd.DataFrame, us: dict, years) -> pd.DataFrame:
    """Each county's trend yield for each year, from earlier years only."""
    nat = pd.Series({int(k): v for k, v in us.items()})
    wide, out = y.pivot(index="fips", columns="year", values="y"), []
    for t in years:
        past = nat[(nat.index < t) & (nat.index >= t - 25)]
        slope = np.polyfit(past.index, past.values, 1)[0]
        w = wide.reindex(columns=range(t - 10, t))
        n = w.notna().sum(axis=1)
        mean_year = (w.notna() * np.arange(t - 10, t)).sum(axis=1) / n
        e = (w.mean(axis=1) + slope * (t - mean_year))[n >= 5]
        out.append(pd.DataFrame({"fips": e.index, "year": t, "exp": e.values}))
    return pd.concat(out)


def gaps(df, keys, past_only=False, last=2025, min_years=3):
    """Each column's gap from the county's normal: all seasons to 2025, or only earlier ones."""
    df = df.sort_values(["fips", "year"]).set_index(["fips", "year"])[keys]
    if past_only:
        normal = df.groupby(level=0).transform(lambda s: s.shift().expanding(min_years).mean())
    else:
        normal = df[df.index.get_level_values(1) <= last].groupby(level=0).mean()
        normal = normal.reindex(df.index.get_level_values(0)).set_axis(df.index)
    return df - normal


def features(cut: int, crop: str, past_only=False) -> dict:
    """{set name: table by (fips, year)} using information through the end of month `cut`."""
    sets = {}
    sat = read("copernicus")
    sat["month"] = sat["dekad"].str[:2].astype(int)
    sat = sat[sat.month <= cut]
    v = sat[sat["product"] == "ndvi"].pivot_table(index=["fips", "year"], columns="dekad", values="value")
    v.columns = [f"v{c}" for c in v.columns]
    v = v.interpolate(axis=1, limit=2)
    v["v_sum"], v["v_max"] = v.sum(axis=1), v.max(axis=1)
    sets["greenness"] = gaps(v.reset_index(), list(v.columns), past_only)
    m = sat[sat["product"] == "soil"].pivot_table(index=["fips", "year"], columns="month", values="value").add_prefix("sm")
    sets["soil moisture"] = gaps(m.reset_index(), list(m.columns), past_only)
    d = read("drought").query("month <= @cut").pivot_table(index=["fips", "year"], columns="month", values="dsci").add_prefix("dr")
    sets["drought"] = d                                     # already on a fixed scale from 0 to 500
    w = read("weather")
    state = w.fips.str[:2].astype(int)
    w = w[state <= 48]
    w["fips"] = state[state <= 48].map(lambda k: NOAA_TO_FIPS[k - 1]) + w.fips.str[2:]
    w = w[w.month <= cut].pivot_table(index=["fips", "year"], columns="month", values=["hot", "gdd", "rain", "dry_days"])
    w.columns = [f"{a}{b}" for a, b in w.columns]
    a = gaps(w.reset_index(), list(w.columns), past_only)
    for c in [c for c in a if c.startswith("rain")]:
        a[c + "_sq"] = a[c] ** 2 * np.sign(a[c]).clip(0)    # too much rain hurts as well
    normals = w.groupby(level=0).mean()[[c for c in w if c[:3] in ("hot", "rai") and c[-1] in "678"]].add_suffix("_normal")
    sets["weather"] = a.join(normals, on="fips")
    g = read("conditions").query("crop == @crop")
    g["md"] = g["week_ending"].str[5:]
    g = g[g.md <= f"{cut:02d}-31"].sort_values("week_ending").groupby(["state_fips_code", "year"])["value"].agg(["last", "first"])
    g = g.reset_index().rename(columns={"state_fips_code": "st", "last": "ge"})
    g["ge_gap"] = g["ge"] - g.groupby("st")["ge"].transform("mean")
    sets["_ratings"] = g[["st", "year", "ge", "ge_gap"]]
    s = pd.read_csv(ROOT / "reference/soil.csv", dtype={"fips": str}).set_index("fips")
    s = s[[crop, "prime"]].rename(columns={crop: "nccpi"}).join(read("water").groupby("fips").aws.mean())
    sets["_soil"] = s
    return sets


def panel(cut, crop, yields, us, first=SATELLITE_FROM, past_only=False, last=2026):
    y = yields[yields.crop == crop]
    p = expected(y, us["yield"][crop], range(first, last + 1)).merge(y[["fips", "year", "y"]], how="left")
    p["gap"] = (p.y / p.exp - 1) * 100
    p["st"] = p.fips.str[:2]
    sets, cols = features(cut, crop, past_only), {}
    for k, t in sets.items():
        if k == "_soil":
            p, cols["soil"] = p.join(t, on="fips"), list(t.columns)
        elif k == "_ratings":
            p, cols["crop ratings"] = p.merge(t, on=["st", "year"], how="left"), ["ge", "ge_gap"]
        else:
            p, cols[k] = p.join(t, on=["fips", "year"]), list(t.columns)
    return p, cols


def combos(cols):
    c = cols
    return {**{k: c[k] for k in ("greenness", "soil moisture", "drought", "weather", "soil", "crop ratings")},
            "greenness + weather": c["greenness"] + c["weather"],
            "everything but greenness": c["soil moisture"] + c["drought"] + c["weather"] + c["soil"] + c["crop ratings"],
            "everything": sum(c.values(), [])}


def ridge(train, cols):
    """Ridge with the penalty that did best when whole training years were held out."""
    best, years = None, sorted(train.year.unique())
    for alpha in (10, 100, 1000, 10000):
        err = 0
        for t in years:
            a, b = train[train.year != t], train[train.year == t]
            err += ((make_pipeline(StandardScaler(), Ridge(alpha)).fit(a[cols], a.gap).predict(b[cols]) - b.gap) ** 2).sum()
        if best is None or err < best[0]:
            best = err, alpha
    return make_pipeline(StandardScaler(), Ridge(best[1])).fit(train[cols], train.gap)


def trees(train, cols):
    return HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=50,
                                         l2_regularization=1.0, random_state=0).fit(train[cols], train.gap)


class Anchored:
    """Ridge with no constant, so a county with normal readings is predicted to hit its trend. Added after the main test."""

    def __init__(self, train, cols):
        seasonal = [c for c in cols if not c.endswith("_normal") and c not in ("nccpi", "prime", "aws", "ge")]
        self.cols, self.scale = seasonal, train[seasonal].std()
        best = (np.inf, None)
        for alpha in (10, 100, 1000, 10000):
            err = sum(((self._fit(train[train.year != t], alpha).predict(train[train.year == t][seasonal] / self.scale)
                        - train[train.year == t].gap) ** 2).sum() for t in train.year.unique())
            best = min(best, (err, alpha))
        self.model = self._fit(train, best[1])

    def _fit(self, t, alpha):
        return Ridge(alpha, fit_intercept=False).fit(t[self.cols] / self.scale, t.gap)

    def predict(self, x):
        return self.model.predict(x[self.cols] / self.scale)


MODELS = {"ridge": ridge, "trees": trees, "anchored": Anchored}


def predict(p, cols, model, test=TEST, forward=True):
    out = []
    for t in test:
        train = p[(p.year < t) if forward else (p.year != t)]
        out.append(pd.Series(MODELS[model](train, cols).predict(p[p.year == t][cols]), index=p.index[p.year == t]))
    return pd.concat(out)


def score(p, pred, draws=2000, seed=0):
    """Skill against the trend baseline in bushels, overall and within years, resampling years for the interval."""
    q = p.loc[pred.index].assign(pred=pred)
    q["e0"], q["e1"] = q.y - q.exp, q.y - q.exp * (1 + q.pred / 100)
    g = q.groupby("year")
    t = pd.DataFrame({"s0": g.e0.apply(lambda e: (e ** 2).sum()), "s1": g.e1.apply(lambda e: (e ** 2).sum()),
                      "w0": g.e0.apply(lambda e: ((e - e.mean()) ** 2).sum()), "w1": g.e1.apply(lambda e: ((e - e.mean()) ** 2).sum()),
                      "n": g.size()})
    rng = np.random.default_rng(seed)
    boot = t.values[rng.integers(0, len(t), (draws, len(t)))].sum(1)
    lo, hi = np.percentile(1 - boot[:, 1] / boot[:, 0], [5, 95])
    s = t.sum()
    return {"skill": 1 - s.s1 / s.s0, "lo": lo, "hi": hi, "within": 1 - s.w1 / s.w0, "years won": int((t.s1 < t.s0).sum()),
            "rmse trend": np.sqrt(s.s0 / s.n), "rmse": np.sqrt(s.s1 / s.n), "n": int(s.n), "by year": (1 - t.s1 / t.s0).round(2).to_dict()}


IRRIGATED = {"04", "05", "06", "08", "16", "20", "22", "28", "31", "35", "40", "48", "53"}


def run(cut, crop, yields, us, models=("ridge", "trees"), names=None, satellite=True, rainfed=False, test=TEST, forward=True, **kw):
    p, cols = panel(cut, crop, yields, us, **kw)
    every = combos(cols)
    if not satellite:                                       # sets that exist before 2014
        keep = cols["drought"] + cols["weather"] + cols["soil"] + cols["crop ratings"]
        every = {**{k: cols[k] for k in ("drought", "weather", "soil", "crop ratings")}, "all four": keep,
                 "weather + drought + soil": cols["drought"] + cols["weather"] + cols["soil"], "everything": keep}
    if rainfed:
        p = p[~p.st.isin(IRRIGATED)]
    p = p.dropna(subset=every["everything"]).reset_index(drop=True)      # the same rows for every feature set
    known = p[p.y.notna()]
    rows = []
    for name, c in every.items():
        if names and name not in names:
            continue
        for m in models:
            rows.append({"crop": crop, "through": cut, "set": name, "model": m, **score(known, predict(known, c, m, test, forward))})
    return pd.DataFrame(rows), p, every


def soil_long_run(yields, crop):
    """Does soil explain average 2016-2025 yield across counties? Each state is predicted from the other states."""
    y = yields[(yields.crop == crop) & (yields.year >= 2016)].groupby("fips").y.agg(["mean", "size"])
    d = y[y["size"] >= 5].join(features(8, crop)["_soil"]).dropna()
    d["st"] = d.index.str[:2]
    w = features(8, crop)["weather"]
    normal = w[[c for c in w if c.endswith("_normal")]].groupby(level=0).first()
    d = d.join(normal).dropna()
    out = {}
    for area, t in (("all states", d), ("mostly rain-fed states", d[~d.st.isin(IRRIGATED)])):
        row = {"counties": len(t), "correlation": t.nccpi.corr(t["mean"])}
        within = t.groupby("st")[["nccpi", "mean"]].transform(lambda s: s - s.mean())
        row["correlation inside a state"] = within.nccpi.corr(within["mean"])
        for name, cols in (("NCCPI", ["nccpi"]), ("all soil", ["nccpi", "prime", "aws"]), ("climate", list(normal)),
                           ("soil + climate", ["nccpi", "prime", "aws", *normal])):
            e = sum(((make_pipeline(StandardScaler(), Ridge(10)).fit(t[t.st != s][cols], t[t.st != s]["mean"])
                      .predict(t[t.st == s][cols]) - t[t.st == s]["mean"]) ** 2).sum() for s in t.st.unique())
            base = sum(((t[t.st != s]["mean"].mean() - t[t.st == s]["mean"]) ** 2).sum() for s in t.st.unique())
            row["R2 " + name] = 1 - e / base
        out[area] = row
    return pd.DataFrame(out).round(2)


def live_2026(yields, us, crop, first=2000, greenness=False):
    """State averages for 2026 from both models' mean, beside the trend and USDA's November forecast."""
    site = json.loads((ROOT / "data/reference/assumptions.json").read_text())["states"]
    acres = json.loads((ROOT / "reference/crops/index.json").read_text())["counties"]
    col = 0 if crop == "corn" else 2
    p, cols = panel(8, crop, yields, us, first=first)
    use = combos(cols)["everything"] if greenness else cols["drought"] + cols["weather"] + cols["soil"] + cols["crop ratings"]
    p = p.dropna(subset=use)
    train, q = p[(p.year < 2026) & p.y.notna()], p[p.year == 2026].copy()
    q["hat"] = q.exp * (1 + (trees(train, use).predict(q[use]) + ridge(train, use).predict(q[use])) / 200)
    q["w"] = q.fips.map(lambda f: acres[f][4 if crop == "corn" else 5]) + 1.0
    g = q.groupby("st").apply(lambda d: pd.Series({"trend": np.average(d.exp, weights=d.w), "model": np.average(d.hat, weights=d.w), "n": len(d)}))
    g["usda"] = [site.get(s, [None] * 5)[col] for s in g.index]
    g["acres"] = [site.get(s, [None] * 5)[col + 1] for s in g.index]
    g = g.dropna().astype(float)
    g = g[(g.n >= 8) & (g.acres >= 1000)]
    miss = {k: round(float(np.sqrt(np.average((g[k] - g.usda) ** 2, weights=g.acres))), 1) for k in ("trend", "model")}
    return g, miss


if __name__ == "__main__":
    yields, us = load_yields(), json.loads((ROOT / "reference/history/us.json").read_text())
    pd.set_option("display.width", 200)
    sixteen = dict(satellite=False, first=2000, test=range(2010, 2026), names=["weather", "crop ratings", "soil", "all four"])
    no_2012 = {**sixteen, "test": [t for t in range(2010, 2026) if t != 2012], "names": ["all four"]}
    for crop in ("corn", "soybean"):
        for title, kw in (("Main test, 2018-2025", {}), ("June", {"cut": 6}), ("July", {"cut": 7}), ("Rain-fed states", {"rainfed": True}),
                          ("Normals from past years, 2020-2025", {"past_only": True, "test": range(2020, 2026)}),
                          ("Leave one year out", {"forward": False, "test": range(2014, 2026)}),
                          ("Trained from 2000, 2010-2025", sixteen), ("Same without 2012", no_2012),
                          ("Anchored models, added afterwards", {"models": ("anchored",)})):
            kw = {"cut": 8, **kw}
            print(f"\n{crop}: {title}\n", run(kw.pop("cut"), crop, yields, us, **kw)[0].drop(columns="by year").round(3).to_string(index=False))
        print("\nSoil and long-run yield\n", soil_long_run(yields, crop))
        for g in (False, True):
            print("\n2026 miss against USDA's November forecast", {"greenness": g}, live_2026(yields, us, crop, 2014 if g else 2000, g)[1])
