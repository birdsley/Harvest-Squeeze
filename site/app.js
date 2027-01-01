(async () => {
const $ = id => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const usd = (v, d = 0) => (+v.toFixed(d) < 0 ? '−$' : '$') + Math.abs(v).toFixed(d).replace(/\B(?=(\d{3})+$)/g, ',');
const signed = (v, d = 0) => (v < 0 ? '−' : '+') + Math.abs(v).toFixed(d);
const day = s => /^\d{4}$/.test(s) ? s : new Date(s + 'T12:00').toLocaleDateString('en-US', {month: 'short', day: 'numeric', year: 'numeric'});

let data, topo;
try {
  [data, topo] = await Promise.all(['data/latest.json', 'vendor/counties-albers-10m.json'].map(async u => {
    const r = await fetch(u); if (!r.ok) throw Error(`${u}: ${r.status}`); return r.json();
  }));
} catch (e) { console.error(e); $('headline').textContent = 'The county data did not load. Reload the page to try again.'; return; }

const A = data.assumptions, F = data.feeds, STATE_COLS = A.states.columns;
const stateNames = new Map(topo.objects.states.geometries.map(g => [g.id, g.properties.name]));
const states = Object.fromEntries(Object.entries(A.states).filter(([k]) => /^\d\d$/.test(k))
  .map(([k, v]) => [k, Object.fromEntries(STATE_COLS.map((c, i) => [c, v[i]]))]));
const counties = new Map(Object.entries(data.counties).map(([f, v]) =>
  [f, {fips: f, ...Object.fromEntries(data.columns.map((c, i) => [c, v[i]]))}]));
const label = c => `${c.name}, ${stateNames.get(c.fips.slice(0, 2))}`;

// ---- State -------------------------------------------------------------
const BASE = {diesel: F.diesel.value, fert: 0, yield: 0, rent: 0};
const S = {crop: 'corn', full: true, layer: 'margin', dieselBase: F.diesel.value, ...BASE, price: A.price.corn.value,
  sel: counties.has(location.hash.slice(2)) ? location.hash.slice(2) : '17113'};
const place = c => {                       // yield and rent for a county under the chosen crop
  const st = states[c.fips.slice(0, 2)] ?? {}, own = c[S.crop + '_yield'];
  return st[S.crop + '_yield'] ? {yield: own ?? st[S.crop + '_yield'], own: own != null, rent: st.rent, miles: c.outlet_mi} : {};
};
const calc = c => margin(place(c), S, A);

// ---- Layers ------------------------------------------------------------
const steps = (cuts, vars) => v => `var(--${vars[cuts.filter(t => v >= t).length]})`;
const DIV = ['d0', 'd1', 'd2', 'd3', 'd4'], DRY = ['d2', 'd1', 'd0'];
const LAYERS = {
  margin: {name: 'Margin', value: c => calc(c)?.net, fmt: v => usd(v) + ' an acre', color: steps([-200, -50, 50, 200], DIV),
    keys: ['Loses over $200 an acre', 'Loses $50 to $200', 'Within $50 of break-even', 'Makes $50 to $200', 'Makes over $200']},
  haul: {name: 'Hauling', value: c => S.crop === 'soybean' ? calc(c)?.haulBu : null, fmt: v => usd(v, 2) + ' a bushel',
    color: steps([.1, .25], DRY), keys: ['Under 10¢ a bushel', '10¢ to 25¢', 'Over 25¢'], outlets: true,
    none: () => 'Hauling is mapped for soybeans only. Switch the crop to Soybeans to see distance to crushers and terminals.'},
  ndvi: {name: 'Crop vigor', feed: 'ndvi', value: c => c.ndvi_diff, fmt: v => signed(v, 2) + ' greenness vs normal',
    color: steps([-.08, -.03, .03, .08], DIV), keys: ['Much less green than normal', 'Less green', 'Near normal', 'Greener', 'Much greener']},
  soil: {name: 'Soil moisture', feed: 'soil', value: c => c.soil_diff, fmt: v => signed(v) + ' points vs normal',
    color: steps([-15, -5, 5, 15], DIV), keys: ['Much drier than normal', 'Drier', 'Near normal', 'Wetter', 'Much wetter']},
  drought: {name: 'Drought', feed: 'drought', value: c => c.drought, fmt: v => v.toFixed(0) + '% in drought',
    color: steps([10, 60], DRY), keys: ['Under 10% of the county', '10% to 60%', 'Over 60%']},
};
const waiting = L => `No ${L.name.toLowerCase()} readings are loaded yet. They appear after the first scheduled data run.`;

for (const [k, L] of Object.entries(LAYERS)) $('layers').append(
  el('label', {}, el('input', {type: 'radio', name: 'layer', value: k, checked: k === S.layer}), el('span', {textContent: L.name})));

// ---- Map ---------------------------------------------------------------
const svg = d3.select('#map'), g = svg.append('g'), path = d3.geoPath();
const feats = topojson.feature(topo, topo.objects.counties).features.filter(f => counties.has(f.id));
const byId = new Map(feats.map(f => [f.id, f]));
const shapes = g.selectAll('.c').data(feats).join('path').attr('class', 'c').attr('d', path);
g.append('path').attr('class', 's').attr('d', path(topojson.mesh(topo, topo.objects.states, (a, b) => a !== b)));
const proj = d3.geoAlbersUsa().scale(1300).translate([487.5, 305]);
const dots = g.selectAll('.o').data(data.outlets.map(o => proj([o[3], o[2]])).filter(Boolean)).join('circle')
  .attr('class', 'o').attr('r', 2.6).attr('cx', p => p[0]).attr('cy', p => p[1]);
const ring = g.append('path').attr('class', 'sel');

const zoom = d3.zoom().scaleExtent([1, 9]).translateExtent([[0, 0], [975, 610]])
  .filter(e => e.type === 'wheel' ? e.ctrlKey || e.metaKey : !e.button && (e.type !== 'touchstart' || e.touches.length > 1))
  .on('zoom', e => { g.attr('transform', e.transform); ring.attr('stroke-width', 0).style('stroke-width', 2.2 / e.transform.k); dots.attr('r', 2.6 / Math.sqrt(e.transform.k)); });
svg.call(zoom).on('dblclick.zoom', null);
$('zin').onclick = () => svg.call(zoom.scaleBy, 1.7);
$('zout').onclick = () => svg.call(zoom.scaleBy, 1 / 1.7);

const tip = $('tip');
shapes.on('pointermove', (e, f) => {
  const c = counties.get(f.id), L = LAYERS[S.layer], v = L.value(c), box = tip.parentElement.getBoundingClientRect();
  tip.replaceChildren(el('strong', {textContent: label(c)}), el('br'), v == null ? 'No data' : L.fmt(v));
  tip.hidden = false;
  tip.style.left = Math.min(e.clientX - box.left + 14, box.width - tip.offsetWidth) + 'px';
  tip.style.top = Math.max(0, e.clientY - box.top - 54) + 'px';
}).on('pointerleave', () => { tip.hidden = true; }).on('click', (e, f) => select(f.id));

function select(fips) { S.sel = fips; history.replaceState(null, '', '#c' + fips); drawPanel(); }

function drawMap() {
  const L = LAYERS[S.layer];
  let any = false;
  shapes.attr('fill', f => { const v = L.value(counties.get(f.id)); if (v == null) return 'var(--none)'; any = true; return L.color(v); });
  dots.attr('display', L.outlets && any ? null : 'none');
  $('empty').hidden = any;
  if (!any) $('empty').textContent = (L.none ?? (() => waiting(L)))();
  const fill = i => L.keys.length === 3 ? DRY[i] : DIV[i];
  const keys = any ? L.keys.map((k, i) => el('span', {}, Object.assign(el('i'), {style: `background:var(--${fill(i)})`}), k)) : [];
  if (any && !L.feed) keys.push(el('span', {}, Object.assign(el('i'), {style: 'background:var(--none)'}), 'No USDA yield published'));
  if (any && L.feed) keys.push(el('span', {}, Object.assign(el('i'), {style: 'background:var(--none)'}), S.layer === 'soil' ? 'No reading, often frozen ground' : 'No reading'));
  if (any && L.outlets) keys.push(el('span', {textContent: 'Dots are crushers and export terminals'}));
  if (any && L.feed) keys.push(el('span', {textContent: `As of ${day(F[L.feed].date)}`}));
  $('legend').replaceChildren(...keys);
}

// ---- County panel ------------------------------------------------------
function ledgerRow(cls, name, from, to, scale, rev, text) {
  const track = el('div', {className: 'track', style: `--rev:${rev / scale * 100}%`});
  const bar = (a, b, over) => { if (b > a) track.append(el('i', {className: over ? 'over' : '', style: `left:${a / scale * 100}%;width:${(b - a) / scale * 100}%`})); };
  bar(from, Math.min(to, rev)); bar(Math.max(from, rev), to, true);
  return el('div', {className: 'row ' + cls}, el('span', {textContent: name}), track, el('b', {textContent: text}));
}
function drawPanel() {
  const c = counties.get(S.sel), p = place(c), m = calc(c);
  ring.attr('d', path(byId.get(S.sel)));
  $('place').textContent = label(c);
  const crop = S.crop === 'corn' ? 'corn' : 'soybeans';
  if (!m) { $('verdict').textContent = `USDA publishes no ${crop} yield for this state.`; $('ledger').replaceChildren(); }
  else {
    $('verdict').textContent = `An acre of ${crop} ${m.net < 0 ? 'falls' : 'clears its costs by'} ${usd(Math.abs(m.net))}${m.net < 0 ? ' short of its costs' : ''}. Break-even is ${usd(m.breakeven, 2)} a bushel.`;
    const scale = Math.max(m.revenue, m.total);
    let at = 0;
    $('ledger').replaceChildren(ledgerRow('first', 'Crop value', 0, m.revenue, scale, m.revenue, usd(m.revenue)),
      ...m.costs.map(x => ledgerRow('', x.label, at, at += x.value, scale, m.revenue, usd(x.value))),
      ledgerRow('last', m.net < 0 ? 'Short by' : 'Left over', Math.min(m.revenue, m.total), scale, scale, m.revenue, usd(Math.abs(m.net))));
  }
  const out = data.outlets[c.outlet], facts = [];
  if (m) facts.push([p.own ? 'Yield, 5-year county average' : 'Yield, 2026 state average', `${m.yield.toFixed(0)} bu an acre`]);
  facts.push(['Nearest soybean outlet', `${out[0]} (${out[1]}), ${c.outlet_mi.toFixed(0)} mi`]);
  for (const k of ['ndvi', 'soil', 'drought']) { const v = LAYERS[k].value(c); facts.push([LAYERS[k].name, v == null ? 'No reading yet' : LAYERS[k].fmt(v)]); }
  $('facts').replaceChildren(...facts.flatMap(([a, b]) => [el('dt', {textContent: a}), el('dd', {textContent: b})]));
}

// ---- States ------------------------------------------------------------
function drawStates() {
  const rows = Object.entries(states).filter(([, s]) => s[S.crop + '_yield']).map(([f, s]) => {
    const cs = [...counties.values()].filter(c => c.fips.startsWith(f));
    const m = margin({yield: s[S.crop + '_yield'], rent: s.rent, miles: d3.median(cs, c => c.outlet_mi)}, S, A);
    return {name: stateNames.get(f), acres: s[S.crop + '_acres_k'], rent: s.rent * (1 + S.rent / 100), ...m};
  }).sort((a, b) => b.net - a.net);
  const max = d3.max(rows, r => Math.abs(r.net));
  $('states').tBodies[0].replaceChildren(...rows.map(r => {
    const bar = el('span', {className: 'bar', style: `width:${Math.abs(r.net) / max * 90}px;background:var(--${r.net < 0 ? 'd0' : 'd4'})`});
    return el('tr', {}, el('td', {textContent: r.name}), el('td', {}, bar, usd(r.net)),
      ...[usd(r.breakeven, 2), r.yield.toFixed(0) + ' bu', usd(r.rent), (r.acres / 1000).toFixed(1) + 'M'].map(t => el('td', {textContent: t})));
  }));
  const up = rows.filter(r => r.net >= 0), share = d3.sum(up, r => r.acres) / d3.sum(rows, r => r.acres) * 100;
  const verb = up.length === 1 ? 'state covers' : 'states cover', whose = S.full ? `all ${up.length === 1 ? 'its' : 'their'}` : 'these';
  const acres = share < 1 ? 'under 1%' : share.toFixed(0) + '%';
  const what = `${usd(S.price, 2)} ${S.crop === 'corn' ? 'corn' : 'soybeans'}`;
  $('headline').textContent = up.length === 0 ? `At ${what}, no state covers ${S.full ? 'all its costs' : 'these costs'}`
    : `At ${what}, ${up.length || 'no'} ${verb} ${whose} costs, on ${acres} of the acres`;
}

// ---- Controls ----------------------------------------------------------
const SLIDERS = [
  ['price', 'Grain price, a bushel', v => usd(v, 2)], ['diesel', 'Diesel, a gallon', v => usd(v, 2), 2.5, 7, .05],
  ['fert', 'Fertilizer cost', v => signed(v) + '%', -50, 100, 5], ['yield', 'Yield', v => signed(v) + '%', -40, 25, 1],
  ['rent', 'Cash rent', v => signed(v) + '%', -40, 40, 5]];
const inputs = {};
for (const [k, name, fmt, min, max, step] of SLIDERS) {
  const out = el('b'), input = el('input', {type: 'range', id: 's-' + k, min: min ?? 0, max: max ?? 20, step: step ?? .05});
  input.oninput = () => { S[k] = +input.value; out.textContent = fmt(S[k]); redraw(); };
  inputs[k] = {input, show: () => { input.value = S[k]; out.textContent = k === 'fert' || k === 'yield' || k === 'rent' ? (S[k] ? fmt(S[k]) : 'No change') : fmt(S[k]); }};
  $('sliders').append(el('label', {}, el('span', {textContent: name}), out, input));
}
function reset() {
  Object.assign(S, BASE, {price: A.price[S.crop].value});
  const [lo, hi] = S.crop === 'corn' ? [3, 8] : [8, 18];
  Object.assign(inputs.price.input, {min: lo, max: hi});
  Object.values(inputs).forEach(i => i.show());
  redraw();
}
let queued;
function redraw() { cancelAnimationFrame(queued); queued = requestAnimationFrame(() => { drawMap(); drawPanel(); drawStates(); }); }
$('reset').onclick = reset;
$('layers').onchange = e => { S.layer = e.target.value; drawMap(); };
$('basis').onchange = e => { S.full = e.target.value === 'full'; redraw(); };
$('crop').onchange = e => { S.crop = document.body.dataset.crop = e.target.value; reset(); };
const names = new Map([...counties.values()].map(c => [label(c).toLowerCase(), c.fips]));
$('names').append(...[...counties.values()].map(c => el('option', {value: label(c)})));
$('find').oninput = e => { const f = names.get(e.target.value.trim().toLowerCase()); if (f) select(f); };

// ---- Sources -----------------------------------------------------------
const FEEDS = [['ndvi', 'Crop vigor (Copernicus Sentinel-3, 300 m)'], ['soil', 'Soil moisture (Copernicus soil water index)'],
  ['drought', 'Drought (US Drought Monitor)'], ['diesel', 'Diesel (EIA, via FRED)'], ['fertilizer', 'Nitrogen fertilizer prices (BLS, via FRED)'],
  ['corn_yield', 'County corn yields (USDA NASS)'], ['soybean_yield', 'County soybean yields (USDA NASS)']];
const rows = FEEDS.map(([k, n]) => {
  const f = F[k], extra = k === 'fertilizer' && f.value != null ? `, ${signed(f.value, 1)}% in a year` : '';
  return [n, f.status === 'missing' ? 'Not loaded yet' : f.status === 'live' ? day(f.date) + extra : `Last value, ${day(f.date)}${extra}`];
});
for (const k of ['corn', 'soybean']) rows.push([A.price[k].label, day(A.price[k].date)]);
rows.push(['State yields and acres (USDA NASS)', 'Nov 2026'], ['Cropland cash rent (USDA NASS)', '2026'], ['Input costs (USDA ERS)', '2027 forecast']);
$('feeds').tBodies[0].append(...rows.map(r => el('tr', {}, ...r.map(t => el('td', {textContent: t})))));
if (['ndvi', 'soil'].some(k => F[k].date)) $('notes').append(el('li', {textContent: `Contains modified Copernicus service information ${new Date().getFullYear()}.`}));

reset();
})();
