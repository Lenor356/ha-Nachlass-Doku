// Kleine Helfer: DOM bauen, Links prüfen, Texte, Datum. Werte landen immer als Text im DOM, nie als HTML.
const Q = new URL(import.meta.url).search;
const { DICT } = await import(`./text.js${Q}`);

const SVG = "http://www.w3.org/2000/svg";

function add(el, child) {
  if (child == null || child === false || child === true) return;
  if (Array.isArray(child)) child.forEach((c) => add(el, c));
  else el.append(child.nodeType ? child : document.createTextNode(String(child)));
}

function build(el, props, children) {
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.setAttribute("class", v);
    else if (k === "value" || k === "checked" || k === "open") el[k] = v;
    else if (k === "vars") Object.entries(v).forEach(([n, x]) => el.style.setProperty(n, x));
    else el.setAttribute(k, v === true ? "" : v);
  }
  add(el, children);
  return el;
}

export const h = (tag, props, ...children) => build(document.createElement(tag), props, children);
export const s = (tag, props, ...children) => build(document.createElementNS(SVG, tag), props, children);
export const asset = (name) => new URL(`./assets/${name}${Q}`, import.meta.url).href;

// Eigene Strichzeichnungen, 24er Raster
const ICONS = {
  branch: "M12 3v6M12 9 6 15v5M12 9l6 6v5", msg: "M4 5h16v11H10l-4 4v-4H4z", both: "M8 4v16M16 4v16",
  copy: "M9 9h11v11H9zM5 15H4V4h11v1", filter: "M4 6h16M7 12h10M10 18h4",
  menu: "M4 7h16M4 12h16M4 17h16", search: "M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13zM15.5 15.5 20 20",
  dots: "M12 5.5v.01M12 12v.01M12 18.5v.01", close: "M6 6l12 12M18 6 6 18", check: "M5 12.5l4.5 4.5L19 7.5",
  pen: "M4 20l1-4L16 5l3 3L8 19l-4 1zM14 7l3 3", refresh: "M19 12a7 7 0 1 1-2.2-5.1M19 4v4h-4",
  print: "M7 9V4h10v5M7 17H4V9h16v8h-3M7 14h10v6H7z", save: "M12 4v11M7.5 10.5 12 15l4.5-4.5M5 19h14",
  config: "M8 6 3 12l5 6M16 6l5 6-5 6", spark: "M12 4c.6 5 2.9 7.4 8 8-5.1.6-7.4 3-8 8-.6-5-2.9-7.4-8-8 5.1-.6 7.4-3 8-8z",
  ask: "M9 9.500a3 3 0 1 1 4.2 2.700c-.9.5-1.2 1-1.2 2M12 17.500v.01", person: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM5 20c.5-4 3-6 7-6s6.5 2 7 6",
  out: "M9 5H5v14h14v-4M13 5h6v6M19 5l-9 9", down: "M6 9.500l6 6 6-6", right: "M9.5 6l6 6-6 6", back: "M14.5 6l-6 6 6 6",
  warn: "M12 4 2.8 19.500h18.400zM12 10v4.500M12 17v.01", info: "M12 11v6M12 7.500v.01M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z",
  move: "M4 7h9M4 12h9M4 17h6M16 9l4 3.5-4 3.500M20 12.500h-6", stop: "M7 7h10v10H7z", plus: "M12 5v14M5 12h14",
  number: "M4 8h9M17 8h3M4 16h3M11 16h9M15 5.5v5M9 13.5v5", select: "M4 6h16v12H4zM9 11l3 3 3-3", play: "M8 5l11 7-11 7z",
  touch: "M9 12V6.500a1.5 1.5 0 0 1 3 0V11l5 1c1.5.3 2 1.2 1.8 2.600L18 20H10.500L6 14.500c1-1 2-.8 3 .5z",
  screen: "M4 5h16v11H4zM9 20h6", voice: "M12 14a3 3 0 0 0 3-3V7a3 3 0 0 0-6 0v4a3 3 0 0 0 3 3zM6.5 11a5.5 5.5 0 0 0 11 0M12 16.500V20",
  auto: "M12 7v5l3.5 2M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z", toggle: "M8 7h8a5 5 0 0 1 0 10H8A5 5 0 0 1 8 7zM16 14a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
};
export const icon = (name, cls = "") =>
  s("svg", { class: `ic ${cls}`, viewBox: "0 0 24 24", "aria-hidden": "true", focusable: "false" }, s("path", { d: ICONS[name] || ICONS.info }));

/** Symbol aus HA (mdi:…). Nur das bekannte Muster wird durchgelassen. */
export const mdi = (name) => (/^[a-z]+:[a-z0-9-]+$/.test(name || "") ? h("ha-icon", { icon: name, "aria-hidden": "true" }) : null);

const KNOWN = new Set(["config", "hausbuch", "lovelace", "history", "logbook", "energy", "map", "todo", "calendar", "media-browser", "developer-tools", "profile", "home"]);
/** Nur Pfade innerhalb dieser HA-Oberfläche: bekannte Bereiche oder vorhandene Dashboards. */
export function safePath(path, panels) {
  if (typeof path !== "string" || !/^\/[A-Za-z0-9]/.test(path) || /[\\\s<>"'\x00-\x1f]/.test(path)) return null;
  let url;
  try { url = new URL(path, "http://ha.invalid"); } catch { return null; }
  if (url.origin !== "http://ha.invalid" || url.pathname !== path.split(/[?#]/)[0]) return null;
  const first = decodeURIComponent(url.pathname.split("/")[1]);
  return KNOWN.has(first) || (panels && Object.hasOwn(panels, first)) ? path : null;
}

export function translator(language) {
  const lang = String(language || "en").toLowerCase().startsWith("de") ? "de" : "en";
  const t = (key, vars) => {
    const entry = DICT[key];
    if (!entry) return key;
    let text = entry[lang === "de" ? 0 : 1];
    if (vars && "n" in vars && text.includes("|")) text = text.split("|")[vars.n === 1 ? 0 : 1];
    return text.replace(/\{(\w+)\}/g, (_, k) => (vars && vars[k] != null ? (typeof vars[k] === "number" ? vars[k].toLocaleString(lang) : vars[k]) : ""));
  };
  t.has = (key) => key in DICT;
  t.lang = lang;
  t.date = (iso, time = true) => {
    const d = new Date(iso);
    if (!iso || Number.isNaN(+d)) return "";
    const now = new Date();
    const o = { day: "numeric", month: "long", ...(d.getFullYear() !== now.getFullYear() && { year: "numeric" }), ...(time && { hour: "2-digit", minute: "2-digit" }) };
    return d.toLocaleString(lang === "de" ? "de-DE" : "en-GB", o);
  };
  t.list = (items) => new Intl.ListFormat(lang, { type: "conjunction" }).format(items);
  return t;
}

export const COLORS = ["heating", "light", "security", "energy", "shade", "media", "garden", "voice", "system", "other"];
export const colorOf = (c) => (COLORS.includes(c) ? c : "other");
export const LOGIC = new Set(["automation", "script", "scene"]);

/** Lange Liste stückweise anhängen; der Rest kommt beim Scrollen oder per Knopf. */
export function chunked(app, items, make, { size = 40, tag = "div", cls = "" } = {}) {
  const list = h(tag, { class: cls });
  const memo = app.listKey();
  let at = 0;
  const more = h("button", { class: "btn more", type: "button", onclick: () => step(true) });
  const wrap = h("div", { class: "chunk" }, list, more);
  const step = (focus, count = size) => {
    const first = at;
    items.slice(at, at + count).forEach((x, i) => list.append(make(x, at + i)));
    at += count;
    app.ui.lists.set(memo, at);
    more.hidden = at >= items.length;
    more.textContent = app.t("more_n", { n: Math.max(0, items.length - at) });
    if (more.hidden) io?.disconnect();
    if (focus) list.children[first]?.querySelector("a,button")?.focus();
  };
  const io = items.length > size ? app.observe(more, () => step()) : null;
  // Beim Zurückkommen steht gleich so viel da wie vorher, sonst fehlt die Stelle, an der man war
  step(false, Math.max(size, app.ui.lists.get(memo) || 0));
  return wrap;
}

export function debounce(fn, ms) {
  let id;
  return (...a) => { clearTimeout(id); id = setTimeout(() => fn(...a), ms); };
}
