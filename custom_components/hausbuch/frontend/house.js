// Hausbild mit anklickbaren Stellen. Das Bild ist zugleich das bebilderte Inhaltsverzeichnis.
const Q = new URL(import.meta.url).search;
const { h, mdi, asset, colorOf, COLORS } = await import(`./base.js${Q}`);

// Lage in Prozent, erzeugt von docs/artwork/render.py (hotspots.json); von Hand leicht verschoben, damit sich die Schilder nicht verdecken
const HOTSPOTS = {
  energy: [47, 18.4], shade: [74, 37.9], garden: [16, 43.5], light: [35.5, 46], media: [46, 54.5],
  voice: [56.5, 65], security: [74, 56], heating: [32.9, 74], system: [56, 79], other: [65, 88.5],
};
const MDI = { heating: "mdi:radiator", light: "mdi:lightbulb", security: "mdi:shield-home", energy: "mdi:solar-power", shade: "mdi:blinds", media: "mdi:television", garden: "mdi:tree", voice: "mdi:microphone", system: "mdi:server", other: "mdi:shape" };

export const picture = (app, cls = "", alt = "") =>
  h("img", { class: `house ${cls}`, src: asset(app.dark ? "house-night.webp" : "house-day.webp"), width: 1500, height: 1120, alt, decoding: "async" });

const VARIANTS = { heating: 3, light: 3, security: 3, shade: 3, other: 3 }; // sonst 2
/** Kleines Bild eines Themas; nth unterscheidet Themen gleicher Farbe. */
export const vignette = (color, cls = "", nth = 0) => h("img", { class: `vig ${cls}`, src: asset(`ch-${colorOf(color)}${((nth || 0) % (VARIANTS[colorOf(color)] || 2)) + 1}.webp`.replace("1.webp", ".webp")), width: 320, height: 320, alt: "", decoding: "async" });

export function houseMap(app, chapters, pick) {
  const by = new Map(COLORS.map((c) => [c, chapters.filter((x) => colorOf(x.color) === c)]));
  return h("div", { class: "map", role: "group", "aria-label": app.t("home.house") }, picture(app),
    Object.entries(HOTSPOTS).map(([c, [x, y]]) => {
      const list = by.get(c);
      if (!list.length) return null;
      const label = app.t(`col.${c}`), full = list.length === 1 ? `${label}: ${list[0].title}` : app.t("home.topics_of", { name: label });
      const inner = [h("span", { class: "dot" }, mdi(MDI[c])), h("span", { class: "lab" }, label), list.length > 1 && h("span", { class: "num" }, list.length)];
      const props = { class: `spot c-${c}`, vars: { left: `${x}%`, top: `${y}%` }, "aria-label": full, title: full };
      return list.length === 1 ? app.link(`/hausbuch/chapter/${encodeURIComponent(list[0].id)}`, props, inner) : h("button", { ...props, type: "button", onclick: () => pick(c) }, inner);
    }));
}

/** Erster Lauf: Das Haus füllt sich vom Keller bis zum Dach. */
export function building(app, text) {
  const top = picture(app, "done");
  const box = h("div", { class: "building" }, picture(app, "ghost"), top);
  const bar = h("div", { class: "track" }, h("div", { class: "fill" }));
  const what = h("span", {}), pc = h("span", {});
  const show = () => {
    const p = Math.max(0, Math.min(1, app.status?.progress || 0));
    top.style.clipPath = `inset(${(1 - p) * 100}% 0 0 0)`;
    bar.firstChild.style.width = `${p * 100}%`;
    what.textContent = text(); pc.textContent = `${Math.round(p * 100)} %`;
  };
  box.addEventListener("progress", show);
  show();
  return [box, h("div", { class: "bigbar", role: "status" }, h("div", { class: "row" }, what, pc), bar)];
}

