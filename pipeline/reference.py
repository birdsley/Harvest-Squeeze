"""Slow-changing data: python -m pipeline.reference [--only NAME ...]

Writes reference/, which the "Update reference data" workflow keeps on the reference-data branch.
Each part is rebuilt only when it is out of date, and a part that fails keeps its last version.

  regions.csv      county -> USDA farm resource region (ERS)
  ethanol.csv      ethanol plants with capacity (EIA), placed at their town (Census)
  soil.csv         NCCPI corn and soybean scores and prime-farmland share (NRCS)
  history/SS.json  county yields and cash rents by year (NASS)
  history/us.json  US yields, and costs per acre by region and year (ERS)
  crops/FIPS.png   what was planted where (NASS Cropland Data Layer), with crops/index.json
  green/FIPS.png   Copernicus greenness on the same footprint
  outlook.json     yield outlook and what is driving it (see outlook.py), with its inputs in model/
"""
import argparse
import datetime as dt
import io
import json
import logging
import os
import re
import shutil
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests
from PIL import Image

from . import geo, satellite, sources

log = logging.getLogger("reference")
REF = geo.ROOT / "reference"
ABBR = dict(zip(sources.STATES, ("01 04 05 06 08 09 10 11 12 13 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 "
                                 "35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56").split()))
MAX_AGE_DAYS = 25
FIRST_YEAR = 1990
EARTH = 6378137.0                                       # web Mercator radius, metres


# ---- Tables --------------------------------------------------------------------------------------

def regions():
    """ERS took the county list offline; this is its 2011 copy. The regions haven't been redrawn."""
    r = sources._get("https://web.archive.org/web/20110902183345id_/"
                     "http://www.ers.usda.gov/Briefing/ARMS/resourceregions/reglink.xls")
    raw = pd.read_excel(io.BytesIO(r.content), header=None)
    pairs = raw[pd.to_numeric(raw[0], errors="coerce").notna() & pd.to_numeric(raw[1], errors="coerce").between(1, 9)]
    names = {1: "Heartland", 2: "Northern Crescent", 3: "Northern Great Plains", 4: "Prairie Gateway",
             5: "Eastern Uplands", 6: "Southern Seaboard", 7: "Fruitful Rim", 8: "Basin and Range",
             9: "Mississippi Portal"}
    df = pd.DataFrame({"fips": pairs[0].astype(int).astype(str).str.zfill(5), "region": pairs[1].astype(int).map(names)})
    if len(df) < 3000:
        raise ValueError(f"only {len(df)} counties in the region file; layout changed?\n{raw.head(8)}")
    df.to_csv(REF / "regions.csv", index=False)
    return f"{len(df)} counties, {df.region.value_counts().to_dict()}"


def parse_ethanol(raw: pd.DataFrame) -> pd.DataFrame:
    """EIA's sheet names each state once, above its plants, with subtotal rows in between."""
    top = raw.index[raw[0].astype(str).str.strip().eq("State")][0]
    df = raw.iloc[top + 1:, :4].set_axis(["state", "company", "city", "capacity"], axis=1)
    df["state"] = df["state"].where(~df["state"].astype(str).str.contains("PADD|Total|U.S.", na=False)).ffill()
    df["capacity"] = pd.to_numeric(df["capacity"], errors="coerce")
    df = df.dropna()
    return df.apply(lambda c: c.str.strip() if c.name != "capacity" else c).reset_index(drop=True)


def _town(s: pd.Series) -> pd.Series:
    s = s.str.lower().str.replace(r"\bsaint\b", "st", regex=True).str.replace(r"\bmount\b", "mt", regex=True)
    s = s.str.replace(r"\bft\b", "fort", regex=True).replace({"fairibault": "faribault", "bringham lake": "bingham lake",
                                                                "jewell": "jewell junction", "steamboat": "steamboat rock"})
    return s.str.replace(r"[^a-z ]", "", regex=True).str.replace(r"\s+", "", regex=True)


def ethanol():
    r = sources._get("https://www.eia.gov/petroleum/ethanolcapacity/ethanolcapacity.xlsx")
    title = pd.read_excel(io.BytesIO(r.content), header=None, nrows=1).iloc[0, 0]
    df = parse_ethanol(pd.read_excel(io.BytesIO(r.content), header=None))
    frames = []
    for kind in ("place", "cousubs"):                   # towns first, then townships for the leftovers
        for year in range(dt.date.today().year, 2022, -1):
            g = requests.get(f"https://www2.census.gov/geo/docs/maps-data/data/gazetteer/{year}_Gazetteer/"
                             f"{year}_Gaz_{kind}_national.zip", timeout=90)
            if g.ok:
                break
        z = zipfile.ZipFile(io.BytesIO(g.content))
        text = z.read(z.namelist()[0]).decode("utf-8", "replace")
        t = pd.read_csv(io.StringIO(text), sep="|" if "|" in text[:200] else "\t", dtype=str)
        t.columns = t.columns.str.strip()
        t["NAME"] = t["NAME"].str.replace(r" (city|town|village|CDP|township|borough|charter township|municipality|"
                                          r"city \(balance\))$", "", regex=True)
        frames.append(t[["USPS", "NAME", "INTPTLAT", "INTPTLONG"]])
    towns = pd.concat(frames)
    towns["key"] = towns["USPS"] + _town(towns["NAME"])
    towns = towns.drop_duplicates("key").set_index("key")
    state_abbr = {v: k for k, v in ABBR.items()}
    topo = json.loads((geo.ROOT / "data/reference/counties-10m.json").read_text())
    usps = {g["properties"]["name"]: state_abbr.get(g["id"]) for g in topo["objects"]["states"]["geometries"]}
    key = df["state"].map(usps) + _town(df["city"])
    df["lat"], df["lon"] = (pd.to_numeric(key.map(towns[c])) for c in ("INTPTLAT", "INTPTLONG"))
    lost = df[df.lat.isna()]
    if len(lost) > len(df) * 0.1:
        raise ValueError(f"{len(lost)} of {len(df)} plants have no town match: {lost[['city', 'state']].values.tolist()}")
    df["state"] = df["state"].map(usps)
    df.dropna().to_csv(REF / "ethanol.csv", index=False)
    return f"{title}: {len(df) - len(lost)} plants placed, unplaced {lost[['city', 'state']].values.tolist()}"


SOIL_SQL = """
SELECT lo.areasymbol,
 SUM(CASE WHEN ci.rulename LIKE '%Corn Submodel%' THEN mo.areaovacres*c.comppct_r*ci.interphr END) /
 NULLIF(SUM(CASE WHEN ci.rulename LIKE '%Corn Submodel%' AND ci.interphr IS NOT NULL THEN 1.0*mo.areaovacres*c.comppct_r END),0),
 SUM(CASE WHEN ci.rulename LIKE '%Soybeans Submodel%' THEN mo.areaovacres*c.comppct_r*ci.interphr END) /
 NULLIF(SUM(CASE WHEN ci.rulename LIKE '%Soybeans Submodel%' AND ci.interphr IS NOT NULL THEN 1.0*mo.areaovacres*c.comppct_r END),0)
FROM legend l
JOIN laoverlap lo ON lo.lkey=l.lkey AND lo.areatypename='County or Parish'
JOIN muaoverlap mo ON mo.lareaovkey=lo.lareaovkey
JOIN component c ON c.mukey=mo.mukey
JOIN cointerp ci ON ci.cokey=c.cokey AND ci.ruledepth=1
 AND ci.mrulename='NCCPI - National Commodity Crop Productivity Index (Ver 3.0)'
WHERE l.areasymbol LIKE '{st}%' GROUP BY lo.areasymbol"""
PRIME_SQL = """
SELECT lo.areasymbol, 1.0*SUM(CASE WHEN m.farmlndcl LIKE 'All areas are prime%' OR m.farmlndcl LIKE 'Prime farmland if%'
 THEN mo.areaovacres ELSE 0 END)/NULLIF(SUM(1.0*mo.areaovacres),0)
FROM legend l
JOIN laoverlap lo ON lo.lkey=l.lkey AND lo.areatypename='County or Parish'
JOIN muaoverlap mo ON mo.lareaovkey=lo.lareaovkey
JOIN mapunit m ON m.mukey=mo.mukey
WHERE l.areasymbol LIKE '{st}%' GROUP BY lo.areasymbol"""


def _sda(sql: str) -> list:
    for wait in (5, 30, 0):
        try:
            r = requests.post("https://sdmdataaccess.sc.egov.usda.gov/Tabular/post.rest",
                              json={"query": sql, "format": "JSON"}, timeout=300)
            r.raise_for_status()
            return r.json().get("Table", [])
        except (requests.RequestException, ValueError) as exc:
            last = exc
            time.sleep(wait)
    raise RuntimeError(f"Soil Data Access: {last}")


def soil():
    def one(st):
        a = pd.DataFrame(_sda(SOIL_SQL.format(st=st)), columns=["area", "corn", "soybean"])
        b = pd.DataFrame(_sda(PRIME_SQL.format(st=st)), columns=["area", "prime"])
        return a.merge(b, on="area", how="outer")

    with ThreadPoolExecutor(4) as ex:
        df = pd.concat(ex.map(one, [s for s in ABBR if s != "DC"]))
    df = df[df["area"].str.fullmatch(r"[A-Z]{2}\d{3}")]
    df.insert(0, "fips", df["area"].str[:2].map(ABBR) + df["area"].str[2:])
    df = df.dropna(subset=["fips"]).drop(columns="area").set_index("fips").astype(float).groupby(level=0).mean()
    if df["corn"].notna().sum() < 2500:
        raise ValueError(f"soil scores for only {df['corn'].notna().sum()} counties")
    df.round(3).to_csv(REF / "soil.csv")
    return f"{len(df)} counties, corn median {df.corn.median():.2f}, McLean IL {df.loc['17113'].round(2).to_dict()}"


# ---- History -------------------------------------------------------------------------------------

def nass(**params) -> pd.DataFrame:
    key = os.environ["USDA_API_KEY"].strip()
    r = requests.get("https://quickstats.nass.usda.gov/api/api_GET/", timeout=300,
                     params={"key": key, "format": "JSON", "source_desc": "SURVEY", **params})
    if not r.ok:
        raise RuntimeError(f"NASS: HTTP {r.status_code} {r.text.replace(key, '***')[:200]}")
    df = pd.DataFrame(r.json()["data"])
    df["value"] = pd.to_numeric(df["Value"].astype(str).str.replace(",", ""), errors="coerce")
    df["year"] = df["year"].astype(int)
    return df.dropna(subset=["value"])


def by_county(df: pd.DataFrame, digits: int) -> dict:
    """{fips: {year: value}} without the 'other counties' rows."""
    code = df["county_code"].astype(str).str.strip()
    df = df[code.ne("") & code.ne("998")]
    fips = df["state_fips_code"].astype(str).str.zfill(2) + df["county_code"].astype(str).str.zfill(3)
    s = df.groupby([fips.rename("fips"), "year"])["value"].mean().round(digits)
    out = {}
    for (f, y), v in s.items():
        out.setdefault(f, {})[int(y)] = float(v)
    return out


def parse_costs(df: pd.DataFrame) -> dict:
    """{region: {year: [total cost, land part]}} in dollars per planted acre."""
    df = df[df["Units"].str.contains("per planted acre")]
    pick = {"Total, costs listed": 0, "Opportunity cost of land": 1}
    out = {}
    for item, pos in pick.items():
        for r in df[df["Item"].str.strip().eq(item)].itertuples():
            out.setdefault(r.Region, {}).setdefault(int(r.Year), [None, None])[pos] = round(float(r.Value), 2)
    return {reg: {y: v for y, v in sorted(ys.items()) if None not in v} for reg, ys in out.items()}


# The cost lines on the site, and the ERS items that make up each one. Land is left out: rents are local.
COST_LINES = {
    "seed": ["Seed"], "fertilizer": ["Fertilizer"], "chemicals": ["Chemicals"], "fuel": ["Fuel, lube, and electricity"],
    "other_operating": ["Custom services", "Repairs", "Purchased irrigation water", "Interest on operating capital"],
    "machinery": ["Capital recovery of machinery and equipment"],
    "labor": ["Hired labor", "Opportunity cost of unpaid labor"],
    "tax_overhead": ["Taxes and insurance", "General farm overhead"]}


def cost_factors(df: pd.DataFrame, years: int = 3) -> dict:
    """{region: {cost line: region cost / US cost}} over the latest years, to scale the national forecast."""
    df = df[df["Units"].str.contains("per planted acre") & (df["Year"] > df["Year"].max() - years)]
    line = df["Item"].str.strip().map({item: k for k, items in COST_LINES.items() for item in items})
    t = df.assign(line=line).dropna(subset=["line"]).pivot_table(index="Region", columns="line", values="Value", aggfunc="sum")
    return t.drop(index="U.S. total").div(t.loc["U.S. total"]).round(3).to_dict("index")


def history():
    year = dt.date.today().year
    common = {"statisticcat_desc": "YIELD", "unit_desc": "BU / ACRE", "prodn_practice_desc": "ALL PRODUCTION PRACTICES"}
    counties, us = {}, {"yield": {}, "cost": {}, "factors": {}}
    page = sources._get("https://www.ers.usda.gov/data-products/commodity-costs-and-returns").text
    for crop, name, util, ers in (("corn", "CORN", {"util_practice_desc": "GRAIN"}, "corn"), ("soybean", "SOYBEANS", {}, "soybeans")):
        spans = [list(range(y, min(y + 8, year + 1))) for y in range(FIRST_YEAR, year + 1, 8)]   # NASS caps a reply at 50,000 rows
        rows = pd.concat([nass(commodity_desc=name, agg_level_desc="COUNTY", year=years, **common, **util)
                          for years in spans])
        for f, v in by_county(rows, 1).items():
            counties.setdefault(f, {})[crop] = v
        n = nass(commodity_desc=name, agg_level_desc="NATIONAL", year__GE=FIRST_YEAR, freq_desc="ANNUAL",
                 reference_period_desc="YEAR", **common, **util)
        us["yield"][crop] = {int(y): float(v) for y, v in n.groupby("year")["value"].first().items()}
        link = re.search(rf'href="([^"]+/{ers}\.csv[^"]*)"', page).group(1)
        csv = sources._get(requests.compat.urljoin("https://www.ers.usda.gov", link)).text
        table = pd.read_csv(io.StringIO(csv))
        us["cost"][crop], us["factors"][crop] = parse_costs(table), cost_factors(table)
    rent = nass(commodity_desc="RENT", agg_level_desc="COUNTY",
                short_desc="RENT, CASH, CROPLAND, NON-IRRIGATED - EXPENSE, MEASURED IN $ / ACRE")
    for f, v in by_county(rent, 1).items():
        counties.setdefault(f, {})["rent"] = v
    out = REF / "history"
    out.mkdir(exist_ok=True)
    states = {}
    for f, v in counties.items():
        states.setdefault(f[:2], {})[f] = v
    for s, v in states.items():
        (out / f"{s}.json").write_text(json.dumps(v, separators=(",", ":")))
    (out / "us.json").write_text(json.dumps(us, separators=(",", ":")))
    return (f"{len(counties)} counties, latest US corn {max(us['yield']['corn'].items())}, "
            f"cost regions {list(us['cost']['corn'])}, McLean IL 2020+ "
            f"{ {y: v for y, v in counties['17113']['corn'].items() if y >= 2020} }")


# ---- County pictures -----------------------------------------------------------------------------

CORN = {1, 12, 13, 225, 226, 228, 237}
SOY = {5, 26, 239, 240, 241, 254}
NOT_CROPS = {0, 63, 64, 65, 81, 82, 83, 87, 88, 92, 111, 112, 121, 122, 123, 124, 131, 141, 142, 143, 152, 176, 190, 195}
CLASS = np.array([0 if c in NOT_CROPS or 93 <= c <= 203 else 1 if c in CORN else 2 if c in SOY else 3 for c in range(256)], "uint8")


def mercator(lon, lat):
    return EARTH * np.radians(lon), EARTH * np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))


def footprint(rings, metres: float, longest: int):
    """Web Mercator box around a county with a 2% margin, and a pixel size near `metres` on the ground."""
    pts = np.concatenate([p[0] for p in rings])
    x, y = mercator(pts[:, 0], pts[:, 1])
    pad = 0.02 * max(np.ptp(x), np.ptp(y))
    w, s, e, n = x.min() - pad, y.min() - pad, x.max() + pad, y.max() + pad
    res = max(metres / np.cos(np.radians(pts[:, 1].mean())), max(e - w, n - s) / longest)
    width, height = max(1, round((e - w) / res)), max(1, round((n - s) / res))
    return (w, s, e, n), width, height


def mask(rings, box, width, height):
    """True inside the county."""
    from PIL import ImageDraw
    w, s, e, n = box
    img = Image.new("1", (width, height), 0)
    draw = ImageDraw.Draw(img)
    for poly in rings:
        x, y = mercator(poly[0][:, 0], poly[0][:, 1])
        draw.polygon(list(zip((x - w) / (e - w) * width, (n - y) / (n - s) * height)), fill=1)
    return np.asarray(img)


def _crop_picture(job):
    import rasterio
    from rasterio.transform import from_bounds
    from rasterio.warp import Resampling, reproject
    path, out, fips, rings = job
    box, width, height = footprint(rings, 90, 700)
    raw = np.zeros((height, width), "uint8")
    with rasterio.open(path) as src:
        reproject(rasterio.band(src, 1), raw, dst_transform=from_bounds(*box, width, height), dst_crs="EPSG:3857",
                  src_nodata=0, dst_nodata=0, resampling=Resampling.mode)
    cls = np.where(mask(rings, box, width, height), CLASS[raw], 0).astype("uint8")
    img = Image.fromarray(cls, "P")
    img.putpalette([0, 0, 0, 255, 198, 41, 110, 160, 50, 150, 130, 110])
    img.save(out / f"{fips}.png", optimize=True, bits=2)
    lat = np.degrees(2 * np.arctan(np.exp((box[1] + box[3]) / 2 / EARTH)) - np.pi / 2)
    acres = (box[2] - box[0]) / width * (box[3] - box[1]) / height * np.cos(np.radians(lat)) ** 2 / 4046.86
    return fips, [round(v) for v in box] + [int(round(a, -2)) for a in np.bincount(cls.ravel(), minlength=4)[1:4] * acres]


def crops():
    page = sources._get("https://www.nass.usda.gov/Research_and_Science/Cropland/Release/index.php").text
    year, link = max(re.findall(r'href="([^"]*/(\d{4})_30m_cdls\.zip)"', page), key=lambda m: m[1])[::-1]
    index = REF / "crops/index.json"
    if index.exists() and json.loads(index.read_text())["year"] == int(year):
        return None
    tmp = geo.ROOT / "tmp_cdl"
    tmp.mkdir(exist_ok=True)
    try:
        with requests.get(requests.compat.urljoin("https://www.nass.usda.gov", link), headers=sources.HEADERS,
                          stream=True, timeout=120) as r, open(tmp / "cdl.zip", "wb") as f:
            r.raise_for_status()
            shutil.copyfileobj(r.raw, f, 1 << 24)
        with zipfile.ZipFile(tmp / "cdl.zip") as z:
            tif = next(n for n in z.namelist() if n.lower().endswith((".tif", ".img")))
            z.extractall(tmp)
        (tmp / "cdl.zip").unlink()
        out = REF / "crops"
        out.mkdir(exist_ok=True)
        jobs = [(str(tmp / tif), out, f, c["rings"]) for f, c in geo.load_counties().items()]
        with ProcessPoolExecutor() as ex:
            boxes = dict(ex.map(_crop_picture, jobs, chunksize=20))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    index.write_text(json.dumps({"year": int(year), "columns": ["w", "s", "e", "n", "corn", "soybean", "other"],
                                 "counties": boxes}, separators=(",", ":")))
    total = np.array([b[4:] for b in boxes.values()]).sum(0) / 1e6
    return f"{year}: {len(boxes)} counties; corn, soybean, other million acres {total.round(1).tolist()}"


def green():
    """Copernicus greenness at its full 300 m, cut to each county's crop-picture footprint."""
    boxes = json.loads((REF / "crops/index.json").read_text())["counties"]
    day = satellite.vegetation_day(dt.datetime.now(dt.timezone.utc).date())
    index = REF / "green/index.json"
    have = json.loads(index.read_text())["date"] if index.exists() else ""
    session = requests.Session()
    token = satellite.get_token(session)
    for _ in range(5):
        start, end = satellite.dekad(day)
        if end.isoformat() == have:
            return None
        probe = satellite.fetch_grid(session, token, "ndvi", start, end)
        if np.isfinite(probe).mean() > 0.3:             # oceans and clouds are always missing
            break
        day = start - dt.timedelta(days=1)
    else:
        raise RuntimeError("no usable greenness in the last 50 days")
    mosaic = satellite.fetch_mosaic(session, token, start, end)
    west, south, east, north = geo.BOUNDS
    rows, cols = mosaic.shape
    out = REF / "green"
    out.mkdir(exist_ok=True)
    for fips, (w, s, e, n, *_rest) in boxes.items():
        lat = np.radians(np.degrees(2 * np.arctan(np.exp((s + n) / 2 / EARTH)) - np.pi / 2))
        res = 300 / np.cos(lat)
        width, height = max(1, round((e - w) / res)), max(1, round((n - s) / res))
        x = w + (np.arange(width) + 0.5) * (e - w) / width
        y = n - (np.arange(height) + 0.5) * (n - s) / height
        lon, la = np.degrees(x / EARTH), np.degrees(2 * np.arctan(np.exp(y / EARTH)) - np.pi / 2)
        c = np.clip(((lon - west) / (east - west) * cols).astype(int), 0, cols - 1)
        r = np.clip(((north - la) / (north - south) * rows).astype(int), 0, rows - 1)
        Image.fromarray(mosaic[np.ix_(r, c)]).save(out / f"{fips}.png", optimize=True)
    index.write_text(json.dumps({"date": end.isoformat()}))
    return f"{end}: {len(boxes)} counties, {np.mean(mosaic <= 250):.0%} of the grid valid"


def outlook():
    from . import outlook as model
    stamp = REF / "built.json"
    return model.outlook(dt.date.today(), json.loads(stamp.read_text()) if stamp.exists() else {})


PARTS = {"regions": regions, "ethanol": ethanol, "soil": soil, "history": history, "crops": crops, "green": green, "outlook": outlook}
VERSION = {"history": 2}                                # raise a number to force a rebuild after changing that part
SELF_TIMED = {"crops", "green", "outlook"}                         # these check their own source for something newer


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", choices=PARTS, help="rebuild these parts now")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    REF.mkdir(exist_ok=True)
    stamp = REF / "built.json"
    built = json.loads(stamp.read_text()) if stamp.exists() else {}
    today = dt.date.today()
    failed = False
    for name, fn in PARTS.items():
        if args.only and name not in args.only:
            continue
        age = (today - dt.date.fromisoformat(built.get(name, "2000-01-01"))).days
        if not args.only and name not in SELF_TIMED and age < MAX_AGE_DAYS \
                and built.get(name + "_version", 1) == VERSION.get(name, 1):
            continue
        stamp.write_text(json.dumps(built))             # the outlook retrains when the yield history is rebuilt
        start = time.time()
        try:
            note = fn()
            if note:
                built[name] = today.isoformat()
                built[name + "_version"] = VERSION.get(name, 1)
            log.info("%s: %s (%.0f s)", name, note or "already current", time.time() - start)
        except Exception as exc:                        # keep the last version of this part
            failed = True
            log.warning("%s FAILED, keeping the last version: %s: %s", name, type(exc).__name__, str(exc)[:600])
    stamp.write_text(json.dumps(built))
    if failed and not built:
        raise SystemExit("nothing was built")


if __name__ == "__main__":
    main()
