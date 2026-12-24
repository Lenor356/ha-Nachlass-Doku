// Gerichtetes Ablaufbild als SVG. Breit: Spalten von links nach rechts. Schmal: Zeilen mit Leitungen am Rand.
const Q = new URL(import.meta.url).search;
const { h, s } = await import(`./base.js${Q}`);

const SOFT = new Set(["checks", "reads", "shows", "contains"]);
const pen = document.createElement("canvas").getContext("2d");
const width = (text, size, weight) => { pen.font = `${weight} ${size}px Roboto, "Noto Sans", sans-serif`; return pen.measureText(text).width * 1.04; };

function wrap(text, max, lines, size = 13.5, weight = 500) {
  const out = [];
  let line = "";
  const words = String(text).split(/(?<=[\s_./-])/);
  const cut = (w) => { while (width(w + "…", size, weight) > max && w.length > 1) w = w.slice(0, -1); return w.trimEnd() + "…"; };
  for (let i = 0; i < words.length; i++) {
    if (width((line + words[i]).trimEnd(), size, weight) <= max) { line += words[i]; continue; }
    if (out.length === lines - 1 || !line) {
      const rest = line + words.slice(i).join("");
      out.push(width(rest, size, weight) <= max ? rest : cut(rest));
      return out;
    }
    out.push(line.trimEnd());
    line = words[i];
    if (width(line.trimEnd(), size, weight) > max) { out.push(cut(line)); return out; }
  }
  if (line.trim()) out.push(line.trimEnd());
  return out;
}

/** Rückkanten umdrehen, dann längster Weg = Spalte. */
function rank(nodes, edges) {
  const out = new Map(nodes.map((n) => [n.id, []]));
  edges.forEach((e) => out.get(e.from).push(e));
  const seen = new Map();
  const visit = (id) => {
    seen.set(id, 1);
    for (const e of out.get(id)) {
      if (seen.get(e.to) === 1) e.back = true;
      else if (!seen.has(e.to)) visit(e.to);
    }
    seen.set(id, 2);
  };
  const fed = new Set(edges.map((e) => e.to));
  nodes.filter((n) => !fed.has(n.id)).forEach((n) => seen.has(n.id) || visit(n.id));
  nodes.forEach((n) => seen.has(n.id) || visit(n.id));
  const r = new Map(nodes.map((n) => [n.id, 0]));
  for (let i = 0; i < nodes.length; i++)
    for (const e of edges) {
      const [a, b] = e.back ? [e.to, e.from] : [e.from, e.to];
      if (r.get(b) < r.get(a) + 1) r.set(b, r.get(a) + 1);
    }
  // Quellen direkt vor ihr erstes Ziel rücken, das spart lange Leitungen
  for (const n of nodes) {
    const next = edges.filter((e) => (e.back ? e.to : e.from) === n.id).map((e) => r.get(e.back ? e.from : e.to));
    const prev = edges.some((e) => (e.back ? e.from : e.to) === n.id);
    if (!prev && next.length) r.set(n.id, Math.min(...next) - 1);
  }
  return r;
}

const arrow = (x, y, dir, soft) => s("path", { class: `head${soft ? " soft" : ""}`, d: dir > 0 ? `M${x - 8} ${y - 4.5}L${x} ${y}l-8 4.5z` : `M${x + 8} ${y - 4.5}L${x} ${y}l8 4.5z` });

function box(app, n, x, y, w, ht, lines, open) {
  const kind = app.t.has(`k.${n.kind}`) ? app.t(`k.${n.kind}`) : "";
  const go = open(n);
  const top = y + ht / 2 - (lines.length * 17 + 15) / 2;
  return s("g", {
    class: `node k-${/^[a-z]+$/.test(n.kind || "") ? n.kind : "x"}${go ? " go" : ""}`, role: go ? "link" : "img", tabindex: go ? "0" : null, "aria-label": `${n.label}, ${kind}`,
    onclick: go, onkeydown: go && ((e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(e); } }),
  },
  s("title", {}, n.label), s("rect", { x, y, width: w, height: ht, rx: 9 }),
  lines.map((l, i) => s("text", { x: x + 12, y: top + 13 + i * 17 }, l)),
  s("text", { class: "kind", x: x + 12, y: top + 12 + lines.length * 17 }, kind));
}

function columns(app, nodes, edges, r, total, open) {
  const cols = Math.max(...r.values()) + 1;
  const gap = Math.max(40, Math.min(76, (total - cols * 176) / Math.max(1, cols - 1)));
  const w = Math.min(212, (total - gap * (cols - 1)) / cols);
  if (w < 136) return null;
  const layers = Array.from({ length: cols }, () => []);
  const make = (id, col, node) => { const o = { id, col, node, up: [], down: [], h: 6 }; layers[col].push(o); return o; };
  const at = new Map(nodes.map((n) => { const o = make(n.id, r.get(n.id), n); o.lines = wrap(n.label, w - 24, 2); o.h = o.lines.length * 17 + 15 + 18; return [n.id, o]; }));
  const routes = edges.map((e) => {
    const [a, b] = e.back ? [at.get(e.to), at.get(e.from)] : [at.get(e.from), at.get(e.to)];
    const via = [a];
    for (let c = a.col + 1; c < b.col; c++) via.push(make(null, c));
    via.push(b);
    via.slice(1).forEach((p, i) => { via[i].down.push(p); p.up.push(via[i]); });
    return { e, via };
  });
  const mean = (l, f) => (l.length ? l.reduce((x, y) => x + f(y), 0) / l.length : null);
  for (let it = 0; it < 8; it++) {
    const down = it % 2 === 0;
    (down ? layers : [...layers].reverse()).forEach((layer) => {
      layer.forEach((o, i) => { o.pos = i; });
      layer.forEach((o) => { o.key = mean(down ? o.up : o.down, (p) => p.pos ?? 0) ?? o.pos; });
      layer.sort((a, b) => a.key - b.key || a.pos - b.pos).forEach((o, i) => { o.pos = i; });
    });
  }
  const space = 14;
  layers.forEach((l) => { let y = 0; l.forEach((o) => { o.y = y; y += o.h + space; }); });
  const mid = (o) => o.y + o.h / 2;
  for (let it = 0; it < 12; it++)
    (it % 2 ? [...layers].reverse() : layers).forEach((l) => {
      l.forEach((o) => { const m = mean([...o.up, ...o.down], mid); if (m != null) o.y = m - o.h / 2; });
      for (let i = 1; i < l.length; i++) l[i].y = Math.max(l[i].y, l[i - 1].y + l[i - 1].h + space);
      const over = mean(l, (o) => mean([...o.up, ...o.down], mid) - mid(o) || 0);
      l.forEach((o) => { o.y += over; });
    });
  const min = Math.min(...layers.flat().map((o) => o.y));
  layers.flat().forEach((o) => { o.y = Math.round(o.y - min + 4); });
  const height = Math.max(...layers.flat().map((o) => o.y + o.h)) + 4;
  const X = (c) => c * (w + gap);
  const lines = routes.map(({ e, via }) => {
    const soft = SOFT.has(e.type);
    let d = "";
    via.slice(1).forEach((p, i) => {
      const q = via[i];
      const x0 = X(q.col) + w, x1 = X(p.col), y0 = mid(q), y1 = mid(p), k = gap * .55;
      d += `${i ? `L${X(q.col)} ${y0}L${x0} ${y0}` : `M${x0} ${y0}`}C${x0 + k} ${y0} ${x1 - k} ${y1} ${x1} ${y1}`;
    });
    const a = via[0], b = via[via.length - 1];
    return s("g", { class: "edge" }, s("path", { class: soft ? "soft" : "", d }), e.back ? arrow(X(a.col) + w, mid(a), -1, soft) : arrow(X(b.col), mid(b), 1, soft));
  });
  const full = cols * w + (cols - 1) * gap;
  return s("svg", { viewBox: `-1 0 ${full + 2} ${height}`, width: full, height }, lines, [...at.values()].map((o) => box(app, o.node, X(o.col), o.y, w, o.h, o.lines, open)));
}

function rows(app, nodes, edges, r, total, open) {
  const order = [...nodes].sort((a, b) => r.get(a.id) - r.get(b.id));
  const from = new Map();
  edges.forEach((e) => from.set(e.from, [...(from.get(e.from) || []), e]));
  const idx = new Map(order.map((n, i) => [n.id, i]));
  // Eine Leitung je Quelle, so kurz und so nah am Text wie möglich
  const lanes = [];
  const trunks = [...from].map(([id, es]) => { const all = [idx.get(id), ...es.map((e) => idx.get(e.to))]; return { id, es, a: Math.min(...all), b: Math.max(...all) }; })
    .sort((x, y) => x.b - x.a - (y.b - y.a));
  trunks.forEach((k) => {
    k.lane = lanes.findIndex((l) => l.every((o) => o.b < k.a || o.a > k.b));
    if (k.lane < 0) k.lane = lanes.push([]) - 1;
    lanes[k.lane].push(k);
  });
  const step = Math.min(13, (total * .3) / Math.max(1, lanes.length));
  const left = Math.round(lanes.length * step + 16);
  const w = Math.min(total - left - 2, 460);
  let y = 2;
  const pos = order.map((n) => { const lines = wrap(n.label, w - 24, 2); const p = { n, lines, y, h: lines.length * 17 + 15 + 16 }; y += p.h + 10; return p; });
  const paths = trunks.map((k) => {
    const x = left - 14 - k.lane * step;
    const p = pos[idx.get(k.id)];
    const y0 = p.y + p.h - 11;
    return s("g", { class: `edge lane-${k.lane % 3}` }, k.es.map((e) => {
      const q = pos[idx.get(e.to)];
      const y1 = q.y + 13, up = y1 < y0 ? -1 : 1, soft = SOFT.has(e.type);
      return [s("path", { class: soft ? "soft" : "", d: `M${left} ${y0}H${x + 5}Q${x} ${y0} ${x} ${y0 + up * 5}V${y1 - up * 5}Q${x} ${y1} ${x + 5} ${y1}H${left - 3}` }), arrow(left, y1, 1, soft)];
    }));
  });
  return s("svg", { viewBox: `0 0 ${left + w + 2} ${y}`, width: left + w + 2, height: y }, paths, pos.map((p) => box(app, p.n, left, p.y, w, p.h, p.lines, open)));
}

export function draw(app, flow, total, open = () => null) {
  const nodes = (flow?.nodes || []).slice(0, 15);
  const ids = new Set(nodes.map((n) => n.id));
  const seen = new Set();
  const edges = (flow?.edges || []).filter((e) => {
    const key = `${e.from}\n${e.to}`;
    return ids.has(e.from) && ids.has(e.to) && e.from !== e.to && !seen.has(key) && seen.add(key);
  }).map((e) => ({ ...e }));
  if (nodes.length < 2 || !edges.length) return null;
  const r = rank(nodes, edges);
  const svg = (total >= 520 && columns(app, nodes, edges, r, total, open)) || rows(app, nodes, edges, r, total, open);
  svg.setAttribute("role", "group");
  svg.setAttribute("aria-label", app.t("flow.label"));
  svg.setAttribute("class", "flow");
  return svg;
}

/** Schaubild, das sich beim Ändern der Breite neu anordnet. */
export function flowView(app, flow, open) {
  if (!draw(app, flow, 300)) return null;
  const slot = h("div", { class: "flowbox" });
  let last = 0;
  app.resize(slot, (w) => {
    const now = Math.floor(w / 8) * 8;
    if (!now || now === last) return;
    last = now;
    slot.replaceChildren(draw(app, flow, now, open));
  });
  const types = new Set((flow.edges || []).map((e) => (SOFT.has(e.type) ? "dashed" : "solid")));
  const key = (kind) => h("span", {}, s("svg", { width: 34, height: 10, "aria-hidden": "true", class: "flow" }, s("g", { class: "edge" }, s("path", { class: kind === "dashed" ? "soft" : "", d: "M0 5H27" }), arrow(33, 5, 1, kind === "dashed"))), app.t(`flow.${kind}`));
  return h("figure", { class: "flowfig" }, slot, h("figcaption", {}, ["solid", "dashed"].filter((k) => types.has(k)).map(key)));
}
