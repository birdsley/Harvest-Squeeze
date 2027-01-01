"""How the published outlook would have done: python research/outlook_backtest.py (writes data/reference/outlook_skill.json).

Seasons 2010 to 2025, one at a time, trained only on earlier seasons from 2000. A month "works" when the 90% interval of
its skill is above zero and it beats the trend in at least 12 of 16 seasons (the plan's 6 of 8).
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import outlook as o        # noqa: E402

TEST = range(2010, 2026)


def backtest(crop, cut):
    p, _ = o.table(crop, cut, 2025)
    p = p[p.gap.notna()].reset_index(drop=True)
    use, hat = p.attrs.get("use") or o.table(crop, cut, 2025)[0].attrs["use"], []
    for t in TEST:
        h = p[p.year == t]
        hat.append(pd.Series(o.fit(p[p.year < t], use)(h), index=h.index))
    q = p.loc[pd.concat(hat).index].assign(hat=pd.concat(hat))
    q["miss0"], q["miss1"] = q.y - q.trend, q.y - q.trend * (1 + q.hat / 100)
    q["left"] = q.gap - q.hat
    return q


def summary(q):
    t = q.groupby("year").agg(a=("miss0", lambda e: (e ** 2).sum()), b=("miss1", lambda e: (e ** 2).sum()), n=("y", "size"))
    boot = t.values[np.random.default_rng(0).integers(0, len(t), (4000, len(t)))].sum(1)
    lo, hi = np.percentile(1 - boot[:, 1] / boot[:, 0], [5, 95])
    low, high = np.percentile(q.left, [10, 90])
    # Honest coverage: each season judged by a range built from the other seasons.
    inside = [((h.left >= (r := np.percentile(q.left[q.year != y], [10, 90]))[0]) & (h.left <= r[1])).mean() for y, h in q.groupby("year")]
    wins = int((t.b < t.a).sum())
    return {"works": bool(lo > 0 and wins >= 12), "skill": round(1 - t.b.sum() / t.a.sum(), 3), "skill_low": round(lo, 3), "skill_high": round(hi, 3),
            "seasons": len(t), "won": wins, "miss": round(float(np.sqrt(t.b.sum() / t.n.sum())), 1), "miss_trend": round(float(np.sqrt(t.a.sum() / t.n.sum())), 1),
            "low": round(low, 1), "high": round(high, 1), "coverage": round(float(np.mean(inside)), 2), "worst_coverage": round(float(min(inside)), 2)}


if __name__ == "__main__":
    out = {"version": 1, "test": "2010 to 2025", "crops": {c: {str(m): summary(backtest(c, m)) for m in (6, 7, 8, 9)} for c in ("corn", "soybean")}}
    o.SKILL.write_text(json.dumps(out, indent=1))
    print(pd.concat({c: pd.DataFrame(v).T for c, v in out["crops"].items()}).to_string())
