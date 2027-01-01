"""County shapes, distances and county averages of satellite grids."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
BOUNDS = (-125.0, 24.0, -66.0, 50.0)          # lower 48: west, south, east, north
SKIP_STATES = {"02", "15", "60", "66", "69", "72", "78"}


def load_counties() -> dict:
    """Return {fips: {"name", "rings"}} in lon/lat, decoded from the us-atlas TopoJSON."""
    topo = json.loads((ROOT / "data/reference/counties-10m.json").read_text())
    scale, shift = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = [np.cumsum(a, axis=0) * scale + shift for a in topo["arcs"]]

    def ring(ids):
        parts = [arcs[i] if i >= 0 else arcs[~i][::-1] for i in ids]
        return np.concatenate([parts[0]] + [p[1:] for p in parts[1:]])

    out = {}
    for g in topo["objects"]["counties"]["geometries"]:
        fips = str(g["id"]).zfill(5)
        if fips[:2] in SKIP_STATES:
            continue
        polys = [g["arcs"]] if g["type"] == "Polygon" else g["arcs"]
        out[fips] = {"name": g["properties"]["name"], "rings": [[ring(r) for r in p] for p in polys]}
    return out


def _area_centroid(r):
    # Offset to the first vertex: raw degrees lose precision in tiny rings.
    x, y = (r - r[0]).T
    cross = x[:-1] * y[1:] - x[1:] * y[:-1]
    area = cross.sum() / 2
    if abs(area) < 1e-12:
        return 0.0, r.mean(axis=0)
    c = np.array([((x[:-1] + x[1:]) * cross).sum(), ((y[:-1] + y[1:]) * cross).sum()]) / (6 * area)
    return abs(area), c + r[0]


def centroids(counties: dict) -> pd.DataFrame:
    """Area-weighted centre of each county, and the average miles from there to a field inside it."""
    rows = []
    for fips, c in counties.items():
        parts = [_area_centroid(p[0]) for p in c["rings"]]
        w = np.array([a for a, _ in parts]) + 1e-12      # the smallest cities collapse to zero area
        lon, lat = np.average([p for _, p in parts], axis=0, weights=w)
        square_miles = w.sum() * 69.09 ** 2 * np.cos(np.radians(lat))
        rows.append((fips, lat, lon, 0.38 * np.sqrt(square_miles)))
    return pd.DataFrame(rows, columns=["fips", "lat", "lon", "across"]).set_index("fips")


def miles(lat1, lon1, lat2, lon2):
    """Great-circle distance in miles (broadcasts)."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    h = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * 3958.8 * np.arcsin(np.sqrt(h))


def load_outlets() -> pd.DataFrame:
    """Operating soybean crushers and export terminals from the value-chain workbook."""
    df = pd.read_excel(ROOT / "USSoyValueChain.xlsx", sheet_name="Value Chain")
    kinds = {"Soybean Processor - Operating": "crusher", "Export Facility": "export terminal"}
    df = df[df["Type"].isin(kinds)].dropna(subset=["Lat", "Long"])
    owner = df["Short Name"].fillna(df["Name"]).fillna("").astype(str).str.strip()
    place = df["City"].fillna(df["County"]).fillna("").astype(str).str.strip().str.title() + ", " + df["State"].astype(str)
    return pd.DataFrame({"label": (owner + ", " + place).str.strip(", "), "kind": df["Type"].map(kinds),
                         "lat": df["Lat"].astype(float), "lon": df["Long"].astype(float)}).reset_index(drop=True)


def load_ethanol() -> pd.DataFrame:
    """Ethanol plants in the same shape as load_outlets(), with capacity in million gallons a year."""
    df = pd.read_csv(ROOT / "reference/ethanol.csv")
    return pd.DataFrame({"label": df.company + ", " + df.city + ", " + df.state, "kind": "ethanol plant",
                         "lat": df.lat, "lon": df.lon, "capacity": df.capacity})


def nearest_outlet(cent: pd.DataFrame, outlets: pd.DataFrame, crop: str) -> pd.DataFrame:
    """Straight-line miles to, and row number of, the nearest place that buys the crop.

    A buyer at the very centre still means a drive from the average field, so miles never go below that.
    """
    kinds = {"corn": ["ethanol plant", "export terminal"], "soybean": ["crusher", "export terminal"]}[crop]
    outlets = outlets[outlets["kind"].isin(kinds)]
    d = miles(cent.lat.values[:, None], cent.lon.values[:, None], outlets.lat.values, outlets.lon.values)
    return pd.DataFrame({f"{crop}_mi": np.maximum(d.min(1), cent["across"]).round(1), f"{crop}_outlet": outlets.index[d.argmin(1)]}, index=cent.index)


def county_index(counties: dict, width: int, height: int):
    """Raster of county numbers (0 = none) over BOUNDS, plus the matching FIPS list."""
    west, south, east, north = BOUNDS
    img = Image.new("I", (width, height), 0)
    draw = ImageDraw.Draw(img)
    fips = sorted(counties)
    for n, f in enumerate(fips, 1):
        for poly in counties[f]["rings"]:
            px = np.column_stack([(poly[0][:, 0] - west) / (east - west) * width,
                                  (north - poly[0][:, 1]) / (north - south) * height])
            draw.polygon([tuple(p) for p in px], fill=n)
    return np.asarray(img), fips


def county_means(grid: np.ndarray, index: np.ndarray, fips: list, min_valid: float = 0.3) -> pd.Series:
    """Mean of the valid (non-NaN) pixels per county; NaN when under min_valid of them are valid."""
    k, v = index.ravel(), grid.ravel()
    ok = ~np.isnan(v)
    n = len(fips) + 1
    total = np.bincount(k, minlength=n)
    count = np.bincount(k[ok], minlength=n)
    mean = np.bincount(k[ok], v[ok], minlength=n) / np.maximum(count, 1)
    mean[count < np.maximum(1, min_valid * total)] = np.nan
    return pd.Series(mean[1:], index=fips)
