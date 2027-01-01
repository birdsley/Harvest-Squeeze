// A small line chart comparing one county (solid) with the US (thin), with a year readout on hover.
// series: [{name, points: [[year, value]], main}]
function lineChart(box, {title, note, series, fmt}) {
  const H = 132, T = 10, B = 20, L = 50;
  const fig = document.createElement('figure');
  const head = Object.assign(document.createElement('figcaption'), {textContent: title});
  const sub = Object.assign(document.createElement('p'), {textContent: note});
  const read = Object.assign(document.createElement('p'), {className: 'read'});
  fig.append(head, sub);
  box.append(fig);
  const W = fig.clientWidth || 340, R = 62;
  const all = series.flatMap(s => s.points), x = d3.scaleLinear(d3.extent(all, p => p[0]), [L, W - R]);
  const y = d3.scaleLinear(d3.extent(all, p => p[1]), [H - B, T]).nice(3);
  const svg = d3.create('svg').attr('width', W).attr('height', H).attr('role', 'img').attr('aria-label', `${title}. ${note}`);
  svg.append('g').selectAll('g').data(y.ticks(3)).join('g').attr('transform', v => `translate(0,${y(v)})`).call(g => {
    g.append('line').attr('x1', L).attr('x2', W - R).attr('class', 'grid');
    g.append('text').attr('x', L - 7).attr('dy', '.32em').attr('text-anchor', 'end').text(fmt);
  });
  for (const v of x.domain()) svg.append('text').attr('x', x(v)).attr('y', H - 4).attr('text-anchor', v === x.domain()[0] ? 'start' : 'end').text(v);
  // Break the line where USDA published nothing.
  const line = d3.line().defined(p => p[1] != null).x(p => x(p[0])).y(p => y(p[1]));
  const ends = [];
  for (const s of series) {
    const have = new Map(s.points), [a, b] = d3.extent(s.points, p => p[0]);
    svg.append('path').attr('class', s.main ? 'line main' : 'line').attr('d', line(d3.range(a, b + 1).map(v => [v, have.get(v)])));
    ends.push({name: s.name, y: y(s.points.at(-1)[1]), x: x(b), main: s.main});
  }
  ends.sort((a, b) => a.y - b.y);
  if (ends.length > 1 && ends[1].y - ends[0].y < 14) { const m = (ends[0].y + ends[1].y) / 2; ends[0].y = m - 7; ends[1].y = m + 7; }
  for (const e of ends) svg.append('text').attr('x', W - R + 5).attr('y', e.y).attr('dy', '.32em').attr('class', e.main ? 'end main' : 'end').text(e.main ? 'County' : e.name);
  const cross = svg.append('line').attr('class', 'cross').attr('y1', T).attr('y2', H - B).attr('display', 'none');
  svg.append('rect').attr('x', L).attr('width', W - L).attr('height', H).attr('fill', 'transparent')
    .on('pointermove', e => {
      const v = Math.round(Math.min(x.domain()[1], x.invert(d3.pointer(e)[0])));
      cross.attr('display', null).attr('x1', x(v)).attr('x2', x(v));
      read.textContent = `${v}: ` + series.map(s => { const p = s.points.find(q => q[0] === v); return `${s.name} ${p ? fmt(p[1]) : 'not published'}`; }).join(', ');
    }).on('pointerleave', () => { cross.attr('display', 'none'); read.textContent = ''; });
  fig.append(svg.node(), read);
}
