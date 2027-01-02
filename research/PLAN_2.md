# Plan 2: a stronger yield model, then a test against futures
Written 2027-01-01, before any result below was computed. Plan 1's results (RESULTS.md) are known, and so is the error
analysis of the published model on 2010 to 2025, so gains on those seasons are treated with suspicion.

## Part 1. The model
**Score.** Walk forward: each season 2010 to 2025 is predicted from earlier seasons only. Main score: share of the trend's
squared error removed, counties weighted by harvested acres times trend yield, data through August. July and September are
reported too. Second score: state yields against USDA's final state yields, beside USDA's own forecast of that month.

**Changes to test, one at a time against the published model:**
1. Soybean drift: (a) recent seasons count more (half-life 8 years), (b) the average training departure is removed, so a
   normal season forecasts the trend, (c) part of each state's average error over the last three seasons is carried forward.
2. Irrigated share of the crop (latest farm census published by then) and its interaction with heat and rain.
3. Longer history: train from the late 1980s. The drought index starts in 2000 and is treated as normal before that.
4. Humidity and nights: vapor pressure deficit and night temperature.
5. Crop timing: planting pace, and heat and rain counted around silking or pod set in that state and year, not by month.
6. Ratings: the poor and very poor share, and the change since the first of July. State topsoil moisture.
7. Soil by weather: water the soil holds times rain and heat.
8. USDA's own state forecast from the month before, which is public when ours is made.
9. Training weighted by bushels.
10. Tuning: 24 settings for boosted trees, plus a random forest, ridge, and the blend. For each test season the setting is the
    one that did best on earlier walk-forward seasons only, so tuning never sees the season it is scored on.

**Rule.** Keep a change if its paired gain is above zero in 2010 to 2017 and in 2018 to 2025, it wins at least 10 of 16
seasons, and the 90% season-bootstrap interval of the gain is above zero. Ten or so changes on two crops means one or two
could pass by luck, so all results are listed. Kept changes are then combined and the combination must pass the same rule.

**How good could it get.** Neighbouring counties share weather, so the part of yield that differs between close neighbours
is mostly soil, management and survey noise. Its size is the rough floor for a model like this.

## Part 2. Futures
Prices: CME daily settlements, December corn and November soybeans (private, never committed). Forecast dates: the first
settlement on or after the 5th of August (data through July) and of September (data through August), before that month's
USDA report. Harvest price: October average, as crop insurance uses. National forecast: county forecasts averaged by
bushels, as a percent of the US trend. Seasons 2010 to 2022 first; 2023 to 2025 opened once afterwards.

1. **Ceiling.** How strongly does the price move with the yield news still to come (final yield minus USDA's current
   forecast)? If even perfect knowledge would not have paid, no model can.
2. **Do we know something USDA has not said?** Does our gap to USDA's current forecast predict its later revision?
3. **Does the market already know it?** Does the same gap predict the futures move to the next USDA report and to harvest?
   An edge needs the right sign (higher yield, lower price), a 90% season-bootstrap interval that excludes zero on the two
   crops pooled, and the right sign in 2023 to 2025. With 13 seasons, only a large edge could show.
4. **Hedging a crop.** A county's grower sells futures on the forecast date for its expected bushels and lifts them at the
   harvest price. Compare no hedge, hedging the trend yield, the model's yield and the true yield. Score: how far revenue
   per acre lands from the revenue planned on the forecast date. No basis, costs of 1 cent a bushel, no insurance.

This is research on past data and not trading advice.
