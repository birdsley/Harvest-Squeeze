"""Fuel, fertilizer, drought and county-yield feeds. Each returns (value, as-of date)."""
import datetime as dt
import io
import json

import pandas as pd
import requests

from .geo import ROOT

HEADERS = {"User-Agent": "harvest-squeeze (github.com/birdsley/Harvest-Squeeze)"}


def _get(url, params=None, **kw):
    r = requests.get(url, params=params, headers={**HEADERS, **kw.pop("headers", {})}, timeout=90, **kw)
    r.raise_for_status()
    return r


def fred(series: str) -> pd.Series:
    """A FRED series by date. The CSV download needs no API key."""
    df = pd.read_csv(io.StringIO(_get("https://fred.stlouisfed.org/graph/fredgraph.csv", {"id": series}).text),
                     na_values=".")
    s = pd.Series(pd.to_numeric(df.iloc[:, 1]).values, index=pd.to_datetime(df.iloc[:, 0])).dropna()
    if s.empty:
        raise ValueError(f"FRED {series}: no observations")
    return s


def diesel():
    s = fred("GASDESW")                                # EIA weekly US on-highway diesel, $/gal
    return round(float(s.iloc[-1]), 3), s.index[-1].date().isoformat()


def fertilizer():
    """Nitrogen fertilizer producer prices, % change from a year earlier (context only)."""
    s = fred("PCU325311325311")
    return round(float(s.iloc[-1] / s.asof(s.index[-1] - pd.DateOffset(years=1)) - 1) * 100, 1), \
        s.index[-1].date().isoformat()


STATES = ("AL AZ AR CA CO CT DE DC FL GA ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH "
          "OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY").split()


def drought(today: dt.date):
    """Share of each county in moderate drought or worse (D1+), US Drought Monitor."""
    url = "https://usdmdataservices.unl.edu/api/CountyStatistics/GetDroughtSeverityStatisticsByAreaPercent"
    start = today - dt.timedelta(days=14)
    frames = []
    for st in STATES:
        r = _get(url, {"aoi": st, "startdate": f"{start:%-m/%-d/%Y}", "enddate": f"{today:%-m/%-d/%Y}",
                       "statisticsType": 1}, headers={"Accept": "application/json"})
        frames.append(pd.DataFrame(r.json()))
    return parse_drought(pd.concat(frames))


def parse_drought(df: pd.DataFrame):
    df = df.rename(columns=str.lower)
    date = df["mapdate"].astype(str).max()
    df = df[df["mapdate"].astype(str) == date]
    s = pd.Series(pd.to_numeric(df["d1"]).values, index=df["fips"].astype(str).str.zfill(5), name="drought")
    return s, pd.to_datetime(date).date().isoformat()


def county_yields(crop: str):
    """Average county yield over the latest five years, where at least three were published."""
    files = [json.loads(p.read_text()) for p in (ROOT / "reference/history").glob("[0-9][0-9].json")]
    years = {f: {int(y): v for y, v in c.get(crop, {}).items()} for states in files for f, c in states.items()}
    last = max(y for v in years.values() for y in v)
    recent = {f: [x for y, x in v.items() if y > last - 5] for f, v in years.items()}
    return pd.Series({f: round(sum(v) / len(v), 1) for f, v in recent.items() if len(v) >= 3}), str(last)
