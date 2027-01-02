# Results 2: a stronger yield model, and a test against futures
Plan: `PLAN_2.md`, committed before these results. Score unless noted: share of the trend's squared error removed, counties
weighted by bushels, seasons 2010 to 2025 each predicted from earlier seasons, data through August.

## The model
![Which changes helped](model_changes.png)

| | Published | New | Gain (90% interval) | Seasons better |
|---|---|---|---|---|
| Corn, through July | 38.5% | 44.8% | 6.3 (3.2 to 10.1) | 12 of 16 |
| Corn, through August | 40.3% | 52.3% | 12.0 (8.1 to 17.6) | 13 of 16 |
| Corn, through September | 41.0% | 53.1% | 12.1 (8.6 to 17.6) | 14 of 16 |
| Soybeans, through July | 13.8% | 15.1% | 1.3 (-0.9 to 3.8) | 9 of 16 |
| Soybeans, through August | 29.1% | 35.2% | 6.1 (4.0 to 8.5) | 16 of 16 |
| Soybeans, through September | 30.9% | 37.9% | 7.0 (3.6 to 11.2) | 14 of 16 |

- Kept for both crops: irrigated share, soil by weather, USDA's state forecast, weighting by bushels. Corn also keeps the
  fuller ratings with topsoil moisture. Every change is in `model_2_changes.csv`. Eleven changes on two crops were tried, so
  one or two could have passed by luck.
- Removing the average drift fixes most of the recent soybean bias (+6.2 points) but failed the rule: slightly worse in 2010
  to 2017. Added to the new soybean model it scores 41.2%. It was chosen after the drift was seen, so 2027 is its real test.
- Tuning does not help. Settings chosen on past seasons only score 50.0% for corn and 34.2% for soybeans, below the plain ones.
- Neighbouring counties within 25 miles still differ by a variance of 59 (corn) and 55 (soybeans) in percent of trend squared,
  against a remaining model error of 172 and 175. Roughly a third of what is left is local and out of reach for these inputs.

Deviations from the plan: longer history starts in 1991 and not the late 1980s, because ratings need five earlier seasons.
Seasons are weighted equally, and bushels weight counties within a season.

## Against USDA
![State yields against USDA](against_usda.png)

State misses in bushels: corn 9.7 for the new model (early September), 9.4 for USDA's August forecast, 8.7 for the two averaged,
8.0 for USDA in September. Soybeans 3.3, 3.2, 3.1 and 2.7. Averaging beats USDA's August forecast by 8% for corn (3 to 14) and by
4% for soybeans (-9 to 15, so not shown).

2026, which no choice used, against USDA's November forecast: corn 11.8 for the published model, 9.0 for the new one; soybeans
3.1 and 2.3.

## Against futures
December corn and November soybeans, CME settlements (private data, not in this repository).

- **Yield news moves prices.** In September, final yields 1% above USDA's forecast went with a price 1.0% lower by harvest
  (0.4 to 1.5).
- **The model sees some of that news coming.** Its gap to USDA's forecast predicted USDA's next change in 2010 to 2022 (slope 0.53,
  0.25 to 0.66).
- **The market already had it.** The same gap did not predict the move to the next report (slope -0.01, -0.18 to 0.13) or to
  harvest (0.39, the wrong sign). Trading it lost 2.0% a trade to harvest in 2010 to 2022 and made nothing in 2023 to 2025. It fails
  the rule set in the plan. Thirteen seasons could only have shown a large edge.

Hedging, miss from planned revenue in dollars an acre, selling in early September. This baseline was added after the first run because
hedging the trend yield alone was too easy to beat.

| | 2010-22 USDA-adjusted yield | 2010-22 model | 2023-25 USDA-adjusted yield | 2023-25 model |
|---|---|---|---|---|
| Corn | 97 | 83 | 70 | 71 |
| Soybeans | 62 | 54 | 66 | 67 |

The gain in the first period did not repeat in the holdout. Most of the value comes from hedging at all: it cut the price part of the
miss from $73 to $9 an acre for corn and from $44 to $6 for soybeans, with USDA's free numbers. No basis, insurance or storage.

This is research on past data and not trading advice.
