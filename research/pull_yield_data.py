"""Collect the county-by-year panel for the yield test. Runs on GitHub; writes study/*.csv.gz."""
import datetime as dt
import io
import json
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import geo, reference, satellite, sources        # noqa: E402

log = logging.getLogger("study")
OUT = geo.ROOT / "study"
SAT_YEARS = range(2014, 2027)
DEKADS = [(m, d) for m in range(5, 10) for d in (1, 11, 21)]
DAILY_YEARS = range(1990, 2027)


def crop_sample(size):
    """County number of each grid cell whose centre was corn or soybeans in the 2025 field map, else 0."""
    counties = geo.load_counties()
    index, fips = geo.county_index(counties, *size)
    boxes = json.loads((geo.ROOT / "reference/crops/index.json").read_text())["counties"]
    west, south, east, north = geo.BOUNDS
    out = np.zeros_like(index)
    rows, cols = np.nonzero(index)
    lon = west + (cols + .5) / size[0] * (east - west)
    lat = north - (rows + .5) / size[1] * (north - south)
    x, y = reference.mercator(lon, lat)
    num = index[rows, cols]
    order = np.argsort(num)
    for chunk in np.split(order, np.flatnonzero(np.diff(num[order])) + 1):
        f = fips[num[chunk[0]] - 1]
        pic = np.asarray(Image.open(geo.ROOT / f"reference/crops/{f}.png"))
        w, s, e, n = boxes[f][:4]
        i = np.clip(((x[chunk] - w) / (e - w) * pic.shape[1]).astype(int), 0, pic.shape[1] - 1)
        j = np.clip(((n - y[chunk]) / (n - s) * pic.shape[0]).astype(int), 0, pic.shape[0] - 1)
        keep = chunk[np.isin(pic[j, i], (1, 2))]
        out[rows[keep], cols[keep]] = num[keep]
    return out, index, fips


def copernicus():
    session, token, stamp = requests.Session(), None, 0
    grids = {"ndvi": crop_sample(satellite.PRODUCTS["ndvi"]["size"]), "soil": crop_sample(satellite.PRODUCTS["soil"]["size"])}
    log.info("counties with crop cells: %d", len(np.unique(grids["ndvi"][0])) - 1)
    today, rows = dt.date.today(), []
    for year in SAT_YEARS:
        for m, d in DEKADS:
            start, end = satellite.dekad(dt.date(year, m, d))
            if end > today:
                continue
            if time.time() - stamp > 400:
                token, stamp = satellite.get_token(session), time.time()
            for product, (crop, whole, fips) in grids.items():
                try:
                    g = satellite.fetch_grid(session, token, product, start, end)
                except RuntimeError as exc:
                    log.warning("%s %s: %s", product, start, str(exc)[:200])
                    continue
                s = geo.county_means(g, crop if product == "ndvi" else whole, fips)
                rows.append(pd.DataFrame({"fips": s.index, "year": year, "dekad": f"{m:02d}{d:02d}", "product": product, "value": s.round(4).values}))
    df = pd.concat(rows).dropna()
    df.to_csv(OUT / "copernicus.csv.gz", index=False)
    return df.groupby("product").size().to_dict()


def daily_weather():
    """County season totals from NOAA's daily grids: heat, growing degree days and rain by month."""
    base = "https://www.ncei.noaa.gov/data/nclimgrid-daily/access/averages"

    def month(job):
        year, m = job
        got = {}
        for var in ("tmax", "tmin", "prcp"):
            for kind in ("scaled", "prelim"):
                for attempt in range(3):
                    r = requests.get(f"{base}/{year}/{var}-{year}{m:02d}-cty-{kind}.csv", timeout=120)
                    if r.status_code in (200, 404):
                        break
                    time.sleep(5)
                if r.ok:
                    break
            if not r.ok:
                return f"{year}-{m:02d} {var}: HTTP {r.status_code}"
            t = pd.read_csv(io.StringIO(r.text), header=None, dtype={1: str})
            t.index = t[1].str.zfill(5)
            v = t.iloc[:, 6:37].apply(pd.to_numeric, errors="coerce")
            got[var] = v.where(v > -900).to_numpy(), t.index
        hi, idx = got["tmax"]
        lo, rain = got["tmin"][0], got["prcp"][0]
        if not (hi.shape == lo.shape == rain.shape):
            return f"{year}-{m:02d}: shapes differ"
        # Degree days above 29 C and between 10 and 29 C, by the usual sine curve between each day's low and high.
        t = np.sin(np.linspace(-np.pi / 2, np.pi / 2, 25))[:, None, None]
        curve = (hi + lo) / 2 + (hi - lo) / 2 * t
        with np.errstate(invalid="ignore"):
            hot = np.clip(curve - 29, 0, None).mean(0)
            warm = np.clip(np.minimum(curve, 29) - 10, 0, None).mean(0)
        return pd.DataFrame({"fips": idx, "year": year, "month": m, "hot": np.nansum(hot, 1), "gdd": np.nansum(warm, 1),
                             "rain": np.nansum(rain, 1), "dry_days": np.nansum(rain < 1, 1), "days": (~np.isnan(hi)).sum(1)}).round(2)

    with ThreadPoolExecutor(6) as ex:
        got = list(ex.map(month, [(y, m) for y in DAILY_YEARS for m in range(4, 10)]))
    bad = [g for g in got if isinstance(g, str)]
    df = pd.concat([g for g in got if not isinstance(g, str)])
    df.to_csv(OUT / "weather.csv.gz", index=False)
    return f"{len(df)} rows, {df.year.min()}-{df.year.max()}, states coded {sorted(df.fips.str[:2].unique())[:4]}.., problems {bad[:8]} ({len(bad)})"


def drought():
    """Drought severity and coverage around 15 June, July and August, 2000 on."""
    url = "https://usdmdataservices.unl.edu/api/CountyStatistics/GetDSCI"

    def one(job):
        st, year, m = job
        a = dt.date(year, m, 12)
        for attempt in range(3):
            try:
                r = requests.get(url, params={"aoi": st, "startdate": f"{m}/12/{year}", "enddate": f"{m}/18/{year}", "statisticsType": 1},
                                 headers={**sources.HEADERS, "Accept": "application/json"}, timeout=90)
                r.raise_for_status()
                t = pd.DataFrame(r.json()).rename(columns=str.lower)
                return pd.DataFrame({"fips": t["fips"].astype(str).str.zfill(5), "year": year, "month": m,
                                     "dsci": pd.to_numeric(t["dsci"])}).drop_duplicates("fips")
            except Exception as exc:
                last = f"{st} {a}: {type(exc).__name__} {str(exc)[:80]}"
                time.sleep(5)
        return last

    farm = [s for s in sources.STATES if reference.ABBR[s] in json.loads((geo.ROOT / "data/reference/assumptions.json").read_text())["states"]]
    with ThreadPoolExecutor(5) as ex:
        got = list(ex.map(one, [(s, y, m) for s in farm for y in range(2000, 2027) for m in (6, 7, 8)]))
    bad = [g for g in got if isinstance(g, str)]
    df = pd.concat([g for g in got if not isinstance(g, str)])
    df.to_csv(OUT / "drought.csv.gz", index=False)
    return f"{len(df)} rows, problems {bad[:5]} ({len(bad)})"


def conditions():
    """State crop condition, share good or excellent, weekly."""
    rows = []
    for crop, name in (("corn", "CORN"), ("soybean", "SOYBEANS")):
        for years in np.array_split(np.arange(1990, 2027), 6):
            df = reference.nass(commodity_desc=name, statisticcat_desc="CONDITION", agg_level_desc="STATE", year=years.tolist())
            df = df[df["unit_desc"].isin(["PCT GOOD", "PCT EXCELLENT"])]
            rows.append(df.groupby(["state_fips_code", "year", "week_ending"])["value"].sum().reset_index().assign(crop=crop))
    df = pd.concat(rows)
    df.to_csv(OUT / "conditions.csv.gz", index=False)
    return f"{len(df)} rows, {df.year.min()}-{df.year.max()}"


def water():
    """Plant-available water the soil can hold in the top 150 cm, county average in cm."""
    sql = """SELECT lo.areasymbol, SUM(1.0*mo.areaovacres*a.aws0150wta)/NULLIF(SUM(CASE WHEN a.aws0150wta IS NOT NULL THEN 1.0*mo.areaovacres END),0)
    FROM legend l JOIN laoverlap lo ON lo.lkey=l.lkey AND lo.areatypename='County or Parish' JOIN muaoverlap mo ON mo.lareaovkey=lo.lareaovkey
    JOIN muaggatt a ON a.mukey=mo.mukey WHERE l.areasymbol LIKE '{st}%' GROUP BY lo.areasymbol"""
    df = pd.DataFrame([r for s in reference.ABBR if s != "DC" for r in reference._sda(sql.format(st=s))], columns=["area", "aws"])
    df = df[df["area"].str.fullmatch(r"[A-Z]{2}\d{3}")]
    df["fips"] = df["area"].str[:2].map(reference.ABBR) + df["area"].str[2:]
    df["aws"] = df["aws"].astype(float).round(2)
    df.dropna()[["fips", "aws"]].to_csv(OUT / "water.csv.gz", index=False)
    return f"{len(df)} counties, median {df.aws.median()}"


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    satellite.log.setLevel(logging.WARNING)
    OUT.mkdir(exist_ok=True)
    for u in ("https://www.ncei.noaa.gov/data/nclimgrid-daily/access/averages/1990/", "https://www.ncei.noaa.gov/data/nclimgrid-daily/access/averages/2026/",
              "https://noaa-nclimgrid-daily-pds.s3.amazonaws.com/?list-type=2&max-keys=40&prefix=access/averages/2026/tmax"):
        import re
        r = requests.get(u, timeout=90)
        names = re.findall(r'(?:href="|<Key>)([^"?<]+cty[^"?<]+)', r.text)
        log.info("LIST %s %s %d %s", u, r.status_code, len(names), [n for n in names if "tmax" in n][:10])
        if names and "s3" not in u:
            log.info("HEAD %s", requests.get(u + names[0], timeout=90).text[:330])
    done = {"water": "water", "conditions": "conditions", "drought": "drought", "daily_weather": "weather", "copernicus": "copernicus"}
    for fn in (water, conditions, drought, daily_weather, copernicus):
        if (OUT / f"{done[fn.__name__]}.csv.gz").exists():
            continue
        t = time.time()
        try:
            log.info("%s: %s (%.0f s)", fn.__name__, fn(), time.time() - t)
        except Exception as exc:
            log.warning("%s FAILED: %s: %s", fn.__name__, type(exc).__name__, str(exc)[:500])
