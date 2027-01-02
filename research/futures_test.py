"""PLAN_2, part 2: the yield forecast against USDA and against CME futures.

Prices are private vendor data: pass a pickle of {(crop, year): settlements in cents} that stays out of the repository.
"""
import numpy as np
import pandas as pd

import model_2 as M

EARLY, LATE = range(2010, 2023), range(2023, 2026)


def line_at(s, t):
    l = M.line(s, t)
    return np.nan if l is None else np.polyval(l, t)


def regions(p, f, off, crop):
    """State and national forecasts in bushels, from county forecasts in percent of trend, with USDA's beside them."""
    q = p.assign(f=f)[f.notna() & p.bu.gt(0)]
    rows = []
    for (st, t), g in list(q.groupby(["st", "year"])) + [(("US", t), g) for t, g in q.groupby("year")]:
        if len(g) < 5 or (crop, st) not in off.index.droplevel(2):
            continue
        s = off.xs((crop, st))
        tr = line_at(s["FINAL"].dropna(), t)
        if t in s.index and np.isfinite(tr):
            rows.append(dict(crop=crop, st=st, year=t, n=len(g), trend=tr, model=tr * (1 + np.average(g.f, weights=g.bu) / 100), final=s.at[t, "FINAL"],
                             **{k.lower(): s.at[t, k] for k in ("AUG", "SEP", "OCT", "NOV")}))
    return pd.DataFrame(rows)


def blend(r, usda, least=5):
    """Mix of model and USDA's forecast, with the weight that did best for that region group in earlier seasons (starts at half)."""
    out = pd.Series(np.nan, r.index)
    for t in sorted(r.year.unique()):
        past = r[(r.year < t)].dropna(subset=["model", usda, "final"])
        w = .5
        if past.year.nunique() >= least:
            a, b = (past.model - past[usda]) / past.trend, (past.final - past[usda]) / past.trend
            w = float(np.clip((a * b).sum() / (a * a).sum(), 0, 1))
        k = r.year == t
        out[k] = w * r.model[k] + (1 - w) * r[usda][k]
    return out


def first(x, day):
    x = x[x.index >= day]
    return x.iloc[0] if len(x) else np.nan


def prices(F, crop, t, report):
    """Settlements in dollars: early August, early September, the day of each report, and the October average."""
    x = F[crop, t] / 100
    o = x[(x.index >= f"{t}-10-01") & (x.index <= f"{t}-10-31")]
    return dict(aug=first(x, f"{t}-08-05"), sep=first(x, f"{t}-09-05"), aug_report=first(x, report.get((t, 8), f"{t}-08-12")),
                sep_report=first(x, report.get((t, 9), f"{t}-09-12")), harvest=o.mean())


def slope(x, y, season, n=4000):
    """Slope through the origin after removing nothing, with a season bootstrap; and the rank correlation."""
    d = pd.DataFrame({"x": np.asarray(x, float), "y": np.asarray(y, float), "s": np.asarray(season)}).dropna()
    g = d.assign(xy=d.x * d.y, xx=d.x ** 2).groupby("s")[["xy", "xx"]].sum().to_numpy()
    ix = np.random.default_rng(0).integers(0, len(g), (n, len(g)))
    b = g[ix].sum(1)
    lo, hi = np.percentile(b[:, 0] / b[:, 1], [5, 95])
    return dict(n=len(d), slope=g[:, 0].sum() / g[:, 1].sum(), lo=lo, hi=hi, rank=d.x.corr(d.y, method="spearman"), sign=float((np.sign(d.x) == np.sign(d.y)).mean()))
