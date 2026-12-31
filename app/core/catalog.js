// The song catalog inside the app: search by title and artist, filter by instrument, browse the whole list.
// The data is compatibility metadata only (ui/catalog.json, made by tools/make_app_catalog.py): no audio, no charts.
// Nothing here uses the network; downloading is a separate, explicit step.

// Lower-case, accents removed, punctuation turned into spaces: "Beyoncé - Halo (Live)" and "beyonce halo live" compare equal.
export function norm(s) {
  return String(s ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/&/g, " and ")
    .replace(/[^a-z0-9\u0080-\uffff]+/g, " ").trim();
}

export function parseCatalog(json) {
  if (!json || !Array.isArray(json.songs)) throw new Error("This is not a song catalog file.");
  return json.songs.map((s) => ({
    id: s.id, title: s.title, artist: s.artist, ms: s.ms | 0, guitar: !!s.g, drums: !!s.d, mic: !!s.m, lang: s.lang || "",
    explicit: !!s.x, link: s.link || "", gone: !!s.gone, _t: norm(s.title), _a: norm(s.artist), _ta: norm(`${s.title} ${s.artist}`),
  }));
}

export const INSTRUMENTS = ["guitar", "drums", "mic"];

export function lengthText(ms) {
  const t = Math.floor(ms / 1000); // truncated, like the catalog's own duration_human
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
}

// Words of the query must each appear (as a word start, or anywhere as a fallback) in the title or artist.
// Ranking: exact title, title starts with query, all words at word starts, then loose matches; ties by artist and title.
function score(song, words, whole) {
  if (!words.length) return 0;
  let s = 0;
  if (song._t === whole) s += 1000;
  else if (song._t.startsWith(whole)) s += 600;
  else if (song._a === whole) s += 500;
  for (const w of words) {
    const re = new RegExp(`(^| )${w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`);
    if (re.test(song._ta)) s += 40;
    else if (song._ta.includes(w)) s += 10;
    else return -1;
  }
  return s;
}

// -> songs (the catalog's own objects) matching `query` and the filters, best first. With no query the order is the
// catalog's own (artist, then title), so browsing is stable.
//   instruments: [] or any of "guitar","drums","mic": a song must work on every one named (so ["guitar","mic"] = both).
//   includeGone: also list songs only older captures held (not in the latest list).
export function searchCatalog(songs, { query = "", instruments = [], letter = "", includeGone = true, explicit = true } = {}) {
  const whole = norm(query), words = whole ? whole.split(" ") : [];
  const out = [];
  for (const s of songs) {
    if (!includeGone && s.gone) continue;
    if (!explicit && s.explicit) continue;
    if (instruments.some((i) => !s[i])) continue;
    if (letter) {
      const first = (s._a[0] ?? "").toUpperCase();
      if (letter === "#" ? /[A-Z]/.test(first) : first !== letter) continue;
    }
    const sc = score(s, words, whole);
    if (sc < 0) continue;
    out.push([sc, s]);
  }
  if (words.length) out.sort((a, b) => b[0] - a[0]);
  return out.map((p) => p[1]);
}

export function describeSong(s) {
  const on = INSTRUMENTS.filter((i) => s[i]);
  return `${s.title} by ${s.artist}, ${lengthText(s.ms)}, works on ${on.length ? on.join(", ") : "no instrument listed"}` +
    (s.explicit ? ", explicit" : "") + (s.gone ? ", not in the newest list" : "");
}

export function pageOf(list, page, size = 25) {
  const pages = Math.max(1, Math.ceil(list.length / size));
  const p = Math.min(Math.max(0, page), pages - 1);
  return { items: list.slice(p * size, p * size + size), page: p, pages, total: list.length, from: list.length ? p * size + 1 : 0, to: Math.min(list.length, p * size + size) };
}

// Letters that have songs (by artist), for a quick-jump list.
export function letters(songs) {
  const set = new Set(songs.map((s) => { const c = (s._a[0] ?? "").toUpperCase(); return /[A-Z]/.test(c) ? c : "#"; }));
  return [...set].sort();
}
