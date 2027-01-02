"""PLAN_2, part 1: changes to the yield model, each scored on seasons it never saw. Needs study2/ and reference/."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pipeline import outlook as o        # noqa: E402

D = ROOT / "study2"
TEST = range(2010, 2026)
EDGE = np.array([0, 10, 20, 30, 40, 50, 61, 71, 81, 91, 101, 111, 122, 132, 142, 153, 163, 173, 183])     # days after 1 April
END = {7: 122, 8: 153, 9: 183}
VARS = ["hot", "gdd", "rain", "dry", "night", "vpd"]


def csv(name):
    return pd.read_csv(D / f"{name}.csv.gz", dtype={"fips": str, "state_fips_code": str})


def states(d):
    return d.assign(st=d.state_fips_code.str.zfill(2))


def official():
    """State and US yields: final, and the forecasts USDA printed in August to November."""
    d = csv("state_yields")
    d["st"] = np.where(d.level == "NATIONAL", "US", d.state_fips_code.fillna("").str.replace(".0", "").str.zfill(2))
    d = d[~d.st.isin(["98", "99"]) | d.level.eq("NATIONAL")]
    d = d[(d.crop == "soybean") | d.util_practice_desc.eq("GRAIN")]
    when = d.reference_period_desc.str.extract(r"YEAR - (\w{3}) FORECAST")[0]
    d["when"] = when.where(when.notna(), np.where(d.reference_period_desc.eq("YEAR"), "FINAL", None))
    return d.dropna(subset=["when"]).pivot_table(index=["crop", "st", "year"], columns="when", values="value", aggfunc="mean")


def line(s: pd.Series, t: int, back=25, least=10):
    p = s[(s.index < t) & (s.index >= t - back)].dropna()
    return np.polyfit(p.index, p.values, 1) if len(p) >= least else None


def add_trend(y, us, years):
    wide, out = y.pivot(index="fips", columns="year", values="y"), []
    for t in years:
        slope = line(us, t)[0]
        w = wide.reindex(columns=range(t - 10, t))
        n = w.notna().sum(axis=1)
        mid = (w.notna() * np.arange(t - 10, t)).sum(axis=1) / n
        e = (w.mean(axis=1) + slope * (t - mid))[n >= 5]
        out.append(pd.DataFrame({"fips": e.index, "year": t, "trend": e.values}))
    return pd.concat(out)


def cumulative():
    w = pd.read_parquet(D / "weather.parquet").sort_values(["fips", "year", "dekad"])
    full = w.groupby(["fips", "year"]).dekad.transform("size") == 18
    w = w[full]
    idx = w.iloc[::18][["fips", "year"]].reset_index(drop=True)
    cube = w[VARS].to_numpy("float64").reshape(-1, 18, len(VARS))
    return idx, np.concatenate([np.zeros((len(cube), 1, len(VARS))), cube.cumsum(1)], 1)


def between(C, a, b):
    """Daily mean of every variable from day a to day b after 1 April, one pair of days per row."""
    def at(d):
        d = np.clip(d, 0, 183)
        k = np.clip(np.searchsorted(EDGE, d, side="right") - 1, 0, 17)
        f = ((d - EDGE[k]) / (EDGE[k + 1] - EDGE[k]))[:, None]
        r = np.arange(len(d))
        return C[r, k] * (1 - f) + C[r, k + 1] * f
    days = (b - a)
    out = (at(b) - at(a)) / np.where(days > 0, days, np.nan)[:, None]
    out[days < 5] = np.nan
    return out


def half_dates(progress, crop, stage):
    """Day after 1 April when half the state's crop had reached a stage, by state and year."""
    p = progress[(progress.crop == crop) & progress.unit_desc.eq(f"PCT {stage}")]
    p = p.assign(day=(pd.to_datetime(p.week_ending) - pd.to_datetime(p.year.astype(str) + "-04-01")).dt.days)
    out = {}
    for k, g in p.groupby(["st", "year"]):
        g = g.groupby("day").value.mean().sort_index()
        v = np.maximum.accumulate(g.values)
        if len(g) >= 3 and v[0] < 50 <= v[-1]:
            i = np.argmax(v >= 50)
            out[k] = g.index[i - 1] + (50 - v[i - 1]) / (v[i] - v[i - 1]) * (g.index[i] - g.index[i - 1])
    return pd.Series(out)


def gap(s: pd.Series, least=5):
    """Value minus the mean of earlier seasons at the same place. Index (place, year)."""
    return s - o.past_mean(s, least)


def latest(d, value, cut):
    """Last weekly reading by the end of the month, by state and year."""
    d = d[d.week_ending.str[5:] <= f"{cut:02d}-31"].sort_values("week_ending")
    return d.groupby(["st", "year"])[value].last()


def build(crop, cut, first=1991):
    """Every feature any change could need. Returns the table and {group: columns}."""
    last = 2026
    off = official()
    us = off.xs((crop, "US"))["FINAL"].dropna()
    y = csv("county_yields").query("crop == @crop")[["fips", "year", "value"]].rename(columns={"value": "y"})
    p = add_trend(y, us, range(first, last + 1)).merge(y, how="left")
    p["gap"], p["st"] = (p.y / p.trend - 1) * 100, p.fips.str[:2]
    G = {}

    idx, C = cumulative()
    key = pd.MultiIndex.from_frame(idx)
    month = {m: (EDGE[(m - 4) * 3], EDGE[(m - 4) * 3 + 3]) for m in range(4, cut + 1)}
    w = {}
    for m, (a, b) in month.items():
        v = between(C, np.full(len(C), a, float), np.full(len(C), b, float)) * (b - a)
        for j, n in enumerate(VARS):
            w[f"{n}{m}"] = v[:, j]
    w = pd.DataFrame(w, index=key)
    usual = w.apply(o.past_mean)
    g = w - usual
    for m in month:
        g[f"rain{m}_wet"] = g[f"rain{m}"].clip(lower=0) ** 2
    G["heat"] = [f"{n}{m}" for n in ("hot", "gdd") for m in month]
    G["rain"] = [f"{n}{m}{x}" for m in month for n, x in (("rain", ""), ("dry", ""), ("rain", "_wet"))]
    G["air"] = [f"{n}{m}" for n in ("night", "vpd") for m in month if m >= 6]
    summer = [m for m in month if m >= 6]
    climate = usual[[f"{n}{m}" for n in ("hot", "rain") for m in summer]].add_suffix("_c")
    p = p.join(g, on=["fips", "year"]).join(climate, on=["fips", "year"])

    d = o.read("drought").query("month <= @cut").pivot_table(index=["fips", "year"], columns="month", values="dsci").add_prefix("drought")
    G["drought"] = list(d)
    p = p.join(d, on=["fips", "year"])
    p[G["drought"]] = p[G["drought"]].fillna(60)                 # no index before 2000: a typical value

    r = states(csv("ratings").query("crop == @crop"))
    r["share"] = r.unit_desc.str[4:]
    r = r.pivot_table(index=["st", "year", "week_ending"], columns="share", values="value").reset_index()
    r["rating"], r["bad"] = r["GOOD"].fillna(0) + r["EXCELLENT"].fillna(0), r["POOR"].fillna(0) + r["VERY POOR"].fillna(0)
    now = latest(r, "rating", cut)
    R = pd.DataFrame({"rating": now, "rating_gap": gap(now), "bad_gap": gap(latest(r, "bad", cut)),
                      "turn_gap": gap(now - latest(r, "rating", 6))})
    G["ratings"], G["ratings_more"] = ["rating", "rating_gap"], ["bad_gap", "turn_gap"]
    p = p.join(R, on=["st", "year"])

    m = states(csv("moisture"))
    m = m[m.unit_desc.str.contains("SHORT")].groupby(["st", "year", "week_ending"]).value.sum().reset_index()
    p = p.join(pd.DataFrame({"dry_soil_gap": gap(latest(m, "value", cut)), "dry_soil_mean": gap(
        m[m.week_ending.str[5:].between("06-01", f"{cut:02d}-31")].groupby(["st", "year"]).value.mean())}), on=["st", "year"])
    G["ratings_more"] += ["dry_soil_gap", "dry_soil_mean"]

    pr = states(csv("progress"))
    plant = half_dates(pr, crop, "PLANTED")
    stage = half_dates(pr, crop, "SILKING" if crop == "corn" else "SETTING PODS")
    at = pd.Series([stage.get((f[:2], t), np.nan) for f, t in key], index=key)
    at = at.fillna(at.groupby(level=0).transform("median")).fillna(stage.median()).to_numpy()
    timed, lim = {}, float(END[cut])
    for name, a, b in (("before", -25, -5), ("during", -5, 15), ("after", 15, 40)):
        v = between(C, np.minimum(at + a, lim), np.minimum(at + b, lim))
        for n in ("hot", "rain", "vpd"):
            timed[f"{n}_{name}"] = v[:, VARS.index(n)]
    timed = pd.DataFrame(timed, index=key)
    timed = (timed - timed.apply(o.past_mean)).fillna(0)
    late = pd.DataFrame({"plant_late": gap(plant), "stage_late": gap(stage.where(stage <= lim))})
    G["timing"] = list(timed) + list(late)
    p = p.join(timed, on=["fips", "year"]).join(late, on=["st", "year"])

    s = pd.read_csv(o.REF / "soil.csv", dtype={"fips": str}).set_index("fips")[[crop, "prime"]].rename(columns={crop: "nccpi"})
    p = p.join(s.join(o.read("water").groupby("fips")["aws"].mean()), on="fips")
    G["place"] = ["nccpi", "prime", "aws"] + list(climate)

    c = csv("irrigation").query("crop == @crop").pivot_table(index=["fips", "year"], columns="prodn_practice_desc", values="value")
    c = (c["IRRIGATED"].fillna(0) / c["ALL PRODUCTION PRACTICES"]).clip(0, 1).unstack()
    censuses = sorted(c.columns)
    c = c.ffill(axis=1)
    use = {t: max([k for k in censuses if k + 2 <= t], default=censuses[0]) for t in range(first, last + 1)}
    p["irr"] = [c.at[f, use[t]] if f in c.index else np.nan for f, t in zip(p.fips, p.year)]
    p["irr"] = p.irr.fillna(0)
    hot, rain = p[[f"hot{m}" for m in summer]].sum(axis=1), p[[f"rain{m}" for m in summer]].sum(axis=1)
    p["irr_hot"], p["irr_rain"], p["irr_drought"] = p.irr * hot, p.irr * rain, p.irr * (p[G["drought"][-1]] - 60)
    G["irrigation"] = ["irr", "irr_hot", "irr_rain", "irr_drought"]
    aws = (p.aws - p.aws.mean()) / p.aws.std()
    p["aws_hot"], p["aws_rain"], p["nccpi_rain"] = aws * hot, aws * rain, (p.nccpi - p.nccpi.mean()) * rain
    G["soil_weather"] = ["aws_hot", "aws_rain", "nccpi_rain"]

    # USDA's latest state forecast when ours is made, against the state's own trend
    word = {7: None, 8: "AUG", 9: "SEP"}[cut]
    fc = {}
    for (st,), q in off.xs(crop).groupby(level=[0]):
        q = q.droplevel(0)
        for t in range(first, last + 1):
            l = line(q["FINAL"], t)
            if l is not None and word and t in q.index and q.at[t, word] > 0:
                fc[st, t] = (q.at[t, word] / np.polyval(l, t) - 1) * 100
    fc = pd.Series(fc, dtype=float)
    if len(fc):
        p["usda"] = [fc.get((a, t), fc.get(("US", t), np.nan)) for a, t in zip(p.st, p.year)]
        p["usda"] = p.usda.fillna(0)
        G["usda"] = ["usda"]

    a = csv("county_area").query("crop == @crop").pivot(index="fips", columns="year", values="value")
    a = a.reindex(columns=range(1970, last + 1)).T.rolling(5, min_periods=1).mean().shift(1).ffill().T
    p["acres"] = [a.at[f, t] if f in a.index else np.nan for f, t in zip(p.fips, p.year)]
    p["bu"] = (p.acres * p.trend).fillna(0)
    need = G["heat"] + G["rain"] + G["air"] + G["ratings"] + G["place"]
    p = p.dropna(subset=need).reset_index(drop=True)
    extra = [c for k in ("ratings_more", "timing") for c in G[k]]
    p[extra] = p[extra].fillna(0)
    return p, G


BASE = ["heat", "rain", "drought", "ratings", "place"]
HGB = dict(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=50, l2_regularization=1.0)


def ridge(tr, use, w, alphas=(10, 100, 1000, 10000, 100000)):
    """Ridge with the penalty chosen on held-out training seasons, from per-season cross products."""
    X, y = tr[use].to_numpy(float), tr.gap.to_numpy()
    w = w / w.mean()
    mu = np.average(X, axis=0, weights=w)
    sd = np.sqrt(np.average((X - mu) ** 2, axis=0, weights=w))
    sd[sd == 0] = 1
    Z = np.c_[np.ones(len(X)), (X - mu) / sd]
    yr = tr.year.to_numpy()
    part = {t: ((Z[yr == t] * w[yr == t, None]).T @ Z[yr == t], (Z[yr == t] * w[yr == t, None]).T @ y[yr == t], (w[yr == t] * y[yr == t] ** 2).sum()) for t in np.unique(yr)}
    A, b = sum(v[0] for v in part.values()), sum(v[1] for v in part.values())
    eye = np.eye(Z.shape[1])
    eye[0, 0] = 0
    def miss(a):
        out = 0
        for Ak, bk, yy in part.values():
            c = np.linalg.solve(A - Ak + a * eye, b - bk)
            out += yy - 2 * c @ bk + c @ Ak @ c
        return out
    a = min(alphas, key=miss)
    c = np.linalg.solve(A + a * eye, b)
    return lambda h: np.c_[np.ones(len(h)), (h[use].to_numpy(float) - mu) / sd] @ c


def trees(tr, use, w, **kw):
    m = HistGradientBoostingRegressor(random_state=0, **{**HGB, **kw}).fit(tr[use], tr.gap, sample_weight=w / w.mean())
    return lambda h: m.predict(h[use])


def forecast(p, use, years=TEST, start=2005, half_life=None, weigh=False, centre=False, **kw):
    """Walk-forward ridge and tree forecasts in percent of trend, as a frame aligned with p."""
    out = pd.DataFrame(np.nan, index=p.index, columns=["ridge", "trees"])
    for t in years:
        tr, h = p[(p.year < t) & (p.year >= start) & p.gap.notna()], p[p.year == t]
        w = np.ones(len(tr))
        if half_life:
            w = w * 0.5 ** ((t - 1 - tr.year) / half_life).to_numpy()
        if weigh:
            share = (tr.bu / tr.groupby("year").bu.transform("mean")).clip(0, 8).to_numpy()
            w = w * (0.2 + share)
        off = 0.0
        if centre:                                   # take out the average departure that weather does not explain
            off = np.average(tr.gap, weights=w)
        a, b = ridge(tr.assign(gap=tr.gap - off), use, w), trees(tr.assign(gap=tr.gap - off), use, w, **kw)
        out.loc[h.index, "ridge"], out.loc[h.index, "trees"] = a(h), b(h)
    return out


def carry(p, f, k=0.5, back=3):
    """Add part of each state's average error over the last seasons, each from its own walk-forward forecast."""
    q = p.assign(f=f)[p.gap.notna() & f.notna() & p.bu.gt(0)]
    e = (q.gap - q.f).mul(q.bu).groupby([q.st, q.year]).sum() / q.bu.groupby([q.st, q.year]).sum()
    e = e.unstack().reindex(columns=range(min(TEST) - back - 3, 2027))
    m = e.T.rolling(back, min_periods=2).mean().shift(1).T * k
    return f + pd.Series([m.at[s, t] if s in m.index and t in m.columns else 0 for s, t in zip(p.st, p.year)], index=p.index).fillna(0)


def sse(p, f, weighted=True):
    """Squared miss in bushels by season: trend, model."""
    q = p.assign(f=f)[p.gap.notna() & f.notna() & p.year.isin(list(TEST))]
    w = q.bu if weighted else pd.Series(1.0, q.index)
    share = w / w.groupby(q.year).transform("sum")          # every season counts the same
    return pd.DataFrame({"trend": (share * (q.y - q.trend) ** 2).groupby(q.year).sum(),
                         "model": (share * (q.y - q.trend * (1 + q.f / 100)) ** 2).groupby(q.year).sum()})


def compare(a, b, n=4000):
    """Gain of b over a in points of skill: all, both halves, seasons won, 90% interval."""
    d, s0 = (a.model - b.model).to_numpy(), a.trend.to_numpy()
    ix = np.random.default_rng(0).integers(0, len(d), (n, len(d)))
    lo, hi = np.percentile(d[ix].sum(1) / s0[ix].sum(1) * 100, [5, 95])
    early = a.index < 2018
    r = dict(gain=d.sum() / s0.sum() * 100, early=d[early].sum() / s0[early].sum() * 100, late=d[~early].sum() / s0[~early].sum() * 100,
             won=int((d > 0).sum()), lo=lo, hi=hi)
    r["keep"] = r["early"] > 0 and r["late"] > 0 and r["won"] >= 10 and lo > 0
    return r


def skill(s):
    return round((1 - s.model.sum() / s.trend.sum()) * 100, 1)


# ---- Tuning: 24 tree settings (8 shapes by 3 lengths), a random forest and the blend -----------------------------------
SHAPES = [dict(max_leaf_nodes=l, min_samples_leaf=m) for l in (6, 15, 31) for m in (50, 200)] + \
         [dict(max_leaf_nodes=15, min_samples_leaf=50, max_features=0.3), dict(max_leaf_nodes=31, min_samples_leaf=200, max_features=0.3, l2_regularization=20.0)]
LENGTHS = (100, 200, 400)


def weights(tr, weigh):
    if not weigh:
        return np.ones(len(tr))
    return 0.2 + (tr.bu / tr.groupby("year").bu.transform("mean")).clip(0, 8).to_numpy()


def candidates(p, use, weigh, start=2005, years=range(2008, 2026), say=print):
    """Walk-forward forecasts of every setting."""
    from sklearn.ensemble import RandomForestRegressor
    cols = {}
    for t in years:
        tr, h = p[(p.year < t) & (p.year >= start) & p.gap.notna()], p[p.year == t]
        w = weights(tr, weigh)
        w = w / w.mean()
        cols.setdefault("ridge", []).append(pd.Series(ridge(tr, use, w)(h), h.index))
        for i, s in enumerate(SHAPES):
            m = HistGradientBoostingRegressor(random_state=0, **{**HGB, **s, "max_iter": max(LENGTHS)}).fit(tr[use], tr.gap, sample_weight=w)
            for k, v in enumerate(m.staged_predict(h[use]), 1):
                if k in LENGTHS:
                    cols.setdefault(f"trees{i}x{k}", []).append(pd.Series(v, h.index))
        m = RandomForestRegressor(150, min_samples_leaf=20, max_features=0.33, n_jobs=-1, random_state=0, max_samples=0.6).fit(tr[use], tr.gap, sample_weight=w)
        cols.setdefault("forest", []).append(pd.Series(m.predict(h[use]), h.index))
        say(t, end=" ", flush=True)
    return pd.DataFrame({k: pd.concat(v) for k, v in cols.items()}).reindex(p.index)


def pick(p, C, years=TEST, mixes=(0, .25, .5, .75, 1)):
    """For each season, the tree setting and blend with the lowest error over earlier walk-forward seasons only."""
    q = p[p.gap.notna() & p.bu.gt(0)]
    share = q.bu / q.groupby("year").bu.transform("sum")
    opts = {(k, m): m * C[k] + (1 - m) * C["ridge"] for k in C if k != "ridge" for m in mixes}
    err = pd.DataFrame({n: (share * (q.trend * (q.gap - f.loc[q.index]) / 100) ** 2).groupby(q.year).sum(min_count=1) for n, f in opts.items()})
    out, chosen = pd.Series(np.nan, p.index), {}
    for t in years:
        best = err[err.index < t].dropna().mean().idxmin()
        chosen[t] = best
        out[p.year == t] = opts[best][p.year == t]
    return out, chosen, err
