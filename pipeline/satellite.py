"""Copernicus vegetation and soil-moisture grids for the lower 48.

One Sentinel Hub Process API call returns the whole country as a single image, and the county
averages are computed here. That costs a handful of requests per run; asking the Statistical API
for 3,100 counties one by one would use a third of the free monthly request quota each time.

Needs CDSE_CLIENT_ID and CDSE_CLIENT_SECRET (the same OAuth client as Sticks Trading).
"""
import calendar
import datetime as dt
import io
import logging
import os

import numpy as np
import pandas as pd
import requests
from PIL import Image

from . import geo

log = logging.getLogger(__name__)
TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
PROCESS_URL = "https://sh.dataspace.copernicus.eu/api/v1/process"
BASELINE_YEARS = 5
MIN_YEARS = 3                         # fewer past readings than this is not a "normal"
SEASON = range(5, 10)                 # May to September: the only months NDVI describes corn and soybeans

# decode(raw byte) -> physical value. Raw bytes above max_raw are flags (water, cloud, missing).
PRODUCTS = {
    "ndvi": {"type": "byoc-6303088f-3c19-4967-9038-119267c6d090", "band": "NDVI", "size": (2400, 1058),
             "max_raw": 250, "decode": lambda a: a / 250 - 0.08},
    "soil": {"type": "byoc-d0413fe0-46dc-4c2c-96a2-437e726d89a3", "band": "SWI040", "size": (590, 260),
             "max_raw": 200, "decode": lambda a: a / 2},
}


def dekad(day: dt.date):
    """The 10-day period (1-10, 11-20, 21-end) that contains `day`."""
    start = 1 if day.day <= 10 else 11 if day.day <= 20 else 21
    end = start + 9 if start < 21 else calendar.monthrange(day.year, day.month)[1]
    return day.replace(day=start), day.replace(day=end)


def vegetation_day(today: dt.date) -> dt.date:
    """In season, today. Off season, mid-August of the last crop: winter NDVI says nothing about yield."""
    if today.month in SEASON:
        return today
    return dt.date(today.year if today.month > 9 else today.year - 1, 8, 15)


def get_token(session) -> str:
    r = session.post(TOKEN_URL, timeout=60, data={
        "grant_type": "client_credentials", "client_id": os.environ["CDSE_CLIENT_ID"],
        "client_secret": os.environ["CDSE_CLIENT_SECRET"]})
    r.raise_for_status()
    return r.json()["access_token"]


def fetch_raw(session, token: str, product: str, start, end, bounds=geo.BOUNDS, size=None) -> np.ndarray:
    """Raw bytes of one image; 255 where there is no observation."""
    p = PRODUCTS[product]
    width, height = size or p["size"]
    script = f"""//VERSION=3
function setup() {{
  return {{input: [{{bands: ["{p['band']}", "dataMask"], units: "DN"}}],
           output: {{bands: 1, sampleType: "UINT8"}}}};
}}
function evaluatePixel(s) {{ return [s.dataMask ? s.{p['band']} : 255]; }}"""
    body = {
        "input": {"bounds": {"bbox": list(bounds),
                             "properties": {"crs": "http://www.opengis.net/def/crs/OGC/1.3/CRS84"}},
                  "data": [{"type": p["type"], "dataFilter": {"timeRange": {
                      "from": f"{start}T00:00:00Z", "to": f"{end}T23:59:59Z"}}}]},
        "output": {"width": width, "height": height,
                   "responses": [{"identifier": "default", "format": {"type": "image/png"}}]},
        "evalscript": script,
    }
    r = session.post(PROCESS_URL, json=body, timeout=180,
                     headers={"Authorization": f"Bearer {token}", "Accept": "image/png"})
    if not r.ok:
        raise RuntimeError(f"Copernicus {product} {start}: HTTP {r.status_code} {r.text[:300]}")
    log.info("%s %s: %s processing units", product, start, r.headers.get("x-processingunits-spent", "?"))
    return np.asarray(Image.open(io.BytesIO(r.content)).convert("L"))


def fetch_grid(session, token: str, product: str, start: dt.date, end: dt.date) -> np.ndarray:
    """One national grid for one 10-day period, NaN where there is no valid observation."""
    raw = fetch_raw(session, token, product, start, end).astype(float)
    return np.where(raw > PRODUCTS[product]["max_raw"], np.nan, PRODUCTS[product]["decode"](raw))


def fetch_mosaic(session, token: str, start: dt.date, end: dt.date) -> np.ndarray:
    """Greenness for the lower 48 at the product's own 1/336 degree, as raw bytes, in 32 requests."""
    west, _, _, north = geo.BOUNDS
    nx, ny, step = 8, 4, 1 / 336
    tw, th = 2478, 2184                                 # 59 x 26 degrees in 8 x 4 tiles
    out = np.full((th * ny, tw * nx), 255, "uint8")
    for j in range(ny):
        for i in range(nx):
            w, n = west + i * tw * step, north - j * th * step
            out[j * th:(j + 1) * th, i * tw:(i + 1) * tw] = fetch_raw(
                session, token, "ndvi", start, end, (w, n - th * step, w + tw * step, n), (tw, th))
    return out


def fetch(product: str, counties: dict, today: dt.date) -> tuple[pd.DataFrame, str]:
    """County value, and difference from the same 10 days in the previous five years."""
    session = requests.Session()
    token = get_token(session)
    index, fips = geo.county_index(counties, *PRODUCTS[product]["size"])

    day = vegetation_day(today) if product == "ndvi" else today
    for _ in range(5):                                  # step back until a period is published
        start, end = dekad(day)
        now = geo.county_means(fetch_grid(session, token, product, start, end), index, fips)
        if now.notna().mean() > 0.5:
            break
        day = start - dt.timedelta(days=1)
    else:
        raise RuntimeError(f"Copernicus {product}: no usable period in the last 50 days")

    past = []
    for back in range(1, BASELINE_YEARS + 1):
        a, b = dekad(dt.date(start.year - back, start.month, start.day))
        past.append(geo.county_means(fetch_grid(session, token, product, a, b), index, fips))
    past = pd.concat(past, axis=1)                      # frozen ground hides soil moisture in some winters
    normal = past.mean(axis=1).where(past.notna().sum(axis=1) >= MIN_YEARS)
    return pd.DataFrame({product: now.round(3), f"{product}_diff": (now - normal).round(3)}), end.isoformat()
