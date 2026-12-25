// Themen- und Objektseite. Überschriften stehen wie Randtitel links neben dem Text.
const Q = new URL(import.meta.url).search;
const { h, icon, mdi, chunked, colorOf, LOGIC } = await import(`./base.js${Q}`);
const { vignette } = await import(`./house.js${Q}`);
const { flowView } = await import(`./flow.js${Q}`);
const { origin, prose, button, question, noteEditor, reasonBlock, reasonEditor, editDialog, moveDialog, finding, ref, opener, nameOf, kindOf, source, loadMany, chPath } = await import(`./common.js${Q}`);

const section = (app, key, ...body) => h("section", { class: `sec sec-${key}`, id: `s-${key}` }, h("h2", {}, app.t(`s.${key}`)), h("div", { class: "secbody" }, ...body));

function pageNav(app, root, keys) {
  return h("nav", { class: "onpage", "aria-label": app.t("s.on_page") }, keys.map((k) => h("button", { type: "button", onclick: () => { const el = root().querySelector(`#s-${k}`); el?.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion:reduce)").matches ? "auto" : "smooth" }); } }, app.t(`s.${k}`))));
}

// ---- Schritte
/** Entitätsnamen im Satz werden zu Verweisen; was nicht im Satz vorkommt, steht darunter. */
function sentence(app, text, ids) {
  let parts = [text || ""];
  const rest = [];
  // Lange Namen zuerst und möglichst in Anführungszeichen, sonst träfe „Flur“ auch „Flur Decke“.
  const named = [...ids].map((id) => [id, nameOf(app, id)]).sort((a, b) => b[1].length - a[1].length);
  const place = (p, name) => { for (const [a, b] of ["‚‘", "„“", "‘’", "“”"]) { const k = p.indexOf(a + name + b); if (k >= 0) return k + 1; } return p.search(new RegExp(`(?<![\\p{L}\\d_.])${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\d_.])`, "u")); };
  for (const [id, name] of named) {
    const i = name.length > 2 ? parts.findIndex((p) => typeof p === "string" && place(p, name) >= 0) : -1;
    if (i < 0) { rest.push(id); continue; }
    const at = place(parts[i], name);
    parts.splice(i, 1, parts[i].slice(0, at), ref(app, id), parts[i].slice(at + name.length));
  }
  return [parts, rest];
}

const MARK = { trigger: "play", condition: "filter", guard: "filter", choose: "branch", if: "branch", case: "check", else: "right", repeat: "refresh", parallel: "both", sequence: "menu", wait: "auto", stop: "stop", message: "msg", script: "play", scene: "spark", event: "spark", variables: "pen", do: "toggle" };
const THING = { light: "lightbulb", cover: "window-shutter", climate: "thermostat", water_heater: "water-boiler", media_player: "speaker", fan: "fan", lock: "lock", vacuum: "robot-vacuum", valve: "pipe-valve", camera: "cctv", humidifier: "air-humidifier", lawn_mower: "robot-mower", alarm_control_panel: "shield-home" };

/** Flache Schrittliste nach Tiefe zu einem Baum ordnen. */
function tree(list) {
  const top = { kids: [] }, path = [[-1, top]];
  for (const s of list) {
    const d = s.depth || 0, node = { s, kids: [] };
    while (path.length > 1 && path.at(-1)[0] >= d) path.pop();
    path.at(-1)[1].kids.push(node);
    path.push([d, node]);
  }
  return top.kids;
}

/** Ablaufbild: Karten an einer Leitung, Verzweigungen als Spuren nebeneinander. */
export function steps(app, list, paper) {
  const { t } = app;
  if (!list?.length) return h("p", { class: "none" }, t("step.none"));
  // Nummer 0 sind Hinweise zu Vorlage oder Parametern, kein Schritt
  const hints = list.filter((s) => String(s.no) === "0");
  const groups = [];
  list.filter((s) => !hints.includes(s)).forEach((s) => { const p = ["trigger", "condition", "action"].includes(s.phase) ? s.phase : "action"; if (groups.at(-1)?.phase !== p) groups.push({ phase: p, items: [] }); groups.at(-1).items.push(s); });
  const kindOfStep = (s) => (MARK[s.kind] ? s.kind : MARK[s.phase] ? s.phase : "do");
  const card = (s) => {
    const [words, ents] = paper ? [s.text, []] : sentence(app, s.text, new Set(s.entities || []));
    const kind = kindOfStep(s), thing = kind === "do" && THING[String(s.entities?.[0] || "").split(".")[0]];
    return h("div", { class: `scard${s.disabled ? " off" : ""}` }, h("span", { class: "mark" }, (thing && !paper && mdi(`mdi:${thing}`)) || icon(MARK[kind])),
      h("div", {}, h("p", {}, h("span", { class: "no" }, s.no || ""), " ", h("span", { class: "say" }, words), s.disabled && h("span", { class: "tag" }, t("step.off"))),
        s.note && h("p", { class: "snote" }, s.note, " ", origin(app, "ha_note")),
        ents.length > 0 && h("p", { class: "ents" }, ents.slice(0, 6).map((e) => ref(app, e, { class: "ent" })), ents.length > 6 && ` +${ents.length - 6}`),
        s.code && (paper ? h("pre", {}, s.code) : h("details", {}, h("summary", {}, t("step.code")), h("pre", {}, s.code)))));
  };
  const line = (nodes) => h("ol", { class: "rail" }, nodes.map(item));
  const item = (n) => {
    const kind = kindOfStep(n.s), last = n.kids.at(-1);
    let below = null;
    if (kind === "choose" && n.kids.length) below = h("ol", { class: "lanes" }, n.kids.map(item));
    else if (kind === "if" && last?.s.kind === "else") below = h("ol", { class: "lanes" }, h("li", { class: "st lane yes" }, line(n.kids.slice(0, -1))), item(last));
    else if (n.kids.length) below = line(n.kids);
    return h("li", { class: `st st-${kind}${["case", "else"].includes(kind) ? " lane" : ""}` }, card(n.s), below);
  };
  return h("div", { class: "steps" }, hints.length > 0 && h("div", { class: "hints" }, hints.map((s) => h("p", {}, s.text))),
    groups.map((g) => h("section", { class: `ph ph-${g.phase}` }, h("h4", {}, t(`step.${g.phase}`)), line(tree(g.items)))));
}

/** Nachbarn fürs Schaubild. Sind es zu viele, stehen gleichartige gemeinsam in einem Kasten. */
export function around(app, o, edges, turned, list = []) {
  const seen = new Map();
  for (const e of edges) {
    if (e.idle) continue;
    const id = e.from === o.id ? e.to : e.from, turn = turned.includes(e.type);
    const from = turn ? e.to : e.from, soft = ["checks", "reads", "shows", "contains"].includes(e.type);
    const key = `${id}\n${from === o.id}`;
    if (id !== o.id && (!seen.has(key) || !soft)) seen.set(key, { id, out: from === o.id, type: e.type, soft });
  }
  // „notify“ ohne Empfänger sagt nichts. Dann steht die Nachricht selbst im Bild.
  const spoken = list.some((s) => s.kind === "message" && !s.disabled);
  const all = [...seen.values()].filter((x) => !(spoken && x.out && x.id === "ext:notify:notify")), nodes = [{ id: o.id, label: o.name, kind: o.kind }], out = [], known = new Set([o.id]);
  const put = (id, label, kind, x) => { if (!known.has(id)) { known.add(id); nodes.push({ id, label, kind }); } out.push(x.out ? { from: o.id, to: id, type: x.type } : { from: id, to: o.id, type: x.type }); };
  const word = (id) => { const k = kindOf(app, id), d = id.split(".")[0]; return (k === "entity" && app.hass.localize?.(`component.${d}.entity_component._.name`)) || (k === "entity" ? d : t(`k.${k}`)); };
  const { t } = app;
  const many = new Set(all.map((x) => x.id)).size > 11, sets = new Map();
  all.forEach((x) => { const key = many ? `${x.out}${x.soft}${word(x.id)}` : `${x.id}${x.out}`; sets.set(key, [...(sets.get(key) || []), x]); });
  const groups = new Map();
  for (const [key, xs] of sets) {
    if (xs.length === 1) put(xs[0].id, nameOf(app, xs[0].id), kindOf(app, xs[0].id), xs[0]);
    else groups.set(`group:${key}`, xs.map((x) => x.id)) && put(`group:${key}`, t("flow.group", { n: xs.length, k: word(xs[0].id), x: xs.map((x) => nameOf(app, x.id)).join(", ") }), kindOf(app, xs[0].id), xs[0]);
  }
  // Uhrzeiten und Nachrichten sind keine Entitäten, gehören aber ins Bild.
  const extra = (s) => (s.disabled ? null : s.phase === "trigger" && !s.entities?.length && String(s.no) !== "0" ? "trigger" : s.kind === "message" && !xsHas(all, "ext:notify:") ? "message" : null);
  const said = new Set();
  for (const s of list) {
    const kind = extra(s), label = s.label || s.text;
    if (!kind || said.has(label) || said.size > 7) continue;
    said.add(label);
    put(`step:${kind}${s.no}`, label, kind, { out: kind === "message", type: kind === "message" ? "controls" : "triggers" });
  }
  return { nodes, edges: out, groups };
}
const xsHas = (xs, start) => xs.some((x) => x.out && x.id.startsWith(start));

function whereRow(app, o) {
  const { t } = app;
  const s = source(app, o);
  return h("li", {}, h("div", { class: "wname" }, ref(app, o.id), h("small", {}, t(`k.${kindOf(app, o.id)}`))), h("div", { class: "wsrc" }, h("span", {}, s.label), s.spot.map((x) => h("code", {}, x))),
    o.link ? app.link(o.link, { class: "btn", "aria-label": `${t("src.open")}: ${o.name}` }, icon("out"), t("src.open")) : app.hass.states?.[o.id] ? button(t("src.open"), () => app.info(o.id), "", "out") : null);
}

const stateTag = (app, o) => {
  const live = app.hass.states?.[o.id]?.state ?? o.state;
  // „off“ heißt nur bei Automationen ausgeschaltet; ein Skript läuft dann bloß gerade nicht.
  const s = o.missing ? "missing" : o.disabled ? "disabled" : !LOGIC.has(o.kind) || (live === "off" && o.kind !== "automation") ? null : live;
  return ["off", "unavailable", "disabled", "missing"].includes(s) ? h("span", { class: "tag bad" }, app.t(`state.${s}`)) : null;
};

/** Knoten ohne eigenen Eintrag tragen im Buch nur ihre Kennung. */
export const named = (app, flow) => ({ edges: flow?.edges || [], nodes: (flow?.nodes || []).map((n) => ({ id: n.id, label: app.book.objects[n.id]?.name || (n.id.startsWith(n.label) ? nameOf(app, n.id) : n.label), kind: kindOf(app, n.id) })) });

// ---- Thema
export function chapter(app, ch) {
  const { t, book } = app;
  const objs = ch.objects.map((id) => book.objects[id]).filter(Boolean);
  const logic = objs.filter((o) => LOGIC.has(o.kind));
  const ids = new Set([ch.id, ...ch.objects]);
  let gone = false, started = false;
  app.onclean(() => { gone = true; });

  const USE = { switch: "toggle", number: "number", select: "select", time: "auto", text: "pen", script: "play", dashboard: "screen", voice: "voice", button: "touch", automatic: "auto", other: "info" };
  const kinds = Object.keys(USE);
  const use = [...ch.operation].map((o) => ({ ...o, kind: Object.hasOwn(USE, o.kind) ? o.kind : "other" })).sort((a, b) => kinds.indexOf(a.kind) - kinds.indexOf(b.kind));
  const useList = use.length ? h("ul", { class: "use" }, use.map((o) => h("li", {}, icon(USE[o.kind]), h("span", { class: "ukind" }, t(`use.${o.kind}`)), h("span", {}, o.kind === "dashboard" && o.link ? app.link(o.link, {}, o.text) : book.objects[o.object] ? ref(app, o.object, {}, o.text) : o.text)))) : h("p", { class: "none" }, t("use.none"));

  const stepBox = (o, i) => {
    const key = `st:${o.id}`;
    const body = h("div", { class: "sbody" });
    let asked = false;
    const load = () => {
      if (asked) return; asked = true;
      const old = app.peek(o.id);
      body.replaceChildren(old ? steps(app, old.steps) : h("p", { class: "none" }, t("loading")));
      app.full(o.id).then((f) => { if (!gone) body.replaceChildren(steps(app, f.steps)); }).catch(() => { asked = false; if (!gone) body.replaceChildren(h("p", { class: "none" }, t("err.load"), " ", button(t("retry"), load, "quiet"))); });
    };
    if (i === 0 && !app.ui.open.has(`${key}:shut`)) app.ui.open.add(key);
    const d = h("details", { class: "obj", open: app.ui.open.has(key), ontoggle: (e) => { app.ui.open[e.target.open ? "add" : "delete"](key); app.ui.open[e.target.open ? "delete" : "add"](`${key}:shut`); if (e.target.open) load(); } },
      h("summary", {}, h("span", { class: "oname" }, h("b", {}, o.name), stateTag(app, o), o.summary && h("small", {}, o.summary)), icon("down", "chev")), body);
    if (d.open) load();
    return d;
  };

  // Gründe und Notizen stehen an den einzelnen Teilen; geladen wird erst, wenn der Leser in die Nähe kommt.
  const why = h("div", { class: "whys" }), notes = h("div", { class: "notes" }), wait = h("p", { class: "none" }, t("loading"));
  const qs = book.questions.filter((q) => ids.has(q.object));
  const ask = h("div", { class: "stack" });
  const drawAsk = () => ask.replaceChildren(...book.questions.filter((q) => ids.has(q.object)).slice(0, 3).map((q) => question(app, q, drawAsk)));
  drawAsk();
  const picker = h("div", {});
  const addNote = () => {
    const have = new Set([...notes.children].map((c) => c.dataset.id));
    const free = objs.filter((o) => !have.has(o.id));
    const sel = h("select", { onchange: () => put(sel.value) }, free.map((o) => h("option", { value: o.id }, o.name)));
    const slot = h("div", {});
    const shut = () => picker.replaceChildren(button(t("note.add"), addNote, "", "pen"));
    const put = (id) => slot.replaceChildren(noteEditor(app, id, null, () => { shut(); refresh(id); }, { open: true, onclose: shut }));
    picker.replaceChildren(h("label", { class: "notefor" }, t("note.for"), sel), slot);
    if (free.length) put(free[0].id);
  };
  if (objs.length) picker.append(button(t("note.add"), addNote, "", "pen"));
  const noNotes = h("p", { class: "none" }, t("note.none")), noWhy = h("p", { class: "none", hidden: true }, t("why.none"));
  const block = (o, ...kids) => { const el = h("div", { class: "by" }, h("h3", {}, ref(app, o.id)), ...kids); el.dataset.id = o.id; return el; };
  const place = (box, el, id) => { const i = ch.objects.indexOf(id); const next = [...box.children].find((c) => ch.objects.indexOf(c.dataset.id) > i); box.insertBefore(el, next || null); };
  const empty = () => {
    const own = notes.childElementCount > 0;
    noNotes.hidden = own;
    noWhy.hidden = !started || wait.isConnected || why.childElementCount > 0 || ask.childElementCount > 0;
    noWhy.textContent = t(own ? "why.see_note" : "why.none");
  };
  const fill = (id, f) => {
    for (const box of [why, notes]) [...box.children].find((c) => c.dataset.id === id)?.remove();
    if (!f) return;
    const guessAsked = qs.some((q) => q.object === id && q.guess);
    const rs = (f.reasons || []).filter((r) => !(r.source === "ai_guess" && guessAsked));
    if (rs.length) place(why, block(f, rs.map((r) => reasonBlock(app, id, r, () => refresh(id)))), id);
    if (f.notes?.length) place(notes, block(f, f.notes.map((n) => noteEditor(app, id, n, () => refresh(id)))), id);
    else if (app.drafts.has(`n:${id}`)) place(notes, block(f, noteEditor(app, id, null, () => refresh(id), { onclose: () => fill(id, f) })), id);
    empty();
  };
  const refresh = (id) => app.full(id).then((f) => { if (!gone) { app.hold(() => { drawAsk(); fill(id, f); }); } }).catch(() => {});
  const start = () => {
    if (started) return; started = true;
    app.hold(() => objs.forEach((o) => { const f = app.peek(o.id); if (f) fill(o.id, f); }));
    loadMany(app, objs.map((o) => o.id), (id, f) => app.hold(() => fill(id, f)), () => gone).then(() => { if (!gone) { wait.remove(); empty(); } });
  };

  const pic = flowView(app, named(app, ch.flow), (n) => opener(app, n.id));
  const files = objs.some((o) => o.source?.type === "yaml" || o.source?.file);
  const fs = book.findings.filter((f) => !f.ignored && ids.has(f.object));
  const limits = (ch.limits || []).map((l) => l.replace(/^(Hier endet die Sicht|The view ends here):\s*/, ""));
  const root = h("article", { class: `page c-${colorOf(ch.color)}` },
    h("header", { class: "chead" }, vignette(ch.color, "big", ch.nth), h("div", {}, h("h1", {}, ch.title),
      ch.areas.length > 0 && h("p", { class: "chips" }, ch.areas.map((id) => { const a = book.areas.find((x) => x.id === id); return a && app.link(`/hausbuch/rooms/${encodeURIComponent(id)}`, { class: "chip" }, a.name); })),
      h("div", { class: "row" }, button(t("ch.edit"), () => editDialog(app, ch), "quiet", "pen"), objs.length > 0 && button(t("ch.move"), () => moveDialog(app, ch), "quiet", "move")))),
    pageNav(app, () => root, ["what", "use", "flow", "where", "why", "limits", "notes"]),
    section(app, "what", prose(app, ch.summary, "lead") || h("p", { class: "none" }, t("home.no_summary")), fs.length > 0 && h("details", { class: "quietbox", open: app.ui.open.has(`f:${ch.id}`), ontoggle: (e) => app.ui.open[e.target.open ? "add" : "delete"](`f:${ch.id}`) }, h("summary", {}, t("f.n", { n: fs.length })), chunked(app, fs, (f) => finding(app, f), { size: 10, cls: "stack" }))),
    section(app, "use", useList),
    section(app, "flow", pic || h("p", { class: "none" }, t("flow.none")), logic.length > 0 && [h("h3", { class: "sub3" }, t("flow.steps")), chunked(app, logic, stepBox, { size: 12, cls: "objs" })]),
    section(app, "where", chunked(app, objs, (o) => whereRow(app, o), { size: 15, tag: "ul", cls: "where" }), files && h("p", { class: "none" }, icon("info"), t("src.yaml_hint"))),
    section(app, "why", why, wait, noWhy, ask),
    section(app, "limits", limits.length ? [h("p", {}, t("limits.lead")), h("ul", { class: "limits" }, limits.map((l) => h("li", {}, l)))] : h("p", { class: "none" }, t("limits.none"))),
    section(app, "notes", notes, noNotes, picker));
  const early = objs.some((o) => app.peek(o.id) || app.drafts.keys().some((k) => k === `n:${o.id}` || k.startsWith(`r:${o.id}:`)));
  if (early) queueMicrotask(() => { if (!gone) start(); }); else app.observe(why.parentElement, start, "1200px");
  return root;
}

/** Aufklappbar unter KI-Texten: die Angaben aus der Konfiguration, auf die sich der Text stützt. */
function proof(app, text, facts) {
  const list = text.origin === "ai" ? (text.facts || []).filter((id) => typeof facts?.[id] === "string").map((id) => facts[id]) : [];
  return list.length > 0 && h("details", { class: "quietbox proof" }, h("summary", {}, app.t("obj.proof", { n: list.length })), h("ul", { class: "limits" }, list.map((x) => h("li", {}, x))));
}

// ---- Integration oder App
function part(app, o) {
  const { t, book } = app;
  const isApp = o.kind === "app";
  let gone = false;
  app.onclean(() => { gone = true; });
  const row = (isApp ? book.apps : book.integrations)?.find((i) => i.id === o.id) || {};
  const body = h("div", {}, h("p", { class: "none" }, t("loading"))), nav = h("div", {});
  const root = h("article", { class: "page c-system" },
    h("header", { class: "chead small" }, vignette("system"), h("div", {}, h("p", { class: "crumb" }, app.link("/hausbuch/parts", {}, t("pt.title")), ", ", t(`k.${o.kind}`)),
      h("h1", {}, o.name, row.trouble > 0 && h("span", { class: "tag bad" }, t("pt.trouble")), o.disabled && h("span", { class: "tag" }, t("pt.off")), row.running === false && h("span", { class: "tag" }, t("pt.stopped"))),
      h("div", { class: "row" }, o.link && app.link(o.link, { class: "btn main" }, icon("out"), t("src.open"))))),
    nav, body);
  // Verborgenes nennt Feld und Fundort und führt dorthin.
  const hidden = (s, at) => [h("span", { class: "none" }, t("pt.hidden")), at?.link && [h("small", { class: "at" }, at.file ? t("pt.at", { f: s.name, file: at.file }) : t("pt.atapp", { f: s.name })), app.link(at.link, { class: "at", "aria-label": `${s.label}: ${t("pt.goto")}` }, t("pt.goto"))]];
  const settings = (list, at) => list?.length > 0 && h("dl", { class: "inputs" }, list.map((s) => [h("dt", {}, s.label), h("dd", {}, s.value === null ? hidden(s, at) : s.value)]));
  const secret = (list) => list?.some((s) => s.value === null);
  const more = (total, list) => total > list.length && h("p", { class: "none" }, t("pt.more", { n: total - list.length }));
  const entity = (id) => { const name = app.hass.states?.[id]?.attributes?.friendly_name || nameOf(app, id); return h("li", {}, book.objects[id] ? ref(app, id) : h("button", { type: "button", class: "aslink", onclick: () => app.info(id) }, name)); };
  const web = (url) => /^https?:\/\//.test(url || "") && h("a", { href: url, target: "_blank", rel: "noreferrer noopener" }, t("pt.docs"));
  const fill = (f) => {
    const a = f.about || {};
    const setups = a.setups || [], yaml = (a.yaml || []).filter((y) => y.file), provides = a.provides || [];
    const hasSettings = setups.length || a.settings?.length || yaml.length;
    const users = chunked(app, a.used_by || [], (id) => h("li", {}, ref(app, id), " ", h("small", {}, t(`k.${kindOf(app, id)}`))), { size: 30, tag: "ul", cls: "limits" });
    const keys = ["what", "setup", !isApp && "gives", "used", a.actions?.length > 0 && "actions", "link", "why", "notes"].filter(Boolean);
    nav.replaceChildren(pageNav(app, () => root, keys));
    const rs = f.reasons || [];
    body.replaceChildren(...[
      section(app, "what", h("p", { class: "prose lead" }, f.summary), isApp && h("p", { class: "none" }, icon("info"), t("pt.appgives"))),
      section(app, "setup", setups.map((s) => h("div", { class: "setup" }, h("h3", {}, s.title || o.name, h("span", { class: `tag ${["loaded", "disabled"].includes(s.state) ? "" : "bad"}` }, s.state_text)), settings(s.settings, s),
        s.parts?.length > 0 && h("details", { class: "quietbox" }, h("summary", {}, s.parts.map((p) => p.title).slice(0, 4).join(", "), s.parts.length > 4 && " …"), s.parts.map((p) => h("div", {}, h("h4", {}, p.title), settings(p.settings, s)))),
        s.link && (secret(s.settings) || s.parts?.some((p) => secret(p.settings))) && h("p", { class: "none" }, t("pt.store", { file: s.file, entry: s.entry }), " ", t(s.reconfigure ? "pt.re" : "pt.nore")))),
      settings(a.settings, { link: a.config_link }), secret(a.settings) && h("p", { class: "none" }, t("pt.storeapp")), yaml.length > 0 && [h("h3", {}, t("pt.yaml")), h("ul", { class: "limits" }, yaml.map((y) => h("li", {}, h("code", {}, `${y.file}${y.line ? `:${y.line}` : ""}`), " ", Object.entries(y.items || {}).map(([k, n]) => `${k}: ${n}`).join(", "))))],
      a.ports?.length > 0 && [h("h3", {}, t("pt.ports")), h("ul", { class: "limits" }, a.ports.map((p) => h("li", {}, t("pt.port", { p: String(p.host) }), p.text && `: ${p.text}`)))],
      a.rights?.length > 0 && [h("h3", {}, t("pt.rights")), h("p", {}, a.rights.join(", "))],
      !hasSettings && h("p", { class: "none" }, t("pt.nosettings"))),
      !isApp && section(app, "gives", a.controls?.length > 0 && [h("h3", {}, t("pt.controls")), chunked(app, a.controls, entity, { size: 20, tag: "ul", cls: "limits" }), more(a.controls_total, a.controls)],
        provides.length > 0 && [!a.controls?.length && h("p", {}, t("pt.reads")), h("h3", {}, t("pt.kinds")), h("p", {}, provides.map((p) => `${p.name}: ${p.count}`).join(", "))],
        a.switched_off > 0 && h("p", { class: "none" }, t("pt.offn", { n: a.switched_off })),
        a.devices?.length > 0 && [h("h3", {}, t("pt.devices")), chunked(app, a.devices, (d) => h("li", {}, app.link(`/config/devices/device/${encodeURIComponent(d.id)}`, {}, d.name), d.model && d.model !== d.name && [" ", h("small", {}, d.model)]), { size: 20, tag: "ul", cls: "limits" }), more(a.devices_total, a.devices)],
        !provides.length && !a.devices?.length && h("p", { class: "none" }, t("pt.nogives"))),
      section(app, "used", a.used_by?.length ? [users, more(a.used_total, a.used_by)] : h("p", { class: "none" }, t(isApp ? "pt.nouse_app" : "pt.nouse")),
        a.related?.length > 0 && [h("h3", {}, t("pt.related")), h("p", {}, a.related.map((id, i) => [i > 0 && ", ", ref(app, id)])), h("p", { class: "none" }, t("pt.related_t"))]),
      a.actions?.length > 0 && section(app, "actions", chunked(app, a.actions, (x) => h("li", {}, h("strong", {}, x.name), " ", h("code", {}, x.id), x.text && h("p", {}, x.text)), { size: 12, tag: "ul", cls: "results" })),
      section(app, "link", h("p", { class: "facts" }, h("code", {}, a.domain || a.slug), a.version && h("span", {}, t("pt.version", { v: a.version })), a.custom && h("span", {}, t("pt.custom"))), web(a.docs)),
      section(app, "why", rs.map((r) => reasonBlock(app, o.id, r, load)), !rs.length && [h("p", { class: "none" }, t("why.none")), reasonEditor(app, o.id, null, load)]),
      section(app, "notes", f.notes?.length ? f.notes.map((n) => noteEditor(app, o.id, n, load)) : noteEditor(app, o.id, null, load)),
    ].filter(Boolean));
  };
  const old = app.peek(o.id);
  if (old) fill(old);
  const load = () => app.full(o.id).then((f) => { if (!gone) app.hold(() => fill(f)); }).catch(() => { if (!gone && !old) body.replaceChildren(h("p", { class: "none" }, t("err.load"), " ", button(t("retry"), load))); });
  load();
  return root;
}

// ---- Einzelnes Teil
export function object(app, o) {
  if (o.kind === "integration" || o.kind === "app") return part(app, o);
  const { t, book } = app;
  let gone = false;
  app.onclean(() => { gone = true; });
  const chapters = o.chapters.map((c) => app.byChapter.get(c)).filter(Boolean);
  const color = colorOf(chapters[0]?.color);
  const area = book.areas.find((a) => a.id === o.area);
  const body = h("div", {}, h("p", { class: "none" }, t("loading")));
  const nav = h("div", {});
  const root = h("article", { class: `page c-${color}` },
    h("header", { class: "chead small" }, vignette(color, "", chapters[0]?.nth), h("div", {}, h("p", { class: "crumb" }, t(`k.${kindOf(app, o.id)}`), chapters.length > 0 && [", ", t("obj.in_chapter"), " ", chapters.map((c, i) => [i > 0 && ", ", app.link(chPath(c.id), {}, c.title)])]), h("h1", {}, o.name, " ", stateTag(app, o)),
      h("p", { class: "facts" }, [area && app.link(`/hausbuch/rooms/${encodeURIComponent(area.id)}`, {}, area.name), ["automation", "script"].includes(o.kind) && h("span", {}, o.last_triggered ? t("obj.last", { date: t.date(o.last_triggered) }) : t("obj.never"))]),
      h("div", { class: "row" }, o.link && app.link(o.link, { class: "btn main" }, icon("out"), t("src.open")), app.hass.states?.[o.id] && button(t("obj.state"), () => app.info(o.id)), chapters[0] && button(t("ch.move"), () => moveDialog(app, chapters[0], o.id), "quiet", "move")))),
    nav, body);

  const fill = (f) => {
    const links = (list) => {
      const by = new Map(list.map(([dir, e]) => { const id = dir === "out" ? e.to : e.from; return [`${id}\n${dir}${e.type}`, [dir, id, e]]; }));
      return chunked(app, [...by.values()], ([dir, id, e]) => h("li", {}, h("span", { class: "etype" }, t(`${dir}.${e.type}`)), ref(app, id), h("small", {}, t(`k.${kindOf(app, id)}`), e.certainty === "dynamic" && `, ${t("e.dynamic")}`, e.disabled && `, ${t("step.off")}`, e.idle && `, ${t("e.idle")}`)), { size: 20, tag: "ul", cls: "links" });
    };
    const READS = ["triggers", "checks", "reads", "shows"];
    const into = f.edges_in || [], out = f.edges_out || [];
    const causes = [...out.filter((e) => READS.includes(e.type)).map((e) => ["out", e]), ...into.filter((e) => !READS.includes(e.type)).map((e) => ["in", e])];
    const effects = [...out.filter((e) => !READS.includes(e.type)).map((e) => ["out", e]), ...into.filter((e) => READS.includes(e.type)).map((e) => ["in", e])];
    // Auslöser stehen als Kante „von der Automation zum Auslöser“; im Bild sollen sie von links kommen.
    const near = around(app, o, [...into, ...out], READS, f.steps);
    const open = (n) => (near.groups.has(n.id) ? () => app.dialog(t("flow.members"), () => h("ul", { class: "form plain" }, near.groups.get(n.id).map((id) => h("li", {}, ref(app, id))))) : n.id === o.id || n.id.startsWith("step:") ? null : opener(app, n.id));
    const pic = near.edges.length > 1 ? flowView(app, near, open) : null;
    const texts = (f.texts || []).filter((x) => x.text);
    const fs = (f.findings || []).map((id) => book.findings.find((x) => x.id === id)).filter((x) => x && !x.ignored);
    const qs = h("div", { class: "stack" });
    const drawQ = () => qs.replaceChildren(...book.questions.filter((q) => q.object === o.id).map((q) => question(app, q, () => app.render())));
    drawQ();
    const guessAsked = book.questions.some((q) => q.object === o.id && q.guess);
    const rs = (f.reasons || []).filter((r) => !(r.source === "ai_guess" && guessAsked));
    const s = source(app, f);
    const hasSteps = f.steps?.length > 0;
    nav.replaceChildren(pageNav(app, () => root, ["what", "flow", "where", "why", "notes"]));
    body.replaceChildren(
      section(app, "what", f.description && h("p", { class: "prose lead" }, f.description, " ", origin(app, "ha_description")), texts.length ? texts.map((x) => h("div", {}, prose(app, x, f.description ? "" : "lead"), proof(app, x, f.facts))) : f.summary ? prose(app, { text: f.summary, origin: "rule" }, f.description ? "" : "lead") : !f.description && h("p", { class: "none" }, t("home.no_summary")),
        fs.length > 0 && h("div", { class: "stack" }, fs.map((x) => finding(app, x, true)))),
      section(app, "flow", pic, hasSteps && steps(app, f.steps), f.mode_text && h("p", { class: "none" }, icon("info"), f.mode_text), !pic && !hasSteps && h("p", { class: "none" }, t("step.none")),
        (causes.length || effects.length) > 0 && h("div", { class: "two" }, causes.length > 0 && h("div", {}, h("h3", {}, t("obj.in")), links(causes)), effects.length > 0 && h("div", {}, h("h3", {}, t("obj.out")), links(effects)))),
      section(app, "where", h("p", {}, s.label, s.spot.map((x) => [" ", h("code", {}, x)])), h("p", { class: "facts" }, h("code", {}, o.id), f.mode && !f.mode_text && h("span", {}, t("obj.mode", { mode: f.mode }))), f.source?.type === "yaml" && h("p", { class: "none" }, icon("info"), t("src.yaml_hint")),
        Object.keys(f.blueprint_inputs || {}).length > 0 && [h("h3", {}, t("obj.inputs")), h("dl", { class: "inputs" }, Object.entries(f.blueprint_inputs).map(([k, v]) => [h("dt", {}, k), h("dd", {}, typeof v === "string" && (app.book.objects[v] || app.hass.states?.[v]) ? ref(app, v) : typeof v === "object" ? h("code", {}, JSON.stringify(v)) : String(v))]))],
        f.dynamic?.length > 0 && h("p", { class: "none" }, icon("info"), h("span", {}, t("obj.dynamic"), " ", f.dynamic.map((x, i) => [i > 0 && ", ", h("code", {}, x)]))),
        f.yaml && h("details", { class: "quietbox" }, h("summary", {}, t("obj.yaml")), h("p", { class: "none" }, t("obj.yaml_t")), h("pre", {}, f.yaml))),
      section(app, "why", rs.map((r) => reasonBlock(app, o.id, r, again)), qs,
        !rs.length && !qs.childElementCount && h("p", { class: "none" }, t(f.notes?.length ? "why.see_note" : "why.none")),
        LOGIC.has(o.kind) && (app.drafts.has(`r:${o.id}:`) || (!rs.some((r) => r.editable) && !qs.childElementCount)) && reasonEditor(app, o.id, null, again)),
      section(app, "notes", f.notes?.length ? f.notes.map((n) => noteEditor(app, o.id, n, again)) : noteEditor(app, o.id, null, again)));
  };
  const again = () => load();
  const old = app.peek(o.id);
  if (old) fill(old);
  const load = () => app.full(o.id).then((f) => { if (!gone && (body.dataset.old || JSON.stringify(f) !== JSON.stringify(old))) app.hold(() => fill(f)); body.dataset.old = "1"; }).catch(() => { if (!gone && !old) body.replaceChildren(h("p", { class: "none" }, t("err.load"), " ", button(t("retry"), load))); });
  load();
  return root;
}
