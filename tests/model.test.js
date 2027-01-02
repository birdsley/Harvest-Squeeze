const test = require('node:test'), assert = require('node:assert');
const {margin, haulPerBushel, milesBetween, costHistory, recentGap, totals} = require('../site/model.js');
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
test('distance matches a known pair', () => assert.ok(Math.abs(milesBetween(41.878, -87.63, 38.627, -90.199) - 262) < 5));
test('county cost swaps land for its own rent, and skips years with no rent nearby', () => {
  const region = {2018: [700, 200], 2024: [900, 230], 2025: [950, 240]};
  assert.deepStrictEqual(costHistory(region, {2023: 310}), [[2024, 980], [2025, 1020]]);
  assert.deepStrictEqual(costHistory(region, undefined), []);
});
test('recent gap uses shared years only', () => {
  const g = recentGap([[2020, 10], [2021, 12], [2022, 14], [2023, 9]], [[2021, 10], [2022, 10], [2023, 10]]);
  assert.deepStrictEqual([g.years, g.wins, g.from, +g.gap.toFixed(3)], [3, 2, 2021, 1.667]);
});
test('regional factors scale only their own cost line', () => {
  const plain = margin(us, s, a), west = margin({...us, factors: {fertilizer: 0.5}}, s, a);
  assert.ok(Math.abs(plain.total - west.total - a.costs.corn.fertilizer / 2) < 1e-9);
  assert.strictEqual(a.costs.corn.fertilizer, 203.40);
});
test('a group of states adds up: bushels times price, less cost, is what it earns', () => {
  const rows = [[200, 1e6], [150, 3e6]].map(([y, acres]) => ({acres, ...margin({...us, yield: y}, s, a)})), t = totals(rows);
  assert.strictEqual(t.bushels, 200e6 + 450e6);
  assert.ok(Math.abs(t.value - t.bushels * s.price) < 1);
  assert.ok(Math.abs(t.earned - rows.reduce((q, r) => q + r.net * r.acres, 0)) < 1);
  assert.ok(Math.abs(t.costs.reduce((q, c) => q + c.value, 0) - t.total) < 1e-6);
  assert.ok(Math.abs(t.breakeven * t.bushels - t.cost) < 1);
  assert.strictEqual(totals([]), null);
});
