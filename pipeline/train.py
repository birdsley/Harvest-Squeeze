"""Train, test and save the yield models: python -m pipeline.train (needs reference/, about ten minutes with the test).

Run once a year, after USDA publishes county yields, and only after any change to the model was planned and tested. Everyday
forecasts load the saved files. Writes models/*.joblib, models/models.json and data/reference/outlook_skill.json.
"""
import argparse
import datetime as dt
import json
import logging
import time

import numpy as np
import pandas as pd

from . import outlook as o

log = logging.getLogger("train")
VERSION = 2                                                  # raise when the saved models change
FIRST, MONTHS = 2005, (7, 8, 9)
TREES = dict(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=50, l2_regularization=1.0,
             early_stopping=False, random_state=0)           # early stopping would hold back random rows of the same seasons
PENALTIES = (10, 100, 1000, 10000, 100000)


def county_weights(p: pd.DataFrame) -> np.ndarray:
    """Bigger growers count more: 0.2 plus the county's bushels over that season's average, capped at 8."""
    w = 0.2 + (p["bu"] / p.groupby("year")["bu"].transform("mean")).clip(0, 8).to_numpy()
    return w / w.mean()


def fit_ridge(x: np.ndarray, y: np.ndarray, year: np.ndarray, w: np.ndarray) -> dict:
    """Ridge regression. The penalty is the one that did best when each training season was left out in turn."""
    mean = np.average(x, axis=0, weights=w)
    sd = np.sqrt(np.average((x - mean) ** 2, axis=0, weights=w))
    sd[sd == 0] = 1
    z = np.c_[np.ones(len(x)), (x - mean) / sd]
    parts = []
    for t in np.unique(year):
        k = year == t
        zw = (z[k] * w[k, None]).T
        parts.append((zw @ z[k], zw @ y[k], (w[k] * y[k] ** 2).sum()))
    a, b = sum(q[0] for q in parts), sum(q[1] for q in parts)
    eye = np.eye(z.shape[1])
    eye[0, 0] = 0                                            # the constant is not shrunk

    def left_out(penalty):
        miss = 0
        for ak, bk, yy in parts:
            c = np.linalg.solve(a - ak + penalty * eye, b - bk)
            miss += yy - 2 * c @ bk + c @ ak @ c
        return miss

    penalty = min(PENALTIES, key=left_out)
    c = np.linalg.solve(a + penalty * eye, b)
    return {"intercept": float(c[0]), "coef": c[1:], "mean": mean, "sd": sd, "penalty": penalty}


def fit(p: pd.DataFrame, crop: str, cut: int, k: dict) -> dict:
    """Train both halves on rows from table() that have a final yield."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    x, w = o.features(p, crop, cut, k), county_weights(p)
    a = time.perf_counter()
    ridge = fit_ridge(x.to_numpy(), p["gap"].to_numpy(), p["year"].to_numpy(), w)
    b = time.perf_counter()
    trees = HistGradientBoostingRegressor(**TREES).fit(x, p["gap"], sample_weight=w)
    return {"crop": crop, "month": cut, "features": list(x), "constants": k, "ridge": ridge, "trees": trees,
            "seconds": {"ridge": round(b - a, 2), "trees": round(time.perf_counter() - b, 2)}}


def backtest(p: pd.DataFrame, crop: str, cut: int, k: dict, years) -> pd.DataFrame:
    """Forecast each season with models trained only on earlier ones."""
    out = []
    for t in years:
        m, h = fit(p[(p["year"] < t) & p["gap"].notna()], crop, cut, k), p[(p["year"] == t) & p["gap"].notna()]
        out.append(h.assign(ridge=o.predict(m, h, "ridge"), trees=o.predict(m, h, "trees")))
    q = pd.concat(out)
    q["hat"] = (q["ridge"] + q["trees"]) / 2
    return q


def mix_weight(r: pd.DataFrame) -> float:
    """Share of the model in the mix with USDA's state forecast that would have missed least."""
    r = r.dropna(subset=["model", "usda", "final"])
    a, b = (r["model"] - r["usda"]) / r["trend"], (r["final"] - r["usda"]) / r["trend"]
    w = r["bu"] / r.groupby("year")["bu"].transform("sum")
    return float(np.clip((w * a * b).sum() / (w * a * a).sum(), 0, 1))


def summary(q: pd.DataFrame, crop: str, cut: int) -> dict:
    """How the model did on seasons it had not seen. Skill weighs counties by bushels and seasons equally."""
    miss0, miss1 = q["y"] - q["trend"], q["y"] - q["trend"] * (1 + q["hat"] / 100)
    w = q["bu"] / q.groupby("year")["bu"].transform("sum")
    t = pd.DataFrame({"a": (w * miss0 ** 2).groupby(q["year"]).sum(), "b": (w * miss1 ** 2).groupby(q["year"]).sum()})
    boot = t.to_numpy()[np.random.default_rng(0).integers(0, len(t), (4000, len(t)))].sum(1)
    lo, hi = np.percentile(1 - boot[:, 1] / boot[:, 0], [5, 95])
    left = q["gap"] - q["hat"]
    low, high = np.percentile(left, [10, 90])
    inside = [((h >= (r := np.percentile(left[q["year"] != y], [10, 90]))[0]) & (h <= r[1])).mean() for y, h in left.groupby(q["year"])]
    won, r = int((t["b"] < t["a"]).sum()), o.state_forecasts(q, q["hat"], crop, cut, None)
    d = {"works": bool(lo > 0 and won >= 12), "skill": 1 - t["b"].sum() / t["a"].sum(), "skill_low": lo, "skill_high": hi, "seasons": len(t), "won": won,
         "median_miss": miss1.abs().median(), "median_miss_trend": miss0.abs().median(), "rmse": (w * miss1 ** 2).sum() / len(t), "rmse_trend": (w * miss0 ** 2).sum() / len(t),
         "low": low, "high": high, "coverage": np.mean(inside), "worst_coverage": min(inside), "mix": None}
    d["rmse"], d["rmse_trend"] = d["rmse"] ** .5, d["rmse_trend"] ** .5
    d["by_season"] = [[int(y), *v] for y, v in zip(t.index, (t[["b", "a"]] ** .5).round(1).to_numpy().tolist())]      # year, model, trend
    if cut in o.SURVEY:
        past = pd.concat([g.assign(mix=(v := mix_weight(r[r["year"] != y])) * g["model"] + (1 - v) * g["usda"]) for y, g in r.groupby("year")]).dropna(subset=["usda", "final"])
        sw = past["bu"] / past.groupby("year")["bu"].transform("sum") / past["year"].nunique()
        rm = lambda c: float((sw * (past[c] - past["final"]) ** 2).sum() ** .5)
        d |= {"mix": mix_weight(r), "state_rmse": rm("model"), "state_rmse_usda": rm("usda"), "state_rmse_mix": rm("mix"), "state_rmse_trend": rm("trend")}
    g = pd.DataFrame({"a": miss0 ** 2, "b": miss1 ** 2}).groupby(q["st"]).agg(a=("a", "sum"), b=("b", "sum"), n=("a", "size"))
    d["weak"] = list(g.index[(g["b"] >= g["a"]) & (g["n"] >= 30)])         # states where the model did no better than the trend
    return {a: (round(float(v), 3 if a.startswith(("skill", "cov", "worst", "mix")) else 1) if isinstance(v, float) else v) for a, v in d.items()}


def main(test: bool, keep: str | None):
    import joblib
    import sklearn
    o.SAVED.mkdir(exist_ok=True)
    last = max(int(y) for y in o.load_yields("corn")["year"])
    card = {"version": VERSION, "trained": f"{FIRST} to {last}", "saved": str(dt.date.today()), "packages": {"scikit-learn": sklearn.__version__, "joblib": joblib.__version__, "numpy": np.__version__}, "models": {}}
    skill = json.loads(o.SKILL.read_text()) if not test else {"crops": {}}
    for crop in o.CROPS:
        for cut in MONTHS:
            t0 = time.perf_counter()
            p = o.table(crop, cut, last, FIRST)
            k, t1 = o.constants(p), time.perf_counter()
            m = fit(p[p["gap"].notna()], crop, cut, k)
            m |= {"version": VERSION, "trained": card["trained"], "rows": int(p["gap"].notna().sum())}
            path = o.SAVED / f"{crop}_{cut:02d}.joblib"
            joblib.dump(m, path, compress=3)
            t2 = time.perf_counter()
            again = o.predict(o.load_model(crop, cut), p[p["year"] == last])
            card["models"][f"{crop}_{cut:02d}"] = {"features": len(m["features"]), "rows": m["rows"], "counties": int(p.loc[p["gap"].notna(), "fips"].nunique()), "penalty": m["ridge"]["penalty"], "kb": round(path.stat().st_size / 1024),
                "seconds": {"build table": round(t1 - t0, 1), **m["seconds"], "load and predict": round(time.perf_counter() - t2, 2)}}
            assert np.allclose(again, o.predict(m, p[p["year"] == last]))
            if test:
                t3 = time.perf_counter()
                q = backtest(p, crop, cut, k, range(2010, last + 1))
                skill["crops"].setdefault(crop, {})[str(cut)] = summary(q, crop, cut)
                card["models"][f"{crop}_{cut:02d}"]["seconds"]["backtest"] = round(time.perf_counter() - t3, 1)
                if keep:
                    q.to_pickle(f"{keep}/backtest_{crop}_{cut:02d}.pkl")
            log.info("%s %s: %s %s", crop, cut, card["models"][f"{crop}_{cut:02d}"], skill["crops"].get(crop, {}).get(str(cut)))
    if test:
        o.SKILL.write_text(json.dumps({"version": VERSION, "test": f"2010 to {last}", "trained": card["trained"], "through": last, "crops": skill["crops"]}, indent=1) + "\n")
    (o.SAVED / "models.json").write_text(json.dumps(card, indent=1) + "\n")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-test", action="store_true", help="save the models without repeating the backtest")
    ap.add_argument("--keep", help="folder for the backtest's county forecasts")
    a = ap.parse_args()
    main(not a.no_test, a.keep)
