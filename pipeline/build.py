"""Build site/data/latest.json: python -m pipeline.build [--offline] [--previous URL]

A feed that fails keeps its last published value and is marked "stale". A feed that has never
loaded stays empty. Nothing is ever filled with made-up numbers.
"""
import argparse
import datetime as dt
import json
import logging
import os
import shutil

import numpy as np
import pandas as pd
import requests

from . import geo, satellite, sources

log = logging.getLogger("build")
OUT = geo.ROOT / "site/data/latest.json"
COUNTY_FEEDS = {"ndvi": ["ndvi", "ndvi_diff"], "soil": ["soil", "soil_diff"], "drought": ["drought"],
                "corn_yield": ["corn_yield"], "soybean_yield": ["soybean_yield"]}


def reference_columns() -> pd.DataFrame:
    """Soil scores, farm region and planted acres by county; also puts the county files beside the site."""
    ref = geo.ROOT / "reference"
    for name in ("history", "crops", "green"):
        shutil.copytree(ref / name, OUT.parent / name, dirs_exist_ok=True)
    for state in {f[:2] for f in geo.load_counties()}:  # a state with no published yields still needs a file
        path = OUT.parent / f"history/{state}.json"
        if not path.exists():
            path.write_text("{}")
    if (ref / "outlook.json").exists():
        o, skill = json.loads((ref / "outlook.json").read_text()), json.loads((geo.ROOT / "data/reference/outlook_skill.json").read_text())
        for crop, t in o["crops"].items():                  # the scores come from this commit, the forecast from the reference run
            t["past"] = skill["crops"][crop][str(int(o["through"][5:7]))]
        (OUT.parent / "outlook.json").write_text(json.dumps(o, separators=(",", ":")))
    fips = {"fips": str}
    soil = pd.read_csv(ref / "soil.csv", dtype=fips, index_col="fips")
    region = pd.read_csv(ref / "regions.csv", dtype=fips).drop_duplicates("fips").set_index("fips")
    crops = json.loads((ref / "crops/index.json").read_text())
    acres = pd.DataFrame.from_dict(crops["counties"], orient="index", columns=crops["columns"])
    return pd.concat([soil.add_prefix("soil_").rename(columns={"soil_prime": "prime"}), region,
                      acres[["corn", "soybean", "other"]].add_suffix("_acres")], axis=1)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--offline", action="store_true", help="skip every live feed")
    ap.add_argument("--previous", help="URL of the published latest.json, used when a feed fails")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    today = dt.datetime.now(dt.timezone.utc).date()

    prev = {"feeds": {}, "columns": [], "counties": {}}
    if args.previous:
        try:
            r = requests.get(args.previous, timeout=60)
            r.raise_for_status()
            prev = r.json()
        except (requests.RequestException, ValueError) as exc:
            log.warning("no previous build to fall back on: %s", exc)
    old = pd.DataFrame.from_dict(prev["counties"], orient="index", columns=prev["columns"] or None)

    assume = json.loads((geo.ROOT / "data/reference/assumptions.json").read_text())
    counties = geo.load_counties()
    outlets = pd.concat([geo.load_outlets(), geo.load_ethanol()], ignore_index=True)
    table = geo.centroids(counties).round(3)
    for crop in ("corn", "soybean"):
        table = table.join(geo.nearest_outlet(table, outlets, crop))
    table = table.drop(columns="across").join(reference_columns())
    table.insert(0, "name", [counties[f]["name"] for f in table.index])
    feeds = {}

    def run(name, needs, fn):
        """Run one feed; fall back to the previous build on failure."""
        missing = [k for k in needs if not os.environ.get(k)]
        try:
            if args.offline and not name.endswith("_yield"):
                raise RuntimeError("offline build")
            if missing:
                raise RuntimeError("needs " + " and ".join(missing))
            value, date = fn()
            feeds[name] = {"status": "live", "date": date}
        except Exception as exc:                       # one broken feed must not stop the site
            log.warning("%s: %s", name, exc)
            was = prev["feeds"].get(name, {})
            cols = COUNTY_FEEDS.get(name)
            if was.get("date") and (cols is None or set(cols) <= set(old.columns)):
                feeds[name] = {**was, "status": "stale"}
                value = old[cols] if cols else was.get("value")
            else:
                feeds[name] = {"status": "missing", "date": None}
                value = None
        return value

    for name, needs, fn in [
        ("ndvi", ["CDSE_CLIENT_ID", "CDSE_CLIENT_SECRET"], lambda: satellite.fetch("ndvi", counties, today)),
        ("soil", ["CDSE_CLIENT_ID", "CDSE_CLIENT_SECRET"], lambda: satellite.fetch("soil", counties, today)),
        ("drought", [], lambda: sources.drought(today)),
        ("corn_yield", [], lambda: sources.county_yields("corn")),
        ("soybean_yield", [], lambda: sources.county_yields("soybean")),
    ]:
        value = run(name, needs, fn)
        if value is None:
            value = pd.DataFrame(np.nan, index=table.index, columns=COUNTY_FEEDS[name])
        elif isinstance(value, pd.Series):
            value = value.to_frame(name)
        table = table.join(value)

    for name, fn in [("diesel", sources.diesel), ("fertilizer", sources.fertilizer)]:
        value = run(name, [], fn)
        feeds[name]["value"] = value
    if feeds["diesel"]["value"] is None:
        feeds["diesel"] = {"status": "stale", **assume["diesel"]}

    clean = table.astype(object).where(table.notna(), None)
    data = {"generated": today.isoformat(), "crop_year": json.loads((geo.ROOT / "reference/crops/index.json").read_text())["year"],
            "green_date": json.loads((geo.ROOT / "reference/green/index.json").read_text())["date"], "assumptions": assume, "feeds": feeds,
            "cost_factors": json.loads((geo.ROOT / "reference/history/us.json").read_text())["factors"],
            "outlets": outlets.astype(object).where(outlets.notna(), None).values.tolist(), "columns": list(clean.columns),
            "counties": dict(zip(clean.index, clean.values.tolist()))}
    OUT.write_text(json.dumps(data, separators=(",", ":"), allow_nan=False))
    log.info("wrote %s (%d counties, %.0f KB)", OUT, len(clean), OUT.stat().st_size / 1024)
    numeric = table[[c for cols in COUNTY_FEEDS.values() for c in cols]].astype(float)
    log.info("county values\n%s", numeric.describe().T.round(3).to_string())
    log.info("state averages\n%s", numeric.groupby(table.index.str[:2]).mean().round(2).to_string())
    log.info("feeds: %s", {k: v["status"] for k, v in feeds.items()})


if __name__ == "__main__":
    main()
