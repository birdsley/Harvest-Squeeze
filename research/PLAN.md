# Can we predict county yield before harvest?

Written 2027-01-01, before any result was computed.

**Question.** Do satellite greenness, soil moisture, drought, weather, soil quality or crop ratings predict how far a
county's corn or soybean yield lands from its own trend?

**Target.** Percent gap between published yield (USDA NASS) and expected yield. Expected yield uses only earlier years:
the county's mean over the last 10 years (at least 5 published) plus the US trend over the prior 25 years. Beating this
baseline is the bar.

**Main test.** Walk forward: predict 2018 to 2025 one year at a time, training only on earlier years from 2014. Every
feature set uses the same rows. Information through 31 August is the headline; 30 June and 31 July show lead time.

**Feature sets.** Greenness (Copernicus, cells that were corn or soybeans in 2025), satellite soil moisture, drought
monitor, weather (heat above 29 C, growing degree days, rain), soil (NCCPI, prime share, water capacity), state crop
ratings, and combinations. Seasonal features are gaps from the county's own normal.

**Models.** Ridge (penalty chosen on training years only) and gradient-boosted trees with fixed settings. No tuning on
test years; both are reported.

**Score.** Skill = 1 - MSE / MSE of the baseline, in bushels. Also skill within each year, after removing the year's
average miss, because eight seasons is a small sample of national good and bad years. Uncertainty resamples years, not
counties. A set "works" if its skill interval is above zero and it beats the baseline in at least 6 of 8 years.

**Checks.** Leave-one-year-out on 2014 to 2025; normals built from past years only; counties in mostly irrigated
states removed; weather trained on the longer history from 2000.

**Separate question.** Does soil quality explain which counties yield more in the long run? Scored by leaving whole
states out.

**Live trial.** Predict 2026 and compare state averages with USDA's November forecast. That is a forecast too, so it
is a comparison and not a grade.
