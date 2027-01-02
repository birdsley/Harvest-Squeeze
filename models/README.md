# Saved yield models
Frozen 2027-01-02, version 2, trained on 2005 to 2025. The site loads these files and never trains.

Each file forecasts how far a county's corn or soybean yield will land from its own trend, in percent, from what is known at the
end of one month.

| File | Data through | Inputs | Training rows | Ridge penalty | Error removed vs trend (90% interval) | Seasons won | Median miss, model / trend (bu) | On the site |
|---|---|---|---|---|---|---|---|---|
| `corn_07.joblib` | July | 42 | 25,992 | 1,000 | 44% (20 to 61) | 14 of 16 | 11.8 / 14.4 | yes |
| `corn_08.joblib` | August | 51 | 25,992 | 1,000 | 52% (31 to 66) | 14 of 16 | 10.8 / 14.4 | yes |
| `corn_09.joblib` | September | 58 | 25,992 | 1,000 | 53% (34 to 66) | 14 of 16 | 10.8 / 14.4 | yes |
| `soybean_07.joblib` | July | 38 | 23,805 | 10,000 | 15% (-2 to 30) | 10 of 16 | 3.8 / 4.4 | no |
| `soybean_08.joblib` | August | 47 | 23,805 | 1,000 | 35% (22 to 46) | 14 of 16 | 3.4 / 4.4 | yes |
| `soybean_09.joblib` | September | 54 | 23,812 | 10,000 | 38% (28 to 48) | 15 of 16 | 3.3 / 4.4 | yes |

Tested on 2010 to 2025, each season forecast from earlier seasons only. Counties are weighted by bushels. Many versions were judged on
those 16 seasons, so expect a little less on new ones. The fair tests are 2026 county yields when USDA publishes them, and 2027.

## Make a prediction
```python
from pipeline import outlook

model = outlook.load_model("corn", 9)                    # crop, last month of data
counties = outlook.table("corn", 9, last=2026, first=2026)   # needs reference/ (see pipeline/README.md)
counties["percent"] = outlook.predict(model, counties)   # percent above or below trend
counties["bushels"] = counties["trend"] * (1 + counties["percent"] / 100)
```
`predict(model, counties, "ridge")` and `"trees"` give the two halves. `outlook.explain` splits a forecast into its causes.

Install the exact versions in `models/requirements.txt`. A joblib file can run code when it is opened, so only load files you trust.

## What is in a file
A dictionary:
- `ridge`: intercept, one weight per input, and the mean and spread used to scale each input.
- `trees`: a scikit-learn `HistGradientBoostingRegressor`, 200 trees, 15 leaves each, learning rate 0.05, at least 50 rows a leaf,
  L2 penalty 1, no early stopping.
- `features`: input names in order. `constants`: averages the soil terms are measured from.
- `crop`, `month`, `trained`, `rows`, `version`, `seconds`.

The forecast is the plain average of the two halves. Training rows weigh 0.2 plus the county's bushels over that season's average, capped at 8.2.

## How long training takes (two cloud processor cores, seconds)
| Model | Build the table | Ridge | Trees | Load and predict | Repeat the 16-season test |
|---|---|---|---|---|---|
| `corn_07` | 17.6 | 0.04 | 5.89 | 0.04 | 80.0 |
| `corn_08` | 24.5 | 0.05 | 7.23 | 0.04 | 102.6 |
| `corn_09` | 29.6 | 0.06 | 10.4 | 0.04 | 121.7 |
| `soybean_07` | 19.6 | 0.03 | 5.75 | 0.04 | 83.4 |
| `soybean_08` | 43.1 | 0.06 | 7.36 | 0.05 | 104.1 |
| `soybean_09` | 31.0 | 0.06 | 8.91 | 0.04 | 120.2 |

All six: 46 seconds of learning, 3 minutes to prepare data and 10 minutes for the test.

## Known weak spots
- Soybeans have run about 3 bushels too high since 2018, and did worse than the trend in 2018, 2019 and 2024.
- Very bad and very good years are understated. Corn counties 46% below trend were forecast 23% below on average.
- Corn in Louisiana and Georgia, and in the few counties of Idaho and Washington, does no better than the trend.
- Mostly irrigated counties gain less, because their trend is already hard to beat.
- The 80% range held for about 60 to 70% of counties in the worst season, because misses in one season go the same way.

## Retraining
Once a year, after USDA's county yields come out: `python -m pipeline.train`, then raise `VERSION` in `pipeline/train.py`. Any change to inputs or
settings needs a written plan and a test first (`research/PLAN_2.md` is the example). A season already in training is never forecast again.
