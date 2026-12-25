// Übersicht, Räume, Nachschlagen, Befunde, Änderungen, Fragen, Suche und die Ansichten für leere oder gestörte Zustände.
const Q = new URL(import.meta.url).search;
const { h, icon, mdi, chunked, colorOf, debounce, LOGIC } = await import(`./base.js${Q}`);
const { picture, vignette, houseMap, building } = await import(`./house.js${Q}`);
const { origin, prose, button, sure, question, finding, change, ref, nameOf, kindOf, chPath, objPath } = await import(`./common.js${Q}`);

export const phase = (app) => { const p = app.status?.phase; return app.t(p && app.t.has(`phase.${p}`) ? `phase.${p}` : "phase.other"); };
const head = (title, lead, ...more) => h("div", { class: "phead" }, h("h1", {}, title), lead && h("p", {}, lead), ...more);

// ---- Zustände ohne Buch
const stage = (...kids) => h("section", { class: "stage" }, ...kids);
export const message = (app, ic, title, text, ...more) => h("section", { class: "message" }, icon(ic), h("h1", {}, title), h("p", {}, text), h("div", { class: "row" }, ...more));

export const loading = (app) => stage(picture(app, "ghost"), h("p", { role: "status" }, app.t("loading")));

export function fault(app) {
  const { t } = app;
  return message(app, "warn", t("conn.title"), t("conn.text"), app.link("/config/integrations/integration/hausbuch", { class: "btn main" }, t("conn.open")), app.link("/config/logs", { class: "btn" }, t("error.logs")));
}

const errorBox = (app) => app.status.last_error && h("details", { class: "errbox" }, h("summary", {}, app.t("error.detail")), h("pre", {}, String(app.status.last_error)));

export function firstRun(app) {
  const { t, status } = app;
  if (status.running) return stage(...building(app, () => phase(app)), h("h1", {}, t("first.title")), h("p", {}, t("first.text")), button(t("run.cancel"), () => app.cancel(), "quiet", "stop"));
  const stopped = status.last_error === "cancelled";
  const bad = !stopped && status.last_error, full = bad === "save_failed";
  return stage(picture(app, bad ? "ghost" : "", t("home.house_plain")), h("h1", {}, t(bad ? "error.title" : stopped ? "error.stopped1" : "empty.title")), h("p", {}, t(full ? "save.failed_t" : bad ? "error.text" : stopped ? "error.stopped1t" : "empty.text")),
    h("div", { class: "row" }, button(t(bad ? "retry" : "run.start"), () => askRun(app), "main"), bad && app.link("/config/logs", { class: "btn" }, t("error.logs"))), bad && errorBox(app));
}

export const gone = (app) => message(app, "ask", app.t("404.title"), app.t("404.text"), app.link("/hausbuch", { class: "btn main" }, app.t("nav.home")), app.link("/hausbuch/changes", { class: "btn" }, app.t("nav.changes")));

/** Was mit Namen geschieht, bevor Texte an die KI gehen, und wann sie von selbst benutzt wird. */
const aiLevel = (app) => app.t(app.status.ai?.level === "owner" ? "ai.level_owner" : app.status.ai?.level === "public" ? "ai.level_public" : "ai.privacy");
const aiMonthly = (app) => { const { ai, next_run: next } = app.status; return ai?.enabled && ai.monthly !== false ? app.t(next ? "ai.monthly_at" : "ai.monthly", { date: app.t.date(next) }) : ""; };

/** Lauf starten. Ist eine KI eingerichtet, wird vorher gezeigt, was sie zu tun bekäme. */
export async function askRun(app) {
  const { t, status } = app;
  if (!status.ai?.enabled || !status.ai.available) { app.run(); return; }
  const est = await app.ws("ai_estimate").catch(() => null);
  app.dialog(t("run.again"), (shut) => {
    const ai = h("input", { type: "checkbox", checked: true });
    const cost = est && (est.calls ? t("run.ai_t", { calls: est.calls, tokens: est.tokens_estimate ?? 0 }) : t("run.ai_none"));
    return h("form", { class: "form", onsubmit: (e) => { e.preventDefault(); shut(); app.run(ai.checked); } }, h("p", {}, t("run.dialog")),
      h("label", { class: "choice" }, ai, h("span", {}, t("run.ai"), cost && h("small", {}, cost), h("small", { class: "privacy" }, aiLevel(app)))),
      aiMonthly(app) && h("p", { class: "none" }, icon("info"), h("span", {}, aiMonthly(app), " ", app.link("/config/integrations/integration/hausbuch", {}, t("ai.settings")))),
      h("div", { class: "row" }, h("button", { class: "btn main", type: "submit" }, t("run.again")), button(t("cancel"), shut, "quiet")));
  });
}

// ---- Übersicht
function tile(app, c) {
  const { t } = app;
  return app.link(chPath(c.id), { class: `tile c-${colorOf(c.color)}`, "data-c": colorOf(c.color) }, vignette(c.color, "", c.nth),
    h("div", {}, h("h3", {}, c.title), h("p", {}, c.summary?.text || t("home.no_summary")),
      h("div", { class: "foot" }, h("span", {}, t("parts", { n: c.objects.length })), c.open_questions > 0 && h("span", { class: "oq" }, icon("ask"), t("open_q", { n: c.open_questions })))));
}

function howto(app) {
  const { t } = app;
  app.dialog(t("home.how"), () => h("div", { class: "howto" }, [1, 2, 3].map((n) => h("section", {}, h("h3", {}, t(`how.${n}`)), h("p", {}, t(`how.${n}t`)))),
    h("dl", {}, ["rule", "owner", "ai", "ai_guess"].map((o) => [h("dt", {}, origin(app, o)), h("dd", {}, t(`origin.${o}_t`))])),
    h("section", {}, h("h3", {}, t("how.words")), h("dl", {}, [1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => [h("dt", {}, t(`how.w${n}`)), h("dd", {}, t(`how.w${n}t`))])))));
}

/** So viele Fragen zeigt die Übersicht. Eine lange Liste schreckt ab, die Reihenfolge steht schon fest. */
const FIRST = 5;

function questionDeck(app) {
  const { t } = app;
  const box = h("div", { class: "deck" });
  const show = (focus) => {
    const every = app.book.questions, qs = every.slice(0, FIRST);
    if (!qs.length) { box.replaceChildren(h("p", { class: "none" }, icon("check"), t("q.none"), app.book.closed_questions?.length > 0 && app.link("/hausbuch/questions", {}, t("q.closed_n", { n: app.book.closed_questions.length })))); return; }
    app.ui.q = ((app.ui.q || 0) + qs.length) % qs.length;
    const nav = (d, ic, label) => h("button", { class: "round", type: "button", "aria-label": t(label), "data-k": label, onclick: () => { app.ui.q += d; show(label); } }, icon(ic));
    box.replaceChildren(question(app, qs[app.ui.q], show),
      h("div", { class: "row pager" }, qs.length > 1 && [nav(-1, "back", "q.prev"), h("span", {}, t("q.count", { at: app.ui.q + 1, n: qs.length })), nav(1, "right", "q.next")], every.length > 1 && app.link("/hausbuch/questions", {}, t("home.see_n", { n: every.length }))));
    if (typeof focus === "string") box.querySelector(`[data-k="${focus}"]`)?.focus();
  };
  show();
  return box;
}

function coverage(app) {
  const { t, book, status } = app;
  const m = book.meta;
  const bad = book.coverage.filter((c) => c.status !== "ok");
  const row = (c) => h("li", { class: `cv-${c.status === "ok" ? "ok" : c.status === "missing" ? "missing" : "partial"}` }, icon(c.status === "ok" ? "check" : c.status === "missing" ? "close" : "info"), h("div", {}, h("b", {}, c.source), c.count > 0 && h("span", { class: "cnt" }, c.count.toLocaleString(t.lang)), h("small", {}, t(`cov.${c.status === "ok" ? "ok" : c.status === "missing" ? "missing" : "partial"}`), c.detail && `: ${c.detail}`)));
  const good = book.coverage.filter((c) => c.status === "ok");
  const ai = status.ai || {};
  return h("section", { class: "cover", id: "coverage" }, h("h2", {}, t("cov.title")), h("p", {}, t("cov.when", { date: t.date(m.created), v: m.ha_version, own: m.version || "?", s: Math.max(.1, Math.round((m.duration_ms || 0) / 100) / 10) }), status.next_run && ` ${t("cov.next", { date: t.date(status.next_run) })}`),
    bad.length ? h("ul", { class: "cv" }, bad.map(row)) : h("p", { class: "none" }, icon("check"), t("cov.all_ok")),
    good.length > 0 && h("details", {}, h("summary", {}, `${t("cov.full")} (${good.length})`), h("ul", { class: "cv" }, good.map(row))),
    h("p", { class: "ai" }, icon("spark"), h("span", {}, t(!ai.enabled ? "ai.off" : ai.available ? "ai.on" : "ai.gone"), ai.enabled ? [" ", aiLevel(app), " ", aiMonthly(app)] : [" ", t("ai.before"), " ", t("ai.privacy"), " ", t("ai.monthly_if")], " ", app.link("/config/integrations/integration/hausbuch", {}, t("ai.settings")))));
}

function home(app) {
  const { t, book, status } = app;
  const m = book.meta, n = m.counts || {};
  const tiles = h("div", { class: "tiles" });
  const h2 = h("h2", { id: "topics", tabindex: "-1" });
  const reset = button(t("home.show_all"), () => { app.ui.color = null; fill(); h2.focus({ preventScroll: true }); }, "quiet", "close");
  const fill = () => {
    const c = app.ui.color;
    const list = book.chapters.filter((x) => !c || colorOf(x.color) === c);
    if (c && !list.length) { app.ui.color = null; fill(); return; }
    h2.textContent = c ? t("home.topics_of", { name: t(`col.${c}`) }) : t("home.topics");
    reset.hidden = !c;
    tiles.replaceChildren(...list.map((x) => tile(app, x)));
    if (!list.length) tiles.append(h("p", { class: "none" }, t("home.no_chapters")));
  };
  fill();
  const pick = (c) => { app.ui.color = c; fill(); h2.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion:reduce)").matches ? "auto" : "smooth" }); h2.focus({ preventScroll: true }); };
  const fs = book.findings.filter((f) => !f.ignored).sort((a, b) => rankSev(a) - rankSev(b) || effect(a) - effect(b));
  const partial = book.coverage.filter((c) => c.status !== "ok").length;
  const full = status.save_failed || status.last_error === "save_failed";
  const err = full ? null : status.last_error, quit = err === "cancelled" || err === "ai_cancelled", soft = quit || String(err).startsWith("ai:");
  const notice = err ? h("div", { class: `notice${soft ? "" : " bad"}` }, icon(soft ? "info" : "warn"), h("div", {}, t(err === "cancelled" ? "error.stopped" : err === "ai_cancelled" ? "error.ai_stopped" : soft ? "error.ai" : "error.old", { date: t.date(m.created) }), !quit && errorBox(app)), button(t("retry"), () => askRun(app)))
    : !m.complete && h("div", { class: "notice" }, icon("info"), h("div", {}, h("b", {}, t("cov.incomplete")), h("p", {}, t("cov.incomplete_t", { n: Math.max(1, partial) }))), button(t("cov.see"), () => { const el = page.querySelector("#coverage"); el.scrollIntoView(); }));
  const missing = (book.emergency?.own || []).filter((x) => !x.text).length;
  const page = h("div", { class: "home" }, full && h("div", { class: "notice bad", role: "alert" }, icon("warn"), h("div", {}, h("b", {}, t("save.failed")), h("p", {}, t("save.failed_t"))), app.link("/config/logs", { class: "btn" }, t("error.logs"))),
    status.backups?.length > 0 && h("div", { class: "notice" }, icon("info"), h("div", {}, h("b", {}, t("save.backup")), h("p", {}, t("save.backup_t")), status.backups.map((x) => h("p", {}, h("code", {}, x))))),
    notice,
    book.orphans?.length > 0 && h("div", { class: "notice" }, icon("info"), h("div", {}, h("b", {}, t("own.orphans_n", { n: book.orphans.length })), h("p", {}, t("own.orphans_t"))), app.link("/hausbuch/texts", { class: "btn" }, t("own.see"))),
    missing > 0 && h("div", { class: "notice" }, icon("info"), h("div", {}, h("b", {}, t("em.todo", { n: missing })), h("p", {}, t("em.todo_t"))), app.link("/hausbuch/emergency", { class: "btn" }, t("em.fill"))),
    h("section", { class: "hero" }, h("div", { class: "intro" }, h("h1", {}, m.location ? t("home.title", { name: m.location }) : t("home.title0")),
      book.overview?.text ? prose(app, book.overview, "lead") : h("p", { class: "prose lead" }, t("home.lead")),
      h("p", { class: "facts" }, t(book.overview?.text ? "home.asof" : "home.counts", { logic: (n.automation || 0) + (n.script || 0), areas: n.area || 0, devices: n.device || 0, date: t.date(m.created) })),
      h("div", { class: "row" }, button(t("home.how"), () => howto(app), "main"), app.link("/hausbuch/print", { class: "btn" }, icon("print"), t("p.title")))),
    houseMap(app, book.chapters, pick)),
    h("div", { class: "h2row" }, h2, reset), tiles,
    h("div", { class: "cols" },
      h("section", {}, h("h2", {}, t("nav.questions")), book.questions.length > 0 && h("p", { class: "sub" }, t("q.lead"), book.questions.length > FIRST && ` ${t("home.five")}`), questionDeck(app)),
      h("div", {},
        h("section", {}, h("div", { class: "h2row" }, h("h2", {}, t("nav.changes")), book.changes.length > 4 && app.link("/hausbuch/changes", {}, t("home.see_all"))),
          book.changes.length ? h("div", { class: "brief" }, book.changes.slice(0, 4).map((c) => change(app, c, true))) : noChanges(app)),
        h("section", {}, h("div", { class: "h2row" }, h("h2", {}, t("nav.findings")), fs.length > 3 && app.link("/hausbuch/findings", {}, `${t("home.see_all")} (${fs.length})`)),
          fs.length ? h("ul", { class: "brief" }, fs.slice(0, 3).map((f) => h("li", { class: `s-${f.severity}` }, icon(f.severity === "warning" ? "warn" : "info", "sev"), app.link("/hausbuch/findings", {}, f.title)))) : h("p", { class: "none" }, icon("check"), t("f.none"))))),
    coverage(app));
  return page;
}
const noChanges = (app) => { const first = app.book.meta.first_run ?? !app.book.meta.compared_to; return h("p", { class: "none" }, icon(first ? "info" : "check"), app.t(first ? "c.first" : "c.none")); };
/** Befunde nach ihrer Folge: 0 geht gerade nicht, 1 könnte Ärger machen, 2 könnte aufgeräumt werden. */
const EFFECT = { app_down: 0, source_down: 0, unavailable: 0, broken: 0, missing_entity: 0, disabled_target: 0, no_message: 0, unknown_hub: 0, disabled: 2, never: 2, unused_helper: 2, no_effect: 2 };
const effect = (f) => { const n = EFFECT[f.rule] ?? 1; return n === 0 && f.severity === "info" ? 2 : n; };
const rankSev = (f) => ({ warning: 0, hint: 1 })[f.severity] ?? 2;

// ---- Räume
/** „3 × Licht, 2 × Abdeckung, 9 weitere“: KNX und andere hängen alles an ein einziges Gerät. */
function things(app, a) {
  const { t } = app;
  const all = Object.entries(a.entities || {}), first = all.filter(([d]) => !["sensor", "binary_sensor", "number", "select", "button"].includes(d)).slice(0, 4);
  const rest = all.reduce((n, [, c]) => n + c, 0) - first.reduce((n, [, c]) => n + c, 0);
  return [...first.map(([d, n]) => `${n} × ${app.hass.localize?.(`component.${d}.entity_component._.name`) || (t.has(`dm.${d}`) ? t(`dm.${d}`) : d)}`), rest > 0 && app.t(first.length ? "r.rest" : "r.values", { n: rest })].filter(Boolean).join(", ");
}
function rooms(app, id) {
  const { t, book } = app;
  if (!book.areas.length) return h("div", {}, head(t("nav.rooms")), h("p", { class: "none" }, t("r.none")));
  const floors = new Map();
  book.areas.forEach((a) => { const f = a.floor || ""; floors.set(f, [...(floors.get(f) || []), a]); });
  const room = (a) => {
    const logic = a.objects.filter((o) => LOGIC.has(kindOf(app, o)));
    const also = (a.also || []).filter((x) => LOGIC.has(kindOf(app, x.id)));
    const topics = book.chapters.filter((c) => c.areas.includes(a.id));
    const d = h("details", { class: "room", open: a.id === id || app.ui.open.has(`r:${a.id}`), ontoggle: (e) => { app.ui.open[e.target.open ? "add" : "delete"](`r:${a.id}`); if (e.target.open && !body.childNodes.length) fill(); } },
      h("summary", {}, h("span", { class: "ricon" }, mdi(a.icon) || icon("screen")), h("span", { class: "rname" }, h("b", {}, a.name), h("small", {}, [t("r.logic", { n: logic.length }), also.length > 0 && t("r.also_n", { n: also.length }), (a.devices > 0 || !a.entities) && t("r.devices", { n: a.devices || 0 }), things(app, a)].filter(Boolean).join(", "))), icon("down", "chev")));
    const body = h("div", { class: "rbody" });
    const fill = () => body.append(topics.length ? h("p", { class: "chips" }, topics.map((c) => app.link(chPath(c.id), { class: `chip c-${colorOf(c.color)}` }, c.title))) : "",
      logic.length && also.length ? h("h3", {}, t("r.own")) : "",
      logic.length ? h("ul", { class: "plain" }, logic.map((o) => h("li", {}, ref(app, o), book.objects[o].summary && h("p", {}, book.objects[o].summary)))) : h("p", { class: "none" }, t("r.nothing")),
      also.length ? h("div", { class: "also" }, h("h3", {}, t("r.also")), h("p", { class: "none" }, t("r.also_t")), h("ul", { class: "plain" }, also.map((x) => h("li", {}, ref(app, x.id), h("small", {}, ` ${t("r.via")} `, x.via.map((v, i) => [i > 0 && ", ", ref(app, v)])))))) : "",
      h("div", { class: "row" }, app.link(`/hausbuch/lookup/${encodeURIComponent(a.id)}`, { class: "btn" }, t("r.entities")), app.link(a.link, { class: "btn quiet" }, icon("out"), t("src.open"))));
    if (d.open) fill();
    d.append(body);
    if (a.id === id) queueMicrotask(() => d.scrollIntoView({ block: "start" }));
    return d;
  };
  return h("div", {}, head(t("nav.rooms"), t("r.lead")), [...floors].map(([f, as]) => h("section", { class: "floor" }, h("h2", {}, f || (floors.size > 1 ? t("r.nofloor") : "")), h("div", { class: "roomgrid" }, as.map(room)))));
}

// ---- Automationen, Skripte und Szenen, Helfer
function listing(app, page) {
  const { t, book } = app;
  const kinds = { automations: ["automation"], scripts: ["script", "scene"], helpers: ["helper"] }[page], helper = page === "helpers";
  const st = ((app.ui.lists ??= {})[page] ??= { q: "", group: helper ? "kind" : "topic", show: "" });
  const all = Object.values(book.objects).filter((o) => kinds.includes(o.kind)).sort((a, b) => a.name.localeCompare(b.name, t.lang, { numeric: true }));
  const found = new Set(book.findings.filter((f) => !f.ignored).map((f) => f.object));
  const topic = new Map(book.chapters.map((c) => [c.id, c])), room = new Map(book.areas.map((a) => [a.id, a.name]));
  const place = (o) => (o.source?.type === "yaml" ? o.source.file : null);
  const word = (o) => (helper ? (t.has(`hk.${o.section}`) && t(`hk.${o.section}`)) || app.hass.localize?.(`component.${o.section}.title`) || book.sections?.[o.section] || o.id.split(".")[0] : t(`k.${o.kind}`));
  const group = { topic: (o) => topic.get(o.chapters?.[0])?.title || t("li.notopic"), room: (o) => room.get(o.area) || t("li.noroom"), file: (o) => place(o) || t("li.ui"), kind: word, name: (o) => (o.name.match(/[\p{L}\d]/u)?.[0] || "#").toUpperCase() };
  const tests = { on: (o) => o.state === "on" && !o.disabled, off: (o) => o.disabled || (o.kind === "automation" && o.state === "off"), never: (o) => o.kind !== "scene" && !o.last_triggered, unused: (o) => o.used === 0, finding: (o) => found.has(o.id) };
  const shows = page === "automations" ? ["on", "off", "never", "finding"] : helper ? ["unused", "finding"] : ["never", "finding"];
  const now = (o) => { const s = app.hass.states?.[o.id]; return s && t("li.now", { x: app.hass.formatEntityState?.(s) || `${s.state}${s.attributes.unit_of_measurement ? ` ${s.attributes.unit_of_measurement}` : ""}` }); };
  const row = (o) => h("li", {}, app.link(objPath(o.id), {}, o.name),
    kinds.length > 1 && o.kind === "scene" && h("span", { class: "tag" }, t("k.scene")), tests.off(o) && !helper && h("span", { class: "tag" }, t("li.off")), found.has(o.id) && h("span", { class: "tag bad" }, t("li.nofinding")), helper && o.used === 0 && h("span", { class: "tag" }, t("li.unused")),
    o.summary && h("p", {}, o.summary),
    h("small", { class: "facts" }, [helper && now(o), helper && o.used > 0 && t("li.used", { n: o.used }), st.group !== "room" && room.get(o.area), o.last_triggered && t("li.last", { date: t.date(o.last_triggered) }), place(o) && `${o.source.file}${o.source.line ? `:${o.source.line}` : ""}`].filter(Boolean).join(" · ")));
  const body = h("div", { class: "listing" });
  const draw = () => {
    const words = st.q.toLowerCase().split(/\s+/).filter(Boolean);
    const list = all.filter((o) => { const s = `${o.name} ${o.id} ${o.summary || ""} ${room.get(o.area) || ""}`.toLowerCase(); return words.every((w) => s.includes(w)) && (!st.show || tests[st.show](o)); });
    const sets = new Map();
    list.forEach((o) => { const g = group[st.group](o); sets.set(g, [...(sets.get(g) || []), o]); });
    const last = [t("li.notopic"), t("li.noroom")];
    const order = [...sets].sort((a, b) => last.includes(a[0]) - last.includes(b[0]) || a[0].localeCompare(b[0], t.lang, { numeric: true }));
    const parts = order.map(([g, xs]) => h("section", {}, h("h2", { tabindex: "-1" }, g, " ", h("span", { class: "cnt" }, xs.length)), chunked(app, xs, row, { size: 40, tag: "ul", cls: "results" })));
    const jump = order.length > 2 && h("div", { class: "chips jump" }, order.map(([g, xs], i) => h("button", { class: "chip", type: "button", onclick: () => { const el = parts[i].querySelector("h2"); el.scrollIntoView({ block: "start" }); el.focus({ preventScroll: true }); } }, `${g} (${xs.length})`)));
    body.replaceChildren(h("p", { class: "facts", role: "status" }, t("li.count", { n: list.length })), ...(list.length ? [jump, ...parts].filter(Boolean) : [h("p", { class: "none" }, t("li.none"))]));
  };
  const pick = (key, values, label) => h("select", { "data-k": `li-${key}`, onchange: (e) => { st[key] = e.target.value; draw(); } }, values.map((v) => h("option", { value: v, selected: st[key] === v }, label(v))));
  const q = h("input", { type: "search", value: st.q, "data-k": "li-q", oninput: debounce(() => { st.q = q.value.trim(); draw(); }, 150) });
  draw();
  return h("div", {}, head(t(`nav.${page}`), t(`li.${page}_t`)), h("div", { class: "filters three" }, h("label", {}, t("li.find"), q),
    h("label", {}, t("li.group"), pick("group", helper ? ["kind", "topic", "room", "file", "name"] : ["topic", "room", "file", "name"], (v) => t(`li.${v}`))),
    h("label", {}, t("li.show"), pick("show", ["", ...shows], (v) => t(`li.${v || "all"}`)))), body);
}
const automations = (app) => listing(app, "automations"), scripts = (app) => listing(app, "scripts"), helpers = (app) => listing(app, "helpers");

// ---- Energie-Dashboard mit Herkunft jedes Werts
function energy(app) {
  const { t, book } = app;
  const list = book.energy || [], word = (key, rest) => (t.has(key) ? t(key) : String(rest).replace(/_/g, " "));
  const live = (id) => { const s = app.hass.states?.[id]; return s ? app.hass.formatEntityState?.(s) || `${s.state} ${s.attributes.unit_of_measurement || ""}` : ""; };
  const from = (n, deep) => {
    const o = book.objects[n.id], where = o?.source?.file && `${o.source.file}${o.source.line ? `:${o.source.line}` : ""}`;
    const platform = app.hass.entities?.[n.id]?.platform, name = platform && (book.integrations.find((i) => i.domain === platform)?.name || platform);
    const line = [ref(app, n.id), o?.missing && h("span", { class: "tag bad" }, t("en.missing")), h("span", { class: "live-v" }, live(n.id)), h("p", {}, (o?.section || o?.kind === "helper") && o.summary ? o.summary : name ? t("en.source", { x: name }) : ""), where && h("small", { class: "facts" }, where)];
    return h("li", {}, line, n.kids.length > 0 && h("details", { open: deep < 1 }, h("summary", {}, `${t("en.from")} (${n.kids.length})`), h("ul", { class: "tree" }, n.kids.map((k) => from(k, deep + 1)))));
  };
  const item = (s) => s.rows.map((r) => h("div", { class: "erow" }, h("b", {}, word(t.has(`er.${s.type}.${r.role}`) ? `er.${s.type}.${r.role}` : `er.${r.role}`, r.role)),
    r.from ? h("ul", { class: "tree top" }, from(r.from, 0)) : h("p", {}, r.id ? [h("code", {}, r.id), " ", h("small", {}, t("en.nothing"))] : typeof r.value === "number" ? r.value.toLocaleString(t.lang, { maximumFractionDigits: 6 }) + (/price/.test(r.role) && app.hass.config?.currency ? ` ${app.hass.config.currency}` : "") : String(r.value))));
  const types = new Map();
  list.forEach((s) => types.set(s.type, [...(types.get(s.type) || []), s]));
  return h("div", {}, head(t("nav.energy"), t("en.t"), h("div", { class: "row" }, app.link("/energy", { class: "btn main" }, icon("out"), t("en.open")), app.link("/config/energy", { class: "btn" }, t("en.set")))),
    !list.length && h("p", { class: "none" }, t(book.energy ? "en.none" : "li.old")),
    [...types].map(([type, xs]) => h("section", {}, h("h2", {}, word(`en.${type}`, type), " ", h("span", { class: "cnt" }, xs.length)), chunked(app, xs, (s) => h("div", { class: "obj ebox" }, s.name && h("h3", {}, s.name), item(s)), { size: 20, cls: "stack" }))));
}

// ---- YAML nach Datei
function yaml(app) {
  const { t, book } = app;
  const st = (app.ui.yaml ??= { q: "" });
  const files = new Map(), put = (file) => files.get(file) || files.set(file, { sections: [], items: [] }).get(file);
  (book.yaml || []).forEach((s) => s.file && put(s.file).sections.push(s));
  Object.values(book.objects).forEach((o) => { if (o.source?.type === "yaml" && o.source.file && o.kind !== "dashboard") put(o.source.file).items.push(o); });
  const body = h("div", { class: "listing" });
  const row = (o) => h("li", {}, app.link(objPath(o.id), {}, o.name), o.kind !== "entity" && h("span", { class: "tag" }, t(`k.${o.kind}`)), o.used === 0 && h("span", { class: "tag" }, t("li.unused")), h("p", {}, o.summary || ""), h("small", { class: "facts" }, `${o.id}${o.source.line ? ` · ${t("ya.line", { n: o.source.line })}` : ""}`));
  const draw = () => {
    const words = st.q.toLowerCase().split(/\s+/).filter(Boolean);
    const hit = (s) => words.every((w) => s.toLowerCase().includes(w));
    const boxes = [...files].sort((a, b) => a[0].localeCompare(b[0], t.lang)).map(([file, f]) => {
      const items = f.items.filter((o) => hit(`${o.name} ${o.id} ${o.summary || ""} ${file}`)).sort((a, b) => (a.source.line || 0) - (b.source.line || 0));
      if (words.length && !items.length && !f.sections.some((s) => hit(`${s.section} ${s.name || ""} ${file}`))) return null;
      const inner = h("div", { class: "rbody" });
      const fill = () => { if (inner.childNodes.length) return; inner.append(f.sections.length ? h("div", {}, h("h3", {}, t("ya.sections")), h("p", { class: "chips" }, f.sections.map((s) => { const id = `integration:${s.section}`, label = `${s.section}${s.name && s.name.toLowerCase() !== s.section ? ` (${s.name})` : ""}${s.line ? ` · ${t("ya.line", { n: s.line })}` : ""}`; return book.objects[id] ? app.link(objPath(id), { class: "chip" }, label) : h("span", { class: "chip" }, label); }))) : "", items.length ? chunked(app, items, row, { size: 40, tag: "ul", cls: "results" }) : ""); };
      const d = h("details", { class: "room", open: words.length > 0 || app.ui.open.has(`y:${file}`), ontoggle: (e) => { app.ui.open[e.target.open ? "add" : "delete"](`y:${file}`); if (e.target.open) fill(); } },
        h("summary", {}, h("span", { class: "ricon" }, icon("config")), h("span", { class: "rname" }, h("b", {}, file), h("small", {}, [items.length > 0 && t("li.count", { n: items.length }), f.sections.length > 0 && f.sections.map((s) => s.section).slice(0, 6).join(", ")].filter(Boolean).join(" · "))), icon("down", "chev")), inner);
      if (d.open) fill();
      return d;
    }).filter(Boolean);
    body.replaceChildren(...(boxes.length ? boxes : [h("p", { class: "none", role: "status" }, t(files.size ? "li.none" : book.yaml ? "ya.none" : "li.old"))]));
  };
  const q = h("input", { type: "search", value: st.q, "data-k": "ya-q", oninput: debounce(() => { st.q = q.value.trim(); draw(); }, 150) });
  draw();
  return h("div", {}, head(t("nav.yaml"), t("ya.t")), h("div", { class: "filters one" }, h("label", {}, t("li.find"), q)), body);
}

// ---- Nachschlagen
function lookup(app, area) {
  const { t, book } = app;
  const st = (app.ui.lookup ??= { q: "", area: "" });
  if (area && st.from !== area) { st.area = area; st.from = area; }
  const body = h("div", {});
  const PAGE = 100;
  let turn = 0;
  const entities = () => {
    const total = h("p", { class: "facts", role: "status" }), list = h("div", { class: "table" }), more = h("button", { class: "btn more", type: "button", hidden: true, onclick: () => load() });
    let busy = false, mine = 0;
    const row = (e) => {
      const name = e.name || e.id, page = !!book.objects[e.id], domain = e.id.split(".")[0];
      return h("div", { class: "tr" }, h("span", {}, page ? app.link(objPath(e.id), {}, name) : h("span", { class: "plainname" }, name), h("code", {}, e.id)),
        h("span", {}, book.areas.find((a) => a.id === e.area)?.name || ""), h("span", {}, e.device || e.platform || "", e.device && e.platform && h("small", {}, e.platform)),
        h("span", {}, e.used_by ? t("l.used", { n: e.used_by }) : h("small", {}, t(LOGIC.has(domain) ? `k.${domain}` : "l.unused"))),
        h("button", { class: "round", type: "button", title: t("l.window"), "aria-label": `${t("l.window")}: ${name}`, onclick: () => app.info(e.id) }, icon("out")));
    };
    const label = () => {
      const c = st.cache;
      total.textContent = c.total ? t("l.total", { n: c.total }) : t("l.none");
      list.hidden = !c.total; more.hidden = c.items.length >= c.total;
      more.textContent = t("more_n", { n: c.total - c.items.length });
    };
    const headRow = () => h("div", { class: "tr th" }, ["l.name", "l.area", "l.from", "l.use"].map((k) => h("span", {}, t(k))));
    const load = async (fresh) => {
      if (busy && !fresh) return;
      const key = `${st.q}\n${st.area}\n${app.status.revision}`;
      if (fresh) mine = ++turn;
      const my = mine;
      // Beim Zurückkommen und Nachladen sofort zeigen, was schon da war
      if (fresh && st.cache?.key === key) { list.replaceChildren(headRow(), ...st.cache.items.map(row)); label(); return; }
      const at = fresh ? 0 : st.cache.items.length;
      busy = true;
      try {
        const r = await app.ws("entities", { ...(st.q && { query: st.q }), ...(st.area && { area: st.area }), offset: at, limit: PAGE });
        if (my !== mine) return;
        if (fresh) { st.cache = { key, items: [], total: 0 }; list.replaceChildren(headRow()); }
        st.cache.items.push(...r.items); st.cache.total = r.items.length ? r.total : st.cache.items.length;
        list.append(...r.items.map(row));
        label();
      } catch { if (my === mine) { total.textContent = t("err.load"); more.hidden = false; more.textContent = t("retry"); more.onclick = () => { more.onclick = null; load(fresh); }; } } finally { if (my === mine) busy = false; }
    };
    const start = debounce(() => load(true), 200);
    const q = h("input", { type: "search", value: st.q, "data-k": "lq", oninput: (e) => { st.q = e.target.value.trim(); start(); } });
    const sel = h("select", { "data-k": "la", onchange: (e) => { st.area = e.target.value; load(true); } }, h("option", { value: "" }, t("l.all_areas")), book.areas.map((a) => h("option", { value: a.id, selected: a.id === st.area }, a.name)));
    app.observe(more, () => { if (st.cache?.items.length && !more.hidden) load(); });
    load(true);
    return [h("div", { class: "filters" }, h("label", {}, t("l.filter"), q), h("label", {}, t("l.area"), sel)), total, list, more];
  };
  body.append(...entities());
  return h("div", {}, head(t("nav.lookup"), t("l.lead"), app.link("/hausbuch/search", { class: "btn" }, icon("filter"), t("sf.open"))), body);
}

// ---- Integrationen und Apps
function parts(app) {
  const { t, book } = app;
  const st = (app.ui.parts ??= { q: "" });
  const byName = (a, b) => a.name.localeCompare(b.name, t.lang);
  const tag = (on, key, cls = "") => on && h("span", { class: `tag ${cls}` }, t(`pt.${key}`));
  const row = (i) => {
    const o = book.objects[i.id];
    return h("li", {}, o ? app.link(objPath(i.id), {}, i.name) : app.link(i.link, {}, i.name),
      tag(i.trouble > 0, "trouble", "bad"), tag(o?.disabled, "off"), tag(i.custom, "custom"), tag(i.running === false, "stopped"), tag(i.running === undefined && i.entities > 0 && !i.used && !["system", "entity"].includes(i.type), "unused"),
      o?.summary && h("p", {}, o.summary));
  };
  const body = h("div", { class: "partlist" });
  const draw = () => {
    const words = st.q.toLowerCase().split(/\s+/).filter(Boolean);
    const hit = (i) => { const s = `${i.name} ${i.domain || ""} ${book.objects[i.id]?.summary || ""}`.toLowerCase(); return words.every((w) => s.includes(w)); };
    const base = (i) => ["system", "helper", "entity"].includes(i.type);
    const list = [...book.integrations].filter(hit).sort((a, b) => (b.trouble > 0) - (a.trouble > 0) || byName(a, b));
    const sec = (key, items) => items.length > 0 && h("section", {}, h("h2", {}, t(`pt.${key}`), " ", h("span", { class: "cnt" }, items.length)), h("p", { class: "sub" }, t(`pt.${key}_t`)), chunked(app, items, row, { size: 40, tag: "ul", cls: "results" }));
    const all = [sec("integrations", list.filter((i) => !base(i))), sec("apps", [...(book.apps || [])].filter(hit).sort(byName)), sec("system", list.filter(base))].filter(Boolean);
    body.replaceChildren(...(all.length ? all : [h("p", { class: "none", role: "status" }, t("pt.none"))]));
  };
  draw();
  return h("div", {}, head(t("pt.title"), t("pt.lead")), h("div", { class: "filters" }, h("label", {}, t("pt.filter"), h("input", { type: "search", value: st.q, "data-k": "pq", oninput: debounce((e) => { st.q = body.parentElement.querySelector("[data-k=pq]").value.trim(); draw(); }, 150) }))), body);
}

// ---- Befunde, Änderungen, Fragen
function findings(app) {
  const { t, book } = app;
  const open = book.findings.filter((f) => !f.ignored), hidden = book.findings.filter((f) => f.ignored);
  return h("div", {}, head(t("nav.findings"), t("f.lead")), !open.length && h("p", { class: "none" }, icon("check"), t("f.none")),
    ["now", "risk", "tidy"].map((s, i) => { const l = open.filter((f) => effect(f) === i); return l.length ? h("section", {}, h("h2", {}, t(`f.${s}`), " ", h("span", { class: "cnt" }, l.length)), h("p", { class: "sub" }, t(`f.${s}_t`)), chunked(app, l, (f) => finding(app, f), { size: 25, cls: "stack" })) : null; }),
    hidden.length > 0 && h("details", { class: "quietbox", open: app.ui.open.has("ign"), ontoggle: (e) => app.ui.open[e.target.open ? "add" : "delete"]("ign") }, h("summary", {}, t("f.ignored", { n: hidden.length })), chunked(app, hidden, (f) => finding(app, f), { size: 25, cls: "stack" })));
}
function changes(app) {
  const { t, book } = app;
  const since = book.meta.compared_to;
  // Der neueste Eintrag im Verlauf ist die Liste, die schon oben steht.
  const log = (book.change_log || []).filter((e, i) => e.changes?.length && !(i === 0 && book.changes.length));
  const past = log.length > 0 && h("section", {}, h("h2", {}, t("c.log")), log.map((e, i) => { const box = h("details", { class: "quietbox", ontoggle: () => { if (!box.querySelector(".chunk")) box.append(chunked(app, e.changes, (c) => change(app, c), { size: 40, cls: "stack" })); } }, h("summary", {}, `${t.date(e.date)} (${e.changes.length})`)); return box; }));
  return h("div", {}, head(t("nav.changes"), since && t("c.since", { date: t.date(since) })), book.changes.length ? chunked(app, book.changes, (c) => change(app, c), { size: 40, cls: "stack" }) : noChanges(app), past);
}
function questions(app) {
  const { t, book } = app;
  const n = h("p", { class: "facts" });
  const count = () => { n.textContent = book.questions.length ? t("open_q", { n: book.questions.length }) : t("q.none"); };
  count();
  const closed = book.closed_questions || [];
  const reopen = async (q, b) => { b.disabled = true; if (await app.save("question/reopen", { question_id: q.id })) { app.toast(t("q.reopened")); await app.reload(); } else b.disabled = false; };
  const shut = closed.length > 0 && h("details", { class: "quietbox", open: app.ui.open.has("closed"), ontoggle: (e) => app.ui.open[e.target.open ? "add" : "delete"]("closed") }, h("summary", {}, t("q.closed_n", { n: closed.length })),
    chunked(app, closed, (q) => h("li", {}, h("div", {}, h("p", {}, q.text), h("small", {}, t(q.answer === "unimportant" ? "q.unimportant" : "q.unknown"))), button(t("q.reopen"), (e) => reopen(q, e.currentTarget), "", "refresh")), { size: 25, tag: "ul", cls: "closed" }));
  return h("div", {}, head(t("nav.questions"), t("q.lead"), n), chunked(app, [...book.questions], (q) => { const el = h("div", {}); el.append(question(app, q, () => { count(); el.remove(); })); return el; }, { size: 15, cls: "stack" }), shut);
}

// ---- Suche
const FILTERS = {
  kind: ["automation", "script", "scene", "helper", "integration", "app"],
  state: ["on", "off"],
  source: ["ui", "yaml", "blueprint"],
  look: ["why", "finding", "never"],
};
/** Passt ein Objekt zu den gewählten Filtern? Nur Automationen kennen ein- und ausgeschaltet. */
function sifter(book, f) {
  const asked = new Set(book.questions.filter((q) => q.kind !== "chapter").map((q) => q.object));
  const found = new Set(book.findings.filter((x) => !x.ignored).map((x) => x.object));
  return (o) => (!f.kind || o.kind === f.kind)
    && (!f.state || (o.kind === "automation" && !o.disabled && o.state === f.state))
    && (!f.source || (f.source === "blueprint" ? !!o.source?.blueprint : o.source?.type === f.source))
    && (!f.look || (f.look === "why" ? asked.has(o.id) : f.look === "finding" ? found.has(o.id) : LOGIC.has(o.kind) && o.kind !== "scene" && !o.last_triggered));
}

export function search(app, q) {
  const { t, book } = app;
  const f = (app.ui.sift ||= {});
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const hit = (...xs) => { const s = xs.filter(Boolean).join(" ").toLowerCase(); return words.every((w) => s.includes(w)); };
  const row = (r) => h("li", {}, app.link(r.path, {}, r.name), h("span", { class: "tag" }, t(`k.${r.kind}`)), r.text && h("p", {}, r.text));
  const sec = (key, list) => list.length ? h("section", {}, h("h2", {}, t(key), " ", h("span", { class: "cnt" }, list.length)), chunked(app, list, row, { size: 25, tag: "ul", cls: "results" })) : null;
  const body = h("div", {});
  let extra = [], on = true, waiting = !!q;
  app.onclean(() => { on = false; });
  const draw = () => {
    const sifted = Object.values(f).some(Boolean);
    if (!q && !sifted) { body.replaceChildren(h("p", { class: "none" }, t("se.start"))); return; }
    const ok = sifter(book, f);
    const topics = sifted ? [] : [...book.chapters.filter((c) => hit(c.title, c.summary?.text)).map((c) => ({ kind: "chapter", name: c.title, path: chPath(c.id), text: c.summary?.text })),
      ...book.areas.filter((a) => hit(a.name, a.floor)).map((a) => ({ kind: "area", name: a.name, path: `/hausbuch/rooms/${encodeURIComponent(a.id)}`, text: a.floor }))];
    const objs = Object.values(book.objects).filter((o) => hit(o.name, o.id, o.summary, o.source?.file) && (!sifted || ok(o))).map((o) => ({ kind: o.kind, name: o.name, path: objPath(o.id), text: o.summary || o.id, best: !!q && hit(o.name) }))
      .sort((a, b) => b.best - a.best || a.name.localeCompare(b.name, t.lang));
    const ents = sifted ? [] : extra;
    body.replaceChildren(...[sec("se.topics", topics), sec("se.objects", objs),
      ents.length > 0 && h("section", {}, h("h2", {}, t("se.entities")), h("ul", { class: "results" }, ents.map((e) => h("li", {}, h("button", { type: "button", class: "aslink", onclick: () => app.info(e.id) }, e.name || e.id), h("p", {}, e.id))))),
      !(topics.length || objs.length || ents.length || (waiting && !sifted)) && h("p", { class: "none", role: "status" }, t("se.none"))].filter(Boolean));
  };
  const label = (key, v) => (key === "kind" ? t(`k.${v}`) : t(`sf.${v}`));
  const picks = Object.entries(FILTERS).map(([key, values]) => h("label", {}, t(`sf.${key}`), h("select", { "data-k": `sf-${key}`, onchange: (e) => { f[key] = e.target.value; reset.hidden = !Object.values(f).some(Boolean); draw(); } },
    h("option", { value: "" }, t("sf.all")), values.map((v) => h("option", { value: v, selected: f[key] === v }, label(key, v))))));
  const reset = button(t("sf.reset"), () => { for (const k of Object.keys(f)) f[k] = ""; picks.forEach((p) => { p.querySelector("select").value = ""; }); reset.hidden = true; draw(); }, "quiet");
  reset.hidden = !Object.values(f).some(Boolean);
  if (q) app.ws("entities", { query: q, limit: 30 }).then((r) => { extra = r.items.filter((e) => !book.objects[e.id]); }).catch(() => {}).finally(() => { waiting = false; if (on) draw(); });
  draw();
  return h("div", {}, head(q ? t("se.title", { q }) : t("search")), h("div", { class: "filters sift" }, picks), reset, body);
}

// ---- Zugänge
function accessDialog(app, item) {
  const { t } = app;
  app.dialog(t("ac.add"), (shut) => {
    const field = (key, props) => h(key === "text" ? "textarea" : "input", { value: item[key] || "", maxlength: { title: 200, where: 500, text: 2000 }[key], ...props });
    const title = field("title", { required: true }), where = field("where", { placeholder: t("ac.where_ph") }), text = field("text", { rows: 3 });
    text.value = item.text || "";
    const go = h("button", { class: "btn main", type: "submit" }, t("save"));
    return h("form", { class: "form", onsubmit: async (e) => { e.preventDefault(); if (!title.value.trim()) return; go.disabled = true; if (await app.save("access/save", { ...(item.id && { access_id: item.id }), title: title.value.trim(), where: where.value.trim(), text: text.value.trim() })) { shut(); app.toast(t("saved")); await app.reload(); } else go.disabled = false; } },
      h("p", { class: "sub" }, t("ac.own_t")), h("label", {}, t("ac.title"), title), h("label", {}, t("ac.where"), where), h("label", {}, t("ac.text"), text), h("div", { class: "row" }, go, button(t("cancel"), shut, "quiet")));
  });
}

function access(app) {
  const { t, book } = app;
  const a = book.access || {}, own = a.own || [];
  const at = (s) => t("ac.line", { f: s.file, n: s.line });
  const copy = (s) => navigator.clipboard && button("", async () => { try { await navigator.clipboard.writeText(`${s.file}:${s.line}`); app.toast(t("ac.copied")); } catch { /* ohne HTTPS nicht erlaubt, der Fundort steht daneben */ } }, "quiet round", "copy", { "aria-label": `${t("ac.copy")}: ${at(s)}`, title: t("ac.copy") });
  const part = (key, list, make, more = null) => h("section", {}, h("h2", {}, t(`ac.${key}`), " ", h("span", { class: "cnt" }, list.length)), h("p", { class: "sub" }, t(`ac.${key}_t`)), list.length ? chunked(app, list, make, { size: 40, tag: "ul", cls: "results" }) : h("p", { class: "none" }, t("ac.none")), more);
  const suggestions = ["backup", "manager", "router", "provider", "server", "project"].map((k) => t(`ac.s.${k}`)).filter((s) => !own.some((o) => o.title === s));
  const mine = (o) => h("li", {}, h("strong", {}, o.title), o.where && h("p", {}, `${t("ac.where")}: ${o.where}`), o.text && h("p", { class: "prose" }, o.text),
    h("div", { class: "row" }, button(t("edit"), () => accessDialog(app, o), "quiet", "pen"), sure(t("del"), t("own.sure"), async (b) => { b.disabled = true; if (await app.save("access/save", { access_id: o.id, title: "" })) { app.toast(t("text.deleted")); await app.reload(); } else b.disabled = false; }, "quiet bad")));
  return h("div", {}, head(t("nav.access"), t("ac.lead")),
    h("section", {}, h("h2", {}, t("ac.own")), h("p", { class: "sub" }, t("ac.own_t")), own.length > 0 && chunked(app, own, mine, { size: 40, tag: "ul", cls: "results" }),
      h("div", { class: "row" }, button(t("ac.add"), () => accessDialog(app, {}), "main", "pen")),
      suggestions.length > 0 && h("div", { class: "hintrow" }, h("span", {}, t("ac.missing")), suggestions.map((s) => h("button", { type: "button", class: "chip", onclick: () => accessDialog(app, { title: s }) }, s)))),
    !book.access ? h("p", { class: "none" }, t("ac.old")) : [
      part("accounts", a.accounts || [], (u) => h("li", {}, h("strong", {}, u.name || "–"), h("span", { class: "tag" }, t(u.owner ? "ac.owner" : u.admin ? "ac.admin" : "ac.user")), u.local_only && h("span", { class: "tag" }, t("ac.local")), !u.active && h("span", { class: "tag" }, t("ac.inactive"))), h("div", { class: "row" }, app.link("/config/person", { class: "btn" }, t("ac.manage")))),
      part("services", a.services || [], (s) => h("li", {}, app.link(s.link, {}, s.name), s.title && s.title !== s.name && h("p", {}, s.title), (s.account || s.host) && h("p", {}, [s.account && t("ac.account", { x: s.account }), s.host && t("ac.host", { x: s.host })].filter(Boolean).join(" · ")), s.file && h("p", {}, t("ac.stored", { file: s.file, f: (s.fields || []).join(", ") })))),
      part("secrets", a.secrets || [], (s) => h("li", {}, h("strong", {}, s.name), h("p", {}, at(s), copy(s)), h("p", {}, s.used?.length ? `${t("ac.used")}: ${s.used.slice(0, 6).map(at).join("; ")}${s.used.length > 6 ? " …" : ""}` : t("ac.unused")))),
      part("plain", a.plain || [], (p) => h("li", {}, h("strong", {}, p.name || t(p.kind === "comment" ? "ac.comment" : "ac.intext")), p.section && p.section !== p.name && h("span", { class: "tag" }, t("ac.in", { x: p.section })), h("p", {}, at(p), copy(p)))),
      h("p", { class: "none" }, t("ac.apps"))]);
}

// ---- Notfall
function answerDialog(app, item) {
  const { t } = app;
  app.dialog(item.question, (shut) => {
    const text = h("textarea", { rows: 6, maxlength: 4000, "aria-label": item.question });
    text.value = item.text || "";
    const go = h("button", { class: "btn main", type: "submit" }, t("save"));
    return h("form", { class: "form", onsubmit: async (e) => { e.preventDefault(); go.disabled = true; if (await app.save("emergency/save", { key: item.key, text: text.value.trim() })) { shut(); app.toast(t("saved")); await app.reload(); } else go.disabled = false; } },
      h("p", { class: "sub" }, item.hint), text, h("div", { class: "row" }, go, button(t("cancel"), shut, "quiet")));
  });
}

function emergency(app) {
  const { t, book } = app, e = book.emergency;
  if (!e) return h("div", {}, head(t("nav.emergency"), t("em.lead")), h("p", { class: "none" }, t("ac.old")));
  const down = book.findings.filter((f) => !f.ignored && ["app_down", "source_down"].includes(f.rule));
  const missing = e.own.filter((x) => !x.text).length;
  return h("div", { class: "emergency" }, head(t("nav.emergency"), t("em.lead")),
    h("div", { class: "row" }, button(t("em.print"), async () => (await import(`./print.js${new URL(import.meta.url).search}`)).printEmergency(app), "main", "print"), app.link("/hausbuch/access", { class: "btn" }, t("em.keys"))),
    down.length > 0 && h("section", {}, h("h2", {}, t("em.now")), h("ul", { class: "brief" }, down.map((f) => h("li", { class: "s-warning" }, icon("warn", "sev"), app.link("/hausbuch/findings", {}, f.title))))),
    h("section", {}, h("h2", {}, t("em.steps")), h("p", { class: "sub" }, t("em.steps_t")), h("ol", { class: "todo" }, e.steps.map((x) => h("li", {}, x)))),
    h("section", {}, h("h2", {}, t("em.own")), h("p", { class: "sub" }, t("em.own_t")),
      h("div", { class: "stack" }, e.own.map((x) => h("div", { class: `question ask${x.text ? " full" : ""}` }, h("h3", {}, x.question), x.text ? h("p", { class: "prose" }, x.text) : h("p", { class: "none" }, x.hint),
        h("div", { class: "row" }, button(t(x.text ? "edit" : "em.fill"), () => answerDialog(app, x), x.text ? "quiet" : "", "pen", { "aria-label": `${t(x.text ? "edit" : "em.fill")}: ${x.question}` }))))),
      !missing && h("p", { class: "none" }, icon("check"), t("em.done"))),
    e.facts.length > 0 && h("section", {}, h("h2", {}, t("em.facts")), h("dl", { class: "inputs" }, e.facts.map((f) => [h("dt", {}, f.label), h("dd", { class: f.warn ? "bad" : "" }, f.warn && icon("warn", "sev"), f.text)]))));
}

// ---- Eigene Texte
function assignDialog(app, orphan, id) {
  const { t, book } = app;
  app.dialog(t("own.assign"), (shut) => {
    const all = Object.values(book.objects).filter((o) => ["automation", "script", "scene", "helper"].includes(o.kind));
    const words = (x) => String(x).toLowerCase().split(/[\s_.:,-]+/).filter((w) => w.length > 2);
    const hint = new Set(words(orphan.name_hint));
    const near = (o) => words(o.name).filter((w) => hint.has(w)).length;
    let picked = null;
    const list = h("div", { class: "pick" }), go = h("button", { class: "btn main", type: "submit", disabled: true }, t("own.assign"));
    const fill = () => {
      const q = words(find.value);
      const hits = all.filter((o) => q.every((w) => `${o.name} ${o.id}`.toLowerCase().includes(w))).sort((a, b) => near(b) - near(a) || a.name.localeCompare(b.name, t.lang)).slice(0, 40);
      list.replaceChildren(...(hits.length ? hits.map((o) => h("label", {}, h("input", { type: "radio", name: "o", checked: picked === o.id, onchange: () => { picked = o.id; go.disabled = false; } }), h("span", {}, o.name, h("small", {}, t(`k.${o.kind}`))))) : [h("p", { class: "none" }, t("l.none"))]));
    };
    const find = h("input", { type: "search", oninput: fill });
    fill();
    return h("form", { class: "form", onsubmit: async (e) => { e.preventDefault(); go.disabled = true; if (await app.save("orphan/assign", { orphan_id: id, object_id: picked })) { shut(); app.toast(t("saved")); await app.reload(); } else go.disabled = false; } },
      h("blockquote", { class: "quote" }, orphan.texts.join("\n\n")), h("label", {}, t("own.find"), find), list, h("div", { class: "row" }, go, button(t("cancel"), shut, "quiet")));
  });
}

function wipeDialog(app) {
  const { t } = app;
  app.dialog(t("own.wipe"), (shut) => {
    const ok = h("input", { type: "checkbox", onchange: () => { go.disabled = !ok.checked; } });
    const go = h("button", { class: "btn danger", type: "submit", disabled: true }, t("own.wipe_do"));
    return h("form", { class: "form", onsubmit: async (e) => { e.preventDefault(); go.disabled = true; if (!await app.save("userdata/delete", { confirm: true })) { go.disabled = false; return; } app.drafts.clear(); shut(); app.toast(t("own.wiped")); await app.reload(); } },
      h("p", {}, t("own.wipe_t")), h("p", {}, app.link("/hausbuch/print", { onclick: shut }, t("own.backup"))), h("label", { class: "choice" }, ok, h("span", {}, t("own.wipe_ok"))),
      h("div", { class: "row" }, go, button(t("cancel"), shut, "quiet")));
  });
}

function texts(app) {
  const { t, book } = app;
  const orphans = book.orphans || [];
  return h("div", {}, head(t("own.title"), t("own.lead")),
    h("section", {}, h("h2", {}, t("own.orphans")), orphans.length ? [h("p", { class: "sub" }, t("own.orphans_t")), h("div", { class: "stack" }, orphans.map((o) => { const id = o.id ?? o.uid; return h("article", { class: "question" }, h("p", { class: "ask" }, o.name_hint || nameOf(app, id)), (o.texts || []).map((x) => h("p", { class: "prose" }, x)),
      h("div", { class: "row" }, button(t("own.assign"), () => assignDialog(app, { ...o, texts: o.texts || [] }, id), "main", "move"), sure(t("del"), t("own.sure"), async (b) => { b.disabled = true; if (await app.save("orphan/delete", { orphan_id: id })) { app.toast(t("text.deleted")); await app.reload(); } else b.disabled = false; }, "quiet bad"))); }))] : h("p", { class: "none" }, icon("check"), t("own.no_orphans"))),
    h("section", {}, h("h2", {}, t("own.wipe")), h("p", { class: "sub" }, t("own.wipe_lead")), button(t("own.wipe_open"), () => wipeDialog(app), "bad")));
}

export const pages = { home, emergency, rooms, automations, scripts, helpers, energy, yaml, parts, lookup, access, findings, changes, questions, texts };
