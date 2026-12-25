// Simuliertes hass mit erfundenen Daten in zwei Größen.
import { makeData } from "./fixtures.js";

const P = new URLSearchParams(location.search);
const kind = P.get("case") || "small", dark = P.get("dark") === "1", lang = P.get("lang") || "de";
const big = P.get("size") === "big" || kind === "big";
document.documentElement.className = `${dark ? "dark" : ""} ${P.get("glass") ? "glass" : ""}`;
document.querySelector("#side").style.width = `${P.get("side") || 0}px`;

customElements.define("ha-icon", class extends HTMLElement {
  connectedCallback() { this.style.cssText = "width:var(--mdc-icon-size,24px);height:var(--mdc-icon-size,24px);border:2px solid currentColor;border-radius:5px;display:inline-block;box-sizing:border-box"; }
});

const { book, full, entities } = makeData(big, lang);
const base = { running: false, phase: null, progress: 0, last_run: book.meta.created, last_error: null, ai: { enabled: P.get("ai") === "1", entity_id: "ai_task.demo", available: true, level: P.get("level") || "public", monthly: true }, has_book: true, language: lang, revision: 1, next_run: "2027-01-01T04:20:00+01:00" };
if (P.get("legacy")) for (const k of ["language", "revision", "next_run"]) delete base[k];
const start = {
  empty: { has_book: false, last_run: null }, running: { has_book: false, running: true, phase: "logic", progress: .46, last_run: null }, error: { has_book: false, last_error: "TimeoutError" },
  full: { save_failed: true, last_error: "save_failed", backups: ["hausbuch.user.beschaedigt"] }, rerun: { running: true, phase: "analyse", progress: .62 }, failed: { last_error: "RuntimeError" }, stopped: { last_error: "cancelled" }, aifail: { last_error: "ai: HomeAssistantError" },
}[kind];
let status = { ...base, ...start };
if (P.get("legacy")) { delete book.closed_questions; delete book.orphans; delete base.ai.level; delete base.ai.monthly; Object.values(full).forEach((f) => f.reasons.forEach((r) => { delete r.id; delete r.editable; })); }
if (kind === "first") { book.changes = []; book.change_log = []; book.meta.compared_to = null; delete book.meta.first_run; }
if (kind === "incomplete") { book.meta.complete = false; }
const subs = new Set();
const calls = (window.calls = []);
window.setStatus = (s) => { status = { ...status, ...s }; subs.forEach((f) => f(structuredClone(status))); };
const bump = () => { if (status.revision != null) window.setStatus({ revision: status.revision + 1 }); };
window.bump = bump; window.full = full;
const changing = /save|answer|ignore|reopen|assign|delete/;
window.subs = subs; window.book = book;

function run() {
  if (status.running) return { started: false, reason: "running" };
  window.setStatus({ running: true, phase: "collect", progress: 0, last_error: null });
  let p = 0;
  const id = setInterval(() => {
    if (!status.running) { clearInterval(id); return; }
    p += .1;
    if (p >= 1) { clearInterval(id); window.setStatus({ running: false, phase: null, progress: 1, has_book: true }); } else window.setStatus({ progress: p, phase: ["collect", "logic", "analyse", "explain"][Math.floor(p * 4)] });
  }, 150);
  return { started: true };
}
const pause = (ms) => new Promise((r) => setTimeout(r, ms));
async function callWS(m) {
  calls.push(m);
  await pause(15);
  if (kind === "conn") throw { code: "unknown_command", message: "Unknown command." };
  if (window.down) throw { code: "unknown_command", message: "Unknown command." };
  if (window.storageFull && changing.test(m.type)) return { ok: false, reason: "storage" };
  if (window.failNext) { window.failNext = false; throw { code: "x", message: "Zeitüberschreitung" }; }
  const act = m.type.slice(9);
  const out = {
    status: () => status, book: () => (status.has_book ? book : null), run, cancel: () => { window.setStatus({ running: false, last_error: "cancelled" }); return {}; },
    object: () => { if (!full[m.object_id]) throw { code: "not_found", message: m.object_id }; return full[m.object_id]; },
    entities: () => {
      const w = (m.query || "").toLowerCase().split(/\s+/);
      const l = entities.filter((e) => (!m.area || e.area === m.area) && w.every((x) => `${e.id} ${e.name}`.toLowerCase().includes(x)));
      return { total: l.length, items: l.slice(m.offset || 0, (m.offset || 0) + (m.limit || 50)) };
    },
    "reason/save": () => {
      const f = full[m.object_id], r = f.reasons.find((x) => x.id === m.reason_id);
      if ((r?.text || "") !== m.expected) return { ok: false, reason: "conflict", current: r?.text || "" };
      if (!m.text) f.reasons = f.reasons.filter((x) => x !== r); else if (r) r.text = m.text; else f.reasons.unshift({ id: `r${calls.length}`, editable: true, text: m.text, source: "owner", stale: false, date: null });
      return { ok: true };
    },
    "question/reopen": () => { const q = book.closed_questions.find((x) => x.id === m.question_id); book.closed_questions = book.closed_questions.filter((x) => x !== q); book.questions.push(q); return { ok: true }; },
    "orphan/assign": () => { const o = book.orphans.find((x) => x.id === m.orphan_id); book.orphans = []; full[m.object_id].notes = [{ id: "n", text: o.texts.join("\n"), date: new Date().toISOString(), stale: false }]; return { ok: true }; },
    "orphan/delete": () => { book.orphans = []; return { ok: true }; },
    "userdata/delete": () => { if (!m.confirm) throw { code: "invalid_format" }; Object.values(full).forEach((f) => { f.notes = []; f.reasons = f.reasons.filter((r) => !r.editable); }); return { ok: true }; },
    "note/save": () => {
      const now = full[m.object_id].notes[0]?.text || "";
      if (m.expected !== now) return { ok: false, reason: "conflict", current: now }; if (m.text) book.questions = book.questions.filter((q) => q.object !== m.object_id);
      full[m.object_id].notes = m.text ? [{ id: "n", text: m.text, date: new Date().toISOString(), stale: false }] : []; return { ok: true }; },
    "question/answer": () => {
      const q = book.questions.find((x) => x.id === m.question_id);
      book.questions = book.questions.filter((x) => x !== q);
      if (!q) throw { code: "not_found", message: m.question_id };
      if (full[q.object] && m.answer !== "unknown") full[q.object].reasons = [{ id: "ra", editable: true, text: m.text || q.guess, source: "owner", stale: false, date: new Date().toISOString() }];
      return { ok: true };
    },
    "chapter/save": () => {
      let c = book.chapters.find((x) => x.id === m.chapter_id);
      if (!c) { c = { ...book.chapters[0], id: `ch-own-${book.chapters.length}`, title: m.title, objects: [], operation: [], flow: { nodes: [], edges: [] }, limits: [], areas: [], summary: null, open_questions: 0 }; book.chapters.push(c); }
      if (m.title) c.title = m.title; if (m.color) c.color = m.color;
      if (m.add) c.objects = [...new Set([...c.objects, ...m.add])]; if (m.remove) c.objects = c.objects.filter((o) => !m.remove.includes(o));
      if (m.delete) book.chapters = book.chapters.filter((x) => x !== c);
      return { chapter_id: c.id };
    },
    "finding/ignore": () => { book.findings.find((f) => f.id === m.finding_id).ignored = m.ignored; return { ok: true }; },
    "access/save": () => {
      const own = book.access.own.filter((x) => x.id !== m.access_id);
      if (m.title) own.push({ id: m.access_id || `a${own.length + 9}`, title: m.title, where: m.where, text: m.text, date: "" });
      book.access.own = own;
      return { ok: true };
    },
    "emergency/save": () => { book.emergency.own.find((x) => x.key === m.key).text = m.text; return { ok: true }; },
    ai_estimate: () => ({ calls: 42, chars: 180000, tokens_estimate: 61000 }),
    export: () => ({ filename: "hausbuch.md", mime: "text/markdown", content: "# Hausbuch" }),
  }[act]();
  if (changing.test(act) && out.ok !== false) bump();
  return structuredClone(out);
}

const states = Object.fromEntries(entities.map((e) => [e.id, { state: "on", attributes: { friendly_name: e.name } }]));
const wire = new EventTarget();
const connection = {
  addEventListener: (n, f) => wire.addEventListener(n, f), removeEventListener: (n, f) => wire.removeEventListener(n, f),
  subscribeMessage: async (cb, m) => { calls.push(m); if (kind === "conn" || window.down) throw { code: "unknown_command" }; subs.add(cb); setTimeout(() => subs.has(cb) && cb(structuredClone(status)), 5); return () => subs.delete(cb); },
};
// HA-Neustart: Verbindung weg, wieder da, Integration noch nicht bereit, dann bereit
window.restartHA = async () => { window.down = true; subs.clear(); wire.dispatchEvent(new Event("disconnected")); await pause(100); wire.dispatchEvent(new Event("ready")); await pause(300); window.down = false; };
const make = () => ({
  language: P.get("user") || lang, locale: { language: P.get("user") || lang }, themes: { darkMode: dark }, user: { is_admin: true }, dockedSidebar: "docked", panels: { "dashboard-zuhause": {} }, states, callWS,
  connection,
});
const load = () => import(`../../custom_components/hausbuch/frontend/hausbuch-panel.js?v=${P.get("v") || 1}`);
if (!P.get("early")) await load();
const el = (window.panel = document.createElement("hausbuch-panel"));
const PRE = "/hausbuch";
const sync = () => { el.route = { prefix: PRE, path: location.pathname.startsWith(PRE) ? location.pathname.slice(PRE.length) : P.get("path") || "" }; };
addEventListener("location-changed", sync); addEventListener("popstate", sync);
addEventListener("hass-more-info", (e) => { window.moreInfo = e.detail.entityId; });
el.hass = make(); el.narrow = innerWidth < 870;
history.replaceState(null, "", PRE + (P.get("path") || ""));
sync();
document.querySelector("#shell").append(el);
window.tick = (n = 1) => { for (let i = 0; i < n; i++) el.hass = make(); };
if (P.get("early")) load();
