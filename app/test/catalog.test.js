import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { parseCatalog, searchCatalog, norm, lengthText, describeSong, pageOf, letters } from "../core/catalog.js";

const mk = (id, title, artist, g, d, m, extra = {}) => ({ id, title, artist, ms: 185000, g, d, m, lang: "en", x: false, link: "", ...extra });
const songs = parseCatalog({ songs: [
  mk("1", "Halo", "Beyoncé", true, true, true),
  mk("2", "Hello", "Adele", true, false, true),
  mk("3", "Halo Effect", "Some Band", true, false, false),
  mk("4", "Smells Like Teen Spirit", "Nirvana", true, true, false),
  mk("5", "Teen Spirit", "Cover Band", false, true, false, { x: true }),
  mk("6", "Old One", "Zed", true, true, true, { gone: true }),
  mk("7", "1999", "Prince", true, true, true),
] });

test("norm folds case, accents, punctuation and ampersands", () => {
  assert.equal(norm("Beyoncé - Halo (Live)"), "beyonce halo live");
  assert.equal(norm("Hall & Oates"), "hall and oates");
  assert.equal(norm(null), "");
});

test("a bad file is refused", () => {
  assert.throws(() => parseCatalog({}), /not a song catalog/);
  assert.equal(parseCatalog({ songs: [] }).length, 0);
});

test("search finds by title or artist and ranks exact and prefix matches first", () => {
  assert.deepEqual(searchCatalog(songs, { query: "halo" }).map((s) => s.id), ["1", "3"]);
  assert.deepEqual(searchCatalog(songs, { query: "beyonce" }).map((s) => s.id), ["1"]);
  assert.deepEqual(searchCatalog(songs, { query: "teen spirit nirvana" }).map((s) => s.id), ["4"]);
  assert.deepEqual(searchCatalog(songs, { query: "spirit" }).map((s) => s.id).sort(), ["4", "5"]);
  assert.deepEqual(searchCatalog(songs, { query: "zzz" }), []);
});

test("instrument filters need every instrument named", () => {
  assert.deepEqual(searchCatalog(songs, { instruments: ["drums"] }).map((s) => s.id).sort(), ["1", "4", "5", "6", "7"]);
  assert.deepEqual(searchCatalog(songs, { instruments: ["guitar", "mic"] }).map((s) => s.id).sort(), ["1", "2", "6", "7"]);
  assert.deepEqual(searchCatalog(songs, { instruments: ["mic", "drums", "guitar"], query: "halo" }).map((s) => s.id), ["1"]);
});

test("the options for older songs, explicit songs and the first letter work", () => {
  assert.ok(!searchCatalog(songs, { includeGone: false }).some((s) => s.id === "6"));
  assert.ok(!searchCatalog(songs, { explicit: false }).some((s) => s.id === "5"));
  assert.deepEqual(searchCatalog(songs, { letter: "B" }).map((s) => s.id), ["1"]);
  assert.deepEqual(searchCatalog(songs, { letter: "#" }).map((s) => s.id), []);
  assert.deepEqual(letters(songs), ["A", "B", "C", "N", "P", "S", "Z"]);
});

test("browsing pages through the whole list in a stable order", () => {
  const p = pageOf(songs, 1, 3);
  assert.deepEqual([p.page, p.pages, p.total, p.from, p.to, p.items.length], [1, 3, 7, 4, 6, 3]);
  assert.equal(pageOf(songs, 99, 3).page, 2);
  assert.equal(pageOf([], 0).pages, 1);
});

test("describing a song says everything a listener needs", () => {
  assert.equal(lengthText(185000), "3:05");
  assert.match(describeSong(songs[0]), /Halo by Beyoncé, 3:05, works on guitar, drums, mic/);
  assert.match(describeSong(songs[4]), /explicit/);
  assert.match(describeSong(songs[5]), /not in the newest list/);
});

test("the shipped catalog loads and is searchable", () => {
  const all = parseCatalog(JSON.parse(readFileSync(new URL("../ui/catalog.json", import.meta.url), "utf8")));
  assert.equal(all.length, 965);
  assert.ok(all.every((s) => s.id && s.title && typeof s.guitar === "boolean"));
  assert.ok(searchCatalog(all, { query: "stuck like glue" }).some((s) => s.artist === "Sugarland"));
  assert.ok(searchCatalog(all, { instruments: ["guitar"] }).length > 100);
});

// ------------------------------------------------------------------ the page section
import { installDom, UI_IDS, textOf } from "./dom.js";
import { initCatalog } from "../ui/catalogview.js";

test("the catalog section searches, filters and pages", async () => {
  const els = installDom(UI_IDS);
  const raw = JSON.parse(readFileSync(new URL("../ui/catalog.json", import.meta.url), "utf8"));
  initCatalog({ $: (i) => els[i], load: async () => raw });
  els["cat-q"].value = "stuck like glue";
  await els["cat-search"].click();
  assert.match(els["cat-status"].textContent, /Showing 1 to \d+ of \d+ song/);
  assert.match(textOf(els["cat-list"].children[0]), /Stuck Like Glue by Sugarland, 4:07, works on guitar, drums, mic/);
  els["cat-q"].value = "";
  await els["cat-search"].click();
  assert.match(els["cat-status"].textContent, /Showing 1 to 25 of 965 songs\. Page 1 of 39\./);
  assert.equal(els["cat-prev"].disabled, true);
  await els["cat-next"].click();
  assert.match(els["cat-status"].textContent, /Showing 26 to 50/);
  assert.equal(els["cat-prev"].disabled, false);
  els["cat-guitar"].checked = true; els["cat-q"].value = "zzzzzz";
  await els["cat-search"].click();
  assert.match(els["cat-status"].textContent, /No songs match/);
});

test("a catalog that cannot be loaded is reported, not hidden", async () => {
  const els = installDom(UI_IDS);
  initCatalog({ $: (i) => els[i], load: async () => { throw new Error("offline"); } });
  await els["cat-search"].click();
  assert.match(els["cat-status"].textContent, /could not be loaded: offline/);
});

test("a result's button fetches its chart and says what happened, success or failure", async () => {
  const els = installDom(UI_IDS);
  const { createFakeHost } = await import("../core/fake-host.js");
  const said = [];
  const NAME = "1e5fd89f_8e50_491a_a0c1_20ad7482002e_20110531_203013z.zip";
  const host = createFakeHost({ network: { [`https://wowwee.pjp.assets.s3.amazonaws.com/songs/${NAME}`]: { status: 403 }, [`https://cdn.paperjamzpro.com/songs/${NAME}`]: { error: "name not resolved" } } });
  const raw = { songs: [{ id: "1", title: "Stuck Like Glue", artist: "Sugarland", ms: 247618, g: true, d: true, m: true, lang: "en", x: false, link: `http://cdn.paperjamzpro.com/songs/${NAME}` }] };
  initCatalog({ $: (i) => els[i], host, say: (t) => said.push(t), load: async () => raw });
  await els["cat-search"].click();
  const li = els["cat-list"].children[0];
  const btn = li.children.find((c) => c.tag === "button");
  assert.match(btn.textContent, /Download chart for Stuck Like Glue by Sugarland/);
  await btn.click();
  assert.ok(said.some((t) => /wowwee\.pjp\.assets\.s3\.amazonaws\.com.*403/.test(t)));
  assert.ok(said.some((t) => /could not connect: name not resolved/.test(t)));
  assert.ok(said.some((t) => /No chart for Stuck Like Glue: every address failed\. Nothing was saved\./.test(t)));
});
