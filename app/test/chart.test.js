import test from "node:test";
import assert from "node:assert/strict";
import {
  newChart, add, itemsOf, Timing, eventsFromChart, chartFromEvents, chordsFromText, parseChordSymbol, parseKey, parseScaleText,
  makeScale, SCALE_PRESETS, saveSection, pasteClip, arrange, extractClip, scaleNotes, chordNotes, describeItem,
} from "../core/chart.js";
import { parseBeats, tempoMapFromBeats, tempoSegments, applyTempoMap, estimateBeats } from "../core/beats.js";

const U = 18750;
const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) <= e, `${a} is not within ${e} of ${b}`);

function guitarChart() {
  const c = newChart({ instrument: "guitar", bpm: 120, end: 20, key: { tonic: 9, mode: "minor" } });
  add(c, { kind: "chord", t: 0, root: 9, quality: "minor", shift: 0 });
  add(c, { kind: "chord", t: 2, root: 5, quality: "major", shift: 0 });
  add(c, { kind: "cue", t: 0.5 });
  return c;
}

test("guitar events follow the shipped conventions", () => {
  const ev = eventsFromChart(guitarChart());
  const hex = (r) => r.slice(1).map((v) => v.toString(16).padStart(2, "0")).join(" ");
  assert.deepEqual(ev.slice(0, 2).map(hex), ["ff 51 03 07", "a1 20 00 00"]);                       // 120 BPM = 500000 us = 0x07A120
  const at0 = ev.filter((r) => r[0] === 0);
  assert.deepEqual(at0.filter((r) => r[1] === 0x91).map((r) => r[2]), [69, 72, 74, 76, 79]);       // A minor pentatonic from the tonic in 60..71
  const chord0 = at0.filter((r) => r[1] === 0x90).map((r) => r[2]);
  assert.deepEqual(chord0, [57, 60, 64]);                                                           // A C E, root first, minor third
  const t2 = ev.filter((r) => r[0] === 2 * U);
  assert.deepEqual(t2.map((r) => r[1]), [0x80, 0x80, 0x80, 0x90, 0x90, 0x90]);                      // the old chord ends, then the new one starts
  assert.deepEqual(t2.filter((r) => r[1] === 0x90).map((r) => r[2]), [53, 57, 60]);                 // F A C
  assert.ok(ev.some((r) => r[0] === Math.round(0.5 * U) && r[1] === 0xb0 && r[2] === 85));
  const last = ev.at(-1);
  assert.deepEqual(last, [20 * U, 0xb0, 123, 0, 0]);
  assert.deepEqual(ev, [...ev].sort((a, b) => a[0] - b[0]));
});

test("drums write tempo and time signature, and no tempo in a microphone track by default", () => {
  const d = newChart({ instrument: "drums", bpm: 90, num: 3, end: 10 });
  const ev = eventsFromChart(d);
  assert.ok(ev.some((r) => r[1] === 0xff && r[2] === 0x58 && r[3] === 4 && r[4] === 3));
  assert.deepEqual(ev.at(-1), [10 * U, 0xb1, 123, 0, 0]);
  const m = newChart({ instrument: "mic", bpm: 90, end: 10 });
  assert.ok(!eventsFromChart(m).some((r) => r[1] === 0xff));
  assert.ok(eventsFromChart(m, { tempo: true }).some((r) => r[1] === 0xff));
});

test("events read back into the same chart", () => {
  const c = guitarChart();
  const back = chartFromEvents(eventsFromChart(c), "guitar");
  assert.deepEqual(itemsOf(back, "chord").map((x) => [x.t, x.root, x.quality]), [[0, 9, "minor"], [2, 5, "major"]]);
  assert.deepEqual(itemsOf(back, "cue").map((x) => x.t), [0.5]);
  assert.deepEqual(scaleNotes(itemsOf(back, "scale")[0]), [69, 72, 74, 76, 79]);
  near(itemsOf(back, "tempo")[0].bpm, 120, 1e-6);
  near(back.end, 20);
  assert.deepEqual(eventsFromChart(back), eventsFromChart(c));
});

test("microphone notes keep their channel, loudness and length", () => {
  const m = newChart({ instrument: "mic", end: 10, key: { tonic: 0, mode: "major" } });
  add(m, { kind: "note", t: 1, len: 0.5, pitch: 62, vel: 90, ch: 0 });
  add(m, { kind: "note", t: 2, len: 0.2, pitch: 64, vel: 100, ch: 1 });
  add(m, { kind: "mark", t: 3, cc: 76, value: 127 });
  const back = chartFromEvents(eventsFromChart(m), "mic");
  assert.deepEqual(itemsOf(back, "note").map((n) => [n.t, n.len, n.pitch, n.vel, n.ch]), [[1, 0.5, 62, 90, 0], [2, 0.2, 64, 100, 1]]);
  assert.deepEqual(itemsOf(back, "mark").map((n) => [n.cc, n.value]), [[76, 127]]);
  assert.equal(itemsOf(back, "scale").length, 1);
});

test("unknown records are kept and written back", () => {
  const recs = [[0, 0xff, 0x51, 3, 7], [0, 0xa1, 0x20, 0, 0], [100, 0xe0, 1, 2, 0], [U, 0xb0, 123, 0, 0]];
  const c = chartFromEvents(recs, "drums");
  assert.deepEqual(c.extra, [[100, 0xe0, 1, 2, 0]]);
  assert.ok(eventsFromChart(c).some((r) => r[0] === 100 && r[1] === 0xe0));
});

test("timing: bars and beats follow tempo changes and time signatures", () => {
  const c = newChart({ bpm: 120, num: 4, den: 4, end: 60 });
  add(c, { kind: "tempo", t: 4, bpm: 60 });
  add(c, { kind: "sig", t: 8, num: 3, den: 4 });
  const tm = new Timing(c);
  near(tm.quarters(4), 8);
  near(tm.quarters(6), 10);
  assert.equal(tm.position(0).text, "bar 1 beat 1");
  assert.equal(tm.position(2.25).text, "bar 2 beat 1 + 50%");
  near(tm.timeAt(3, 1), 4);                                 // bar 3 starts after 8 quarters = 4 s at 120 BPM
  near(tm.timeAt(4, 1), 8);                                 // two 4/4 bars at 60 BPM after t=4
  assert.equal(tm.position(8).text, "bar 4 beat 1");
  near(tm.timeAt(5, 1), 11);                                // a 3/4 bar at 60 BPM lasts 3 s
  assert.equal(tm.position(11).text, "bar 5 beat 1");
  const g = tm.stepQ(tm.quarters(1.1), 1, 1);
  near(g, 3);
  near(tm.snapQ(2.4, 1), 2);
});

test("bar 1 can start after a lead-in", () => {
  const c = newChart({ bpm: 120, end: 30 });
  c.origin = 1;
  const tm = new Timing(c);
  assert.equal(tm.position(0.5).text, "1.00 beats before bar 1");
  assert.equal(tm.position(1).text, "bar 1 beat 1");
  near(tm.timeAt(2, 1), 3);
});

test("names and typed input", () => {
  assert.deepEqual(parseChordSymbol("F#m7"), { root: 6, quality: "minor", approx: true });
  assert.deepEqual(parseChordSymbol("Bb"), { root: 10, quality: "major", approx: false });
  assert.deepEqual(parseChordSymbol("Cmaj7/E"), { root: 0, quality: "major", approx: true });
  assert.throws(() => parseChordSymbol("H"), /cannot read the chord/);
  assert.deepEqual(parseKey("Am"), { tonic: 9, mode: "minor" });
  assert.deepEqual(parseKey("F# minor"), { tonic: 6, mode: "minor" });
  assert.deepEqual(parseKey("Bb"), { tonic: 10, mode: "major" });
  assert.deepEqual(parseScaleText("C D# F G A#", 0), [0, 3, 5, 7, 10]);
  assert.deepEqual(parseScaleText("0 3 5 6 7 10", 0), SCALE_PRESETS.Blues);
  assert.throws(() => parseScaleText("", 0), /no notes/);
});

test("a typed chord chart lands on the chart's bars", () => {
  const c = newChart({ bpm: 120, end: 40 });
  const r = chordsFromText(c, "key=Am\n| Am | F | C G | % |\nEm7 - Dm");
  assert.deepEqual(r.chords.map((x) => [x.root, x.quality]), [[9, "minor"], [5, "major"], [0, "major"], [7, "major"], [0, "major"], [7, "major"], [4, "minor"], [2, "minor"]]);
  near(r.chords[1].t, 2);                                   // bar 2 at 120 BPM 4/4
  near(r.chords[2].t, 4);
  near(r.chords[3].t, 5);                                   // C G share bar 3
  assert.equal(r.key.tonic, 9);
  assert.equal(r.endBar, 8);
  assert.ok(r.notes.some((n) => /nearest triad/.test(n)));
  const later = chordsFromText(c, "C | G", 5);
  near(later.chords[0].t, 8);
  assert.throws(() => chordsFromText(c, "key=C"), /no chords/);
});

test("a saved section is dropped in again on the beat, even where the tempo differs", () => {
  const c = newChart({ instrument: "guitar", bpm: 120, end: 60 });
  add(c, { kind: "tempo", t: 16, bpm: 60 });
  for (const [t, r] of [[0, 0], [2, 7], [4, 9], [6, 5]]) add(c, { kind: "chord", t, root: r, quality: "major", shift: 0 });
  add(c, { kind: "cue", t: 1 });
  const clip = saveSection(c, "Verse", 1, 4);
  assert.equal(clip.items.length, 5);
  near(clip.lenQ, 16);
  const made = pasteClip(c, clip, 16);                      // bar 9 onward is at 60 BPM: twice as slow
  assert.equal(made.length, 5);
  const chords = itemsOf(c, "chord").filter((x) => x.t >= 16).map((x) => x.t);
  assert.deepEqual(chords, [16, 20, 24, 28]);
  assert.equal(itemsOf(c, "cue").find((x) => x.t > 16).t, 18);
  const r = arrange(c, ["Verse", "Verse"], 32);
  assert.equal(r.placed, 10);
  near(r.end, 64);                                           // two 16-quarter sections at 60 BPM
  assert.throws(() => arrange(c, ["Chorus"], 0), /no section called/);
  assert.throws(() => saveSection(c, "", 1, 2), /name/);
  assert.throws(() => saveSection(c, "Empty", 40, 41), /nothing to save/);
});

test("pasting with replace clears what is in the way", () => {
  const c = newChart({ instrument: "guitar", bpm: 120, end: 30 });
  for (const [t, r] of [[0, 0], [2, 7]]) add(c, { kind: "chord", t, root: r, quality: "major", shift: 0 });
  const clip = extractClip(c, 1, 2);
  add(c, { kind: "chord", t: 8, root: 2, quality: "minor", shift: 0 });
  add(c, { kind: "chord", t: 9, root: 4, quality: "minor", shift: 0 });
  pasteClip(c, clip, 8, { replace: true });
  assert.deepEqual(itemsOf(c, "chord").filter((x) => x.t >= 8).map((x) => [x.t, x.root]), [[8, 0], [10, 7]]);
});

test("microphone note lengths scale with the tempo where they land", () => {
  const c = newChart({ instrument: "mic", bpm: 120, end: 60 });
  add(c, { kind: "tempo", t: 8, bpm: 60 });
  add(c, { kind: "note", t: 0, len: 0.5, pitch: 60, vel: 90, ch: 0 });
  saveSection(c, "Line", 1, 1);
  const [n] = pasteClip(c, c.sections.Line, 8);
  near(n.len, 1);
});

test("a line of the list reads out time, position and what it is", () => {
  const c = guitarChart();
  const tm = new Timing(c);
  assert.equal(describeItem(c, itemsOf(c, "chord")[1], tm), "0:02.000, bar 2 beat 1: chord F");
  assert.match(describeItem(c, itemsOf(c, "scale")[0], tm), /scale A Minor pentatonic: A C D E G/);
});

test("beat lists: plain times, numbered beats, and junk", () => {
  const b = parseBeats("# header\n0.50\t1\n1.00\t2\n1.50\t3\n2.00\t4\n2.50\t1\n");
  assert.equal(b.length, 5);
  assert.equal(b[4].n, 1);
  assert.equal(parseBeats("0.5\n1.0\n1.5\n2.0").every((x) => x.n === null), true);
  assert.throws(() => parseBeats("0.5\n0.55\n0.6\n0.65"), /not a list of one time per beat/);
  assert.throws(() => parseBeats("1\n2"), /at least four/);
});

test("a tempo map starts each stretch on a beat and keeps the meter from the beat numbers", () => {
  const beats = [];
  let t = 0.4, n = 1;
  for (let i = 0; i < 16; i++) { beats.push({ t, n }); t += 0.5; n = n === 4 ? 1 : n + 1; }        // 120 BPM, 4 bars of 4
  for (let i = 0; i < 12; i++) { beats.push({ t, n }); t += 0.4; n = n === 3 ? 1 : n + 1; }        // 150 BPM, 3/4
  n = 1;
  const map = tempoMapFromBeats(beats.map((b, i) => (i >= 16 ? { ...b, n: ((i - 16) % 3) + 1 } : b)));
  assert.equal(map.tempo.length, 2);
  near(map.tempo[0].t, 0);
  near(map.tempo[0].bpm, 120, 1e-6);
  near(map.tempo[1].t, 0.4 + 16 * 0.5);
  near(map.tempo[1].bpm, 150, 1e-6);
  near(map.origin, 0.4);
  assert.deepEqual(map.sigs.map((s) => [s.num, s.den]), [[4, 4], [3, 4]]);
  const c = applyTempoMap(newChart({ bpm: 100, end: 30 }), map);
  const tm = new Timing(c);
  assert.equal(tm.position(0.4 + 2).text, "bar 2 beat 1");
  near(tm.timeAt(5, 1), 0.4 + 8);
  assert.equal(tm.position(0.4 + 8).text, "bar 5 beat 1");
});

test("without beat numbers every fourth beat starts a bar, counted from a chosen beat", () => {
  const beats = Array.from({ length: 16 }, (_, i) => ({ t: 1 + i * 0.5, n: null }));
  const m = tempoMapFromBeats(beats, { firstDownbeat: 2 });
  near(m.origin, 1.5);
  assert.equal(m.tempo.length, 1);
  assert.match(m.notes.join(" "), /1 beat before the first downbeat/);
});

test("tempo stretches follow a real slowdown but ignore jitter", () => {
  const steady = Array.from({ length: 40 }, (_, i) => 1 + i * 0.5 + (i % 2 ? 0.01 : -0.01));
  assert.equal(tempoSegments(steady, 0.04).length, 1);
  const drift = Array.from({ length: 40 }, (_, i) => 1 + i * 0.5 + i * i * 0.004);
  assert.ok(tempoSegments(drift, 0.04).length > 1);
});

test("the built-in estimate finds the tempo of a click track", () => {
  const R = U, x = new Float32Array(R * 30);
  let seed = 7;
  const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 2 ** 32 - 0.5);
  const times = [];
  for (let t = 0.3; t < 29.5; t += 0.5) {
    times.push(t);
    for (let k = 0, i0 = Math.round(t * R); k < 400; k++) x[i0 + k] += Math.sin(k * 0.5) * Math.exp(-k / 70);
  }
  for (let i = 0; i < x.length; i++) x[i] += rnd() * 0.02;
  const e = estimateBeats(x);
  near(e.bpm, 120, 2);
  const hit = times.filter((t) => e.beats.some((b) => Math.abs(b.t - t) < 0.04)).length;
  assert.ok(hit >= times.length - 2, `${hit} of ${times.length} beats found`);
  assert.throws(() => estimateBeats(new Float32Array(R * 3)), /too short/);
});

import { makeSongFromChart, prepareAudio } from "../core/convert.js";
import { parseSong } from "../core/pjsong.js";
import { planPreview } from "../core/previewplan.js";

test("an edited chart and audio make a song of that instrument, ending with the audio", () => {
  const c = guitarChart();
  const audio = Float32Array.from({ length: U * 6 }, (_, i) => 0.3 * Math.sin(i * 0.05));
  const r = makeSongFromChart(c, audio, 0.5);
  const s = parseSong(r.bytes);
  assert.equal(s.sig, "PJSG");
  assert.deepEqual(s.events.map(([id]) => id), [1]);
  assert.equal(s.streams.length, 1);
  assert.equal(s.streams[0].rate, U);
  const ev = s.events[0][1];
  assert.equal(ev.at(-1)[0], Math.round(6.5 * U));                       // 6 s of audio with 0.5 s of silence in front
  assert.equal(new TextDecoder("latin1").decode(s.meta.find(([i]) => i === 1)[1]), "Untitled");
  const moved = parseSong(makeSongFromChart(c, audio, -0.5).bytes).events[0][1];
  assert.equal(moved.find((r) => r[1] === 0x90)[0], Math.trunc(0.5 * U));   // a negative offset moves the chart later
  assert.throws(() => makeSongFromChart(c, new Float32Array(10), 0), /too short/);
});

test("the preview plan lists clicks, cues, chords and notes in time order", () => {
  const c = guitarChart();
  const p = planPreview(c, 0, 4);
  assert.deepEqual(p.filter((x) => x.kind === "accent").map((x) => x.t), [0, 2]);
  assert.equal(p.filter((x) => x.kind === "click").length, 6);
  assert.deepEqual(p.filter((x) => x.kind === "chord").map((x) => [x.t, x.dur]), [[0, 2], [2, 18]]);
  assert.equal(p.filter((x) => x.kind === "cue").length, 1);
  assert.deepEqual(p, [...p].sort((a, b) => a.t - b.t));
  const mid = planPreview(c, 3, 6, { chords: true });
  assert.deepEqual(mid.map((x) => [x.kind, x.t]), [["chord", 3]]);               // the chord already sounding starts at the playhead
});

import { parseTimeText, parseNoteText, parseScaleValue, parseItemValue, valueText } from "../core/chartinput.js";

test("times, notes, scales and item values as typed", () => {
  const c = newChart({ bpm: 120, end: 60 });
  const tm = new Timing(c);
  near(parseTimeText("1:05.5", tm), 65.5);
  near(parseTimeText("12.5s", tm), 12.5);
  near(parseTimeText("3", tm), 4);
  near(parseTimeText("3.2", tm), 4.5);
  near(parseTimeText("3.2.50", tm), 4.75);
  assert.throws(() => parseTimeText("soon", tm), /cannot read the time/);
  assert.throws(() => parseTimeText("0", tm), /count from 1/);
  assert.equal(parseNoteText("C4"), 60);
  assert.equal(parseNoteText("Bb3"), 58);
  assert.equal(parseNoteText("62"), 62);
  assert.throws(() => parseNoteText("H4"), /cannot read the note/);
  assert.deepEqual(parseScaleValue("A Minor pentatonic"), { base: 69, steps: [0, 3, 5, 7, 10] });
  assert.deepEqual(parseScaleValue("C D E G A"), { base: 60, steps: [0, 2, 4, 7, 9] });
  assert.throws(() => parseScaleValue("A"), /which scale/);
  const chord = { kind: "chord", root: 0, quality: "major", shift: 0 };
  assert.deepEqual(parseItemValue(chord, "F#m high"), { root: 6, quality: "minor", shift: 1 });
  assert.deepEqual(parseItemValue({ kind: "sig" }, "6/8"), { num: 6, den: 8 });
  assert.deepEqual(parseItemValue({ kind: "note" }, "D4 0.5 80"), { pitch: 62, len: 0.5, vel: 80 });
  assert.throws(() => parseItemValue({ kind: "tempo" }, "5"), /between 20 and 400/);
  assert.throws(() => parseItemValue({ kind: "note" }, "D4 0.5 127"), /126/);
  assert.equal(valueText({ kind: "chord", root: 9, quality: "minor", shift: 0 }), "Am");
});

import * as be from "../core/beatedit.js";
import { flagBeats } from "../core/beats.js";

const grid = (n, bpm = 120, t0 = 1, perBar = 4) => Array.from({ length: n }, (_, i) => ({ t: t0 + (i * 60) / bpm, down: i % perBar === 0 }));

test("review: halve and double keep the bars where they were", () => {
  const b = grid(16);
  const h = be.halve(b);
  assert.equal(h.length, 8);
  assert.deepEqual(h.map((x) => x.down), [true, false, true, false, true, false, true, false]);
  near(h[1].t, b[2].t);
  const d = be.double(h);
  assert.equal(d.length, 15);
  near(d[1].t, (h[0].t + h[1].t) / 2);
  assert.equal(d[1].down, false);
});

test("review: repair fills a skipped beat and drops a doubled one", () => {
  const b = grid(16);
  const skipped = b.filter((_, i) => i !== 6);
  const r = be.repair(skipped);
  assert.equal(r.filled, 1);
  near(r.beats[6].t, b[6].t, 1e-9);
  const doubled = [...b.slice(0, 5), { t: b[4].t + 0.1, down: false }, ...b.slice(5)].sort((x, y) => x.t - y.t);
  const r2 = be.repair(doubled);
  assert.equal(r2.dropped, 1);
  assert.equal(r2.beats.length, 16);
  assert.throws(() => be.repair([{ t: 1, down: true }]), /too few/);
});

test("review: meter, first downbeat, toggling, deleting, adding, moving", () => {
  const b = grid(12);
  assert.equal(be.detectMeter(b), 4);
  const three = be.setMeter(b, 3);
  assert.deepEqual(three.map((x) => x.down).slice(0, 7), [true, false, false, true, false, false, true]);
  const later = be.setFirstDownbeat(b, 2);
  assert.deepEqual(later.map((x) => x.down).slice(0, 7), [false, false, true, false, false, false, true]);
  assert.equal(be.firstDown(later), 2);
  assert.equal(be.toggleDown(b, 1)[1].down, true);
  assert.equal(be.removeBeat(b, 0).length, 11);
  assert.throws(() => be.addBeat(b, b[3].t + 0.01), /already a beat/);
  assert.equal(be.addBeat(b, b[3].t + 0.25).length, 13);
  const m = be.moveBeat(b, 2, 0.01);
  near(m[2].t, b[2].t + 0.01);
  assert.equal(b[2].t, 2);                                                     // the original list is untouched
});

test("review: the report says tempo, meter and odd gaps", () => {
  const r = be.report(grid(16));
  assert.match(r.text, /16 beats, about 120\.0 BPM/);
  assert.match(r.text, /4 beats to a bar/);
  assert.match(r.text, /first downbeat at 1\.000 s/);
  assert.match(be.report(grid(16, 50)).text, /looks slow/);
  const odd = grid(16); odd.splice(5, 1);
  assert.match(be.report(odd).text, /1 uneven gap/);
});

test("tempo styles: constant, per bar, per beat, and fit", () => {
  const steady = grid(33, 100);
  const c = tempoMapFromBeats(steady, { mode: "constant" });
  assert.equal(c.tempo.length, 1);
  near(c.tempo[0].bpm, 100, 1e-6);
  const slow = Array.from({ length: 33 }, (_, i) => ({ t: 1 + (i * 0.6) + (i > 16 ? (i - 16) * 0.1 : 0), down: i % 4 === 0 }));
  assert.equal(tempoMapFromBeats(slow, { mode: "constant" }).tempo.length, 1);
  const bar = tempoMapFromBeats(slow, { mode: "bar" });
  assert.equal(bar.tempo.length, 2);
  near(bar.tempo[1].bpm, 60 / 0.7, 1e-6);
  const beat = tempoMapFromBeats(slow, { mode: "beat" });
  assert.equal(beat.tempo.length, 2);
  assert.ok(tempoMapFromBeats(slow, { mode: "fit" }).tempo.length >= 2);
  const c2 = applyTempoMap(newChart({ end: 40 }), bar);
  const tm = new Timing(c2);
  near(tm.timeAt(5, 1), slow[16].t, 1e-6);                                    // bar 5 starts exactly on its beat
  assert.deepEqual(flagBeats([{ t: 1, n: null }, { t: 2, n: null }, { t: 3, n: null }], { perBar: 2, firstDownbeat: 2 }).map((x) => x.down), [false, true, false]);
});

test("review: snapping moves beats onto nearby clicks in the audio", () => {
  const R = 18750, x = new Float32Array(R * 12), times = [];
  for (let t = 1; t < 11; t += 0.5) { times.push(t); for (let k = 0, i0 = Math.round(t * R); k < 400; k++) x[i0 + k] += Math.sin(k * 0.5) * Math.exp(-k / 70); }
  const off = times.map((t, i) => ({ t: t + (i % 2 ? 0.02 : -0.02), down: i % 4 === 0 }));
  const r = be.snapToOnsets(off, x, R);
  assert.ok(r.moved >= 15);
  const err = r.beats.map((b, i) => Math.abs(b.t - times[i]));
  assert.ok(Math.max(...err) < 0.02, `worst error ${Math.max(...err)}`);
  assert.equal(be.clickPlan(off, 5).every((p) => p.t >= 5 - 0.03), true);
});
