"""Inputs for PLAN_2. Runs on GitHub; writes study2/. Public sources only: NOAA and USDA NASS."""
import io
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import geo, outlook, reference        # noqa: E402

log = logging.getLogger("study2")
OUT = geo.ROOT / "study2"
YEARS = np.arange(1981, 2027)
CROPS = {"corn": "CORN", "soybean": "SOYBEANS"}
KEEP = ["state_fips_code", "county_code", "year", "reference_period_desc", "week_ending", "unit_desc", "class_desc", "util_practice_desc",
        "prodn_practice_desc", "short_desc", "domain_desc", "value"]


def ask(years=None, chunk=6, **q):
    out = []
    for part in (np.array_split(years, max(1, len(years) // chunk)) if years is not None else [None]):
        p = dict(q, year=[int(y) for y in part]) if part is not None else q
        for attempt in range(4):
            try:
                out.append(reference.nass(**p))
                break
            except RuntimeError as exc:
                if "400" in str(exc) and "no data" in str(exc).lower() or "bad request" in str(exc).lower():
                    log.info("nothing for %s", {k: v for k, v in p.items() if k != "year"} | {"from": p.get("year", ["all"])[0]})
                    break
                if "413" in str(exc) or "exceeds" in str(exc).lower():
                    out += [ask(part[i:i + 1], 1, **q) for i in range(len(part))]
                    break
                time.sleep(15)
        else:
            log.warning("gave up on %s", p)
    d = pd.concat(out) if out else pd.DataFrame(columns=KEEP)
    return d[[c for c in KEEP if c in d]]


def save(d, name):
    d.to_csv(OUT / f"{name}.csv.gz", index=False)
    return f"{len(d)} rows, {d.year.min()}-{d.year.max()}"


def crops(**q):
    return pd.concat([ask(commodity_desc=name, **q).assign(crop=crop) for crop, name in CROPS.items()])


def state_yields():
    """Final yields and every monthly forecast as USDA published it."""
    d = pd.concat([crops(statisticcat_desc="YIELD", agg_level_desc=a, years=np.arange(1970, 2027), chunk=10, freq_desc="ANNUAL").assign(level=a) for a in ("STATE", "NATIONAL")])
    d = d[d.unit_desc.eq("BU / ACRE") & d.prodn_practice_desc.eq("ALL PRODUCTION PRACTICES") & d.domain_desc.eq("TOTAL")]
    print(d.reference_period_desc.value_counts().head(12).to_dict())
    return save(d, "state_yields")


def state_area():
    d = pd.concat([crops(statisticcat_desc="AREA HARVESTED", agg_level_desc=a, years=np.arange(1970, 2027), chunk=10, freq_desc="ANNUAL").assign(level=a) for a in ("STATE", "NATIONAL")])
    return save(d[d.prodn_practice_desc.eq("ALL PRODUCTION PRACTICES") & d.unit_desc.eq("ACRES") & d.domain_desc.eq("TOTAL")], "state_area")


def county(stat, unit, name):
    d = crops(statisticcat_desc=stat, agg_level_desc="COUNTY", years=np.arange(1970, 2026), chunk=2)
    d = d[d.unit_desc.eq(unit) & d.prodn_practice_desc.eq("ALL PRODUCTION PRACTICES") & d.domain_desc.eq("TOTAL")]
    code = d.county_code.astype(str).str.strip()
    d = d[code.ne("") & code.ne("998")]
    d = d[(d.crop == "soybean") | d.util_practice_desc.eq("GRAIN")]
    d["fips"] = d.state_fips_code.astype(str).str.zfill(2) + d.county_code.astype(str).str.zfill(3)
    return save(d.groupby(["crop", "fips", "year"]).value.mean().reset_index(), name)


def progress():
    d = crops(statisticcat_desc="PROGRESS", agg_level_desc="STATE", years=YEARS, chunk=6)
    d = d[d.unit_desc.isin([f"PCT {s}" for s in ("PLANTED", "EMERGED", "SILKING", "DOUGH", "DENTED", "MATURE", "BLOOMING", "SETTING PODS", "DROPPING LEAVES", "HARVESTED")])]
    return save(d[["crop", "state_fips_code", "year", "week_ending", "unit_desc", "value"]], "progress")


def ratings():
    d = crops(statisticcat_desc="CONDITION", agg_level_desc="STATE", years=np.arange(1986, 2027), chunk=6)
    return save(d[["crop", "state_fips_code", "year", "week_ending", "unit_desc", "value"]], "ratings")


def moisture():
    d = ask(commodity_desc="SOIL", statisticcat_desc="MOISTURE", agg_level_desc="STATE", years=np.arange(1995, 2027), chunk=3)
    d = d[d.short_desc.str.contains("TOPSOIL") & ~d.short_desc.str.contains("PREVIOUS|AVG")]
    return save(d[["state_fips_code", "year", "week_ending", "unit_desc", "value"]], "moisture")


def irrigation():
    d = crops(source_desc="CENSUS", statisticcat_desc="AREA HARVESTED", agg_level_desc="COUNTY", years=np.array([1997, 2002, 2007, 2012, 2017, 2022]), chunk=1, domain_desc="TOTAL")
    d = d[d.unit_desc.eq("ACRES") & ((d.crop == "soybean") | d.util_practice_desc.eq("GRAIN")) & d.prodn_practice_desc.isin(["ALL PRODUCTION PRACTICES", "IRRIGATED"])]
    d["fips"] = d.state_fips_code.astype(str).str.zfill(2) + d.county_code.astype(str).str.zfill(3)
    return save(d.groupby(["crop", "fips", "year", "prodn_practice_desc"]).value.max().reset_index(), "irrigation")


def weather():
    """Ten-day county sums, April to September, 1981 on: degree days, rain, dry days, nights and vapor pressure deficit."""
    base = "https://www.ncei.noaa.gov/data/nclimgrid-daily/access/averages"

    def month(job):
        year, m = job
        got = {}
        for var in ("tmax", "tmin", "prcp"):
            for kind in ("scaled", "prelim"):
                for attempt in range(4):
                    try:
                        r = requests.get(f"{base}/{year}/{var}-{year}{m:02d}-cty-{kind}.csv", timeout=120)
                        if r.status_code in (200, 404):
                            break
                    except requests.RequestException:
                        pass
                    time.sleep(6)
                if r.ok:
                    break
            if not r.ok:
                return f"{year}-{m:02d} {var} HTTP {r.status_code}"
            t = pd.read_csv(io.StringIO(r.text), header=None, dtype={1: str}).set_index(1)
            v = t.iloc[:, 5:36].apply(pd.to_numeric, errors="coerce")
            got[var] = v.where(v > -900)
        idx = got["tmax"].index
        hi, lo, rain = (got[k].reindex(idx).to_numpy() for k in ("tmax", "tmin", "prcp"))
        wave = np.sin(np.linspace(-np.pi / 2, np.pi / 2, 25))[:, None, None]
        curve = (hi + lo) / 2 + (hi - lo) / 2 * wave
        sat = lambda t: 0.6108 * np.exp(17.27 * t / (t + 237.3))          # kPa; dew point taken as the night low
        day = {"hot": np.clip(curve - 29, 0, None).mean(0), "gdd": np.clip(np.minimum(curve, 29) - 10, 0, None).mean(0),
               "rain": rain, "dry": np.where(np.isnan(rain), np.nan, rain < 1), "night": lo, "vpd": sat(hi) - sat(lo)}
        fips, out = outlook.noaa_fips(idx.to_series().str.zfill(5)).values, []
        for k, (a, b) in enumerate(((0, 10), (10, 20), (20, 31))):
            out.append(pd.DataFrame({"fips": fips, "year": year, "dekad": (m - 4) * 3 + k, "days": (~np.isnan(hi[:, a:b])).sum(1),
                                     **{n: np.nansum(v[:, a:b], 1).round(1) for n, v in day.items()}}))
        return pd.concat(out).dropna(subset=["fips"])

    with ThreadPoolExecutor(8) as ex:
        got = list(ex.map(month, [(y, m) for y in YEARS for m in range(4, 10)]))
    bad = [g for g in got if isinstance(g, str)]
    d = pd.concat([g for g in got if not isinstance(g, str)])
    d = d.astype({"year": "int16", "dekad": "int8", "days": "int8", **{c: "float32" for c in ("hot", "gdd", "rain", "dry", "night", "vpd")}})
    d.to_parquet(OUT / "weather.parquet", compression="zstd", index=False)
    return f"{len(d)} rows, {d.year.min()}-{d.year.max()}, problems {bad[:6]} ({len(bad)})"


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    OUT.mkdir(exist_ok=True)
    jobs = {"state_yields": state_yields, "state_area": state_area, "county_yields": lambda: county("YIELD", "BU / ACRE", "county_yields"),
            "county_area": lambda: county("AREA HARVESTED", "ACRES", "county_area"), "progress": progress, "ratings": ratings,
            "moisture": moisture, "irrigation": irrigation, "weather": weather}
    for name, fn in jobs.items():
        if list(OUT.glob(f"{name}.*")):
            continue
        t = time.time()
        try:
            log.info("%s: %s (%.0f s)", name, fn(), time.time() - t)
        except Exception as exc:
            log.warning("%s FAILED: %s: %s", name, type(exc).__name__, str(exc)[:500])
