// Bausteine, die mehrere Ansichten teilen: Herkunft, Verweise, Fragen, Notizen, Verschieben, Befunde, Änderungen.
const Q = new URL(import.meta.url).search;
const { h, icon, colorOf, COLORS } = await import(`./base.js${Q}`);
const { vignette } = await import(`./house.js${Q}`);

export const objPath = (id) => `/hausbuch/object/${encodeURIComponent(id)}`;
export const chPath = (id) => `/hausbuch/chapter/${encodeURIComponent(id)}`;

export function nameOf(app, id) {
  return app.book?.objects[id]?.name || app.byChapter?.get(id)?.title || app.names[id] || app.hass.states?.[id]?.attributes?.friendly_name || String(id).replace(/^ext:([^:]*):/, "$1 ");
}
export const kindOf = (app, id) => app.book?.objects[id]?.kind || (String(id).startsWith("ext:") ? "external" : /^(integration|app):/.test(id) ? String(id).split(":")[0] : String(id).startsWith("device:") ? "device" : app.byChapter?.has(id) ? "chapter" : "entity");

const look = (app, id) => { const kind = app.t(`k.${kindOf(app, id)}`); return app.t("obj.look", { kind: app.t.lang === "de" ? kind : kind.toLowerCase() }); };

/** Verweis auf ein Objekt: Buchseite, sonst Entitätsfenster von HA, sonst Text. */
export function ref(app, id, props = {}, label = nameOf(app, id)) {
  if (app.book.objects[id]) return app.link(objPath(id), props, label);
  if (app.byChapter.has(id)) return app.link(chPath(id), props, label);
  if (app.hass.states?.[id]) return h("button", { ...props, type: "button", class: `aslink ${props.class || ""}`, onclick: () => app.info(id) }, label);
  if (String(id).startsWith("device:")) return app.link(`/config/devices/device/${encodeURIComponent(id.slice(7))}`, props, label);
  return h("span", props, label);
}
export function opener(app, id) {
  if (app.book.objects[id]) return () => app.go(objPath(id));
  if (app.hass.states?.[id]) return () => app.info(id);
  return null;
}

const MARK = { rule: "config", ai: "spark", ai_guess: "ask", owner: "person", ha_description: "person", ha_note: "person", yaml_comment: "person" };
export function origin(app, kind) {
  const known = MARK[kind] ? kind : "rule";
  const human = ["owner", "ha_description", "ha_note", "yaml_comment"].includes(known);
  return h("span", { class: `origin o-${human ? "owner" : known}`, title: app.t(`origin.${human ? "owner" : known}_t`) }, icon(MARK[known]), app.t(`origin.${known}`));
}
export const prose = (app, text, cls = "") => text?.text ? h("p", { class: `prose ${cls}` }, text.text, " ", origin(app, text.origin)) : null;

export const button = (label, onclick, cls = "", ic = null, more = {}) => h("button", { class: `btn ${cls}`, type: "button", onclick, ...more }, ic && icon(ic), label);

/** Mehrere Anfragen, höchstens 5 gleichzeitig; bricht ab, wenn die Ansicht weg ist. */
export async function loadMany(app, ids, each, stop = () => false) {
  const queue = [...ids];
  await Promise.all(Array.from({ length: Math.min(5, queue.length) }, async () => {
    while (queue.length && !stop()) {
      const id = queue.shift();
      let full = null;
      try { full = await app.full(id); } catch { /* wird als fehlend gemeldet */ }
      if (!stop()) each(id, full);
    }
  }));
}

// ---- Fragen
function dropQuestions(app, match) {
  app.book.questions.filter(match).forEach((q) => app.book.chapters.forEach((c) => { if (c.objects.includes(q.object)) c.open_questions = Math.max(0, c.open_questions - 1); }));
  app.book.questions = app.book.questions.filter((q) => !match(q));
}
export function question(app, q, done) {
  const { t } = app;
  const key = `q:${q.id}`;
  const card = h("div", { class: `question${q.kind === "ai_guess" ? " guess" : ""}` });
  const send = async (answer, text) => {
    card.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    if (!await app.save("question/answer", { question_id: q.id, answer, ...(text && { text }) })) { card.querySelectorAll("button").forEach((b) => { b.disabled = false; }); return; }
    app.drafts.delete(key);
    dropQuestions(app, (x) => x.id === q.id);
    app.forget(q.object);
    app.toast(t("q.answered"));
    done?.();
  };
  const field = () => {
    const area = h("textarea", { rows: 2, "data-k": key, "aria-label": q.text, placeholder: t("q.ph"), oninput: (e) => { app.drafts.set(key, { text: e.target.value, base: "", object: q.object }); ok.disabled = !e.target.value.trim(); } });
    area.value = app.drafts.get(key)?.text || "";
    const ok = button(t("save"), () => send("text", area.value.trim()), "main");
    ok.disabled = !area.value.trim();
    return [area, h("div", { class: "row" }, ok, button(t("q.unknown"), () => send("unknown"), "quiet"), button(t("q.unimportant"), () => send("unimportant"), "quiet"))];
  };
  const subject = app.book.objects[q.object] || app.byChapter.has(q.object);
  card.append(h("p", { class: "ask" }, q.text));
  if (subject) card.append(h("p", { class: "about" }, ref(app, q.object, {}, look(app, q.object))));
  if (q.guess) card.append(h("blockquote", {}, q.guess, " ", origin(app, "ai_guess")));
  if (q.kind === "chapter") {
    card.append(h("div", { class: "row" }, app.byChapter.has(q.object) && button(t("q.sort"), () => moveDialog(app, app.byChapter.get(q.object)), "main", "move"), button(t("q.fits"), () => send("confirm"), "", "check"), button(t("q.unimportant"), () => send("unimportant"), "quiet")));
  } else if (q.guess && !app.drafts.has(key)) {
    const row = h("div", { class: "row" }, button(t("q.yes"), () => send("confirm"), "main", "check"),
      button(t("q.other"), () => { row.replaceWith(...field()); card.querySelector("textarea").focus(); }), button(t("q.unknown"), () => send("unknown"), "quiet"));
    card.append(row);
  } else card.append(...field());
  return card;
}

// ---- Eigene Texte: Notizen und Gründe
/**
 * Text ansehen, schreiben, ändern, löschen. Erkennt, wenn ihn inzwischen jemand anders geändert hat.
 * o: { key, text, label, add, placeholder, view(), send(text, expected), done(text), onclose, open }
 */
function ownText(app, o) {
  const { t } = app;
  const box = h("div", { class: "note" });
  const now = o.text ?? "";
  const show = () => box.replaceChildren(...(now ? [...o.view(), h("div", { class: "row meta" }, o.meta, button(t("edit"), () => edit(true), "quiet", "pen", { "data-k": `edit:${o.key}` }))] : [button(o.add, () => edit(true), "", "pen", { "data-k": `add:${o.key}` })]));
  const close = () => { app.drafts.delete(o.key); if (o.onclose) o.onclose(); else show(); };

  const send = async (text, expected) => {
    box.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    const r = await app.save(...o.send(text, expected));
    box.querySelectorAll("button").forEach((b) => { b.disabled = false; });
    if (!r) return;
    if (r.ok === false) { clash(text, r.current || ""); return; }
    app.drafts.delete(o.key);
    app.toast(t(text ? "saved" : "text.deleted"));
    o.done(text);
  };

  /** Beide Fassungen nebeneinander; nichts geht ohne Entscheidung verloren. */
  function clash(mine, theirs) {
    const side = (title, text, ...more) => h("div", {}, h("h4", {}, title), h("p", { class: "prose" }, text || t("clash.deleted")), h("div", { class: "row" }, ...more));
    box.replaceChildren(h("div", { class: "clash", role: "alert" }, h("p", {}, icon("warn"), t("clash.lead")), h("div", { class: "two" },
      side(t("clash.theirs"), theirs, button(t("clash.keep"), () => { app.drafts.delete(o.key); app.reload(); o.done(theirs); })),
      side(t("clash.mine"), mine, button(t("clash.use"), () => send(mine, theirs), "main"))),
    theirs && mine && button(t("clash.both"), () => { app.drafts.set(o.key, { text: `${theirs}\n\n${mine}`, base: theirs }); edit(true); }, "quiet")));
    box.querySelector("button").focus({ preventScroll: true });
  }

  function edit(focus) {
    const old = app.drafts.get(o.key);
    // Noch nichts getippt? Dann einfach mit der neuesten Fassung weiter.
    if (!old || old.text === old.base) app.drafts.set(o.key, { text: now, base: now });
    const d = app.drafts.get(o.key);
    const area = h("textarea", { rows: 4, "data-k": o.key, "aria-label": o.label, placeholder: o.placeholder, oninput: (e) => { app.drafts.set(o.key, { text: e.target.value }); ok.disabled = !e.target.value.trim(); } });
    area.value = d.text;
    const ok = button(t("save"), () => send(area.value.trim(), d.base), "main");
    ok.disabled = !area.value.trim();
    box.replaceChildren(d.base !== now ? h("p", { class: "stale" }, icon("warn"), t("clash.soon")) : "", area, h("div", { class: "row" }, ok, button(t("cancel"), close, "quiet"), now && button(t("del"), () => send("", d.base), "quiet bad")));
    if (focus) area.focus({ preventScroll: true });
  }
  if (o.open || app.drafts.has(o.key)) edit(false); else show();
  if (o.open) queueMicrotask(() => box.querySelector("textarea")?.focus({ preventScroll: true }));
  return box;
}

export function noteEditor(app, id, note, after, { open = false, onclose } = {}) {
  const { t } = app;
  return ownText(app, {
    key: `n:${id}`, text: note?.text, label: `${t("note.for")} ${nameOf(app, id)}`, add: t("note.add"), placeholder: t("note.ph"), open, onclose,
    view: () => [h("p", { class: "prose" }, note.text), note.stale && h("p", { class: "stale" }, icon("warn"), t("why.stale"))].filter(Boolean),
    meta: note && [origin(app, "owner"), h("span", {}, t.date(note.date, false))],
    send: (text, expected) => ["note/save", { object_id: id, text, expected }],
    done: (text) => {
      app.forget(id);
      // Eine Notiz erledigt die Frage nach dem Grund, Löschen kann sie zurückbringen.
      if (text) dropQuestions(app, (q) => q.object === id); else app.reload();
      if (after) after(); else app.render();
    },
  });
}

/** Grund aus beliebiger Quelle; nur eigene lassen sich ändern. Ohne r: neuer Grund. */
export function reasonEditor(app, id, r, after) {
  const { t } = app;
  return ownText(app, {
    key: `r:${id}:${r?.id || ""}`, text: r?.text, label: t("why.label", { name: nameOf(app, id) }), add: t("why.add"), placeholder: t("q.ph"),
    view: () => [reason(app, r)], meta: null,
    send: (text, expected) => ["reason/save", { object_id: id, ...(r?.id && { reason_id: r.id }), text, expected }],
    done: (text) => { app.forget(id); if (text) dropQuestions(app, (q) => q.object === id); else app.reload(); after(); },
  });
}
export const reason = (app, r) => h("div", { class: `reason${r.source === "ai_guess" ? " guess" : ""}` }, h("p", { class: "prose" }, r.text, " ", origin(app, r.source)), r.stale && h("p", { class: "stale" }, icon("warn"), app.t("why.stale")));
export const reasonBlock = (app, id, r, after) => (r.editable && r.id ? reasonEditor(app, id, r, after) : reason(app, r));

/** Knopf, der erst beim zweiten Druck handelt. */
export function sure(label, again, act, cls = "bad") {
  const b = button(label, () => { if (b.dataset.sure) { act(b); return; } b.dataset.sure = "1"; b.textContent = again; }, cls, null, { onblur: () => { delete b.dataset.sure; b.textContent = label; } });
  return b;
}

// ---- Themen ordnen
const themeOptions = (app, now) => COLORS.map((c) => h("option", { value: c, selected: c === colorOf(now) }, app.t(`col.${c}`)));

export function editDialog(app, ch) {
  const { t } = app;
  app.dialog(t("ch.edit"), (shut) => {
    const name = h("input", { type: "text", value: ch.title, maxlength: 80, required: true });
    const look = h("select", { onchange: () => pic.replaceChildren(vignette(look.value)) }, themeOptions(app, ch.color));
    const pic = h("div", { class: "pic" }, vignette(ch.color, "", ch.nth));
    const send = async (data) => { const r = await app.save("chapter/save", { chapter_id: ch.id, ...data }); if (r) { shut(); await app.reload(); app.toast(t("saved")); if (data.delete) app.go("/hausbuch"); } };
    return h("form", { class: "form", onsubmit: (e) => { e.preventDefault(); const title = name.value.trim(); if (title) send({ ...(title !== ch.title && { title }), ...(look.value !== colorOf(ch.color) && { color: look.value }) }); } },
      h("div", { class: "two" }, h("div", {}, h("label", {}, t("ch.name"), name), h("label", {}, t("ch.look"), look)), pic),
      h("div", { class: "row" }, h("button", { class: "btn main", type: "submit" }, t("save")), button(t("cancel"), shut, "quiet")),
      h("div", { class: "danger" }, h("p", {}, t("ch.dissolve_t")), sure(t("ch.dissolve"), t("ch.dissolve_sure"), () => send({ delete: true }))));
  });
}

export function moveDialog(app, ch, preset = null) {
  const { t } = app;
  app.dialog(t("ch.move"), (shut) => {
    const boxes = ch.objects.map((id) => [id, h("input", { type: "checkbox", checked: preset === id, onchange: check })]);
    const target = h("select", { onchange: () => { fresh.hidden = target.value !== "+"; check(); if (!fresh.hidden) title.focus(); } },
      app.book.chapters.filter((c) => c.id !== ch.id).map((c) => h("option", { value: c.id }, c.title)), h("option", { value: "+" }, t("ch.new")));
    const title = h("input", { type: "text", maxlength: 80, oninput: check });
    const fresh = h("label", { hidden: target.value !== "+" }, t("ch.new_name"), title);
    const go = h("button", { class: "btn main", type: "submit" }, t("ch.do_move"));
    const picked = () => boxes.filter(([, b]) => b.checked).map(([id]) => id);
    function check() { go.disabled = !picked().length || (target.value === "+" && !title.value.trim()); }
    check();
    return h("form", { class: "form", onsubmit: async (e) => {
      e.preventDefault();
      const ids = picked();
      go.disabled = true;
      const r = await app.save("chapter/save", target.value === "+" ? { title: title.value.trim(), color: colorOf(ch.color), add: ids } : { chapter_id: target.value, add: ids })
        && await app.save("chapter/save", { chapter_id: ch.id, remove: ids });
      if (!r) { check(); return; }
      shut(); await app.reload(); app.toast(t("ch.moved", { n: ids.length }));
      if (!app.byChapter.has(ch.id) && location.pathname === chPath(ch.id)) app.go("/hausbuch");
    } },
    h("fieldset", { class: "pick" }, h("legend", {}, t("ch.choose")), boxes.map(([id, b]) => h("label", {}, b, h("span", {}, nameOf(app, id), h("small", {}, t(`k.${kindOf(app, id)}`)))))),
    h("label", {}, t("ch.to"), target), fresh, h("div", { class: "row" }, go, button(t("cancel"), shut, "quiet")));
  });
}

// ---- Befunde und Änderungen
export function finding(app, f, self = false) {
  const { t } = app;
  const sev = ["warning", "hint", "info"].includes(f.severity) ? f.severity : "info";
  const el = h("article", { class: `finding s-${sev}` });
  const set = async (ignored, reason) => { const r = await app.save("finding/ignore", { finding_id: f.id, ignored, ...(reason && { reason }) }); if (r) { f.ignored = ignored; app.render(); } };
  const row = h("div", { class: "row" }, app.book.objects[f.object] && !self && ref(app, f.object, { class: "btn" }, look(app, f.object)),
    f.ignored ? button(t("f.unignore"), () => set(false), "quiet") : button(t("f.ignore"), () => {
      const why = h("input", { type: "text", maxlength: 200, "aria-label": t("f.why"), placeholder: t("f.why") });
      row.replaceWith(h("form", { class: "row", onsubmit: (e) => { e.preventDefault(); set(true, why.value.trim()); } }, why, h("button", { class: "btn main", type: "submit" }, t("f.ignore"))));
      why.focus();
    }, "quiet"));
  el.append(icon(sev === "warning" ? "warn" : "info", "sev"), h("div", {}, h("h3", {}, f.title), f.detail && h("p", {}, f.detail), f.check && h("p", { class: "check" }, h("b", {}, `${t("f.check")}: `), f.check),
    h("p", { class: "meta" }, t(`f.${["high", "medium", "low"].includes(f.certainty) ? f.certainty : "low"}`)), row));
  return el;
}

const text = (v) => (v == null || v === "" ? "–" : typeof v === "object" ? JSON.stringify(v) : String(v));
export function change(app, c, brief) {
  const { t } = app;
  const type = ["added", "changed", "removed", "renamed"].includes(c.type) ? c.type : "changed";
  return h("article", { class: `change t-${type}` }, h("span", { class: "tag" }, t(`c.${type}`)), h("div", {}, h("h3", {}, type === "removed" ? c.name : ref(app, c.object, {}, c.name)),
    !brief && c.details?.length ? h("dl", {}, c.details.map((d) => [h("dt", {}, d.label), h("dd", {}, d.old != null && h("del", {}, h("span", { class: "sr" }, `${t("c.was")}: `), text(d.old)), " ", d.new != null && h("ins", {}, h("span", { class: "sr" }, `${t("c.now")}: `), text(d.new)))])) : null));
}

export function source(app, o) {
  const { t } = app;
  const src = o.source || {};
  const type = ["ui", "yaml", "blueprint", "integration", "external"].includes(src.type) ? src.type : "integration";
  const spot = [src.file && `${src.file}${src.line ? `:${src.line}` : ""}`, src.blueprint].filter(Boolean);
  return { label: t(`src.${type}`), type, spot };
}
