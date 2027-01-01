"""Run with: python -m pytest -q"""
import datetime as dt
import io

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from pipeline import geo, reference, satellite, sources


@pytest.fixture(scope="module")
def counties():
    return geo.load_counties()


def test_centroids_match_known_places(counties):
    c = geo.centroids(counties)
    assert len(c) > 3100
    for fips, lat, lon in [("17113", 40.49, -88.85), ("19153", 41.69, -93.57), ("01003", 30.7, -87.7)]:
        assert geo.miles(c.lat[fips], c.lon[fips], lat, lon) < 10


def test_distance_known_city_pair():
    assert abs(geo.miles(41.878, -87.630, 38.627, -90.199) - 262) < 5      # Chicago to St. Louis


def test_county_means_ignore_cloud(counties):
    index, fips = geo.county_index(counties, 1200, 529)
    grid = np.full(index.shape, 0.5)
    grid[:, ::2] = np.nan
    assert geo.county_means(grid, index, fips).loc["19153"] == pytest.approx(0.5)
    assert geo.county_means(np.full(index.shape, np.nan), index, fips).isna().all()


def test_ndvi_waits_for_the_season():
    assert satellite.vegetation_day(dt.date(2026, 12, 31)) == dt.date(2026, 8, 15)
    assert satellite.vegetation_day(dt.date(2027, 2, 1)) == dt.date(2026, 8, 15)
    assert satellite.vegetation_day(dt.date(2027, 7, 4)) == dt.date(2027, 7, 4)
    assert satellite.dekad(dt.date(2027, 2, 25)) == (dt.date(2027, 2, 21), dt.date(2027, 2, 28))


class FakeCopernicus:
    """Returns raw NDVI 170 (0.60) this year and 195 (0.70) in earlier years."""

    def post(self, url, json=None, data=None, **kw):
        if data:
            return type("R", (), {"ok": True, "raise_for_status": lambda s: None, "json": lambda s: {"access_token": "t"}})()
        year = json["input"]["data"][0]["dataFilter"]["timeRange"]["from"][:4]
        raw = np.full((json["output"]["height"], json["output"]["width"]), 170 if year == "2026" else 195, "uint8")
        raw[:, :600] = 255                                     # the west is under cloud
        buf = io.BytesIO()
        Image.fromarray(raw).save(buf, "PNG")
        return type("R", (), {"ok": True, "content": buf.getvalue(), "headers": {}})()


def test_satellite_compares_with_normal(counties, monkeypatch):
    monkeypatch.setenv("CDSE_CLIENT_ID", "x")
    monkeypatch.setenv("CDSE_CLIENT_SECRET", "x")
    monkeypatch.setattr(satellite.requests, "Session", FakeCopernicus)
    df, date = satellite.fetch("ndvi", counties, dt.date(2026, 12, 31))
    assert date == "2026-08-20"
    assert df.loc["19153"].tolist() == pytest.approx([0.6, -0.1])
    assert np.isnan(df.ndvi["06037"])


def test_normal_survives_two_missing_years(counties, monkeypatch):
    monkeypatch.setattr(satellite, "get_token", lambda s: "t")
    gaps = {2025}

    def grid(session, token, product, start, end):
        w, h = satellite.PRODUCTS[product]["size"]
        return np.full((h, w), np.nan if start.year in gaps else 60.0 if start.year == 2026 else 50.0)

    monkeypatch.setattr(satellite, "fetch_grid", grid)
    gaps.add(2024)
    assert satellite.fetch("soil", counties, dt.date(2026, 12, 31))[0].soil_diff["19153"] == 10
    gaps.add(2023)
    assert np.isnan(satellite.fetch("soil", counties, dt.date(2026, 12, 31))[0].soil_diff["19153"])


def test_parsers():
    s, date = sources.parse_drought(pd.DataFrame({"mapDate": ["20261222", "20261229"], "fips": [1001, 1001], "d1": ["5", "40.5"]}))
    assert (s["01001"], date) == (40.5, "2026-12-29")


def test_five_year_yield(tmp_path, monkeypatch):
    (tmp_path / "reference/history").mkdir(parents=True)
    (tmp_path / "reference/history/19.json").write_text('{"19153": {"corn": {"2019": 1, "2021": 200, "2023": 210, "2025": 220}}, "19001": {"corn": {"2025": 5}}}')
    monkeypatch.setattr(sources, "ROOT", tmp_path)
    s, year = sources.county_yields("corn")
    assert (s.to_dict(), year) == ({"19153": 210.0}, "2025")


def test_reference_parsers():
    raw = pd.DataFrame([["Title", None, None, None, None], ["State", "Respondent", "City", "MMgal/yr", "Mb/d"],
                        ["PADD 2", None, None, 435, 9], ["Illinois", "Adkins", "Lena", 60, 4], [None, "ADM", "Decatur", 375, 24]])
    assert reference.parse_ethanol(raw)[["state", "capacity"]].values.tolist() == [["Illinois", 60], ["Illinois", 375]]
    assert reference._town(pd.Series(["Ft Dodge", "St. Joseph", "Mount Vernon"])).tolist() == ["fortdodge", "stjoseph", "mtvernon"]
    rows = pd.DataFrame({"state_fips_code": "17", "county_code": ["113", "113", "998"], "year": [2024, 2025, 2025], "value": [230.04, 240, 1]})
    assert reference.by_county(rows, 1) == {"17113": {2024: 230.0, 2025: 240.0}}
    costs = pd.DataFrame({"Units": "dollars per planted acre", "Region": "Heartland", "Year": 2025,
                          "Item": ["Total, costs listed", "Opportunity cost of land"], "Value": [900, 220]})
    assert reference.parse_costs(costs) == {"Heartland": {2025: [900, 220]}}


def test_county_picture_lines_up(counties):
    box, w, h = reference.footprint(counties["17113"]["rings"], 90, 700)
    inside = reference.mask(counties["17113"]["rings"], box, w, h)
    x, y = reference.mercator(np.array(-88.99), np.array(40.48))           # Bloomington
    assert inside[int((box[3] - y) / (box[3] - box[1]) * h), int((x - box[0]) / (box[2] - box[0]) * w)]
    assert not inside[0, 0]


def test_cost_factors_compare_region_with_us():
    rows = [(r, y, item, v) for y in (2023, 2024, 2025) for r, fert, rep in (("U.S. total", 200, 50), ("Prairie Gateway", 100, 60))
            for item, v in (("Fertilizer  ", fert), ("Repairs", rep), ("Opportunity cost of land", 999))]
    df = pd.DataFrame(rows, columns=["Region", "Year", "Item", "Value"]).assign(Units="dollars per planted acre")
    assert reference.cost_factors(df) == {"Prairie Gateway": {"fertilizer": 0.5, "other_operating": 1.2}}
