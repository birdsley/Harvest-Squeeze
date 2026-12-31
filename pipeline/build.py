"""Build site/data/latest.json: python -m pipeline.build [--offline] [--previous URL]

A feed that fails keeps its last published value and is marked "stale". A feed that has never
loaded stays empty. Nothing is ever filled with made-up numbers.
"""
import argparse
import datetime as dt
import json
import logging
import os

import numpy as np
import pandas as pd
import requests

from . import geo, satellite, sources

log = logging.getLogger("build")
OUT = geo.ROOT / "site/data/latest.json"
COUNTY_FEEDS = {"ndvi": ["ndvi", "ndvi_diff"], "soil": ["soil", "soil_diff"], "drought": ["drought"],
                "corn_yield": ["corn_yield"], "soybean_yield": ["soybean_yield"]}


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
    outlets = geo.load_outlets()
    table = geo.nearest_outlet(geo.centroids(counties), outlets)
    table.insert(0, "name", [counties[f]["name"] for f in table.index])
    feeds = {}

    def run(name, needs, fn):
        """Run one feed; fall back to the previous build on failure."""
        missing = [k for k in needs if not os.environ.get(k)]
        try:
            if args.offline:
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
        ("corn_yield", ["USDA_API_KEY"], lambda: sources.county_yields("corn", today.year - 1)),
        ("soybean_yield", ["USDA_API_KEY"], lambda: sources.county_yields("soybean", today.year - 1)),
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
    data = {"generated": today.isoformat(), "assumptions": assume, "feeds": feeds,
            "outlets": outlets.round(4).values.tolist(), "columns": list(clean.columns),
            "counties": dict(zip(clean.index, clean.values.tolist()))}
    OUT.write_text(json.dumps(data, separators=(",", ":"), allow_nan=False))
    log.info("wrote %s (%d counties, %.0f KB)", OUT, len(clean), OUT.stat().st_size / 1024)
    numeric = table[[c for cols in COUNTY_FEEDS.values() for c in cols]].astype(float)
    log.info("county values\n%s", numeric.describe().T.round(3).to_string())
    log.info("state averages\n%s", numeric.groupby(table.index.str[:2]).mean().round(2).to_string())
    log.info("feeds: %s", {k: v["status"] for k, v in feeds.items()})


if __name__ == "__main__":
    main()
