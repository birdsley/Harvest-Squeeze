(async () => {
const $ = id => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const commas = s => s.replace(/\B(?=(\d{3})+$)/g, ',');
const usd = (v, d = 0) => { const [a, b] = Math.abs(v).toFixed(d).split('.'); return (+v.toFixed(d) < 0 ? '−$' : '$') + commas(a) + (b ? '.' + b : ''); };
const signed = (v, d = 0) => (v < 0 ? '−' : '+') + Math.abs(v).toFixed(d);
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
const BASE = {diesel: F.diesel.value, fert: 0, yield: 0, rent: 0};
const S = {view: 'us', sel: '17113', crop: 'corn', full: true, layer: 'margin', cause: 'all', flayer: 'health',
  dieselBase: F.diesel.value, ...BASE, price: A.price.corn.value};
const factors = (c, crop = S.crop) => data.cost_factors[crop][c.region];      // undefined where USDA surveys no costs
// Yield, rent, haul and regional costs for a county. No published yield of its own means no margin.
const place = c => ({yield: c[S.crop + '_yield'], rent: states[c.fips.slice(0, 2)]?.rent, miles: c[S.crop + '_mi'], factors: factors(c)});
const calc = c => margin(place(c), S, A);

// ---- National layers ---------------------------------------------------
const steps = (cuts, vars) => v => `var(--${vars[cuts.filter(t => v >= t).length]})`;
const DIV = ['d0', 'd1', 'd2', 'd3', 'd4'], DRY = ['d2', 'd1', 'd0'], GOOD = ['d2', 'd3', 'd4'];
const forecast = (c, crop = S.crop) => {
  const t = O.crops[crop], v = t?.counties[c.fips];
  return v && Object.fromEntries(t.columns.map((k, i) => [k, v[i]]));
};
const LAYERS = {
  margin: {name: 'Margin', value: c => calc(c)?.net, fmt: v => usd(v) + ' an acre', cuts: [-200, -50, 50, 200], vars: DIV,
    keys: ['Loses over $200 an acre', 'Loses $50 to $200', 'Within $50 of break-even', 'Makes $50 to $200', 'Makes over $200'], none: 'No county yield published'},
  outlook: {name: 'Yield outlook', value: c => { const f = forecast(c); return f && (f.forecast / f.trend - 1) * 100; }, fmt: v => signed(v) + '% vs trend', cuts: [-10, -3, 3, 10], vars: DIV,
    keys: ['Over 10% below trend', '3% to 10% below', 'Near trend', '3% to 10% above', 'Over 10% above'], none: 'Not enough yield history', season: true},
  haul: {name: 'Hauling', value: c => calc(c)?.haulBu, fmt: v => usd(v, 2) + ' a bushel', cuts: [.1, .25], vars: DRY,
    keys: ['Under 10¢ a bushel', '10¢ to 25¢', 'Over 25¢'], none: 'No county yield published', outlets: true},
  quality: {name: 'Soil quality', value: c => c['soil_' + S.crop], fmt: v => v.toFixed(2) + ' of 1', cuts: [.35, .6], vars: GOOD,
    keys: ['Under 0.35', '0.35 to 0.60', 'Over 0.60'], none: 'No score'},
  ndvi: {name: 'Crop vigor', feed: 'ndvi', value: c => c.ndvi_diff, fmt: v => signed(v, 2) + ' greenness vs normal', cuts: [-.08, -.03, .03, .08], vars: DIV,
    keys: ['Much less green than normal', 'Less green', 'Near normal', 'Greener', 'Much greener'], none: 'No reading'},
  soil: {name: 'Soil moisture', feed: 'soil', value: c => c.soil_diff, fmt: v => signed(v) + ' points vs normal', cuts: [-15, -5, 5, 15], vars: DIV,
    keys: ['Much drier than normal', 'Drier', 'Near normal', 'Wetter', 'Much wetter'], none: 'No reading, often frozen ground'},
  drought: {name: 'Drought', feed: 'drought', value: c => c.drought, fmt: v => v.toFixed(0) + '% in drought', cuts: [10, 60], vars: DRY,
    keys: ['Under 10% of the county', '10% to 60%', 'Over 60%'], none: 'No reading'},
};
for (const L of Object.values(LAYERS)) L.color = steps(L.cuts, L.vars);
// What one cause did to the forecast, on the same colors.
const layer = () => S.layer !== 'outlook' || S.cause === 'all' ? LAYERS[S.layer] : {...LAYERS.outlook, color: steps([-3, -1, 1, 3], DIV),
  value: c => { const f = forecast(c); return f && f[S.cause] / f.trend * 100; }, fmt: v => signed(v, 1) + '% of trend yield',
  keys: ['Took off over 3%', 'Took off 1% to 3%', 'Little effect', 'Added 1% to 3%', 'Added over 3%']};
const radios = (box, name, items, on) => box.append(...Object.entries(items).map(([k, v]) =>
  el('label', {}, el('input', {type: 'radio', name, value: k, checked: k === on}), el('span', {textContent: v.name}))));
const swatch = (color, text) => el('span', {}, Object.assign(el('i'), {style: `background:${color}`}), text);

// ---- Map ---------------------------------------------------------------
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
    ring.style('stroke-width', 2.2 / k); dots.attr('r', 2.6 / k ** .7).style('stroke-width', .6 / k ** .7); borders.style('stroke-width', (1.1 + k / 8) / k);
    shapes.style('stroke-width', (.25 + k / 12) / k);
  });
svg.call(zoom).on('dblclick.zoom', null);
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
  (still.matches ? svg : svg.transition().duration(650)).call(zoom.transform, t);
}

const tip = $('tip');
shapes.on('pointermove', (e, f) => {
  const c = counties.get(f.id), L = layer(), v = L.value(c), box = tip.parentElement.getBoundingClientRect();
  const again = S.view === 'state' && f.id === S.sel, same = S.view === 'state' && f.id.slice(0, 2) === S.sel.slice(0, 2);
  tip.replaceChildren(el('strong', {textContent: label(c)}), el('br'), v == null ? 'No data' : L.fmt(v), el('br'),
    el('small', {textContent: again ? 'Click again to see its fields' : same ? 'Click to select' : `Click to zoom to ${stateNames.get(f.id.slice(0, 2))}`}));
  tip.hidden = false;
  tip.style.left = Math.min(e.clientX - box.left + 14, box.width - tip.offsetWidth) + 'px';
  tip.style.top = Math.max(0, e.clientY - box.top - 72) + 'px';
}).on('pointerleave', () => { tip.hidden = true; })
  .on('click', (e, f) => go(S.view === 'state' && f.id === S.sel ? 'county' : 'state', f.id));

// ---- Moving between the country, a state and a county --------------------
const hashes = {us: () => ' ', state: f => '#c' + f, county: f => '#field-' + f};
function go(view, fips = S.sel, push = true) {
  const moved = view !== S.view || fips.slice(0, 2) !== S.sel.slice(0, 2);
  Object.assign(S, {view, sel: fips});
  document.body.dataset.view = view;
  tip.hidden = true;
  if (push) history[moved ? 'pushState' : 'replaceState'](null, '', view === 'us' ? location.pathname : hashes[view](fips));
  const st = fips.slice(0, 2);
  if (moved && view !== 'county') fit(view === 'state' ? stateShapes.get(st) : null);
  shapes.classed('dim', f => view === 'state' && f.id.slice(0, 2) !== st);
  const crumb = (text, v) => v === view ? el('span', {textContent: text, ariaCurrent: 'page'}) : el('button', {textContent: text, onclick: () => go(v)});
  $('crumbs').replaceChildren(crumb('United States', 'us'));
  if (view !== 'us') $('crumbs').append(crumb(stateNames.get(st), 'state'));
  if (view === 'county') $('crumbs').append(crumb(counties.get(fips).name, 'county'));
  redraw();
  if (view === 'county') { drawField(); if (push && innerWidth <= 1000) $('crumbs').scrollIntoView(); }
}
function fromHash() {
  const m = location.hash.match(/^#(c|field-)(\d{5})$/);
  if (m && counties.has(m[2])) go(m[1] === 'c' ? 'state' : 'county', m[2], false); else go('us', S.sel, false);
}
addEventListener('popstate', fromHash);
addEventListener('keydown', e => { if (e.key === 'Escape' && S.view !== 'us' && !/INPUT/.test(e.target.tagName)) go(S.view === 'county' ? 'state' : 'us'); });

function drawMap() {
  const L = layer();
  $('causes').hidden = S.layer !== 'outlook' || S.view === 'county';
  let any = false;
  shapes.attr('fill', f => { const v = L.value(counties.get(f.id)); if (v == null) return 'var(--none)'; any = true; return L.color(v); });
  dots.attr('display', o => L.outlets && BUYERS[S.crop].includes(o.kind) ? null : 'none');
  $('empty').hidden = any || S.view === 'county';
  if (!any) $('empty').textContent = L.season ? `There is no ${cropName()} outlook for ${O.year ?? 'this season'} yet. Corn starts in early August and soybeans in early September, when past forecasts began to beat a simple trend.` : `No ${L.name.toLowerCase()} readings are loaded yet. They appear after the next scheduled data run.`;
  if (S.view === 'county') return;
  const keys = any ? [...L.keys.map((k, i) => swatch(`var(--${L.vars[i]})`, k)), swatch('var(--none)', L.none)] : [];
  if (any && L.outlets) keys.push(el('span', {textContent: `Dots are ${BUYERS[S.crop].map(k => k + 's').join(' and ')}`}));
  if (any && L.season) keys.push(el('span', {textContent: `${O.year} crop, data through ${day(O.through)}`}));
  if (any && L.feed) keys.push(el('span', {textContent: `As of ${day(F[L.feed].date)}`}));
  $('legend').replaceChildren(...keys);
}

// ---- One county from above ---------------------------------------------
const FIELD = {health: {name: 'Crop greenness'}, crops: {name: 'What was planted'}, photo: {name: 'Photo only'}};
const GREEN = [[0, '#8f3d12', 'Under 0.4, bare or stressed'], [.4, '#d98a3d', '0.4 to 0.6'], [.6, '#f0d465', '0.6 to 0.7'], [.7, '#9cc653', '0.7 to 0.8'], [.8, '#2f8a3c', 'Over 0.8, full canopy']];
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
  field = null; canvas.width = canvas.height = 1; $('photo').removeAttribute('src'); $('outline').replaceChildren(); $('legend').replaceChildren();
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
  $('legend').replaceChildren(...(S.flayer === 'health' ? [...GREEN.map(v => swatch(v[1], v[2])), el('span', {textContent: `As of ${day(data.green_date)}`})]
    : S.flayer === 'crops' ? [...CROPS.slice(1).map(v => swatch(...v)), el('span', {textContent: `${data.crop_year} crop year`})]
    : [el('span', {textContent: 'USGS aerial photo. Dates vary by county.'})]));
  const crops = [[c.corn_acres, 'corn'], [c.soybean_acres, 'soybeans'], [c.other_acres, 'other crops and hay']].filter(v => v[0] >= 1000).map(v => `${acresText(v[0])} of ${v[1]}`);
  $('fieldnote').textContent = total < 1000 ? 'Almost nothing in this county is farmed for crops.'
    : `About ${acresText(total)} acres were farmed in ${data.crop_year}: ${crops.join(', ')}. ${(lush * 100).toFixed(0)}% of that land read 0.7 or greener in ${new Date(data.green_date + 'T12:00').toLocaleDateString('en-US', {month: 'long', year: 'numeric'})}.`;
  canvas.setAttribute('aria-label', `${label(c)} from above. ${$('fieldnote').textContent}`);
}

// ---- Side panel --------------------------------------------------------
function ledgerRow(cls, name, from, to, scale, rev, text) {
  const track = el('div', {className: 'track', style: `--rev:${rev / scale * 100}%`});
  const bar = (a, b, over) => { if (b > a) track.append(el('i', {className: over ? 'over' : '', style: `left:${a / scale * 100}%;width:${(b - a) / scale * 100}%`})); };
  bar(from, Math.min(to, rev)); bar(Math.max(from, rev), to, true);
  return el('div', {className: 'row ' + cls}, el('span', {textContent: name}), track, el('b', {textContent: text}));
}
const verdict = (m, what) => `${what} ${m.net < 0 ? 'falls' : 'clears its costs by'} ${usd(Math.abs(m.net))}${m.net < 0 ? ' short of its costs' : ''}`;
const nearest = (c, kind) => d3.least(outlets.filter(o => o.kind === kind), o => milesBetween(c.lat, c.lon, o.lat, o.lon));
function soilText(c) {
  const k = 'soil_' + S.crop, v = c[k];
  if (v == null) return 'No score';
  const peers = [...counties.values()].filter(o => o[S.crop + '_acres'] >= 10000 && o[k] != null);
  return `${v.toFixed(2)} of 1, better than ${(peers.filter(o => o[k] < v).length / peers.length * 100).toFixed(0)}% of ${S.crop === 'corn' ? 'corn' : 'soybean'} counties`;
}
function drawPanel() {
  const c = counties.get(S.sel), p = place(c), m = calc(c), deep = S.view === 'county', ahead = S.layer === 'outlook' && !deep;
  ring.attr('d', path(byId.get(S.sel)));
  $('place').textContent = deep ? 'Track record' : label(c);
  $('open').hidden = deep;
  if (!m) { $('verdict').textContent = `No margin here, because USDA publishes no recent ${cropName()} yield for this county.`; $('ledger').replaceChildren(); }
  else {
    $('verdict').textContent = `${verdict(m, `An acre of ${cropName()}`)}${deep ? ` at ${usd(S.price, 2)}` : ''}. Break-even is ${usd(m.breakeven, 2)} a bushel.`;
    const scale = Math.max(m.revenue, m.total);
    let at = 0;
    $('ledger').replaceChildren(ledgerRow('first', 'Crop value', 0, m.revenue, scale, m.revenue, usd(m.revenue)),
      ...m.costs.map(x => ledgerRow('', x.label, at, at += x.value, scale, m.revenue, usd(x.value))),
      ledgerRow('last', m.net < 0 ? 'Short by' : 'Left over', Math.min(m.revenue, m.total), scale, scale, m.revenue, usd(Math.abs(m.net))));
  }
  const f = forecast(c);
  $('ledger').hidden = ahead;
  $('outlook').replaceChildren(...(ahead || deep ? drawOutlook(c, f) : []));
  if (ahead) $('verdict').textContent = f ? outlookText(f, label(c)) : `No outlook here, because USDA has published too few ${cropName()} yields for this county.`;
  const facts = [];
  if (m) facts.push(['Yield, 5-year county average', `${m.yield.toFixed(0)} bu an acre`], ['Input costs', p.factors ? `${c.region} region` : `US average (none surveyed in ${c.region})`]);
  if (deep) {
    facts.push([`Soil score for ${cropName()} (NCCPI)`, soilText(c)], ['Prime farmland', c.prime == null ? 'No score' : `${(c.prime * 100).toFixed(0)}% of the county`]);
    for (const [kind, name] of [['crusher', 'Nearest soybean crusher'], ['ethanol plant', 'Nearest ethanol plant'], ['export terminal', 'Nearest export terminal']]) {
      const o = nearest(c, kind);
      facts.push([name, `${o.label}, ${milesBetween(c.lat, c.lon, o.lat, o.lon).toFixed(0)} mi${o.capacity ? ` (${o.capacity.toFixed(0)}M gal a year)` : ''}`]);
    }
    if (m) facts.push([`Hauling ${cropName()}`, `${usd(m.haulBu, 2)} a bushel`]);
  } else {
    const o = outlets[c[S.crop + '_outlet']];
    facts.push([`Nearest ${S.crop === 'corn' ? 'corn' : 'soybean'} buyer`, `${o.label} (${o.kind}), ${milesBetween(c.lat, c.lon, o.lat, o.lon).toFixed(0)} mi`], ['Soil quality', c['soil_' + S.crop] == null ? 'No score' : LAYERS.quality.fmt(c['soil_' + S.crop])]);
  }
  for (const k of ['ndvi', 'soil', 'drought']) { const v = LAYERS[k].value(c); facts.push([LAYERS[k].name, v == null ? 'No reading' : LAYERS[k].fmt(v)]); }
  $('facts').replaceChildren(...facts.flatMap(([a, b]) => [el('dt', {textContent: a}), el('dd', {textContent: b})]));
  drawCharts(c);
}

// ---- Yield outlook -----------------------------------------------------
const DRIVERS = [['place', 'Soil and usual climate'], ['heat', 'Temperature'], ['rain', 'Rain'], ['drought', 'Drought'], ['ratings', 'Crop ratings'], ['usda', "USDA's survey"]];
const drivers = () => DRIVERS.filter(([k]) => !O.crops[S.crop] || O.crops[S.crop].columns.includes(k));      // USDA has no state survey before August
const lower = s => s.startsWith('USDA') ? s : s.toLowerCase();
const bu = v => `${signed(v, Math.abs(v) < 10 ? 1 : 0)}`;
function outlookText(f, where) {
  const pct = (f.forecast / f.trend - 1) * 100;
  const gap = Math.abs(pct) < 1 ? 'right on its trend' : `${Math.abs(pct).toFixed(0)}% ${pct < 0 ? 'below' : 'above'} its trend`;
  return `The ${O.year} ${S.crop} crop looks like ${f.forecast.toFixed(0)} bushels an acre, ${gap}.`;
}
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
function drawOutlook(c, f) {
  const box = [], past = O.crops[S.crop]?.past;
  if (S.view === 'county') box.push(el('h3', {textContent: `${O.year ?? ''} yield outlook`}), el('p', {textContent: f ? outlookText(f) : `No ${cropName()} outlook for this county.`}));
  if (!f) return box;
  let at;
  const walk = drivers().map(([k, name]) => ({k, name, v: f[k]}));
  const sorted = [walk[0], ...walk.slice(1).sort((a, b) => Math.abs(b.v) - Math.abs(a.v))];
  at = f.trend;
  for (const w of sorted) { w.from = at; w.to = at += w.v; }
  const ends = [f.trend, f.forecast, ...sorted.map(w => w.to)], pad = (Math.max(...ends) - Math.min(...ends)) * .06;
  const x = d3.scaleLinear([Math.min(...ends) - pad, Math.max(...ends) + pad], [0, 100]);
  const row = (cls, name, note, marks, text) => {
    const track = el('div', {className: 'walk', style: `--trend:${x(f.trend)}%`}, ...marks);
    return el('div', {className: 'drive ' + cls}, el('span', {textContent: name}), track, el('b', {textContent: text}), ...(note ? [el('small', {textContent: note})] : []));
  };
  const bar = (a, b, cls) => el('i', {className: cls, style: `left:${x(Math.min(a, b))}%;width:${Math.max(.6, Math.abs(x(a) - x(b)))}%`});
  const dot = v => el('i', {className: 'dot', style: `left:${x(v)}%`});
  box.push(el('div', {className: 'drives'},
    row('first', 'Trend yield', '', [dot(f.trend)], f.trend.toFixed(0)),
    ...sorted.map(w => row('', w.name, reading(w.k, f), [bar(w.from, w.to, w.v < 0 ? 'down' : 'up')], bu(w.v))),
    row('last', 'Outlook', `Eight times in ten it lands between ${f.low.toFixed(0)} and ${f.high.toFixed(0)}`, [dot(f.forecast)], f.forecast.toFixed(0))));
  const code = c.fips.slice(0, 2), state = stateNames.get(code), [model, survey, mix] = O.crops[S.crop].states[code] ?? [], final = states[code]?.[S.crop + '_yield'];
  if (model) box.push(el('p', {className: 'fine', textContent: `Across ${state} the model averages ${model.toFixed(0)} bushels.` +
    (mix ? ` USDA's ${O.survey} forecast was ${survey.toFixed(0)}, and the weighted average of the two is ${mix.toFixed(0)}, the mix that has missed least.` : '') +
    (final && A.state_yield_year === O.year ? ` USDA's November forecast is ${final}.` : '')}));
  if (past.weak?.includes(code)) box.push(el('p', {className: 'fine', textContent: `Be careful here: in past seasons the model did no better than the trend in ${state}.`}));
  box.push(el('p', {className: 'fine', textContent: `Tested on ${O.test}: it beat the trend in ${past.won} of ${past.seasons} seasons. Half of all county forecasts missed by less than ${past.median_miss} bushels, against ${past.median_miss_trend} for the trend.${S.crop === 'soybean' ? ' Soybeans are the less certain of the two crops.' : ''}`}));
  return box;
}
// Counties weighted by how much of the crop they plant.
function outlookMean(list) {
  const rows = list.map(c => ({w: c[S.crop + '_acres'], f: forecast(c)})).filter(r => r.f && r.w);
  const w = d3.sum(rows, r => r.w);
  return rows.length && Object.fromEntries(['trend', 'forecast', ...drivers().map(d => d[0])].map(k => [k, d3.sum(rows, r => r.w * r.f[k]) / w]));
}
function outlookHeadline() {
  const st = S.view === 'state' ? S.sel.slice(0, 2) : null, t = outlookMean([...counties.values()].filter(c => !st || c.fips.startsWith(st)));
  const where = st ? stateNames.get(st) + ' ' : '';
  if (!t) return `No ${O.year ?? ''} ${where}${S.crop} outlook`;
  const pct = (t.forecast / t.trend - 1) * 100, top = d3.greatest(drivers().slice(1), d => Math.abs(t[d[0]]));
  const size = Math.abs(pct) < 1 ? 'on trend' : `${Math.abs(pct).toFixed(0)}% ${pct < 0 ? 'below' : 'above'} trend`;
  const why = Math.abs(t[top[0]]) < .5 ? '' : t[top[0]] * pct > 0 && Math.abs(pct) >= 1 ? `, mostly because of ${lower(top[1])}` : `, with ${lower(top[1])} ${t[top[0]] < 0 ? 'holding it back' : 'helping'} most`;
  if (S.cause !== 'all') {
    const d = DRIVERS.find(d => d[0] === S.cause), v = t[d[0]] / t.trend * 100;
    if (v == null || isNaN(v)) return `USDA's first survey comes out in August`;
    const name = d[1];
    return Math.abs(v) < .5 ? `${name} made little difference to ${where}${cropName()} in ${O.year}` : `${name} ${v < 0 ? 'took' : 'added'} ${Math.abs(v).toFixed(1)}% ${v < 0 ? 'off' : 'to'} ${where}${cropName()} yields in ${O.year}`;
  }
  return `${O.year} ${where}${cropName()} ${S.crop === 'corn' ? 'looks' : 'look'} ${size}${S.crop === 'corn' ? why : why.replace('holding it', 'holding them')}`;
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
  const gapText = (r, more, less, fmt) => r == null ? 'Too few shared years to compare.'
    : `${r.gap > 0 ? more : less} the US by ${fmt(Math.abs(r.gap))} on average, ${r.from} to ${r.to}.`;
  const first = mine[0][0], from = a => a.filter(p => p[0] >= first);
  lineChart(box, {title: 'Yield, bushels an acre', note: gapText(recentGap(mine, usYield), 'Beats', 'Trails', v => v.toFixed(0) + ' bushels'),
    series: [{name: 'US', points: from(usYield)}, {name, points: mine, main: true}], fmt: v => v.toFixed(0)});
  const region = cost[c.region], spent = costHistory(region, h.rent);
  if (spent.length < 3) {
    box.append(el('p', {textContent: region ? 'USDA has published too few cash rents here to work out past costs.' : `USDA doesn't survey ${cropName()} costs in this farm region (${c.region ?? 'unknown'}).`}));
    return;
  }
  const usCost = pairs(cost['U.S. total']).map(([y, v]) => [y, v[0]]).filter(p => p[0] >= spent[0][0]);
  lineChart(box, {title: 'Cost an acre', note: gapText(recentGap(spent, usCost), 'Above', 'Below', v => usd(v)) + ` ${c.region} costs with local rent.`,
    series: [{name: 'US', points: usCost}, {name, points: spent, main: true}], fmt: v => usd(v)});
  const per = (costs, yields) => { const y = new Map(yields); return costs.filter(p => y.get(p[0])).map(([t, v]) => [t, v / y.get(t)]); };
  const perMine = per(spent, mine), perUs = per(usCost, usYield);
  if (perMine.length >= 3) lineChart(box, {title: 'Cost a bushel', note: gapText(recentGap(perMine, perUs), 'Above', 'Below', v => usd(v, 2)),
    series: [{name: 'US', points: perUs}, {name, points: perMine, main: true}], fmt: v => usd(v, 2)});
}

// ---- States ------------------------------------------------------------
// A state's haul and costs are its counties', weighted by how much of the crop each one plants.
const byState = {};
for (const crop of ['corn', 'soybean']) byState[crop] = d3.rollup(counties.values(), v => {
  const mean = f => d3.sum(v, c => c[crop + '_acres'] * f(c)) / d3.sum(v, c => c[crop + '_acres']);
  const lines = Object.keys(Object.values(data.cost_factors[crop])[0]);
  return {miles: mean(c => c[crop + '_mi']), factors: Object.fromEntries(lines.map(k => [k, mean(c => factors(c, crop)?.[k] ?? 1)]))};
}, c => c.fips.slice(0, 2));
function drawStates() {
  const rows = Object.entries(states).filter(([, s]) => s[S.crop + '_yield']).map(([f, s]) => ({
    f, name: stateNames.get(f), acres: s[S.crop + '_acres_k'], rent: s.rent * (1 + S.rent / 100),
    ...margin({yield: s[S.crop + '_yield'], rent: s.rent, ...byState[S.crop].get(f)}, S, A)})).sort((a, b) => b.net - a.net);
  const max = d3.max(rows, r => Math.abs(r.net));
  $('states').tBodies[0].replaceChildren(...rows.map(r => {
    const bar = el('span', {className: 'bar', style: `width:${Math.abs(r.net) / max * 90}px;background:var(--${r.net < 0 ? 'd0' : 'd4'})`});
    return el('tr', {}, el('td', {textContent: r.name}), el('td', {}, bar, usd(r.net)),
      ...[usd(r.breakeven, 2), r.yield.toFixed(0) + ' bu', usd(r.rent), (r.acres / 1000).toFixed(1) + 'M'].map(t => el('td', {textContent: t})));
  }));
  if (S.layer === 'outlook' && S.view !== 'county') { $('headline').textContent = outlookHeadline(); return; }
  if (S.view === 'county') { $('headline').textContent = label(counties.get(S.sel)); return; }
  if (S.view === 'state') {
    const r = rows.find(r => r.f === S.sel.slice(0, 2)), name = stateNames.get(S.sel.slice(0, 2));
    $('headline').textContent = r ? verdict(r, `The average ${name} acre of ${cropName()}`) : `USDA publishes no ${cropName()} yield for ${name}`;
    return;
  }
  const up = rows.filter(r => r.net >= 0), share = d3.sum(up, r => r.acres) / d3.sum(rows, r => r.acres) * 100;
  const verb = up.length === 1 ? 'state covers' : 'states cover', whose = S.full ? `all ${up.length === 1 ? 'its' : 'their'}` : 'these';
  const acres = share < 1 ? 'under 1%' : share.toFixed(0) + '%', what = `${usd(S.price, 2)} ${cropName()}`;
  $('headline').textContent = up.length === 0 ? `At ${what}, no state covers ${S.full ? 'all its costs' : 'these costs'}`
    : `At ${what}, ${up.length} ${verb} ${whose} costs, on ${acres} of the acres`;
}

// ---- Controls ----------------------------------------------------------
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
function reset() {
  Object.assign(S, BASE, {price: A.price[S.crop].value});
  const [lo, hi] = S.crop === 'corn' ? [3, 8] : [8, 18];
  Object.assign(inputs.price.input, {min: lo, max: hi});
  Object.values(inputs).forEach(i => i.show());
  redraw();
}
let queued;
function redraw() { cancelAnimationFrame(queued); queued = requestAnimationFrame(() => { drawMap(); drawPanel(); drawStates(); }); }
radios($('layers'), 'layer', LAYERS, S.layer);
radios($('causes'), 'cause', {all: {name: 'Whole forecast'}, ...Object.fromEntries(DRIVERS.slice(1).map(([k, name]) => [k, {name}]))}, S.cause);
radios($('flayers'), 'flayer', FIELD, S.flayer);
$('reset').onclick = reset;
$('photo').onerror = () => $('photo').removeAttribute('src');      // the field map still works without it
$('open').onclick = () => go('county');
$('layers').onchange = e => { S.layer = e.target.value; redraw(); };
$('causes').onchange = e => { S.cause = e.target.value; redraw(); };
$('flayers').onchange = e => { S.flayer = e.target.value; paintField(); };
$('basis').onchange = e => { S.full = e.target.value === 'full'; redraw(); };
$('crop').onchange = e => { S.crop = document.body.dataset.crop = e.target.value; reset(); };
const names = new Map([...counties.values()].map(c => [label(c).toLowerCase(), c.fips]));
$('names').append(...[...counties.values()].map(c => el('option', {value: label(c)})));
$('find').oninput = e => { const f = names.get(e.target.value.trim().toLowerCase()); if (f) go(S.view === 'county' ? 'county' : 'state', f); };

// ---- Sources -----------------------------------------------------------
const FEEDS = [['ndvi', 'Crop vigor (Copernicus Sentinel-3, 300 m)'], ['soil', 'Soil moisture (Copernicus soil water index)'],
  ['drought', 'Drought (US Drought Monitor)'], ['diesel', 'Diesel (EIA, via FRED)'], ['fertilizer', 'Nitrogen fertilizer prices (BLS, via FRED)'],
  ['corn_yield', 'County corn yields (USDA NASS)'], ['soybean_yield', 'County soybean yields (USDA NASS)']];
const rows = FEEDS.map(([k, n]) => {
  const f = F[k], extra = k === 'fertilizer' && f.value != null ? `, ${signed(f.value, 1)}% in a year` : '';
  return [n, f.status === 'missing' ? 'Not loaded yet' : f.status === 'live' ? day(f.date) + extra : `Last value, ${day(f.date)}${extra}`];
});
for (const k of ['corn', 'soybean']) rows.push([A.price[k].label, day(A.price[k].date)]);
rows.push(['State yields and acres (USDA NASS)', 'Nov 2026'], ['Cropland cash rent (USDA NASS)', '2026'], ['Input costs (USDA ERS)', '2027 forecast'],
  ['Cost history by farm region (USDA ERS)', '1996 to 2025'], ['Field maps (USDA Cropland Data Layer)', String(data.crop_year)], ['Field greenness (Copernicus Sentinel-3)', day(data.green_date)],
  ...(O.through ? [['Yield outlook weather (NOAA) and crop ratings (USDA)', day(O.through)]] : []), ['Soil scores (USDA NRCS, NCCPI 3.0)', 'Current survey'], ['Ethanol plants (EIA)', 'Jan 2025'], ['Aerial photos (USGS National Map)', 'Dates vary']);
$('feeds').tBodies[0].append(...rows.map(r => el('tr', {}, ...r.map(t => el('td', {textContent: t})))));
$('notes').append(el('li', {textContent: `Contains modified Copernicus service information ${data.generated.slice(0, 4)}.`}));

reset();
fromHash();
})();
