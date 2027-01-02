# Harvest Squeeze: static dashboard

`pipeline/` gathers the data in Python. `site/` is plain HTML, CSS and JavaScript with no build step. Two
GitHub workflows run on Tuesdays and Thursdays:

| Workflow | What it does |
|---|---|
| Update reference data | Yield outlook, field maps, field greenness, soil scores, yield and cost history, ethanol plants. Rebuilds only what is out of date and keeps one commit on the `reference-data` branch. |
| Update data and publish site | National satellite layers, drought, diesel, fertilizer. Joins the reference data and publishes. |

To run it locally:

    git fetch --depth 1 origin reference-data && mkdir reference && git archive FETCH_HEAD | tar x -C reference
    python -m pipeline.build --offline      # no network needed after that
    python -m http.server -d site           # then open http://localhost:8000
    python -m pytest -q && node --test tests/*.test.js

To rebuild one part by hand: `python -m pipeline.reference --only soil` (needs `rasterio` and `xlrd`).

## Yield outlook
`outlook.py` forecasts county yields with the saved models in `models/` and splits each forecast into what every source adds or takes
away. Nothing is trained during a season. When a new month is complete it downloads that month's weather, drought, ratings, soil moisture and
USDA forecasts, so a season's first corn forecast comes in early August and its first soybean forecast in early September. NOAA can take a few
days to finish a month; until then the last forecast stays. A crop is shown only in months where its model beat the trend in past seasons
(`data/reference/outlook_skill.json`). `train.py` makes the models once a year: see `models/README.md`.

## Secrets
`CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET` (Copernicus) and `USDA_API_KEY` (NASS). A feed that fails keeps its last value.

## Updating by hand
`data/reference/assumptions.json` holds futures prices, USDA costs, state yields and rents. Futures have no free
official feed, so refresh `price` when they move. Costs change in June and November, state yields August to January,
rents in August.
