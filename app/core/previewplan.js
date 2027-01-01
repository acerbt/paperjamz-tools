// What the editor plays when you press Play: a list of sounds with start times, built from the chart alone (no audio here).
// [{ t, kind: "click"|"accent"|"cue"|"chord"|"note", dur, freqs: [Hz...] }], times in seconds from the start of the song.
import { Timing, itemsOf, chordNotes } from "./chart.js";

const hz = (n) => 440 * 2 ** ((n - 69) / 12);

export function planPreview(chart, from = 0, to = chart.end, want = { beats: true, chords: true, cues: true, notes: true }) {
  const tm = new Timing(chart), out = [];
  const inside = (t) => t >= from - 1e-9 && t < to;
  if (want.beats) {
    const b0 = tm.bars[0], beatQ0 = 4 / b0.den;
    for (let q = tm.qOrigin - beatQ0; q > -1e-9; q -= beatQ0) { const t = tm.seconds(q); if (inside(t)) out.push({ t, kind: "click", dur: 0.04, freqs: [1000] }); }
    tm.bars.forEach((b, i) => {
      const next = tm.bars[i + 1]?.q ?? Infinity, beatQ = 4 / b.den;
      for (let k = 0, q = b.q; q < next - 1e-9; k++, q = b.q + k * beatQ) {
        const t = tm.seconds(q);
        if (t >= to) break;
        if (inside(t)) out.push(k % b.num === 0 ? { t, kind: "accent", dur: 0.05, freqs: [1500] } : { t, kind: "click", dur: 0.04, freqs: [1000] });
      }
    });
  }
  if (want.cues) for (const c of itemsOf(chart, "cue")) if (inside(c.t)) out.push({ t: c.t, kind: "cue", dur: 0.03, freqs: [2600] });
  if (want.chords) {
    const ch = itemsOf(chart, "chord");
    ch.forEach((c, i) => {
      const end = Math.min(ch[i + 1]?.t ?? chart.end, chart.end);
      if (inside(c.t) || (c.t < from && end > from)) out.push({ t: Math.max(c.t, from), kind: "chord", dur: Math.max(0.05, end - Math.max(c.t, from)), freqs: chordNotes(c).map((n) => hz(n - 12)) });
    });
  }
  if (want.notes) for (const n of itemsOf(chart, "note")) if (inside(n.t)) out.push({ t: n.t, kind: "note", dur: Math.max(0.05, n.len), freqs: [hz(n.pitch)] });
  return out.sort((a, b) => a.t - b.t);
}
