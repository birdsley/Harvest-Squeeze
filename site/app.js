(async () => {
const $ = id => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const commas = s => s.replace(/\B(?=(\d{3})+$)/g, ',');
const usd = (v, d = 0) => { const [a, b] = Math.abs(v).toFixed(d).split('.'); return (+v.toFixed(d) < 0 ? '−$' : '$') + commas(a) + (b ? '.' + b : ''); };
const signed = (v, d = 0) => (+v.toFixed(d) < 0 ? '−' : +v.toFixed(d) > 0 ? '+' : '') + Math.abs(v).toFixed(d);
const count = v => v >= 1e9 ? (v / 1e9).toFixed(1) + 'B' : v >= 1e8 ? (v / 1e6).toFixed(0) + 'M' : v >= 1e6 ? (v / 1e6).toFixed(1) + 'M' : commas((Math.round(v / 1000) * 1000).toFixed(0));
const money = v => (v < 0 ? '−$' : '$') + count(Math.abs(v));
const acresText = v => v >= 1e6 ? (v / 1e6).toFixed(1) + ' million' : commas(String(Math.round(v / 1000) * 1000));
const day = s => /^\d{4}$/.test(s) ? s : new Date(s + 'T12:00').toLocaleDateString('en-US', {month: 'short', day: 'numeric', year: 'numeric'});
const files = {};
const load = url => files[url] ??= fetch(url).then(r => { if (!r.ok) throw Error(`${url}: ${r.status}`); return r.json(); }).catch(e => { delete files[url]; throw e; });

let data, topo;
try { [data, topo] = await Promise.all([load('data/latest.json'), load('vendor/counties-albers-10m.json')]); }
catch (e) { console.error(e); $('headline').textContent = 'The county data did not load. Reload the page to try again.'; return; }

const O = await load('data/outlook.json').catch(e => { console.error(e); return {crops: {}}; });      // the site works without it
const A = data.assumptions, F = data.feeds;
const stateNames = new Map(topo.objects.states.geometries.map(g => [g.id, g.properties.name]));
const states = Object.fromEntries(Object.entries(A.states).filter(([k]) => /^\d\d$/.test(k))
  .map(([k, v]) => [k, Object.fromEntries(A.states.columns.map((c, i) => [c, v[i]]))]));
const counties = new Map(Object.entries(data.counties).map(([f, v]) =>
  [f, {fips: f, ...Object.fromEntries(data.columns.map((c, i) => [c, v[i]]))}]));
const outlets = data.outlets.map(([label, kind, lat, lon, capacity]) => ({label, kind, lat, lon, capacity}));
const BUYERS = {corn: ['ethanol plant', 'export terminal'], soybean: ['crusher', 'export terminal']};
const label = c => `${c.name}, ${stateNames.get(c.fips.slice(0, 2))}`;
const cropName = () => S.crop === 'corn' ? 'corn' : 'soybeans';

// ---- State -------------------------------------------------------------
// view is us, state or county. st is the open state, sel the chosen county; pick says a county was chosen on purpose.
const BASE = {diesel: F.diesel.value, fert: 0, yield: 0, rent: 0};
const S = {view: 'us', st: '17', sel: '17113', pick: false, crop: 'corn', full: true, layer: 'margin', cause: 'all', flayer: 'health', every: false, more: false, sort: {},
  dieselBase: F.diesel.value, ...BASE, price: A.price.corn.value};
const ahead = () => S.layer === 'outlook';
const factors = (c, crop = S.crop) => data.cost_factors[crop][c.region];      // undefined where USDA surveys no costs
// Yield, rent, haul and regional costs for a county. No published yield of its own means no margin.
const place = c => ({yield: c[S.crop + '_yield'], rent: states[c.fips.slice(0, 2)]?.rent, miles: c[S.crop + '_mi'], factors: factors(c)});
const calc = c => margin(place(c), S, A);
const inState = st => [...counties.values()].filter(c => c.fips.startsWith(st));
const byCrop = (list, f) => { const r = list.map(c => [c[S.crop + '_acres'], f(c)]).filter(([w, v]) => w && v != null), w = d3.sum(r, v => v[0]); return w ? d3.sum(r, v => v[0] * v[1]) / w : null; };

// ---- Maps --------------------------------------------------------------
// Dark means ordinary, bright means far from it.
const MID = '#45423d', BAD = '#ff5f45', GOOD = '#4fd0dc';
const both = r => d3.scaleLinear([-r, -r / 2, 0, r / 2, r], [BAD, '#9a3f30', MID, '#2f7d86', GOOD]).interpolate(d3.interpolateLab).clamp(true);
const one = (lo, hi, to) => d3.scaleLinear([lo, hi], [MID, to]).interpolate(d3.interpolateLab).clamp(true);
const forecast = (c, crop = S.crop) => {
  const t = O.crops[crop], v = t?.counties[c.fips];
  return v && Object.fromEntries(t.columns.map((k, i) => [k, v[i]]));
};
const LAYERS = {
  margin: {name: 'Margin', key: 'by margin an acre', value: c => calc(c)?.net, fmt: v => usd(v) + ' an acre', color: both(400), ends: ['Loses $400', 'Breaks even', 'Makes $400'], none: 'no county yield published'},
  outlook: {name: 'Yield forecast', key: 'by forecast against trend', value: c => { const f = forecast(c); return f && (f.forecast / f.trend - 1) * 100; }, fmt: v => signed(v) + '% against trend', color: both(20),
    ends: ['20% below', 'On trend', '20% above'], none: 'too few published yields', season: true},
  haul: {name: 'Hauling', key: 'by hauling cost a bushel', value: c => calc(c)?.haulBu, fmt: v => usd(v, 2) + ' a bushel to haul', color: one(0, .4, BAD), ends: ['Free', '20¢', '40¢'], none: 'no county yield published', outlets: true},
  quality: {name: 'Soil quality', key: 'by soil score', value: c => c['soil_' + S.crop], fmt: v => v.toFixed(2) + ' of 1 for soil', color: one(.2, .9, GOOD), ends: ['0.20', '0.55', '0.90'], none: 'no score'},
  ndvi: {name: 'Greenness', feed: 'ndvi', key: 'by greenness against normal', value: c => c.ndvi_diff, fmt: v => signed(v, 2) + ' greenness against normal', color: both(.12), ends: ['Less green', 'Normal', 'Greener'], none: 'no reading'},
  soil: {name: 'Soil moisture', feed: 'soil', key: 'by soil moisture against normal', value: c => c.soil_diff, fmt: v => signed(v) + ' points against normal', color: both(30), ends: ['30 points drier', 'Normal', '30 wetter'], none: 'no reading, often frozen ground'},
  drought: {name: 'Drought', feed: 'drought', key: 'by share of the county in drought', value: c => c.drought, fmt: v => v.toFixed(0) + '% in drought', color: one(0, 100, BAD), ends: ['None', 'Half', 'All'], none: 'no reading'},
};
const DRIVERS = [['place', 'Soil, usual climate'], ['heat', 'Temperature'], ['rain', 'Rain'], ['drought', 'Drought'], ['ratings', 'Crop ratings'], ['usda', "USDA's survey"]];
const drivers = () => DRIVERS.filter(([k]) => !O.crops[S.crop] || O.crops[S.crop].columns.includes(k));      // USDA has no state survey before August
const lower = s => s.startsWith('USDA') ? s : s.toLowerCase();
// What one cause did to the forecast, on the same colors.
const layer = () => !ahead() || S.cause === 'all' ? LAYERS[S.layer] : {...LAYERS.outlook, key: `by what ${lower(DRIVERS.find(d => d[0] === S.cause)[1])} did to yield`, color: both(8),
  value: c => { const f = forecast(c); return f && f[S.cause] / f.trend * 100; }, fmt: v => signed(v, 1) + '% of trend yield', ends: ['Took 8%', 'No effect', 'Added 8%']};
const radios = (box, name, items, on) => box.append(...Object.entries(items).map(([k, v]) =>
  el('label', {}, el('input', {type: 'radio', name, value: k, checked: k === on}), typeof v === 'string' ? el('span', {textContent: v}) : v)));
const swatch = (color, text) => el('span', {}, Object.assign(el('i'), {style: `background:${color}`}), text);

const svg = d3.select('#map'), g = svg.append('g'), path = d3.geoPath();
const feats = topojson.feature(topo, topo.objects.counties).features.filter(f => counties.has(f.id));
const byId = new Map(feats.map(f => [f.id, f]));
const stateShapes = new Map(topojson.feature(topo, topo.objects.states).features.map(f => [f.id, f]));
const shapes = g.selectAll('.c').data(feats).join('path').attr('class', 'c').attr('d', path);
const borders = g.append('path').attr('class', 's').attr('d', path(topojson.mesh(topo, topo.objects.states, (a, b) => a !== b)));
const proj = d3.geoAlbersUsa().scale(1300).translate([487.5, 305]);      // the projection the shapes were drawn in
const dots = g.selectAll('.o').data(outlets.filter(o => proj([o.lon, o.lat]))).join('circle')
  .attr('class', 'o').attr('cx', o => proj([o.lon, o.lat])[0]).attr('cy', o => proj([o.lon, o.lat])[1]);
const ring = g.append('path').attr('class', 'sel');

const zoom = d3.zoom().scaleExtent([1, 24]).translateExtent([[0, 0], [975, 610]])
  .filter(e => e.type === 'wheel' ? e.ctrlKey || e.metaKey : !e.button && (e.type !== 'touchstart' || e.touches.length > 1))
  .on('zoom', e => {
    const k = e.transform.k;
    g.attr('transform', e.transform);
    ring.style('stroke-width', 2.4 / k); dots.attr('r', 2.6 / k ** .7).style('stroke-width', .6 / k ** .7); borders.style('stroke-width', (1.3 + k / 8) / k);
    shapes.style('stroke-width', (.25 + k / 12) / k);
  });
svg.call(zoom).on('dblclick.zoom', null).call(zoom.transform, d3.zoomIdentity);
$('zin').onclick = () => svg.call(zoom.scaleBy, 1.7);
$('zout').onclick = () => svg.call(zoom.scaleBy, 1 / 1.7);
const still = matchMedia('(prefers-reduced-motion: reduce)');
function fit(feature) {
  let t = d3.zoomIdentity;
  if (feature) {
    const [[x0, y0], [x1, y1]] = path.bounds(feature), k = Math.min(24, .9 / Math.max((x1 - x0) / 975, (y1 - y0) / 610));
    t = t.translate(487.5, 305).scale(k).translate(-(x0 + x1) / 2, -(y0 + y1) / 2);
  }
  svg.interrupt();
  (still.matches ? svg : svg.transition().duration(500).ease(d3.easeCubicOut)).call(zoom.transform, t);
}

const tip = $('tip');
shapes.on('pointermove', (e, f) => {
  const c = counties.get(f.id), L = layer(), v = L.value(c), box = tip.parentElement.getBoundingClientRect(), st = f.id.slice(0, 2), here = S.view === 'state' && st === S.st;
  tip.replaceChildren(el('strong', {textContent: label(c)}), el('br'), v == null ? L.none[0].toUpperCase() + L.none.slice(1) : L.fmt(v), el('br'),
    el('small', {textContent: here && S.pick && f.id === S.sel ? 'Click again to open it' : here ? 'Click to select' : `Click for ${stateNames.get(st)}`}));
  tip.hidden = false;
  tip.style.left = Math.min(e.clientX - box.left + 16, box.width - tip.offsetWidth) + 'px';
  tip.style.top = Math.max(0, e.clientY - box.top - 88) + 'px';
}).on('pointerleave', () => { tip.hidden = true; })
  .on('click', (e, f) => go(S.view === 'state' && S.pick && f.id === S.sel ? 'county' : 'state', f.id));

// ---- Moving between the country, a state and a county --------------------
// to is a county's five digits or a state's two.
function go(view, to = S.sel, push = true) {
  const st = to.slice(0, 2), moved = view !== S.view || st !== S.st;
  Object.assign(S, {view, st, sel: to.length === 5 ? to : S.sel, pick: to.length === 5 && view !== 'us'});
  if (moved) { S.more = false; S.sort = {}; }
  document.body.dataset.view = view;
  tip.hidden = true;
  if (push) history[moved ? 'pushState' : 'replaceState'](null, '', view === 'us' ? location.pathname + location.search : view === 'county' ? '#field-' + to : to.length === 5 ? '#c' + to : '#s' + st);
  if (moved && view !== 'county') fit(view === 'state' ? stateShapes.get(st) : null);
  shapes.classed('dim', f => view === 'state' && f.id.slice(0, 2) !== st);
  const crumb = (text, v, to) => v === view ? el('span', {textContent: text, ariaCurrent: 'page'}) : el('button', {textContent: text, onclick: () => go(v, to)});
  $('crumbs').replaceChildren(crumb('United States', 'us'));
  if (view !== 'us') $('crumbs').append(crumb(stateNames.get(st), 'state', st));
  if (view === 'county') $('crumbs').append(crumb(counties.get(to).name, 'county'));
  redraw();
  if (view === 'county') drawField();
  if (push && moved) { const top = $('top').getBoundingClientRect().top; if (top < 0) scrollBy({top, behavior: 'instant'}); }
}
function fromHash() {
  const m = location.hash.match(/^#(c|s|field-)(\d{5}|\d\d)$/);
  if (m && (m[1] === 's' ? stateNames.has(m[2]) : counties.has(m[2]))) go(m[1] === 'field-' ? 'county' : 'state', m[2], false); else go('us', S.sel, false);
}
addEventListener('popstate', fromHash);

let values;                                             // [county, value] pairs on the map now
function drawMap() {
  const L = layer();
  values = feats.map(f => [counties.get(f.id), L.value(counties.get(f.id))]);
  const any = values.some(v => v[1] != null);
  shapes.attr('fill', (f, i) => values[i][1] == null ? 'var(--none)' : L.color(values[i][1])).classed('nil', (f, i) => values[i][1] == null);
  dots.attr('display', o => L.outlets && BUYERS[S.crop].includes(o.kind) ? null : 'none');
  ring.attr('d', S.pick ? path(byId.get(S.sel)) : null);
  $('empty').hidden = any;
  if (!any) $('empty').textContent = L.season ? `There is no ${cropName()} forecast for ${O.year ?? 'this season'} yet. Corn starts in early August and soybeans in early September, when past forecasts began to beat a simple trend.` : `No ${L.name.toLowerCase()} readings are loaded yet. They appear after the next scheduled data run.`;
  drawKey(L, any);
}
// The color key doubles as a count of how many acres sit at each color.
function drawKey(L, any) {
  if (!any) { $('key').replaceChildren(); return; }
  const d = L.color.domain(), lo = d[0], hi = d.at(-1), n = 24, at = v => Math.max(0, Math.min(n - 1, Math.floor((v - lo) / (hi - lo) * n)));
  const bins = d3.range(n).map(() => 0), list = values.filter(([c, v]) => v != null && (S.view === 'us' || c.fips.startsWith(S.st)));
  for (const [c, v] of list) bins[at(v)] += c[S.crop + '_acres'] || 0;
  const y = d3.scaleLinear([0, d3.max(bins) || 1], [0, 80]), chart = d3.create('svg').attr('class', 'hist').attr('viewBox', `0 0 ${n * 10} 84`).attr('preserveAspectRatio', 'none').attr('aria-hidden', 'true');
  chart.selectAll('rect').data(bins).join('rect').attr('x', (b, i) => i * 10 + .5).attr('width', 9).attr('y', b => 84 - Math.max(3, y(b))).attr('height', b => Math.max(3, y(b))).attr('fill', (b, i) => L.color(lo + (i + .5) / n * (hi - lo)));
  chart.selectAll('.hit').data(bins).join('rect').attr('class', 'hit').attr('x', (b, i) => i * 10).attr('width', 10).attr('height', 84).attr('fill', 'transparent')
    .on('pointerenter', (e, b) => { const i = bins.length && chart.selectAll('.hit').nodes().indexOf(e.target); shapes.classed('off', (f, j) => values[j][1] == null || at(values[j][1]) !== i); });
  chart.on('pointerleave', () => shapes.classed('off', false));
  const notes = [`Dark counties: ${L.none}.`];
  if (L.outlets) notes.push(`Dots are ${BUYERS[S.crop].map(k => k + 's').join(' and ')}.`);
  if (L.season) notes.push(`${O.year} crop, with data through ${day(O.through)}.`);
  if (L.feed) notes.push(`As of ${day(F[L.feed].date)}.`);
  $('key').replaceChildren(el('h3', {textContent: `${S.crop === 'corn' ? 'Corn' : 'Soybean'} acres ${L.key}`}), chart.node(), el('div', {className: 'ends'}, ...L.ends.map(t => el('span', {textContent: t}))), el('p', {className: 'fine', textContent: notes.join(' ')}));
}

// ---- One county from above ---------------------------------------------
const FIELD = {health: 'Greenness', crops: 'What was planted', photo: 'Photo only'};
const GREEN = [[0, '#a8502a', 'Under 0.4, bare or stressed'], [.4, '#d98a3d', '0.4 to 0.6'], [.6, '#e8d06a', '0.6 to 0.7'], [.7, '#8fc25a', '0.7 to 0.8'], [.8, '#2f9a4a', 'Over 0.8, full canopy']];
const CROPS = [null, ['#ffc629', 'Corn'], ['#4e9a3a', 'Soybeans'], ['#b79a7c', 'Other crops and hay']];
const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const EARTH = 6378137, merc = ([lon, lat]) => [EARTH * lon * Math.PI / 180, EARTH * Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360))];
const pixels = async url => {
  const r = await fetch(url); if (!r.ok) throw Error(`${url}: ${r.status}`);
  const b = await createImageBitmap(await r.blob(), {colorSpaceConversion: 'none'});
  const c = new OffscreenCanvas(b.width, b.height), x = c.getContext('2d'); x.drawImage(b, 0, 0);
  return {w: b.width, h: b.height, d: x.getImageData(0, 0, b.width, b.height).data};
};
let field;                                               // the pictures of the county now open

async function drawField() {
  const f = S.sel, c = counties.get(f), canvas = $('overlay');
  field = null; canvas.width = canvas.height = 1; $('photo').removeAttribute('src'); $('outline').replaceChildren(); $('fieldkey').replaceChildren();
  $('fieldnote').textContent = 'Loading fields';
  let box, crop, green;
  try {
    const index = await load('data/crops/index.json');
    box = index.counties[f].slice(0, 4);
    [crop, green] = await Promise.all([pixels(`data/crops/${f}.png`), pixels(`data/green/${f}.png`)]);
  } catch (e) {
    console.error(e);
    if (S.sel === f && S.view === 'county') $('fieldnote').textContent = 'The field map for this county did not load. Go back to the state and try again.';
    return;
  }
  if (S.sel !== f || S.view !== 'county') return;        // the reader moved on while it loaded
  const [w, s, e, n] = box, ratio = (e - w) / (n - s);
  $('field').style.setProperty('--ratio', ratio);
  const px = ratio > 1 ? [1400, Math.round(1400 / ratio)] : [Math.round(1400 * ratio), 1400];
  $('photo').src = 'https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/export?' +
    new URLSearchParams({bbox: box.join(), bboxSR: 3857, imageSR: 3857, size: px.join(), format: 'jpg', f: 'image'});
  // Everything outside the county is shaded, and buyers inside the picture are marked.
  const X = v => (v - w) / (e - w) * 1000, Y = v => (n - v) / (n - s) * 1000 / ratio;
  const geom = byId.get(f).geometry, polys = geom.type === 'Polygon' ? [geom.coordinates] : geom.coordinates;
  const d = polys.flat().map(r => 'M' + r.map(p => { const q = merc(proj.invert(p)); return X(q[0]).toFixed(1) + ',' + Y(q[1]).toFixed(1); }).join('L') + 'Z').join('');
  const o = d3.select('#outline').attr('viewBox', `0 0 1000 ${1000 / ratio}`);
  o.append('path').attr('class', 'outside').attr('d', `M0,0H1000V${1000 / ratio}H0Z` + d);
  o.append('path').attr('class', 'edge').attr('d', d);
  const inside = outlets.map(p => ({...p, xy: merc([p.lon, p.lat])})).filter(p => p.xy[0] > w && p.xy[0] < e && p.xy[1] > s && p.xy[1] < n);
  const towns = d3.groups(inside, p => p.xy.join()).map(([, v]) => ({xy: v[0].xy, text: v.length > 1 ? `${v.length} plants` : v[0].label.split(',')[0]}));
  const pins = o.selectAll('g').data(towns).join('g').attr('transform', p => `translate(${X(p.xy[0])},${Y(p.xy[1])})`);
  pins.append('circle').attr('r', 8);
  pins.append('text').attr('dy', '.35em').attr('x', p => X(p.xy[0]) > 700 ? -14 : 14).attr('text-anchor', p => X(p.xy[0]) > 700 ? 'end' : 'start').text(p => p.text);
  field = {crop, green, c};
  paintField();
}

function paintField() {
  if (!field) return;
  const {crop, green, c} = field, canvas = $('overlay'), x = canvas.getContext('2d');
  canvas.width = crop.w; canvas.height = crop.h;
  const out = x.createImageData(crop.w, crop.h), cls = {0: 0, 255: 1, 110: 2, 150: 3}, seen = Array(GREEN.length).fill(0);
  const cropInk = CROPS.map(v => v && rgb(v[0])), greenInk = GREEN.map(v => rgb(v[1]));
  for (let j = 0; j < crop.h; j++) for (let i = 0; i < crop.w; i++) {
    const at = (j * crop.w + i) * 4, k = cls[crop.d[at]] ?? 0;
    if (!k) continue;
    const raw = green.d[(Math.floor(j / crop.h * green.h) * green.w + Math.floor(i / crop.w * green.w)) * 4];
    let ink = cropInk[k];
    if (raw <= 250) { const v = raw / 250 - .08, b = GREEN.findLastIndex(s => v >= s[0]); const q = Math.max(0, b); seen[q]++; if (S.flayer === 'health') ink = greenInk[q]; }
    else if (S.flayer === 'health') continue;
    out.data.set([...ink, 210], at);
  }
  if (S.flayer !== 'photo') x.putImageData(out, 0, 0);
  const total = c.corn_acres + c.soybean_acres + c.other_acres, lush = (seen[3] + seen[4]) / d3.sum(seen);
  $('fieldkey').replaceChildren(...(S.flayer === 'health' ? [...GREEN.map(v => swatch(v[1], v[2])), el('span', {textContent: `As of ${day(data.green_date)}`})]
    : S.flayer === 'crops' ? [...CROPS.slice(1).map(v => swatch(...v)), el('span', {textContent: `${data.crop_year} crop year`})]
    : [el('span', {textContent: 'USGS aerial photo. Dates vary by county.'})]));
  const crops = [[c.corn_acres, 'corn'], [c.soybean_acres, 'soybeans'], [c.other_acres, 'other crops and hay']].filter(v => v[0] >= 1000).map(v => `${acresText(v[0])} of ${v[1]}`);
  $('fieldnote').textContent = total < 1000 ? 'Almost nothing in this county is farmed for crops.'
    : `About ${acresText(total)} acres were farmed in ${data.crop_year}: ${crops.join(', ')}. ${(lush * 100).toFixed(0)}% of that land read 0.7 or greener in ${new Date(data.green_date + 'T12:00').toLocaleDateString('en-US', {month: 'long', year: 'numeric'})}.`;
  canvas.setAttribute('aria-label', `${label(c)} from above. ${$('fieldnote').textContent}`);
}


// ---- What states earn --------------------------------------------------
// A state's haul and costs are its counties', weighted by how much of the crop each one plants.
const byState = {};
for (const crop of ['corn', 'soybean']) byState[crop] = d3.rollup(counties.values(), v => {
  const mean = f => d3.sum(v, c => c[crop + '_acres'] * f(c)) / d3.sum(v, c => c[crop + '_acres']);
  const lines = Object.keys(Object.values(data.cost_factors[crop])[0]);
  return {miles: mean(c => c[crop + '_mi']), factors: Object.fromEntries(lines.map(k => [k, mean(c => factors(c, crop)?.[k] ?? 1)]))};
}, c => c.fips.slice(0, 2));
const stateRows = () => Object.entries(states).filter(([, s]) => s[S.crop + '_yield']).map(([f, s]) => {
  const r = {id: f, name: stateNames.get(f), acres: s[S.crop + '_acres_k'] * 1000, ...margin({yield: s[S.crop + '_yield'], rent: s.rent, ...byState[S.crop].get(f)}, S, A)};
  return {...r, bushels: r.yield * r.acres, value: r.revenue * r.acres, earned: r.net * r.acres};
});
const verdict = (m, what) => `${what} ${m.net < 0 ? 'falls' : 'clears its costs by'} ${usd(Math.abs(m.net))}${m.net < 0 ? ' short of its costs' : ''}`;
// State forecasts weighted by harvested acres. mix is the model averaged with USDA's survey, or the model alone before August.
function outlookSum(rows) {
  const t = O.crops[S.crop]?.states ?? {}, list = rows.filter(r => t[r.id]).map(r => { const [model, survey, mix] = t[r.id]; return {acres: r.acres, model, survey, mix: mix ?? model, final: states[r.id][S.crop + '_yield']}; });
  const mean = k => { const have = list.filter(r => r[k] != null), w = d3.sum(have, r => r.acres); return w ? d3.sum(have, r => r.acres * r[k]) / w : null; };
  return list.length && {model: mean('model'), survey: mean('survey'), mix: mean('mix'), final: A.state_yield_year === O.year ? mean('final') : null, bushels: d3.sum(list, r => r.acres * r.mix)};
}

// ---- Headline and figures ----------------------------------------------
function headline(rows) {
  const st = S.view === 'state', where = st ? stateNames.get(S.st) : '', list = st ? inState(S.st) : [...counties.values()], crop = cropName();
  if (S.view === 'county') return label(counties.get(S.sel));
  if (ahead()) return outlookHeadline();
  const mean = byCrop(list, LAYERS[S.layer].value), acre = `the average ${where ? where + ' ' : ''}${S.crop} acre`, Acre = acre[0].toUpperCase() + acre.slice(1);
  if (S.layer !== 'margin') {
    if (mean == null) return `No ${LAYERS[S.layer].name.toLowerCase()} readings ${where ? 'for ' + where : 'yet'}`;
    const near = Math.abs(mean);
    return {haul: `It costs ${(mean * 100).toFixed(0)}¢ to haul the average ${where ? where + ' ' : ''}bushel of ${crop}`, quality: `${Acre} scores ${mean.toFixed(2)} of 1 for soil`,
      ndvi: near < .005 ? `${Acre} is as green as normal` : `${Acre} is ${mean < 0 ? 'less green' : 'greener'} than normal, by ${near.toFixed(2)}`,
      soil: near < .5 ? `Soil on ${acre} is as moist as normal` : `Soil on ${acre} is ${near.toFixed(0)} points ${mean < 0 ? 'drier' : 'wetter'} than normal`,
      drought: `${mean.toFixed(0)}% of ${where ? where + "'s " : ''}${crop} land is in drought`}[S.layer];
  }
  if (st) { const r = rows.find(r => r.id === S.st); return r ? verdict(r, `The average ${where} acre of ${crop}`) : `USDA publishes no ${crop} yield for ${where}`; }
  const up = rows.filter(r => r.net >= 0), share = d3.sum(up, r => r.acres) / d3.sum(rows, r => r.acres) * 100;
  const costs = S.full ? `all ${up.length === 1 ? 'its' : 'their'} costs` : 'these costs', what = `At ${usd(S.price, 2)} ${crop}`;
  return up.length === 0 ? `${what}, no state covers ${S.full ? 'all its costs' : 'these costs'}` : `${what}, ${up.length} ${up.length === 1 ? 'state covers' : 'states cover'} ${costs}, on ${share < 1 ? 'under 1' : share.toFixed(0)}% of the acres`;
}
const tone = v => +v.toFixed(0) < 0 ? 'bad' : 'good';
function drawStats(rows) {
  const mine = S.view === 'us' ? rows : rows.filter(r => r.id === S.st), c = counties.get(S.sel);
  let out = [];
  if (S.view === 'county') {
    const m = calc(c), bushels = m && m.yield * c[S.crop + '_acres'];
    if (m) out = [['Margin an acre', usd(m.net), `at ${usd(S.price, 2)} a bushel`, tone(m.net)], ['Break-even', usd(m.breakeven, 2), 'a bushel'], ['Yield', m.yield.toFixed(0), 'bushels an acre, five-year average'],
      ['Harvest in a normal year', count(bushels), `bushels from ${count(c[S.crop + '_acres'])} acres`], ['Profit or loss on it', money(m.net * c[S.crop + '_acres']), `on ${money(m.revenue * c[S.crop + '_acres'])} of ${cropName()}`, tone(m.net)]];
  } else if (ahead()) {
    const s = outlookSum(mine), t = outlookMean(S.view === 'us' ? [...counties.values()] : inState(S.st));
    if (s && t) out = [['Model', s.model.toFixed(0), `bushels an acre, ${(p => Math.abs(p) < .5 ? 'on trend' : signed(p) + '% against trend')((t.forecast / t.trend - 1) * 100)}`],
      ...(s.survey ? [[`USDA's ${O.survey} survey`, s.survey.toFixed(0), 'bushels an acre'], ['The two combined', s.mix.toFixed(0), 'the mix that has missed least']] : []),
      ['Implied harvest', count(s.bushels), 'bushels'], ...(s.final ? [['USDA in November', s.final.toFixed(0), 'bushels an acre, its latest']] : [])];
  } else {
    const t = totals(mine);
    if (t) out = [['Harvest', count(t.bushels), `bushels from ${count(t.acres)} acres`], ['Crop value', money(t.value), `at ${usd(S.price, 2)} a bushel`], ['Cost to grow it', money(t.cost), `${usd(t.total)} an acre${S.full ? '' : ', some left out'}`],
      [t.earned < 0 ? 'Loss' : 'Profit', money(t.earned), 'crop value less costs', tone(t.net)], ['Margin an acre', usd(t.net), `breaks even at ${usd(t.breakeven, 2)}`, tone(t.net)]];
  }
  $('stats').style.setProperty('--n', out.length || 1);
  $('stats').replaceChildren(...out.map(([name, v, note, cls]) => el('div', {}, el('dt', {textContent: name}), el('dd', {className: cls ?? '', textContent: v}), el('small', {textContent: note}))));
}

// ---- Side panel --------------------------------------------------------
const GROUPS = [['Land rent', ['land']], ['Seed, fertilizer, spray', ['seed', 'fertilizer', 'chemicals']], ['Machinery and labor', ['machinery', 'labor']], ['Fuel, repairs, overhead', ['fuel', 'other_operating', 'tax_overhead']], ['Hauling', ['haul']]];
const span = (cls, a, b) => el('i', {className: cls, style: `left:${a}%;width:${b - a}%`});
function row(cls, name, at, marks, text, tag = 'div') {
  return el(tag, {className: 'row ' + cls}, el('span', {textContent: name}), el('div', {className: 'track', style: `--at:${at}%`}, ...marks), el('b', {textContent: text}));
}
function ledger(m) {
  const lines = S.every ? m.costs : GROUPS.map(([label, keys]) => ({label, value: d3.sum(m.costs.filter(c => keys.includes(c.key)), c => c.value)})).filter(c => c.value);
  const k = 100 / Math.max(m.revenue, m.total), rev = m.revenue * k;
  let at = 0;
  const bar = v => { const a = at * k, b = (at += v) * k; return [...(a < rev ? [span('', a, Math.min(b, rev))] : []), ...(b > rev ? [span('over', Math.max(a, rev), b)] : [])]; };
  const end = row('end', m.net < 0 ? 'Short by' : 'Left over', rev, [m.net < 0 ? span('over', rev, 100) : span('up', m.total * k, rev)], usd(Math.abs(m.net)));
  end.lastChild.className = tone(m.net);
  return [row('first', 'Crop value', rev, [span('value', 0, rev)], usd(m.revenue)), ...lines.map(c => row('', c.label, rev, bar(c.value), usd(c.value))), end,
    el('button', {className: 'link', textContent: S.every ? 'Group the costs' : 'Show every cost', onclick: () => { S.every = !S.every; redraw(); }})];
}
const nearest = (c, kind) => d3.least(outlets.filter(o => o.kind === kind), o => milesBetween(c.lat, c.lon, o.lat, o.lon));
function soilText(c) {
  const k = 'soil_' + S.crop, v = c[k];
  if (v == null) return 'No score';
  const peers = [...counties.values()].filter(o => o[S.crop + '_acres'] >= 10000 && o[k] != null);
  return `${v.toFixed(2)} of 1, better than ${(peers.filter(o => o[k] < v).length / peers.length * 100).toFixed(0)}% of ${S.crop === 'corn' ? 'corn' : 'soybean'} counties`;
}
const factList = rows => el('dl', {className: 'facts'}, ...rows.flatMap(([a, b]) => [el('dt', {textContent: a}), el('dd', {textContent: b})]));
function drawPanel(rows) {
  const deep = S.view === 'county', one = deep || S.pick, c = counties.get(S.sel), box = [], crop = cropName();
  const m = one ? calc(c) : totals(S.view === 'us' ? rows : rows.filter(r => r.id === S.st)), where = S.view === 'us' ? 'US' : stateNames.get(S.st);
  if (ahead() && !deep) {
    const t = one ? forecast(c) : outlookMean(S.view === 'us' ? [...counties.values()] : inState(S.st));
    box.push(el('h2', {textContent: one ? label(c) : 'What moved the forecast'}));
    if (!t) box.push(el('p', {className: 'say', textContent: O.crops[S.crop] ? `No forecast here, because USDA has published too few ${crop} yields.` : `No ${crop} forecast yet.`}));
    else {
      box.push(el('p', {className: 'say', textContent: one ? `${t.forecast.toFixed(0)} bushels an acre, and eight times in ten between ${t.low.toFixed(0)} and ${t.high.toFixed(0)}` : `What each cause added to or took off the trend, as a share of yield`}), ...causes(t, {pickable: true, percent: !one}), el('p', {className: 'fine', textContent: 'Choose a cause to see it on the map'}));
      if (S.view === 'state' && O.crops[S.crop].past.weak?.includes(S.st)) box.push(el('p', {className: 'fine bad', textContent: `Be careful with ${where}. The model has done no better than the trend here.`}));
    }
  } else {
    box.push(el('h2', {textContent: deep ? `An acre of ${crop}` : one ? label(c) : `The average ${where} acre`}));
    if (!m) box.push(el('p', {className: 'say', textContent: `No margin, because USDA publishes no recent ${crop} yield for ${one ? 'this county' : where}.`}));
    else box.push(el('p', {className: 'say', textContent: one && !deep ? `${m.yield.toFixed(0)} bushels an acre, breaking even at ${usd(m.breakeven, 2)}` : `Each cost stacks up against the crop's value`}), ...ledger(m));
  }
  if (deep) {
    const facts = [['crusher', 'Soybean crusher'], ['ethanol plant', 'Ethanol plant'], ['export terminal', 'Export terminal']].map(([kind, name]) => { const o = nearest(c, kind); return [name, `${o.label}, ${milesBetween(c.lat, c.lon, o.lat, o.lon).toFixed(0)} miles`]; });
    facts.push(['Soil score', soilText(c)], ['Prime farmland', c.prime == null ? 'No score' : `${(c.prime * 100).toFixed(0)}% of the county`]);
    for (const k of ['ndvi', 'soil', 'drought']) { const v = LAYERS[k].value(c); if (v != null) facts.push([LAYERS[k].name, LAYERS[k].fmt(v).replace(/ (greenness|in drought)/, '')]); }
    if (m) facts.push(['Input costs', factors(c) ? `${c.region} region` : 'US average']);
    box.push(factList(facts));
  } else if (one) box.push(el('button', {className: 'btn', textContent: 'Fields, history and costs', onclick: () => go('county')}));
  $('place').replaceChildren(...box);
}

// ---- Yield forecast ----------------------------------------------------
// What each driver was this season beside what is usual here, in words a farmer would use.
function reading(key, f) {
  const than = (v, u, more, less, unit, digits = 0) => `${Math.abs(v - u).toFixed(digits)}${unit} ${v >= u ? more : less} usual`;
  const months = `June to ${new Date(O.through + 'T12:00').toLocaleDateString('en-US', {month: 'long'})}`;
  if (key === 'heat') return f.hot_usual < 1 && f.hot < 1 ? 'Almost no days above 84°F, as usual' : `Heat above 84°F was ${f.hot_usual < 1 ? 'higher than' : than(f.hot / f.hot_usual * 100, 100, 'more than', 'less than', '%')}${f.hot_usual < 1 ? ' usual' : ''}`;
  if (key === 'rain') return `${f.rain_in.toFixed(1)} in. ${months}, ${than(f.rain_in, f.rain_usual, 'more than', 'less than', ' in.', 1)}`;
  if (key === 'drought') return `August severity ${f.dsci.toFixed(0)} of 500, usually ${f.dsci_usual.toFixed(0)}`.replace('August', new Date(Math.min(new Date(O.through + 'T12:00'), new Date(O.year, 7, 15))).toLocaleDateString('en-US', {month: 'long'}));
  if (key === 'ratings') return `${f.rating.toFixed(0)}% of the state's crop good or excellent, usually ${f.rating_usual.toFixed(0)}%`;
  if (key === 'usda') return f.usda_bu == null ? `No ${O.survey} forecast for this state, so the US one is used` : `Its ${O.survey} forecast for the state was ${f.usda_bu.toFixed(0)} bushels, on a trend of ${f.usda_trend.toFixed(0)}`;
  return 'What a normal season does here, against the trend';
}
// Counties weighted by how much of the crop they plant.
function outlookMean(list) {
  const rows = list.map(c => ({w: c[S.crop + '_acres'], f: forecast(c)})).filter(r => r.f && r.w);
  const w = d3.sum(rows, r => r.w);
  return rows.length && Object.fromEntries(['trend', 'forecast', ...drivers().map(d => d[0])].map(k => [k, d3.sum(rows, r => r.w * r.f[k]) / w]));
}
// The forecast as steps from the trend, biggest cause first. Pickable rows recolor the map.
function causes(f, {pickable, notes, percent} = {}) {
  if (percent) f = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v / f.trend * 100]));
  const first = percent ? '0%' : f.trend.toFixed(0), last = percent ? signed(f.forecast - 100) + '%' : f.forecast.toFixed(0), unit = percent ? '%' : '';
  const walk = drivers().map(([k, name]) => ({k, name, v: f[k]})), sorted = [walk[0], ...walk.slice(1).sort((a, b) => Math.abs(b.v) - Math.abs(a.v))];
  let at = f.trend;
  for (const w of sorted) { w.from = at; w.to = at += w.v; }
  const ends = [f.trend, f.forecast, ...sorted.map(w => w.to)], pad = (d3.max(ends) - d3.min(ends)) * .08 || 1, x = d3.scaleLinear([d3.min(ends) - pad, d3.max(ends) + pad], [0, 100]), t0 = x(f.trend);
  const make = (cls, k, name, marks, text, note) => {
    const r = row(cls, name, t0, marks, text, pickable && k ? 'button' : 'div');
    if (pickable && k) { r.ariaPressed = String(S.cause === k); r.onclick = () => { S.cause = S.cause === k ? 'all' : k; redraw(); }; }
    if (note) r.append(el('small', {textContent: note}));
    return r;
  };
  const dot = v => el('i', {className: 'dot', style: `left:${x(v)}%`});
  return [make('first', '', 'Trend', [dot(f.trend)], first),
    ...sorted.map(w => make('', w.k, w.name, [span(w.v < 0 ? 'down' : 'up', x(Math.min(w.from, w.to)), Math.max(x(Math.max(w.from, w.to)), x(Math.min(w.from, w.to)) + .8))], signed(w.v, 1) + unit, notes && reading(w.k, f))),
    make('end', 'all', 'Forecast', [dot(f.forecast)], last)];
}
function outlookHeadline() {
  const st = S.view === 'state' ? S.st : null, t = outlookMean(st ? inState(st) : [...counties.values()]);
  const where = st ? stateNames.get(st) + ' ' : '';
  if (!t) return `No ${O.year ?? ''} ${where}${S.crop} forecast`;
  const pct = (t.forecast / t.trend - 1) * 100, top = d3.greatest(drivers().slice(1), d => Math.abs(t[d[0]]));
  const size = Math.abs(pct) < 1 ? 'on trend' : `${Math.abs(pct).toFixed(0)}% ${pct < 0 ? 'below' : 'above'} trend`;
  const why = Math.abs(t[top[0]]) < .5 ? '' : t[top[0]] * pct > 0 && Math.abs(pct) >= 1 ? (top[0] === 'usda' ? `, mostly because USDA's survey came in ${pct > 0 ? 'high' : 'low'}` : `, mostly because of ${lower(top[1])}`) : `, with ${lower(top[1])} ${t[top[0]] < 0 ? 'holding it back' : 'helping'} most`;
  if (S.cause !== 'all') {
    const d = DRIVERS.find(d => d[0] === S.cause), v = t[d[0]] / t.trend * 100;
    if (v == null || isNaN(v)) return `USDA's first survey comes out in August`;
    const name = d[1];
    return Math.abs(v) < .5 ? `${name} made little difference to ${where}${cropName()} in ${O.year}` : `${name} ${v < 0 ? 'took' : 'added'} ${Math.abs(v).toFixed(1)}% ${v < 0 ? 'off' : 'to'} ${where}${cropName()} yields in ${O.year}`;
  }
  return `${O.year} ${where}${cropName()} ${S.crop === 'corn' ? 'looks' : 'look'} ${size}${S.crop === 'corn' ? why : why.replace('holding it', 'holding them')}`;
}

// A county's own forecast, with what each cause was this season.
function drawWhy() {
  const c = counties.get(S.sel), f = S.view === 'county' && forecast(c), box = $('why');
  box.hidden = !f;
  if (!f) return;
  const code = S.st, state = stateNames.get(code), [model, survey, mix] = O.crops[S.crop].states[code] ?? [], final = A.state_yield_year === O.year && states[code]?.[S.crop + '_yield'], past = O.crops[S.crop].past, pct = (f.forecast / f.trend - 1) * 100;
  const side = [el('h3', {textContent: 'How it compares'}), el('dl', {className: 'score'}, ...[['This county', `${f.forecast.toFixed(0)} bushels`], ['Likely range, eight times in ten', `${f.low.toFixed(0)} to ${f.high.toFixed(0)}`],
    ...(model ? [[`${state}, model`, model.toFixed(0)]] : []), ...(survey ? [[`${state}, USDA's ${O.survey} survey`, survey.toFixed(0)], [`${state}, the two combined`, mix.toFixed(0)]] : []), ...(final ? [[`${state}, USDA in November`, String(final)]] : [])]
    .flatMap(([a, b]) => [el('dt', {textContent: a}), el('dd', {textContent: b})])),
    el('p', {className: 'fine', textContent: `Half of all county forecasts have missed by under ${past.median_miss} bushels.${past.weak?.includes(code) ? ` Be careful here: the model has done no better than the trend in ${state}.` : ''}`})];
  box.replaceChildren(el('h2', {textContent: `The ${O.year} ${S.crop} crop: ${Math.abs(pct) < 1 ? 'on trend' : `${Math.abs(pct).toFixed(0)}% ${pct < 0 ? 'below' : 'above'} trend`}`}),
    el('div', {className: 'split'}, el('div', {}, ...causes(f, {notes: true})), el('div', {}, ...side)));
}
// How the model did on seasons it had not seen.
let scored;
function drawRecord() {
  const t = O.crops[S.crop], box = $('record'), want = ahead() && S.view !== 'county' && t ? S.crop : '';
  box.hidden = !want;
  if (want === scored) return;
  scored = want;
  if (!want) return;
  const p = t.past, chart = el('div'), pc = v => (v * 100).toFixed(0) + '%';
  const list = [['Seasons it beat the trend', `${p.won} of ${p.seasons}`], ["Share of the trend's error removed", `${pc(p.skill)}`], ['Likely range of that share', `${pc(p.skill_low)} to ${pc(p.skill_high)}`], ['Typical county miss', `${p.median_miss} bushels`], ['The trend alone', `${p.median_miss_trend} bushels`], ['Counties inside the 80% range', `${pc(p.coverage)}`], ['In its worst season', `${pc(p.worst_coverage)}`]];
  const right = [el('h3', {textContent: 'Scores'}), el('dl', {className: 'score'}, ...list.flatMap(([a, b]) => [el('dt', {textContent: a}), el('dd', {textContent: b})]))];
  const weak = (p.weak ?? []).map(f => stateNames.get(f)), watch = ['Very bad and very good years come out too close to normal.', ...(S.crop === 'soybean' ? ['Forecasts have run about 3 bushels too high since 2018.'] : []), ...(weak.length ? [`In ${weak.join(' and ')} it has done no better than the trend.`] : [])];
  right.push(el('h3', {textContent: 'What to watch for'}), ...watch.map(t => el('p', {className: 'watch', textContent: t})));
  const left = [];
  if (p.by_season) left.push(el('h3', {textContent: 'Miss by season, bushels an acre'}), el('p', {className: 'fine', textContent: 'Ring: the trend alone. Dot: the model, blue where it missed by less. Bigger counties count more.'}), chart);
  if (p.state_rmse_trend) {
    const bars = [['Trend', p.state_rmse_trend], ['Our model', p.state_rmse], ["USDA's survey", p.state_rmse_usda], ['The two combined', p.state_rmse_mix]];
    left.push(el('h3', {textContent: "Typical miss on a state's yield, bushels an acre"}), el('div', {}, ...bars.map(([n, v], i) => row('', n, 0, [span(i === 3 ? 'up' : '', 0, v / p.state_rmse_trend * 100)], v.toFixed(1)))));
  }
  box.replaceChildren(el('h2', {textContent: `How good the ${S.crop} forecast is`}), el('p', {className: 'say', textContent: `Tested on ${O.test}, each season forecast from earlier ones only`}), el('div', {className: 'split'}, el('div', {}, ...left), el('div', {}, ...right)));
  if (p.by_season) seasonChart(chart, p.by_season);
}

let charted;
async function drawCharts(c) {
  const want = S.view === 'county' ? c.fips + S.crop : '';
  if (want === charted) return;                          // sliders don't change history
  charted = want;
  const box = $('charts');
  box.replaceChildren();
  if (!want) return;
  let us, own;
  try { [us, own] = await Promise.all([load('data/history/us.json'), load(`data/history/${c.fips.slice(0, 2)}.json`)]); }
  catch (e) { console.error(e); if (charted === want) { charted = null; box.append(el('p', {textContent: 'The history did not load. Reload the page to try again.'})); } return; }
  if (charted !== want) return;
  const h = own[c.fips] ?? {}, pairs = o => Object.entries(o ?? {}).map(([y, v]) => [+y, v]);
  const usYield = pairs(us.yield[S.crop]), mine = pairs(h[S.crop]), cost = us.cost[S.crop], name = c.name;
  if (mine.length < 3) { box.append(el('p', {textContent: `USDA has published too few ${cropName()} yields here to show a history.`})); return; }
  const gapText = (r, more, less, fmt) => r == null ? 'Too few shared years to compare'
    : `${r.gap > 0 ? more : less} the US by ${fmt(Math.abs(r.gap))} on average, ${r.from} to ${r.to}`;
  const first = mine[0][0], from = a => a.filter(p => p[0] >= first);
  lineChart(box, {title: 'Yield, bushels an acre', note: gapText(recentGap(mine, usYield), 'Beats', 'Trails', v => v.toFixed(0) + ' bushels'),
    series: [{name: 'US', points: from(usYield)}, {name, points: mine, main: true}], fmt: v => v.toFixed(0)});
  const region = cost[c.region], spent = costHistory(region, h.rent);
  if (spent.length < 3) {
    box.append(el('p', {textContent: region ? 'USDA has published too few cash rents here to work out past costs.' : `USDA doesn't survey ${cropName()} costs in this farm region (${c.region ?? 'unknown'}).`}));
    return;
  }
  const usCost = pairs(cost['U.S. total']).map(([y, v]) => [y, v[0]]).filter(p => p[0] >= spent[0][0]);
  lineChart(box, {title: 'Cost an acre', note: gapText(recentGap(spent, usCost), 'Above', 'Below', v => usd(v)) + `. ${c.region} costs with local rent`,
    series: [{name: 'US', points: usCost}, {name, points: spent, main: true}], fmt: v => usd(v)});
  const per = (costs, yields) => { const y = new Map(yields); return costs.filter(p => y.get(p[0])).map(([t, v]) => [t, v / y.get(t)]); };
  const perMine = per(spent, mine), perUs = per(usCost, usYield);
  if (perMine.length >= 3) lineChart(box, {title: 'Cost a bushel', note: gapText(recentGap(perMine, perUs), 'Above', 'Below', v => usd(v, 2)),
    series: [{name: 'US', points: perUs}, {name, points: perMine, main: true}], fmt: v => usd(v, 2)});
}

// ---- Tables ------------------------------------------------------------
// The country lists its states and a state lists its counties. Every column sorts.
const barCell = max => (v, text) => { const w = Math.min(50, Math.abs(v) / max * 50); return el('span', {className: 'cell'}, el('i', {}, el('u', {style: `left:${v < 0 ? 50 - w : 50}%;width:${w}%;background:var(--${v < 0 ? 'bad' : 'good'})`})), el('span', {textContent: text})); };
function drawTable(rows) {
  if (S.view === 'county') { $('places').hidden = true; return; }
  $('places').hidden = false;
  const us = S.view === 'us', crop = cropName(), t = O.crops[S.crop];
  let list, cols, sum, note;
  if (ahead()) {
    const gap = f => f && (f.forecast / f.trend - 1) * 100;
    if (us) {
      list = rows.filter(r => t?.states[r.id]).map(r => { const [model, survey, mix] = t.states[r.id]; return {...r, model, survey, mix: mix ?? model, harvest: (mix ?? model) * r.acres, gap: gap(outlookMean(inState(r.id))), final: r.yield / (1 + S.yield / 100)}; });
      cols = [['harvest', 'Expected bushels', count], ['gap', 'Against trend', v => signed(v) + '%', 'bar'], ['model', 'Model', v => v.toFixed(0)], ...(O.survey ? [['survey', `USDA ${O.survey}`, v => v.toFixed(0)], ['mix', 'Combined', v => v.toFixed(0)]] : []),
        ...(A.state_yield_year === O.year ? [['final', 'USDA November', v => v.toFixed(0)]] : []), ['acres', 'Acres', count]];
      note = `Bushels an acre unless it says otherwise. Expected bushels use ${O.survey ? "the model and USDA's survey combined" : 'the model'}.`;
    } else {
      list = inState(S.st).map(c => ({id: c.fips, name: c.name, acres: c[S.crop + '_acres'], f: forecast(c)})).filter(r => r.f).map(r => ({...r, gap: gap(r.f), model: r.f.forecast, trend: r.f.trend, low: r.f.low, high: r.f.high, cause: d3.greatest(drivers().slice(1), d => Math.abs(r.f[d[0]]))}));
      cols = [['acres', 'Acres planted', count], ['gap', 'Against trend', v => signed(v) + '%', 'bar'], ['model', 'Forecast', v => v.toFixed(0)], ['trend', 'Trend', v => v.toFixed(0)], ['low', 'Low', v => v.toFixed(0)], ['high', 'High', v => v.toFixed(0)], ['cause', 'Biggest cause', (v, r) => `${v[1]}, ${signed(r.f[v[0]], 1)}`]];
      note = 'Bushels an acre. Yields land between low and high eight times in ten.';
    }
  } else {
    list = us ? rows : inState(S.st).map(c => { const m = calc(c), acres = c[S.crop + '_acres']; return m && acres ? {id: c.fips, name: c.name, acres, ...m, bushels: m.yield * acres, value: m.revenue * acres, earned: m.net * acres} : null; }).filter(Boolean);
    cols = [['bushels', 'Bushels', count], ['value', 'Crop value', money], ['earned', 'Profit or loss', money], ['net', 'Margin an acre', v => usd(v), 'bar'], ['breakeven', 'Break-even', v => usd(v, 2)], ['yield', 'Yield', v => v.toFixed(0)], ['acres', us ? 'Acres harvested' : 'Acres planted', count]];
    if (us) sum = {name: 'United States', ...totals(rows)};
    note = us ? `The ${A.state_yield_year ?? 2026} harvest at ${usd(S.price, 2)} a bushel and ${A.crop_year} costs. Choose a state to see its counties.` : 'A normal year: five-year average yields on the acres USDA mapped. Choose a county to see it on the map.';
  }
  if (sum) sum.earned = sum.value - sum.cost;
  const key = cols.some(c => c[0] === S.sort.key) || S.sort.key === 'name' ? S.sort.key : cols[0][0], down = S.sort.key === key ? S.sort.down : true;
  const val = r => key === 'cause' ? r.f[r.cause[0]] : r[key];
  list.sort((a, b) => (val(a) == null) - (val(b) == null) || (down ? d3.descending : d3.ascending)(val(a), val(b)));
  const name = us ? 'State' : 'County', head = [['name', name], ...cols];
  const openHead = document.activeElement?.dataset?.key;
  $('table').tHead.replaceChildren(el('tr', {}, ...head.map(([k, text]) => {
    const b = el('button', {textContent: text, onclick: () => { S.sort = {key: k, down: key === k ? !down : k !== 'name'}; redraw(); }}), h = el('th', {scope: 'col'}, b);
    b.dataset.key = k;
    if (k === key) h.setAttribute('aria-sort', down ? 'descending' : 'ascending');
    return h;
  })));
  if (openHead) $('table').tHead.querySelector(`[data-key=${openHead}]`)?.focus();
  const bars = Object.fromEntries(cols.filter(c => c[3]).map(([k]) => [k, barCell(d3.quantile(list.map(r => Math.abs(r[k])), .9) || 1)]));
  const LIMIT = 15, shown = S.more ? list : list.slice(0, LIMIT);
  const line = (r, cls) => el('tr', {className: cls ?? (S.pick && r.id === S.sel ? 'on' : '')}, el('td', {}, r.id ? el('button', {textContent: r.name, onclick: () => { go('state', r.id); if (!us) $('stage').scrollIntoView({behavior: still.matches ? 'auto' : 'smooth'}); }}) : r.name),
    ...cols.map(([k, , fmt]) => { const v = r[k], text = v == null ? 'None' : fmt(v, r); return el('td', {className: k === 'earned' ? tone(v) : ''}, v != null && bars[k] ? bars[k](v, text) : text); }));
  $('table').tBodies[0].replaceChildren(...(sum ? [line(sum, 'sum')] : []), ...shown.map(r => line(r)));
  $('tablehead').textContent = us ? (ahead() ? `${O.year ?? ''} ${S.crop} forecast by state` : `What each state grows and earns from ${crop}`) : `${stateNames.get(S.st)} counties`;
  $('tablenote').textContent = list.length ? note : `There is nothing to list for ${crop} here.`;
  $('more').hidden = list.length <= LIMIT;
  $('more').textContent = S.more ? `Show the first ${LIMIT}` : `Show all ${list.length} ${us ? 'states' : 'counties'}`;
}
$('more').onclick = () => { S.more = !S.more; redraw(); if (!S.more) $('places').scrollIntoView(); };

// ---- Prices and costs --------------------------------------------------
const SLIDERS = [
  ['price', 'Grain price, a bushel', v => usd(v, 2)], ['diesel', 'Diesel, a gallon', v => usd(v, 2), 2.5, 7, .05],
  ['fert', 'Fertilizer cost', v => signed(v) + '%', -50, 100, 5], ['yield', 'Yield', v => signed(v) + '%', -40, 25, 1],
  ['rent', 'Cash rent', v => signed(v) + '%', -40, 40, 5]];
const inputs = {};
for (const [k, name, fmt, min, max, step] of SLIDERS) {
  const out = el('b'), input = el('input', {type: 'range', id: 's-' + k, min: min ?? 0, max: max ?? 20, step: step ?? .05});
  const show = () => { out.textContent = k in BASE && k !== 'diesel' && !S[k] ? 'No change' : fmt(S[k]); };
  input.oninput = () => { S[k] = +input.value; show(); redraw(); };
  inputs[k] = {input, show: () => { input.value = S[k]; show(); }};
  $('sliders').append(el('label', {}, el('span', {textContent: name}), out, input));
}
// The prices behind the margins show while the drawer is open, and stay in sight after any change.
function drawAssumed() {
  const used = !ahead() || S.view === 'county', open = used && $('change').ariaExpanded === 'true', price = S.price !== A.price[S.crop].value, diesel = S.diesel !== S.dieselBase;
  $('change').hidden = !used; $('drawer').hidden = !open;
  const extra = [['fert', 'fertilizer'], ['yield', 'yields'], ['rent', 'rent']].filter(([k]) => S[k]).map(([k, n]) => `${n} ${S[k] < 0 ? 'down' : 'up'} ${Math.abs(S[k])}%`);
  const set = price ? 'your price' : A.price[S.crop].label.replace(/ (corn|soybean) futures/, ' futures');
  $('assumed').hidden = !used || !(open || price || diesel || extra.length || !S.full);
  $('assumed').textContent = `Assumes ${cropName()} at ${usd(S.price, 2)} (${set}), diesel at ${usd(S.diesel, 2)} and ${A.crop_year} costs${S.full ? '' : ' without machinery and labor'}${extra.length ? `, with ${extra.join(', ')}` : ''}`;
}
function reset() {
  Object.assign(S, BASE, {price: A.price[S.crop].value, full: true});
  document.querySelector('[name=basis][value=full]').checked = true;
  const [lo, hi] = S.crop === 'corn' ? [3, 8] : [8, 18];
  Object.assign(inputs.price.input, {min: lo, max: hi});
  Object.values(inputs).forEach(i => i.show());
  redraw();
}

// ---- Controls ----------------------------------------------------------
let queued;
function redraw() {
  cancelAnimationFrame(queued);
  queued = requestAnimationFrame(() => {
    const rows = stateRows();
    $('headline').textContent = headline(rows);
    document.title = `${S.view === 'us' ? '' : (S.view === 'state' ? stateNames.get(S.st) : label(counties.get(S.sel))) + ', '}Harvest Squeeze`;
    if (S.view !== 'county') drawMap();
    drawStats(rows); drawAssumed(); drawPanel(rows); drawWhy(); drawRecord(); drawTable(rows);
    $('history').hidden = S.view !== 'county';
    drawCharts(counties.get(S.sel));
  });
}
function setLayer(k) {
  S.layer = k; S.cause = 'all'; S.sort = {};
  document.querySelector(`[name=layer][value=${k}]`).checked = true;
  if (S.view === 'county') go('state', S.sel); else redraw();
}
const keys = Object.keys(LAYERS);
radios($('maps'), 'layer', Object.fromEntries(keys.map((k, i) => [k, el('span', {}, el('b', {textContent: i + 1}), LAYERS[k].name)])), S.layer);
radios($('flayers'), 'flayer', FIELD, S.flayer);
$('maps').onchange = e => setLayer(e.target.value);
$('flayers').onchange = e => { S.flayer = e.target.value; paintField(); };
$('basis').onchange = e => { S.full = e.target.value === 'full'; redraw(); };
const setCrop = k => { S.crop = k; document.querySelector(`[name=crop][value=${k}]`).checked = true; reset(); };
$('crop').onchange = e => setCrop(e.target.value);
$('reset').onclick = reset;
$('home').onclick = () => go('us');
$('change').onclick = e => { const open = e.target.ariaExpanded !== 'true'; e.target.ariaExpanded = String(open); e.target.textContent = open ? 'Close' : 'Change prices and costs'; drawAssumed(); };
$('photo').onerror = () => $('photo').removeAttribute('src');      // the field map still works without it

// The search box takes a county, a state, a map or a crop.
const words = [...keys.map(k => ({text: LAYERS[k].name, kind: 'Map', run: () => setLayer(k)})), {text: 'Corn', kind: 'Crop', run: () => setCrop('corn')}, {text: 'Soybeans', kind: 'Crop', run: () => setCrop('soybean')},
  ...[...new Set([...counties.keys()].map(f => f.slice(0, 2)))].map(f => ({text: stateNames.get(f), kind: 'State', run: () => go('state', f)})),
  ...[...counties.values()].map(c => ({text: label(c), kind: 'County', run: () => go(S.view === 'county' ? 'county' : 'state', c.fips)}))].map(w => ({...w, low: w.text.toLowerCase()}));
const q = $('q'), hits = $('hits');
let found = [], on = 0;
function suggest() {
  const t = q.value.trim().toLowerCase().replace(/\s+/g, ' ');
  found = t ? [...words.filter(w => w.low.startsWith(t)), ...words.filter(w => !w.low.startsWith(t) && w.low.includes(t))].slice(0, 8) : [];
  on = 0; listHits(t);
}
function listHits(t) {
  hits.hidden = !t; q.ariaExpanded = String(!!t);
  hits.replaceChildren(...(found.length ? found.map((w, i) => { const li = el('li', {id: 'hit' + i, role: 'option', ariaSelected: String(i === on)}, w.text, el('small', {textContent: w.kind})); li.onpointerdown = e => { e.preventDefault(); take(w); }; return li; }) : [el('li', {className: 'nil', textContent: 'No county, state or map by that name'})]));
  if (found.length) q.setAttribute('aria-activedescendant', 'hit' + on); else q.removeAttribute('aria-activedescendant');
}
function take(w) { q.value = ''; found = []; listHits(''); q.blur(); w.run(); }
q.oninput = suggest;
q.onblur = () => listHits('');
q.onfocus = () => { if (q.value) suggest(); };
q.onkeydown = e => {
  if (e.key === 'Escape') { q.value = ''; listHits(''); q.blur(); e.stopPropagation(); }
  else if (/^Arrow(Up|Down)$/.test(e.key) && found.length) { e.preventDefault(); on = (on + (e.key === 'ArrowDown' ? 1 : found.length - 1)) % found.length; listHits('x'); }
};
$('cmd').onsubmit = e => { e.preventDefault(); if (found[on]) take(found[on]); };
addEventListener('keydown', e => {
  if (e.ctrlKey || e.metaKey || e.altKey || /^(text|search)$/.test(e.target.type ?? '')) return;
  if (e.key === '/') { e.preventDefault(); q.focus(); }
  else if (keys[e.key - 1]) setLayer(keys[e.key - 1]);
  else if (e.key === 'Escape' && S.view !== 'us') go(S.view === 'county' ? 'state' : 'us', S.view === 'county' ? S.sel : S.st);
});
let sized = innerWidth, wait;
addEventListener('resize', () => { clearTimeout(wait); wait = setTimeout(() => { if (innerWidth !== sized) { sized = innerWidth; charted = scored = null; redraw(); } }, 200); });

// ---- Sources -----------------------------------------------------------
const FEEDS = [['ndvi', 'Greenness (Copernicus Sentinel-3, 300 m)'], ['soil', 'Soil moisture (Copernicus soil water index)'],
  ['drought', 'Drought (US Drought Monitor)'], ['diesel', 'Diesel (EIA, via FRED)'], ['fertilizer', 'Nitrogen fertilizer prices (BLS, via FRED)'],
  ['corn_yield', 'County corn yields (USDA NASS)'], ['soybean_yield', 'County soybean yields (USDA NASS)']];
const rows = FEEDS.map(([k, n]) => {
  const f = F[k], extra = k === 'fertilizer' && f.value != null ? `, ${signed(f.value, 1)}% in a year` : '';
  return [n, f.status === 'missing' ? 'Not loaded yet' : f.status === 'live' ? day(f.date) + extra : `Last value, ${day(f.date)}${extra}`];
});
for (const k of ['corn', 'soybean']) rows.push([A.price[k].label, day(A.price[k].date)]);
rows.push(['State yields and acres (USDA NASS)', 'Nov 2026'], ['Cropland cash rent (USDA NASS)', '2026'], ['Input costs (USDA ERS)', '2027 forecast'],
  ['Cost history by farm region (USDA ERS)', '1996 to 2025'], ['Field maps (USDA Cropland Data Layer)', String(data.crop_year)], ['Field greenness (Copernicus Sentinel-3)', day(data.green_date)],
  ...(O.through ? [['Forecast weather (NOAA) and crop ratings (USDA)', day(O.through)]] : []), ['Soil scores (USDA NRCS, NCCPI 3.0)', 'Current survey'], ['Ethanol plants (EIA)', 'Jan 2025'], ['Aerial photos (USGS National Map)', 'Dates vary']);
$('feeds').tBodies[0].append(...rows.map(r => el('tr', {}, ...r.map(t => el('td', {textContent: t})))));
$('credit').textContent = `Contains modified Copernicus service information ${data.generated.slice(0, 4)}.`;

reset();
fromHash();
})();
