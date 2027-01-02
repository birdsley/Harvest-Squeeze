// Every dollar figure on the page comes from here. No DOM access, so Node can test it.
const COST_ROWS = [
  ['land', 'Land rent'], ['fertilizer', 'Fertilizer'], ['machinery', 'Machinery ownership'],
  ['seed', 'Seed'], ['other_operating', 'Repairs, custom work, interest'], ['tax_overhead', 'Taxes, insurance, overhead'],
  ['chemicals', 'Chemicals'], ['labor', 'Labor'], ['fuel', 'Fuel, lube, power'], ['haul', 'Hauling'],
];
// Costs a farm can put off for a year: replacing machinery, and paying the operator for unpaid work.
const DEFERRABLE = ['machinery', 'labor'];

function haulPerBushel(miles, diesel, h) {
  return miles / 100 * h.usd_per_bu_100mi * Math.max(0, 1 + h.diesel_elasticity * (diesel / h.diesel_ref - 1));
}

// place: {yield, rent, miles, factors}; factors scale each US cost line to the local farm region.
// s: {crop, price, diesel, dieselBase, fert, yield, rent, full}; fert, yield and rent are % changes.
function margin(place, s, a) {
  if (!place.yield || !place.rent) return null;
  const base = {...a.costs[s.crop]}, y = place.yield * (1 + s.yield / 100);
  for (const [line, f] of Object.entries(place.factors ?? {})) base[line] *= f;
  const haulBu = haulPerBushel(place.miles, s.diesel, a.haul);
  const all = {
    ...base, land: place.rent * (1 + s.rent / 100), haul: haulBu * y,
    fertilizer: base.fertilizer * (1 + s.fert / 100), fuel: base.fuel * s.diesel / s.dieselBase,
  };
  const costs = COST_ROWS.filter(([k]) => s.full || !DEFERRABLE.includes(k)).map(([key, label]) => ({key, label, value: all[key]}));
  const total = costs.reduce((t, c) => t + c.value, 0), revenue = y * s.price;
  return {yield: y, revenue, costs, total, net: revenue - total, breakeven: total / y, haulBu};
}

function milesBetween(lat1, lon1, lat2, lon2) {
  const r = Math.PI / 180, s = Math.sin((lat2 - lat1) * r / 2) ** 2
    + Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin((lon2 - lon1) * r / 2) ** 2;
  return 2 * 3958.8 * Math.asin(Math.sqrt(s));
}

// Past cost per acre: the farm region's cost with this county's own rent in place of the region's land cost.
// region: {year: [total, land]}; rent: {year: $/acre}, which USDA skips in some years, so look back two.
function costHistory(region, rent) {
  return Object.entries(region ?? {}).map(([y, [total, land]]) => {
    const own = [0, 1, 2].map(b => rent?.[y - b]).find(v => v != null);
    return own == null ? null : [+y, total - land + own];
  }).filter(Boolean);
}

// Average gap between two [[year, value]] series over the last n years they share.
function recentGap(a, b, n = 10) {
  const other = new Map(b), both = a.filter(([y]) => other.has(y)).slice(-n);
  if (both.length < 3) return null;
  return {gap: both.reduce((t, [y, v]) => t + v - other.get(y), 0) / both.length, years: both.length,
    wins: both.filter(([y, v]) => v > other.get(y)).length, from: both[0][0], to: both.at(-1)[0]};
}

// What a group of states earns together. rows: [{acres, ...margin()}], acres in units of one.
function totals(rows) {
  const sum = f => rows.reduce((t, r) => t + r.acres * f(r), 0), acres = sum(() => 1);
  if (!acres) return null;
  const bushels = sum(r => r.yield), value = sum(r => r.revenue), cost = sum(r => r.total);
  return {acres, bushels, value, cost, earned: value - cost, yield: bushels / acres, revenue: value / acres, total: cost / acres,
    net: (value - cost) / acres, breakeven: cost / bushels, haulBu: sum(r => r.haulBu * r.yield) / bushels,
    costs: rows[0].costs.map((c, i) => ({...c, value: sum(r => r.costs[i].value) / acres}))};
}

if (typeof module !== 'undefined') module.exports = {margin, haulPerBushel, milesBetween, costHistory, recentGap, totals, COST_ROWS};
