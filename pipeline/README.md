# Harvest Squeeze: static dashboard

`pipeline/` gathers the data in Python and writes `site/data/latest.json`. `site/` is plain HTML, CSS and
JavaScript with no build step. GitHub Actions rebuilds and publishes both on Tuesdays and Thursdays.

    python -m pipeline.build --offline      # no network: shapes, distances and USDA reference figures
    python -m http.server -d site           # then open http://localhost:8000
    python -m pytest -q && node --test tests/*.test.js

## Going live
1. Repository Settings, Pages: set Source to "GitHub Actions".
2. Settings, Secrets and variables, Actions: add `CDSE_CLIENT_ID` and `CDSE_CLIENT_SECRET` (the client
   Sticks uses works) and `USDA_API_KEY`. A missing key leaves that layer empty; the rest still publishes.
3. Actions, "Update data and publish site", Run workflow.

## Updating by hand
`data/reference/assumptions.json` holds futures prices, USDA costs, state yields and rents. Futures have no free
official feed, so refresh `price` when they move. Costs change in June and November, state yields August to January,
rents in August.
