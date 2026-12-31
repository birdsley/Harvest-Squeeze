const test = require('node:test'), assert = require('node:assert');
const {margin, haulPerBushel} = require('../site/model.js');
const a = require('../data/reference/assumptions.json');
const s = {crop: 'corn', price: 4.82, diesel: 4.708, dieselBase: 4.708, fert: 0, yield: 0, rent: 0, full: true};
const us = {yield: 179.6, rent: a.costs.corn.land_us, miles: 30};

test('costs add up to the USDA total plus hauling', () => {
  const m = margin(us, s, a);
  assert.ok(Math.abs(m.total - m.haulBu * 179.6 - 983.73) < 0.05);
  const soy = margin({yield: 53.3, rent: a.costs.soybean.land_us, miles: 0}, {...s, crop: 'soybean', price: 12.14}, a);
  assert.ok(Math.abs(soy.total - 714.15) < 0.05);
});
test('selling at the break-even price leaves nothing', () => {
  const m = margin(us, s, a);
  assert.ok(Math.abs(margin(us, {...s, price: m.breakeven}, a).net) < 1e-6);
});
test('each squeeze moves the margin the right way', () => {
  const n = margin(us, s, a).net;
  for (const worse of [{diesel: 6}, {fert: 20}, {yield: -10}, {rent: 10}, {price: 4}]) assert.ok(margin(us, {...s, ...worse}, a).net < n);
  assert.ok(margin(us, {...s, full: false}, a).net > n);
});
test('hauling rises with distance, and no yield means no answer', () => {
  assert.ok(haulPerBushel(100, 4, a.haul) > haulPerBushel(50, 4, a.haul));
  assert.strictEqual(margin({}, s, a), null);
});
