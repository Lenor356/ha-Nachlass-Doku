// Hausbuch: Einstieg der Oberfläche. Webkomponente ohne Bauschritt, Daten nur über die Verbindung von Home Assistant.
// Die Versionsangabe (?v=…) wandert an alle Teile weiter, damit der Browser nach einem Update nichts Altes mischt.
const Q = new URL(import.meta.url).search;
const [{ h, icon, safePath, translator, debounce }, { CSS }, views, detail, { printView }] = await Promise.all(
  ["base", "style", "views", "detail", "print"].map((n) => import(`./${n}.js${Q}`)));

// Überlebt den Wechsel zu einer anderen HA-Seite und zurück
const UI = { open: new Set(), lists: new Map() };

/** Angefangene Texte. Liegen in sessionStorage, damit sie auch ein Neuladen der Seite überstehen. */
class Drafts {
  #map = new Map(); #later;
  constructor() {
    try { for (const [k, v] of Object.entries(JSON.parse(sessionStorage.getItem("hausbuch-drafts") || "{}"))) if (typeof v?.text === "string" && v.text !== v.base) this.#map.set(k, v); } catch { /* gesperrt oder beschädigt: ohne Gedächtnis weiter */ }
  }
  #store() {
    clearTimeout(this.#later);
    this.#later = setTimeout(() => this.flush(), 150);
  }
  flush() { try { sessionStorage.setItem("hausbuch-drafts", JSON.stringify(Object.fromEntries(this.#map))); } catch { /* siehe oben */ } }
  has(k) { return this.#map.has(k); }
  get(k) { return this.#map.get(k); }
  /** base = Fassung, die beim Öffnen gespeichert war; daran erkennt der Kern fremde Änderungen. */
  set(k, v) { this.#map.set(k, { ...this.#map.get(k), ...v }); this.#store(); }
  delete(k) { this.#map.delete(k); this.#store(); }
  keys() { return [...this.#map.keys()]; }
  clear() { this.#map.clear(); this.flush(); }
}

const NAV = ["home", "emergency", "rooms", "automations", "scripts", "helpers", "energy", "yaml", "parts", "lookup", "access", "findings", "changes"];
/** Zu welchem Reiter eine Objektseite gehört. */
const HOME_OF = { automation: "automations", script: "scripts", scene: "scripts", helper: "helpers", integration: "parts", app: "parts" };

class HausbuchPanel extends HTMLElement {
  #hass; #route; #narrow = false; #root; #main; #live; #bar; #unsub; #clean = []; #full = new Map(); #timer; #key; #path; #loading; #again = false; #alive = false; #epoch = 0; #old = new Map(); #rev; #want = null; #limit; #count = 0; #conn; #beat; #scrolled; #own;

  constructor() {
    super();
    this.#root = this.attachShadow({ mode: "open" });
    const self = this;
    // Alles, was die Ansichten brauchen
    this.app = {
      book: undefined, status: null, fault: null, drafts: new Drafts(), names: Object.create(null), ui: UI, offline: false, t: translator("en"),
      get hass() { return self.#hass; },
      get dark() { return !!self.#hass?.themes?.darkMode; },
      ws: (type, data) => self.#hass.callWS({ type: `hausbuch/${type}`, ...data }),
      go: (path) => self.#go(path),
      link: (path, props, ...kids) => self.#link(path, props, kids),
      info: (entityId) => self.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId } })),
      full: (id) => self.#object(id),
      /** Letzter bekannter Stand, damit beim Nachladen nichts zusammenklappt. */
      peek: (id) => self.#old.get(id),
      forget: (id) => self.#full.delete(id),
      listKey: () => `${self.#path}#${self.#count++}`,
      hold: (fn) => self.#hold(fn),
      /** Schreibbefehl. null = nicht gespeichert (schon gemeldet), sonst die Antwort, auch bei „conflict“. */
      save: async (type, data) => {
        let r;
        try { r = await self.app.ws(type, data); } catch (e) {
          if (e?.code === "not_found") { self.#toast(self.app.t("err.gone"), true); self.#loadBook(); } else self.#toast(self.app.t("err.save"), true);
          return null;
        }
        if (r?.ok === false && r.reason !== "conflict") { self.#toast(self.app.t(r.reason === "storage" ? "err.storage" : "err.save"), true); return null; }
        return r || {};
      },
      reload: () => self.#loadBook(),
      render: () => self.#render(true),
      run: (ai) => self.#run(ai),
      cancel: () => self.app.try(() => self.app.ws("cancel")),
      toast: (text) => self.#toast(text),
      dialog: (title, make) => self.#dialog(title, make),
      onclean: (fn) => self.#clean.push(fn),
      observe: (el, fn, margin = "500px") => {
        const o = new IntersectionObserver((es) => es.some((e) => e.isIntersecting) && fn(), { root: self, rootMargin: margin });
        o.observe(el); self.#clean.push(() => o.disconnect()); return o;
      },
      resize: (el, fn) => {
        const o = new ResizeObserver((es) => fn(es[es.length - 1].contentRect.width));
        o.observe(el); self.#clean.push(() => o.disconnect());
      },
      try: async (fn) => { try { return await fn(); } catch (e) { self.#toast(self.app.t("err.action", { msg: e?.message || e?.code || String(e) }), true); return null; } },
    };
    this.#root.append(h("style", {}, CSS));
    this.#bar = h("header", { class: "bar" });
    this.#live = h("div", { class: "live" });
    this.#main = h("main", { id: "main", tabindex: "-1" });
    this.#root.append(h("div", { class: "wrap" }, this.#bar, this.#live, this.#main), h("div", { class: "toasts", role: "status", "aria-live": "polite" }));
    // Leseposition je Verlaufseintrag merken. Während sie wiederhergestellt wird, nichts überschreiben.
    this.addEventListener("scroll", () => { clearTimeout(this.#scrolled); this.#scrolled = setTimeout(() => this.#keepTop(), 200); }, { passive: true });
    for (const e of ["wheel", "touchstart", "pointerdown", "keydown"]) this.addEventListener(e, () => { this.#want = null; }, { passive: true });
    new ResizeObserver(() => this.#settle()).observe(this.#main);
  }

  #keepTop() {
    if (!this.#alive || this.#want != null || !location.pathname.startsWith("/hausbuch")) return;
    try { history.replaceState({ ...history.state, hbTop: Math.round(this.scrollTop) }, ""); } catch { /* Browser bremst zu viele Aufrufe */ }
  }
  /** Inhalte kommen nach und nach; so lange nachrücken, bis die alte Stelle erreicht ist oder jemand selbst rollt. */
  #settle() {
    if (this.#want == null) return;
    this.scrollTop = this.#want;
    if (Math.abs(this.scrollTop - this.#want) < 2 && this.app.book) { const w = this.#want; setTimeout(() => { if (this.#want === w) this.#want = null; }, 600); }
  }

  // ---- Eigenschaften von HA. hass kommt mehrmals je Sekunde, gezeichnet wird nur bei echten Unterschieden.
  set hass(hass) {
    const old = this.#hass;
    this.#hass = hass;
    if (this.#look() && old) this.#render(true);
    if (hass.dockedSidebar !== old?.dockedSidebar) this.#drawBar();
    if (this.#alive && !this.#unsub) this.#start();
  }
  get hass() { return this.#hass; }

  /** Sprache wie im Buch (Einstellung der Integration), Hell/Dunkel wie in HA. Meldet, ob sich etwas geändert hat. */
  #look() {
    const lang = this.app.status?.language || this.app.book?.meta?.language || this.#hass.locale?.language || this.#hass.language;
    const dark = !!this.#hass.themes?.darkMode;
    const key = `${lang}|${dark}`;
    if (key === this.#key) return false;
    this.#key = key;
    this.app.t = translator(lang);
    this.toggleAttribute("dark", dark);
    this.lang = this.app.t.lang;
    return true;
  }
  set route(route) {
    this.#route = route;
    const path = route?.path || "";
    if (path !== this.#path) { this.#path = path; this.#render(false); }
  }
  get route() { return this.#route; }
  set narrow(v) { if (v !== this.#narrow) { this.#narrow = v; this.toggleAttribute("narrow", !!v); this.#drawBar(); } }
  get narrow() { return this.#narrow; }
  set panel(p) { this._panel = p; }
  get panel() { return this._panel; }

  connectedCallback() {
    // HA legt das Element an, bevor dieses Modul fertig geladen ist. Schon gesetzte Werte durch die Setter schicken.
    for (const p of ["hass", "narrow", "route", "panel"]) if (Object.hasOwn(this, p)) { const v = this[p]; delete this[p]; this[p] = v; }
    this.#alive = true;
    if (this.#hass) { this.#render(false); this.#start(); }
    addEventListener("pagehide", this.#leave);
  }
  #leave = () => this.app.drafts.flush();

  disconnectedCallback() {
    this.#alive = false;
    this.#epoch++;
    clearTimeout(this.#timer); clearTimeout(this.#beat);
    removeEventListener("pagehide", this.#leave);
    this.app.drafts.flush();
    this.#conn?.removeEventListener?.("ready", this.#ready); this.#conn?.removeEventListener?.("disconnected", this.#lost); this.#conn = null;
    this.#sweep();
    const un = this.#unsub;
    this.#unsub = null;
    Promise.resolve(un).then((f) => f?.()).catch(() => {});
    this.#root.querySelectorAll("dialog").forEach((d) => d.remove());
  }

  // ---- Daten
  #lost = () => { this.app.offline = true; this.#drawLive(); };
  #ready = () => { this.#restart(); };
  #restart() {
    const un = this.#unsub;
    this.#unsub = null;
    Promise.resolve(un).then((f) => f?.()).catch(() => {});
    if (this.#alive) this.#start();
  }

  #start() {
    const epoch = ++this.#epoch;
    const conn = this.#hass.connection;
    clearTimeout(this.#timer); clearTimeout(this.#beat);
    if (this.#conn !== conn) {
      this.#conn = conn;
      conn.addEventListener?.("ready", this.#ready); conn.addEventListener?.("disconnected", this.#lost);
    }
    // Nach einem HA-Neustart selbst neu anmelden: Die Integration ist dann oft noch nicht bereit, und das
    // automatische Wiederanmelden der Verbindung versucht es nur einmal.
    const sub = conn.subscribeMessage((s) => epoch === this.#epoch && this.#onStatus(s), { type: "hausbuch/subscribe" }, { resubscribe: false });
    this.#unsub = sub;
    sub.then(() => this.app.ws("status")).then((s) => { if (epoch === this.#epoch) this.#onStatus(s); }).catch(() => {
      if (epoch !== this.#epoch) return;
      // Ist das Buch schon da, bleibt es lesbar; sonst eine eigene Seite.
      if (this.app.book) this.#lost(); else { this.app.fault = "conn"; this.#render(true); }
      this.#timer = setTimeout(() => { if (epoch === this.#epoch) this.#restart(); }, 5000);
    });
  }

  /** Wurde die Integration neu geladen, kommen keine Ereignisse mehr. Ab und zu nachsehen und dann neu anmelden. */
  #pulse() {
    clearTimeout(this.#beat);
    const epoch = this.#epoch;
    this.#beat = setTimeout(() => {
      if (epoch !== this.#epoch) return;
      if (document.hidden) { this.#pulse(); return; }
      this.app.ws("status").then((s) => { if (epoch !== this.#epoch) return; if (s.revision !== this.app.status?.revision || s.running !== this.app.status?.running) this.#restart(); else this.#pulse(); }).catch(() => { if (epoch === this.#epoch) this.#restart(); });
    }, 45000);
  }

  #onStatus(s) {
    if (!s) return;
    const was = this.app.status;
    const hadFault = this.app.fault;
    const wasOffline = this.app.offline;
    // Nach einem Update läuft in einer offenen Seite noch das alte Programm.
    this.#own ??= s.version; this.app.stale = !!s.version && this.#own !== s.version;
    this.app.status = s; this.app.fault = null; this.app.offline = false;
    const relook = this.#look();
    this.#pulse();
    clearTimeout(this.#timer);
    // Netz mit doppeltem Boden: Falls ein Ereignis verloren geht, fragt die Seite während des Laufs nach.
    if (s.running) this.#timer = setTimeout(() => this.app.ws("status").then((x) => this.#alive && this.#onStatus(x)).catch(() => {}), 4000);
    const ended = was?.running && !s.running;
    if (ended && (!s.last_error || s.last_error === "ai_cancelled")) this.#toast(this.app.t("run.done"));
    const fresh = s.revision != null && s.revision !== this.#rev;
    if (s.has_book && (!this.app.book || ended || fresh || (wasOffline && s.revision == null))) { this.#rev = s.revision; if (relook) this.#render(true); else this.#drawLive(); this.#loadBook(); return; }
    if (!s.has_book) this.app.book = null;
    this.#rev = s.revision;
    const big = relook || !was || hadFault || was.running !== s.running || was.last_error !== s.last_error || was.save_failed !== s.save_failed || was.has_book !== s.has_book;
    if (big) this.#render(true); else this.#drawLive();
  }

  #loadBook() {
    // Kommt während des Ladens noch eine Änderung, danach noch einmal laden
    if (this.#loading) { this.#again = true; return this.#loading; }
    this.#loading = this.app.ws("book").then((b) => {
      if (b) b.objects = Object.assign(Object.create(null), b.objects); // Kennungen wie "__proto__" treffen nichts
      this.app.book = b; this.app.byChapter = new Map((b?.chapters || []).map((c) => [c.id, c]));
      const nth = {};
      for (const c of b?.chapters || []) { nth[c.color] = (nth[c.color] ?? -1) + 1; c.nth = nth[c.color]; }
      this.#full.clear();
      this.#rescue();
      this.#look();
    }).catch(() => { if (this.app.book === undefined) this.app.fault = "conn"; }).finally(() => {
      this.#loading = null;
      if (this.#again) { this.#again = false; if (this.#alive) this.#loadBook(); return; }
      if (this.#alive) this.#render(true);
    });
    return this.#loading;
  }

  /** Frage wurde anderswo beantwortet: Der angefangene Text zieht zum Grund des Objekts um, statt zu verschwinden. */
  #rescue() {
    const { app } = this;
    if (!app.book) return;
    const open = new Set(app.book.questions.map((q) => `q:${q.id}`));
    for (const k of app.drafts.keys()) {
      const d = app.drafts.get(k);
      if (!k.startsWith("q:") || open.has(k)) continue;
      app.drafts.delete(k);
      if (!d.text.trim() || !app.book.objects[d.object] || app.drafts.has(`r:${d.object}:`)) continue;
      app.drafts.set(`r:${d.object}:`, { text: d.text, base: "" });
      this.#toast(app.t("q.moved", { name: app.book.objects[d.object].name }), true);
    }
  }

  #object(id) {
    if (!this.#full.has(id)) {
      const p = this.app.ws("object", { object_id: id });
      p.then((f) => { Object.assign(this.app.names, f?.names); this.#old.set(id, f); }).catch(() => this.#full.delete(id));
      this.#full.set(id, p);
    }
    return this.#full.get(id);
  }

  async #run(ai) {
    const r = await this.app.try(() => this.app.ws("run", ai == null ? {} : { ai }));
    if (r && !r.started) this.#toast(this.app.t.has(`run.${r.reason}`) ? this.app.t(`run.${r.reason}`) : this.app.t("run.not", { msg: r.reason || "" }), true);
    if (r?.started) this.app.ws("status").then((s) => this.#onStatus(s)).catch(() => {});
  }

  // ---- Wege
  #go(path) {
    clearTimeout(this.#scrolled); this.#keepTop();
    history.pushState(null, "", path);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  /** Link nur auf bekannte Pfade; ist der Pfad fremd, bleibt es einfacher Text. */
  #link(path, props, kids) {
    const ok = safePath(path, this.#hass?.panels);
    if (!ok) return h("span", { class: props?.class }, ...kids);
    return h("a", { ...props, href: ok, onclick: (e) => {
      props?.onclick?.(e);
      if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault(); this.#go(ok);
    } }, ...kids);
  }

  // ---- Zeichnen
  #sweep() { this.#clean.splice(0).forEach((f) => f()); }

  /** Etwas umbauen, ohne dass Eingabestelle und Textmarke verloren gehen. */
  #hold(fn) {
    const active = this.#root.activeElement;
    const mark = active?.dataset?.k, sel = active?.selectionStart, end = active?.selectionEnd;
    fn();
    const el = mark && this.#root.activeElement !== active && [...this.#root.querySelectorAll("[data-k]")].find((x) => x.dataset.k === mark);
    if (!el) return;
    el.focus({ preventScroll: true });
    if (sel != null) try { el.setSelectionRange(sel, end); } catch { /* Feldart ohne Textmarke */ }
  }

  #render(keep) {
    if (!this.#hass || !this.#alive) return;
    const { app } = this;
    const active = this.#root.activeElement;
    const top = keep ? this.#want ?? this.scrollTop : Number(history.state?.hbTop) || 0;
    const draw = () => {
      this.#sweep();
      this.#count = 0;
      this.#drawBar(); this.#drawLive();
      let view;
      try { view = this.#view(); } catch (e) {
        console.error("Hausbuch", e);
        view = views.message(app, "warn", app.t("err.load"), e.message);
      }
      this.#main.replaceChildren(view);
    };
    if (keep) this.#hold(draw);
    else {
      draw();
      if (active && active !== this.#root.querySelector(".find input")) this.#main.focus({ preventScroll: true });
    }
    clearTimeout(this.#limit);
    this.scrollTop = top;
    this.#want = top > 0 ? top : null;
    this.#limit = setTimeout(() => { this.#want = null; }, 8000);
    this.#settle();
  }

  #parts() { return (this.#path || "").split("/").filter(Boolean).map((x) => { try { return decodeURIComponent(x); } catch { return x; } }); }

  #view() {
    const { app } = this;
    if (app.fault) return views.fault(app);
    if (!app.status || app.book === undefined) return views.loading(app);
    if (!app.book) return views.firstRun(app);
    const [page = "home", ...rest] = this.#parts();
    const id = rest.join("/");
    if (page === "chapter") { const c = app.byChapter.get(id); return c ? detail.chapter(app, c) : views.gone(app); }
    if (page === "object") return app.book.objects[id] ? detail.object(app, app.book.objects[id]) : views.gone(app);
    if (page === "print") return printView(app);
    if (page === "search") return views.search(app, id);
    return Object.hasOwn(views.pages, page) ? views.pages[page](app, id) : views.gone(app);
  }

  #drawBar() {
    if (!this.#hass) return;
    const { app } = this, { t } = app;
    const [page = "home", ...rest] = this.#parts();
    const typed = this.#root.querySelector(".find input");
    const has = !!app.book && !app.fault;
    const showMenu = this.#narrow || this.#hass.dockedSidebar === "always_hidden";
    const find = has && (typed || h("input", {
      type: "search", autocomplete: "off", spellcheck: "false", "data-k": "find",
      oninput: debounce(() => {
        // Nicht e.target: nach dem Ereignis zeigt es im Shadow DOM auf die ganze Seite
        const q = this.#root.querySelector(".find input")?.value.trim();
        const now = this.#parts()[0] === "search";
        if (!q) { if (now) this.#go("/hausbuch"); return; }
        const path = `/hausbuch/search/${encodeURIComponent(q)}`;
        // Weitertippen ersetzt den Eintrag, damit „Zurück“ nicht durch jeden Buchstaben führt
        if (now) { history.replaceState(null, "", path); window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: true } })); } else this.#go(path);
      }, 250),
    }));
    if (find) {
      find.placeholder = t(this.#narrow ? "search" : "search.ph"); find.setAttribute("aria-label", t("search"));
      if (page === "search" ? !find.value : true) { if (this.#root.activeElement !== find) find.value = page === "search" ? rest.join("/") : ""; }
    }
    const nav = has && h("nav", { "aria-label": t("nav.main") }, NAV.filter((n) => n !== "energy" || app.book.energy?.length).map((n) => app.link(n === "home" ? "/hausbuch" : `/hausbuch/${n}`, { "aria-current": n === page || (page === "object" && (rest.join("/") === "dashboard:energy" ? "energy" : HOME_OF[app.book.objects[rest.join("/")]?.kind]) === n) ? "page" : null }, t(`nav.${n}`))));
    const menu = h("div", { class: "pop", hidden: true, role: "group", "aria-label": t("actions") },
      h("button", { type: "button", onclick: () => views.askRun(app) }, icon("refresh"), t("run.again")),
      app.link("/hausbuch/print", {}, icon("print"), t("p.title")),
      app.link("/hausbuch/texts", {}, icon("person"), t("own.title")),
      app.link("/config/integrations/integration/hausbuch", {}, icon("config"), t("ai.settings")));
    const dots = h("button", { class: "round", type: "button", "aria-label": t("actions"), "aria-expanded": "false", onclick: () => toggle(menu.hidden) }, icon("dots"));
    const toggle = (on) => { menu.hidden = !on; dots.setAttribute("aria-expanded", String(on)); };
    const box = has && h("div", { class: "popwrap", onfocusout: (e) => { if (e.relatedTarget && !box.contains(e.relatedTarget)) toggle(false); }, onkeydown: (e) => { if (e.key === "Escape") { toggle(false); dots.focus(); } } }, dots, menu);
    menu.addEventListener("click", () => toggle(false));
    this.#root.onclick = (e) => { if (box && !e.composedPath().includes(box)) toggle(false); };
    const keepFocus = typed && this.#root.activeElement === typed;
    this.#bar.replaceChildren(...[
      h("a", { class: "skip", href: "#main", onclick: (e) => { e.preventDefault(); this.#main.focus(); } }, t("nav.skip")),
      showMenu && h("button", { class: "round", type: "button", "aria-label": t("menu"), onclick: () => this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true })) }, icon("menu")),
      app.link("/hausbuch", { class: "brand" }, t("app")), nav,
      find && h("label", { class: "find" }, icon("search"), find), box].filter(Boolean));
    if (keepFocus) { typed.focus({ preventScroll: true }); }
    // Auf schmalen Bildschirmen den gewählten Reiter ins Bild holen, ohne die Seite zu rollen
    const at = nav && nav.querySelector("[aria-current]");
    if (at) nav.scrollLeft = Math.max(0, at.offsetLeft - nav.offsetLeft - 40);
  }

  /** Schmaler Streifen unter der Leiste, solange ein Lauf neben einem vorhandenen Buch läuft. */
  #drawLive() {
    const { app } = this, { t } = app, s = app.status;
    if (!app.book && s?.running) { this.#main.querySelector(".building")?.dispatchEvent(new CustomEvent("progress")); }
    if (app.offline && app.book && !app.fault) { this.#live.replaceChildren(h("div", { class: "strip lost", role: "status" }, icon("warn"), h("span", {}, t("conn.lost")))); return; }
    if (app.stale) { this.#live.replaceChildren(h("div", { class: "strip wait", role: "status" }, icon("info"), h("span", {}, t("wait.stale")), h("button", { class: "btn", type: "button", onclick: () => { app.drafts.flush(); location.reload(); } }, t("wait.reload")))); return; }
    if (!s?.running && s?.reread && app.book && !app.fault) {
      const at = new Date(s.reread.at).toLocaleTimeString(t.lang === "de" ? "de-DE" : "en-GB", { hour: "2-digit", minute: "2-digit" });
      this.#live.replaceChildren(h("div", { class: "strip wait", role: "status" }, icon("info"), h("span", {}, t(`wait.${s.reread.reason}`, { at, date: t.date(app.book.meta.created), v: app.book.meta.version || "?", own: s.version }))));
      return;
    }
    if (!s?.running || !app.book || app.fault) { this.#live.replaceChildren(); return; }
    const p = Math.round((s.progress || 0) * 100);
    const old = this.#live.firstChild;
    if (old?.querySelector(".fill")) {
      old.querySelector(".fill").style.width = `${p}%`;
      old.querySelector(".what").textContent = views.phase(app); old.querySelector(".pc").textContent = `${p} %`;
      return;
    }
    this.#live.replaceChildren(h("div", { class: "strip", role: "status" }, h("span", { class: "what" }, views.phase(app)), h("div", { class: "track" }, h("div", { class: "fill", vars: { width: `${p}%` } })), h("span", { class: "pc" }, `${p} %`),
      h("button", { class: "btn quiet", type: "button", onclick: () => app.cancel() }, icon("stop"), t("run.cancel"))));
  }

  #toast(text, bad) {
    const el = h("div", { class: `toast${bad ? " bad" : ""}` }, icon(bad ? "warn" : "check"), text);
    this.#root.querySelector(".toasts").append(el);
    setTimeout(() => el.remove(), bad ? 7000 : 3000);
  }

  #dialog(title, make) {
    const { t } = this.app;
    const d = h("dialog", { "aria-label": title, onclose: () => { d.remove(); back?.focus?.(); } });
    const back = this.#root.activeElement;
    const shut = () => d.close();
    d.append(h("div", { class: "dhead" }, h("h2", {}, title), h("button", { class: "round", type: "button", "aria-label": t("close"), onclick: shut }, icon("close"))), make(shut));
    d.addEventListener("click", (e) => { if (e.target === d) shut(); });
    this.#root.append(d);
    d.showModal();
  }
}

if (!customElements.get("hausbuch-panel")) customElements.define("hausbuch-panel", HausbuchPanel);
