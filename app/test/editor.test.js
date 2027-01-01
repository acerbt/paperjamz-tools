import test from "node:test";
import assert from "node:assert/strict";
import { deflateRawSync } from "node:zlib";
import { installDom, UI_IDS, optionTexts } from "./dom.js";
import { initEditor } from "../ui/editview.js";
import { createFakeHost } from "../core/fake-host.js";
import { buildSong, parseSong } from "../core/pjsong.js";
import { itemsOf } from "../core/chart.js";

function page(host, { decode = async () => ({ channels: [new Float32Array(18750 * 8).map((_, i) => 0.3 * Math.sin(i / 7))], rate: 18750 }) } = {}) {
  const els = installDom(UI_IDS);
  for (const id of ["ed-snap", "ed-replace", "ed-p-audio", "ed-p-beats", "ed-p-chords", "ed-p-cues", "ed-p-notes"]) els[id].checked = true;
  Object.assign(els, {});
  const val = { "ed-part": "guitar", "ed-unit": "1", "ed-bpm": "120", "ed-sig": "4/4", "ed-end": "30", "ed-tol": "40", "ed-perbar": "4", "ed-first": "1", "ed-bmin": "70", "ed-bmax": "180", "ed-startbar": "1", "ed-sec-from": "1", "ed-sec-to": "2", "ed-cc": "76", "ed-ccv": "127", "ed-off": "0", "ed-level": "peak" };
  for (const [k, v] of Object.entries(val)) els[k].value = v;
  const said = [];
  const played = [];
  const player = { playing: false, play(a) { played.push(a); this.playing = true; }, stop() { this.playing = false; } };
  const ed = initEditor({ $: (i) => els[i], host, say: (t) => said.push(t), decode, player, wait: async () => {} });
  return { els, said, ed, played };
}
const key = (els, k, extra = {}) => els["ed-list"].fire("keydown", { key: k, ...extra });
const list = (els) => optionTexts(els["ed-list"]);

test("start a guitar chart, put chords in, see them in the list, undo and redo", async () => {
  const host = createFakeHost({});
  const { els, said, ed } = page(host);
  await ed.refresh();
  await els["ed-new"].click();
  assert.match(said.at(-1), /new guitar chart at 120 BPM in 4\/4/);
  assert.equal(list(els).length, 2);                                       // a tempo and a time signature
  els["ed-chord"].value = "Am";
  await els["ed-add-chord"].click();
  els["ed-chord"].value = "F";
  await els["ed-chord"].fire("keydown", { key: "Enter" });                 // Enter inserts and moves on
  assert.deepEqual(itemsOf(ed.chart, "chord").map((c) => [c.t, c.root, c.quality]), [[0, 9, "minor"], [0.5, 5, "major"]]);
  assert.ok(list(els).some((t) => /0:00\.500, bar 1 beat 2: chord F/.test(t)), list(els).join("\n"));
  await key(els, "z", { ctrlKey: true });
  assert.equal(itemsOf(ed.chart, "chord").length, 1);
  await key(els, "y", { ctrlKey: true });
  assert.equal(itemsOf(ed.chart, "chord").length, 2);
});

test("a microphone chart takes notes and markers, a guitar chart refuses them", async () => {
  const { els, said, ed } = page(createFakeHost({}));
  await els["ed-new"].click();
  els["ed-pitch"].value = "C4";
  await els["ed-add-note"].click();
  assert.match(said.at(-1), /belong to mic songs/);
  els["ed-part"].value = "mic";
  await els["ed-new"].click();
  els["ed-pitch"].value = "C4";
  await els["ed-add-note"].click();
  await els["ed-add-mark"].click();
  assert.deepEqual(itemsOf(ed.chart, "note").map((n) => [n.pitch, n.len]), [[60, 0.5]]);
  assert.deepEqual(itemsOf(ed.chart, "mark").map((n) => [n.cc, n.value]), [[76, 127]]);
});

test("bad input is said plainly and changes nothing", async () => {
  const { els, said, ed } = page(createFakeHost({}));
  await els["ed-add-chord"].click();
  assert.match(said.at(-1), /Open a chart or start a new one/);
  await els["ed-new"].click();
  els["ed-chord"].value = "H";
  await els["ed-add-chord"].click();
  assert.match(said.at(-1), /cannot read the chord/);
  assert.equal(itemsOf(ed.chart, "chord").length, 0);
  els["ed-bpm"].value = "5";
  await els["ed-set-bpm"].click();
  assert.match(said.at(-1), /between 20 and 400/);
  els["ed-goto"].value = "nonsense";
  await els["ed-go"].click();
  assert.match(said.at(-1), /cannot read the time/);
});

test("the playhead moves by bars, beats and grid lines, and says where it is", async () => {
  const { els, said } = page(createFakeHost({}));
  await els["ed-new"].click();
  await key(els, "PageDown");
  assert.match(said.at(-1), /0:02\.000, bar 2 beat 1/);
  await key(els, "PageDown", { ctrlKey: true });
  assert.match(said.at(-1), /0:02\.500, bar 2 beat 2/);
  els["ed-unit"].value = "0.5";
  await key(els, "ArrowRight", { altKey: true, shiftKey: true });
  assert.match(said.at(-1), /0:02\.750/);
  await key(els, "PageUp");
  assert.match(said.at(-1), /0:02\.000, bar 2 beat 1/);
  els["ed-goto"].value = "3.2";
  await els["ed-go"].click();
  assert.match(said.at(-1), /0:04\.500, bar 3 beat 2/);
});

test("typed chord text, a saved section and dropping it in again", async () => {
  const { els, said, ed } = page(createFakeHost({}));
  await els["ed-new"].click();
  els["ed-text"].value = "key=Am\n| Am | F | C | G |";
  await els["ed-put-text"].click();
  assert.equal(itemsOf(ed.chart, "chord").length, 4);
  assert.equal(itemsOf(ed.chart, "scale").length, 1);
  els["ed-sec-name"].value = "Verse"; els["ed-sec-from"].value = "1"; els["ed-sec-to"].value = "4";
  await els["ed-sec-save"].click();
  assert.match(said.at(-1), /Saved Verse: bars 1 to 4, 4 items/);
  assert.match(optionTexts(els["ed-sec-list"])[0], /Verse \(4 bars, 4 items\)/);
  els["ed-goto"].value = "5"; await els["ed-go"].click();
  await els["ed-sec-drop"].click();
  assert.deepEqual(itemsOf(ed.chart, "chord").map((c) => c.t), [0, 2, 4, 6, 8, 10, 12, 14]);
  els["ed-arr"].value = "Verse, Verse, Chorus";
  await els["ed-arrange"].click();
  assert.match(said.at(-1), /no section called "Chorus"/);
  assert.equal(itemsOf(ed.chart, "chord").length, 8);                      // the failed arrangement changed nothing
});

test("copy the selected chord and paste it at the playhead", async () => {
  const { els, ed } = page(createFakeHost({}));
  await els["ed-new"].click();
  els["ed-chord"].value = "Dm";
  await els["ed-add-chord"].click();
  const chord = itemsOf(ed.chart, "chord")[0];
  els["ed-list"].value = String(chord.uid);
  await els["ed-list"].fire("change");
  await key(els, "c", { ctrlKey: true });
  els["ed-goto"].value = "3"; await els["ed-go"].click();
  await key(els, "v", { ctrlKey: true });
  assert.deepEqual(itemsOf(ed.chart, "chord").map((c) => [c.t, c.root]), [[0, 2], [4, 2]]);
});

test("changing and deleting the selected event", async () => {
  const { els, said, ed } = page(createFakeHost({}));
  await els["ed-new"].click();
  els["ed-chord"].value = "C";
  await els["ed-add-chord"].click();
  const c = itemsOf(ed.chart, "chord")[0];
  els["ed-list"].value = String(c.uid); await els["ed-list"].fire("change");
  assert.equal(els["ed-sel-value"].value, "C");
  els["ed-sel-value"].value = "Em high"; els["ed-sel-time"].value = "2";
  await els["ed-apply"].click();
  assert.deepEqual([c.root, c.quality, c.shift, c.t], [4, "minor", 1, 2]);
  await els["ed-later"].click();
  assert.equal(c.t, 2.5);
  await key(els, "Delete");
  assert.equal(itemsOf(ed.chart, "chord").length, 0);
  const tempo = itemsOf(ed.chart, "tempo")[0];
  els["ed-list"].value = String(tempo.uid); await els["ed-list"].fire("change");
  await els["ed-delete"].click();
  assert.match(said.at(-1), /needs at least one tempo/);
});

test("a tempo map from a beat list file replaces the tempo and bars", async () => {
  const { els, said, ed } = page(createFakeHost({}));
  await els["ed-new"].click();
  const text = Array.from({ length: 24 }, (_, i) => `${(0.5 + i * 0.4).toFixed(3)}\t${(i % 4) + 1}`).join("\n");
  els["ed-beats"].files = [{ name: "song.beats", text: async () => text }];
  await els["ed-use-beats"].click();
  assert.match(said.at(-1), /24 beats loaded.*Review them, then press Apply/);
  assert.equal(itemsOf(ed.chart, "tempo")[0].bpm, 120);                   // nothing changes until Apply
  await els["ed-bl-apply"].click();
  assert.match(said.at(-1), /Tempo mapped: 1 tempo change, 150\.0 to 150\.0 BPM, 6 bars/);
  assert.equal(ed.chart.origin, 0.5);
  assert.equal(itemsOf(ed.chart, "tempo").length, 1);
  els["ed-beats"].files = [{ name: "x.beats", text: async () => "0.5\n0.55\n0.6\n0.65" }];
  await els["ed-use-beats"].click();
  assert.match(said.at(-1), /not a list of one time per beat/);
  assert.equal(itemsOf(ed.chart, "tempo").length, 1);
});

test("saving a chart, opening it again, and building a song from it", async () => {
  const host = createFakeHost({});
  const { els, said, ed } = page(host);
  await ed.refresh();
  await els["ed-new"].click();
  els["ed-title"].value = "My Tune"; await els["ed-title"].fire("change");
  els["ed-artist"].value = "Me"; await els["ed-artist"].fire("change");
  els["ed-chord"].value = "G";
  await els["ed-add-chord"].click();
  await els["ed-save"].click();
  const saved = [...host.files.keys()].find((k) => k.startsWith("Charts/"));
  assert.equal(saved, "Charts/My Tune guitar.pjchart.json");
  await els["ed-save"].click();
  assert.ok(host.files.has("Charts/My Tune guitar 2.pjchart.json"));       // never overwritten
  await els["ed-build"].click();
  assert.match(said.at(-1), /Choose your music file first/);
  els["ed-audio"].files = [{ name: "mine.mp3" }];
  await els["ed-audio"].fire("change");
  await els["ed-build"].click();
  assert.match(said.at(-1), /Saved My Tune - Me guitar\.pjs/);
  const song = parseSong(host.files.get("Songs/My Tune - Me guitar.pjs"));
  assert.equal(song.sig, "PJSG");
  assert.ok(song.events[0][1].some((r) => r[1] === 0x90 && r[2] === 55));  // G is chord root 55 (G3)
  // a new page opens the saved chart
  const two = page(host);
  await two.ed.refresh();
  assert.ok(optionTexts(two.els["ed-src"]).some((t) => /Saved chart: My Tune guitar\.pjchart\.json/.test(t)));
  await two.els["ed-open"].click();
  assert.equal(itemsOf(two.ed.chart, "chord").length, 1);
});

test("a downloaded chart opens as the part you pick, and a bare template works too", async () => {
  const song = {
    sig: "PJS*", version: 0x10001, guid: new Uint8Array(16).fill(3),
    meta: [[0x10000, new Uint8Array(4)], [0x1000, new Uint8Array(4)], [1, new TextEncoder().encode("Charted")], [2, new TextEncoder().encode("Band")]],
    events: [[1, [[0, 0xff, 0x51, 3, 7], [0, 0xa1, 0x20, 0, 0], [0, 0x90, 57, 127, 0], [0, 0x90, 60, 127, 0], [0, 0x90, 64, 127, 0], [37500, 0x80, 57, 0, 0], [37500, 0x80, 60, 0, 0], [37500, 0x80, 64, 0, 0]]],
      [3, [[0, 0xff, 0x51, 3, 8], [0, 0x52, 0xaf, 0, 0]]]], streams: [],
  };
  const host = createFakeHost({ library: { "Charts/bare_20110101_000000z.zip": buildSong(song) } });
  const { els, ed } = page(host);
  await ed.refresh();
  assert.match(optionTexts(els["ed-src"])[0], /Chart: bare/);
  await els["ed-open"].click();
  assert.equal(ed.chart.instrument, "guitar");
  assert.equal(ed.chart.title, "Charted");
  assert.deepEqual(itemsOf(ed.chart, "chord").map((c) => [c.root, c.quality]), [[9, "minor"]]);
  els["ed-part"].value = "drums";
  await els["ed-open"].click();
  assert.equal(ed.chart.instrument, "drums");
  assert.ok(Math.abs(itemsOf(ed.chart, "tempo")[0].bpm - 110) < 0.1);
});

test("play builds a sound plan from the playhead and stop ends it", async () => {
  const { els, played } = page(createFakeHost({}));
  await els["ed-new"].click();
  els["ed-chord"].value = "C";
  await els["ed-add-chord"].click();
  els["ed-goto"].value = "2"; await els["ed-go"].click();
  await els["ed-play"].click();
  assert.equal(played.length, 1);
  assert.equal(played[0].from, 2);
  assert.ok(played[0].plan.some((p) => p.kind === "chord"));
  assert.equal(played[0].audio, null);
  await key(els, " ");                                                     // Space stops
});

test("a refused insert does not move the playhead", async () => {
  const { els, ed } = page(createFakeHost({}));
  els["ed-part"].value = "drums";
  await els["ed-new"].click();
  els["ed-chord"].value = "C";
  await els["ed-add-chord"].click();
  assert.equal(itemsOf(ed.chart, "chord").length, 0);
  assert.match(els["ed-pos"].textContent, /Playhead 0:00\.000/);
});


test("review the beats: fix the meter, halve, repair, undo, then apply in another style", async () => {
  const { els, said, ed } = page(createFakeHost({}));
  await els["ed-new"].click();
  const times = Array.from({ length: 33 }, (_, i) => 1 + i * 0.25 + (i > 16 ? (i - 16) * 0.05 : 0));       // 240 BPM, slowing to 200 after a while
  els["ed-beats"].files = [{ name: "x.beats", text: async () => times.map((t) => t.toFixed(3)).join("\n") }];
  await els["ed-use-beats"].click();
  assert.equal(optionTexts(els["ed-bl"]).length, 33);
  assert.match(optionTexts(els["ed-bl"])[0], /0:01\.000: bar 1 beat 1 \(starts a bar\)/);
  assert.match(els["ed-bl-report"].textContent, /about 200\.0 BPM \(200\.0 to 240\.0\).*looks fast/);
  await els["ed-bl-halve"].click();
  assert.equal(optionTexts(els["ed-bl"]).length, 17);
  assert.match(els["ed-bl-report"].textContent, /about 1[02]\d\.\d BPM/);
  els["ed-bl-meter"].value = "3"; await els["ed-bl-meter"].fire("change");
  assert.match(els["ed-bl-report"].textContent, /3 beats to a bar/);
  await els["ed-bl-undo"].click();
  assert.match(els["ed-bl-report"].textContent, /2 beats to a bar/);
  els["ed-bl"].value = "2"; await els["ed-bl"].fire("change");
  await els["ed-bl-first"].click();
  assert.match(optionTexts(els["ed-bl"])[0], /lead-in/);
  assert.match(optionTexts(els["ed-bl"])[2], /bar 1 beat 1 \(starts a bar\)/);
  els["ed-bl-mode"].value = "constant";
  await els["ed-bl-apply"].click();
  assert.equal(itemsOf(ed.chart, "tempo").length, 1);
  assert.equal(ed.chart.origin, times[4]);
  await els["ed-bl-discard"].click();
  await els["ed-bl-apply"].click();
  assert.match(said.at(-1), /Load a beat list or make an estimate first/);
});


test("Beat This panel: shows what is there, installs the recommended build, then finds beats into the review list", async () => {
  const host = createFakeHost({ beat: { gpu: "NVIDIA Test GPU", polls: 2 } });
  const { els, said, ed } = page(host);
  await ed.refreshBeatThis();
  assert.match(els["ed-bt-status"].textContent, /not installed.*NVIDIA Test GPU/);
  assert.equal(els["ed-bt-variant"].value, "gpu");
  assert.equal(els["ed-bt-run"].disabled, true);
  await els["ed-new"].click();
  await els["ed-bt-run"].click();                                          // disabled in a page; the handler still refuses politely
  assert.match(said.at(-1), /Choose your music file first/);
  els["ed-bt-variant"].value = "cpu";
  await els["ed-bt-install"].click();
  assert.match(els["ed-bt-status"].textContent, /installed \(CPU build/);
  assert.match(said.at(-1), /Beat This is installed/);
  assert.equal(els["ed-bt-run"].disabled, false);
  assert.match(els["ed-bt-log"].value, /Installed/);
  els["ed-audio"].files = [{ name: "song.wav" }];
  await els["ed-audio"].fire("change");
  await els["ed-bt-run"].click();
  assert.match(said.at(-1), /Beat This found \d+ beats\. They are in the Beats under review panel.*Review them, then press Apply/);
  assert.ok(optionTexts(els["ed-bl"]).length >= 15);
  assert.equal(itemsOf(ed.chart, "tempo")[0].bpm, 120);
  els["ed-bl-mode"].value = "constant";
  await els["ed-bl-apply"].click();
  assert.match(said.at(-1), /Tempo mapped/);
});

test("Beat This panel: a failed run says what failed and leaves the review list and chart alone", async () => {
  const host = createFakeHost({ beat: { installed: true, variant: "cpu", analyzeOutcome: "failed" } });
  const { els, said, ed } = page(host);
  await ed.refreshBeatThis();
  await els["ed-new"].click();
  els["ed-audio"].files = [{ name: "song.wav" }];
  await els["ed-audio"].fire("change");
  await els["ed-bt-run"].click();
  assert.match(said.at(-1), /Beat This failed at "Finding the beats".*stopped with code 1/);
  assert.equal(optionTexts(els["ed-bl"]).length, 0);
  await els["ed-bt-cancel"].click();
  assert.match(said.at(-1), /Asked the running job to stop/);
});
