# Yield test results

Plan: [PLAN.md](PLAN.md), committed before anything was computed. Code: `yield_signal.py`. Skill is the share of squared
error removed compared with each county's own trend. Brackets are 90% intervals from resampling whole seasons.

![Skill by data source](yield_signal_by_source.png)

## Main test: seasons 2018 to 2025, data through 31 August

| Boosted trees | Corn | Seasons won | Soybeans | Seasons won |
|---|---|---|---|---|
| Weather, drought, soil, crop ratings, soil moisture | 0.16 (0.07 to 0.23) | 7 of 8 | 0.15 (0.09 to 0.21) | 7 of 8 |
| The same plus satellite greenness | 0.10 (-0.04 to 0.22) | 4 of 8 | 0.12 (0.03 to 0.20) | 6 of 8 |
| Weather alone | 0.09 (0.01 to 0.15) | 5 of 8 | 0.02 (-0.08 to 0.10) | 5 of 8 |
| Satellite greenness alone | -0.21 (-0.41 to -0.03) | 2 of 8 | -0.29 (-0.53 to -0.09) | 2 of 8 |

By the rule set in the plan (interval above zero, at least 6 of 8 seasons), the combined set without greenness passes
for both crops with trees. With ridge it passes for soybeans and wins only 5 of 8 corn seasons.

**What greenness adds to the combined set:** corn -0.06 (-0.12 to 0.00), soybeans -0.03 (-0.08 to 0.01). No gain.

## Checks

- **Longer history, no satellites** (trained from 2000, tested on 2010 to 2025): corn 0.39 (0.23 to 0.51), soybeans 0.25
  (0.14 to 0.34), 14 of 16 seasons each. Typical miss falls from 24.9 to 19.5 bushels for corn and 6.7 to 5.8 for
  soybeans. Without 2012: 0.28 and 0.22. On 2018 to 2025 alone: corn 0.25, soybeans 0.03 (-0.09 to 0.13).
- **Lead time**, combined set without greenness: corn -0.06 at the end of June, 0.10 in July, 0.16 in August. Soybeans
  -0.30, -0.19, 0.15.
- **Rain-fed states only:** corn 0.18, soybeans 0.13; with greenness 0.08 and 0.13.
- **Normals from past years only, 2020 to 2025:** corn 0.26, soybeans 0.25; with greenness 0.23 and 0.26.
- **Leave one year out, 2014 to 2025:** corn 0.28, soybeans 0.27; with greenness 0.26 and 0.24.
- **Added after seeing the results:** 2014 to 2017 were all above trend, so models trained on few seasons start out too
  optimistic, which drags down every single-source score. With the constant removed, greenness alone scores 0.08 (0.02 to
  0.14) for corn and 0.04 (-0.04 to 0.11) for soybeans. So it carries some signal, just less than the other sources.

## Soil

NCCPI does not predict which years are good (skill -0.02 corn, -0.01 soybeans). It does say which counties yield more:
in mostly rain-fed states its correlation with 2016 to 2025 average yield is 0.76 for corn and 0.66 for soybeans, and it
explains 58% and 43% of the differences in states the model never saw. With irrigated states included, 32% and 29%.

## 2026 trial

Typical state miss against USDA's November forecast, which is itself a forecast. Corn: trend 12.8 bushels, model 9.7, model
with greenness 13.7. Soybeans: trend 4.0, model 4.4, with greenness 4.3. County yields for 2026 are not published yet.

## Limits

Only 8 to 12 satellite seasons. The crop mask is 2025's and fields rotate. Greenness is at 300 m, which blends
neighbouring fields. Crop ratings are by state. Counties USDA stops publishing drop out of the sample.
