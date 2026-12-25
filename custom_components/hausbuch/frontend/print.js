// Druckfassung und Dateiausgabe. Gedruckt wird aus einem eigenen Rahmen, weil HA selbst nur den sichtbaren Ausschnitt druckt.
const Q = new URL(import.meta.url).search;
const { h, colorOf, LOGIC } = await import(`./base.js${Q}`);
const { picture, vignette } = await import(`./house.js${Q}`);
const { draw } = await import(`./flow.js${Q}`);
const { origin, prose, button, reason, source, loadMany } = await import(`./common.js${Q}`);
const { steps, named } = await import(`./detail.js${Q}`);
const { PRINT, FLOW } = await import(`./style.js${Q}`);

function sheet(app, full, loaded) {
  const { t, book } = app;
  const part = (key, ...kids) => { const k = kids.flat().filter(Boolean); return k.length ? h("section", {}, h("h3", {}, t(`s.${key}`)), k) : null; };
  return h("div", { class: "paper" },
    h("section", { class: "title" }, picture({ dark: false }), h("h1", {}, book.meta.location ? t("home.title", { name: book.meta.location }) : t("home.title0")), book.overview?.text ? prose(app, book.overview) : h("p", {}, t("home.lead")), h("p", { class: "small" }, t("cov.when", { date: t.date(book.meta.created), v: book.meta.ha_version, s: Math.max(.1, Math.round((book.meta.duration_ms || 0) / 100) / 10) }))),
    emergency(app),
    h("section", { class: "toc" }, h("h2", {}, t("p.contents")), h("ol", {}, book.emergency && h("li", {}, t("nav.emergency")), book.chapters.map((c) => h("li", {}, c.title)), book.energy?.length > 0 && h("li", {}, t("nav.energy")), yamlItems(book).length > 0 && h("li", {}, t("nav.yaml")), h("li", {}, t("pt.title")), book.access && h("li", {}, t("nav.access"))),
      h("dl", {}, ["rule", "owner", "ai", "ai_guess"].map((o) => [h("dt", {}, origin(app, o)), h("dd", {}, t(`origin.${o}_t`))]))),
    book.chapters.map((c) => {
      const objs = c.objects.map((id) => book.objects[id]).filter(Boolean);
      const pic = draw(app, named(app, c.flow), 680);
      return h("article", { class: `c-${colorOf(c.color)}` }, h("div", { class: "ahead" }, vignette(c.color, "", c.nth), h("h2", {}, c.title)),
        part("what", prose(app, c.summary)), part("use", c.operation.length > 0 && h("ul", {}, c.operation.map((o) => h("li", {}, o.text)))), part("flow", pic),
        part("why", objs.flatMap((o) => (loaded.get(o.id)?.reasons || []).map((r) => h("div", {}, h("b", {}, o.name), reason(app, r))))),
        part("notes", objs.flatMap((o) => (loaded.get(o.id)?.notes || []).map((n) => h("div", {}, h("b", {}, o.name), h("p", { class: "prose" }, n.text, " ", origin(app, "owner")))))),
        part("limits", c.limits?.length > 0 && h("ul", {}, c.limits.map((l) => h("li", {}, l.replace(/^(Hier endet die Sicht|The view ends here):\s*/, ""))))),
        full && objs.map((o) => { const s = source(app, o), f = loaded.get(o.id); return h("section", { class: "part" }, h("h3", {}, o.name), h("p", { class: "small" }, `${t(`k.${o.kind}`)}. ${s.label}`, s.spot.map((x) => [" ", h("code", {}, x)]), " ", h("code", {}, o.id)), o.summary && h("p", {}, o.summary), LOGIC.has(o.kind) && f?.steps?.length > 0 && steps(app, f.steps, true)); }));
    }), power(app), files(app), tech(app), keys(app));
}

const yamlItems = (book) => Object.values(book.objects).filter((o) => o.kind === "entity" && o.section && o.source?.file);

/** Energie-Dashboard: jeder Wert mit seiner Herkunft. */
function power(app) {
  const { t, book } = app;
  if (!book.energy?.length) return null;
  const word = (key, rest) => (t.has(key) ? t(key) : String(rest).replace(/_/g, " "));
  const from = (n) => h("li", {}, h("b", {}, book.objects[n.id]?.name || n.id), " ", book.objects[n.id]?.section ? book.objects[n.id].summary : "", n.kids.length > 0 && h("ul", {}, n.kids.map(from)));
  return h("article", {}, h("div", { class: "ahead" }, h("h2", {}, t("nav.energy"))), book.energy.map((s) => h("section", { class: "part" }, h("h3", {}, s.name || word(`en.${s.type}`, s.type)),
    s.rows.map((r) => h("div", {}, h("p", { class: "small" }, word(t.has(`er.${s.type}.${r.role}`) ? `er.${s.type}.${r.role}` : `er.${r.role}`, r.role)), r.from ? h("ul", {}, from(r.from)) : h("p", {}, String(r.value)))))));
}

/** Notfallseite. Leere Antworten bekommen Platz zum Ausfüllen von Hand. */
function emergency(app) {
  const { t, book } = app, e = book.emergency;
  if (!e) return null;
  return h("article", { class: "emergency" }, h("div", { class: "ahead" }, h("h2", {}, t("nav.emergency"))),
    h("section", {}, h("h3", {}, t("em.steps")), h("ol", {}, e.steps.map((x) => h("li", {}, x)))),
    e.own.map((x) => h("section", { class: "part" }, h("h3", {}, x.question), x.text ? h("p", { class: "prose" }, x.text) : [h("p", { class: "small" }, x.hint), h("div", { class: "blank" })])),
    e.facts.length > 0 && h("section", {}, h("h3", {}, t("em.facts")), h("ul", {}, e.facts.map((f) => h("li", {}, h("b", {}, f.label), " ", f.text)))));
}

/** In YAML angelegte Entitäten nach Datei. */
function files(app) {
  const { t, book } = app, by = new Map();
  yamlItems(book).forEach((o) => by.set(o.source.file, [...(by.get(o.source.file) || []), o]));
  return by.size ? h("article", {}, h("div", { class: "ahead" }, h("h2", {}, t("nav.yaml"))), [...by].map(([file, xs]) => h("section", {}, h("h3", {}, file), h("ul", {}, xs.map((o) => h("li", {}, h("b", {}, o.name), " ", o.summary, " ", h("code", {}, `${o.id}${o.source.line ? ` · ${o.source.line}` : ""}`))))))) : null;
}

/** Integrationen und Apps in Kurzform. Einstellungen stehen in der Datei und auf den Seiten. */
function tech(app) {
  const { t, book } = app;
  const list = (key, items) => items?.length > 0 && h("section", {}, h("h3", {}, t(`pt.${key}`)), h("ul", {}, items.map((i) => h("li", {}, h("b", {}, i.name), " ", book.objects[i.id]?.summary))));
  return h("article", {}, h("div", { class: "ahead" }, h("h2", {}, t("pt.title"))), list("integrations", book.integrations), list("apps", book.apps));
}

/** Zugänge für den Ausdruck: wo sie stehen, nie der Wert. */
function keys(app) {
  const { t, book } = app, a = book.access;
  if (!a) return null;
  const at = (s) => t("ac.line", { f: s.file, n: s.line });
  const list = (key, items, make) => items?.length ? h("section", {}, h("h3", {}, t(`ac.${key}`)), h("ul", {}, items.map((i) => h("li", {}, make(i))))) : null;
  return h("article", {}, h("div", { class: "ahead" }, h("h2", {}, t("nav.access"))), h("p", {}, t("ac.lead")),
    list("own", a.own, (o) => [h("b", {}, o.title), ` ${[o.where, o.text].filter(Boolean).join(" – ")}`]),
    list("accounts", a.accounts?.filter((u) => u.active), (u) => `${u.name} (${t(u.owner ? "ac.owner" : u.admin ? "ac.admin" : "ac.user")})`),
    list("services", a.services, (s) => [h("b", {}, s.name), ` ${[s.title !== s.name && s.title, s.account && t("ac.account", { x: s.account }), s.host && t("ac.host", { x: s.host }), s.file && t("ac.stored", { file: s.file, f: (s.fields || []).join(", ") })].filter(Boolean).join(", ")}`]),
    list("secrets", a.secrets, (s) => [h("b", {}, s.name), ` ${at(s)}`]),
    list("plain", a.plain, (p) => [h("b", {}, p.name || t(p.kind === "comment" ? "ac.comment" : "ac.intext")), ` ${at(p)}`]),
    h("p", { class: "small" }, t("ac.apps")));
}

/** Eigenen Rahmen füllen und drucken. */
async function paper(app, make) {
  const { t, book } = app;
  const frame = h("iframe", { "aria-hidden": "true", tabindex: "-1", title: t("p.preview") });
  frame.style.cssText = "position:fixed;left:-9999px;top:0;width:794px;height:1123px;border:0";
  document.body.append(frame);
  const doc = frame.contentDocument;
  doc.title = `${t("app")} ${book.meta.location || ""} ${String(book.meta.created).slice(0, 10)}`.trim();
  doc.documentElement.lang = t.lang;
  doc.head.append(h("style", {}, PRINT + FLOW));
  doc.body.append(make());
  await Promise.all([...doc.images].map((i) => i.decode().catch(() => {})));
  if (!frame.contentWindow?.print) { app.toast(t("p.fail"), true); frame.remove(); return; }
  const title = document.title;
  document.title = doc.title;
  const end = () => { document.title = title; setTimeout(() => frame.remove(), 500); };
  frame.contentWindow.addEventListener("afterprint", end, { once: true });
  try { frame.contentWindow.focus(); frame.contentWindow.print(); } catch { app.toast(t("p.fail"), true); end(); }
}

/** Nur die Notfallseite: zwei Blätter, die neben den Sicherungskasten passen. */
export const printEmergency = (app) => paper(app, () => h("div", { class: "paper" }, emergency(app)));

export function printView(app) {
  const { t, book } = app;
  const opt = (app.ui.print ??= { size: "short", level: "owner" });
  let off = false;
  app.onclean(() => { off = true; });
  const radio = (name, value) => h("label", { class: "choice" }, h("input", { type: "radio", name, value, checked: opt[name] === value, onchange: () => { opt[name] = value; } }), h("span", {}, t(`p.${value}`), h("small", {}, t(`p.${value}_t`))));
  const note = h("p", { class: "facts", role: "status" });

  const go = button(t("p.go"), async () => {
    go.disabled = true;
    const ids = [...new Set(book.chapters.flatMap((c) => c.objects))].filter((id) => book.objects[id]);
    const loaded = new Map();
    let at = 0, bad = 0;
    await loadMany(app, ids, (id, f) => { at++; f ? loaded.set(id, f) : bad++; note.textContent = t("p.prep", { at, n: ids.length }); }, () => off);
    if (off) return;
    note.textContent = bad ? t("p.unfinished", { n: bad }) : "";
    go.disabled = false;
    await paper(app, () => sheet(app, opt.size === "full", loaded));
  }, "main", "print");

  const file = (format, label) => button(t(label), async (e) => {
    const b = e.currentTarget;
    b.disabled = true;
    const r = await app.try(() => app.ws("export", { format, level: opt.level }));
    b.disabled = false;
    if (!r) return;
    const url = URL.createObjectURL(new Blob([r.content], { type: format === "html" ? "text/html" : "text/markdown" }));
    const a = h("a", { href: url, download: String(r.filename).replace(/[/\\]/g, "_") });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }, "", "save");

  return h("div", { class: "printpage" }, h("div", { class: "phead" }, h("h1", {}, t("p.title")), h("p", {}, t("p.lead"))),
    h("div", { class: "two" }, h("fieldset", {}, h("legend", {}, t("p.paper")), radio("size", "short"), radio("size", "full"), h("div", { class: "row" }, go), note),
      h("fieldset", {}, h("legend", {}, t("p.file")), radio("level", "owner"), radio("level", "public"), h("div", { class: "row" }, file("html", "p.html"), file("markdown", "p.md")))));
}
