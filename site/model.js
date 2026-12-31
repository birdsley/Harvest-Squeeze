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

// s: {crop, price, diesel, dieselBase, fert, yield, rent, full}; fert, yield and rent are % changes.
function margin(place, s, a) {
  if (!place.yield || !place.rent) return null;
  const base = a.costs[s.crop], y = place.yield * (1 + s.yield / 100);
  const haulBu = haulPerBushel(s.crop === 'corn' ? a.haul.corn_flat_miles : place.miles, s.diesel, a.haul);
  const all = {
    ...base, land: place.rent * (1 + s.rent / 100), haul: haulBu * y,
    fertilizer: base.fertilizer * (1 + s.fert / 100), fuel: base.fuel * s.diesel / s.dieselBase,
  };
  const costs = COST_ROWS.filter(([k]) => s.full || !DEFERRABLE.includes(k)).map(([key, label]) => ({key, label, value: all[key]}));
  const total = costs.reduce((t, c) => t + c.value, 0), revenue = y * s.price;
  return {yield: y, revenue, costs, total, net: revenue - total, breakeven: total / y, haulBu};
}

if (typeof module !== 'undefined') module.exports = {margin, haulPerBushel, COST_ROWS};
