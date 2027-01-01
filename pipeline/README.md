# Harvest Squeeze: static dashboard

`pipeline/` gathers the data in Python. `site/` is plain HTML, CSS and JavaScript with no build step. Two
GitHub workflows run on Tuesdays and Thursdays:

| Workflow | What it does |
|---|---|
| Update reference data | Field maps, field greenness, soil scores, yield and cost history, ethanol plants. Rebuilds only what is out of date and keeps one commit on the `reference-data` branch. |
| Update data and publish site | National satellite layers, drought, diesel, fertilizer. Joins the reference data and publishes. |

To run it locally:

    git fetch --depth 1 origin reference-data && mkdir reference && git archive FETCH_HEAD | tar x -C reference
    python -m pipeline.build --offline      # no network needed after that
    python -m http.server -d site           # then open http://localhost:8000
    python -m pytest -q && node --test tests/*.test.js

To rebuild one part by hand: `python -m pipeline.reference --only soil` (needs `rasterio` and `xlrd`).

## Secrets
`CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET` (Copernicus) and `USDA_API_KEY` (NASS). A feed that fails keeps its last value.

## Updating by hand
`data/reference/assumptions.json` holds futures prices, USDA costs, state yields and rents. Futures have no free
official feed, so refresh `price` when they move. Costs change in June and November, state yields August to January,
rents in August.
