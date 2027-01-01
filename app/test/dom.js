// A tiny stand-in for the DOM: just what ui/app.js touches. Elements made at run time (the slot and sound pickers)
// are found by id through the tree, like the real getElementById does.
export function makeEl(tag = "div") {
  const listeners = {};
  const e = {
    tag, id: "", children: [], disabled: false, hidden: false, textContent: "", value: "", files: [], dataset: {}, htmlFor: "", draggable: false,
    addEventListener(t, f) { (listeners[t] ??= []).push(f); },
    fire(t, ev = {}) { return Promise.all((listeners[t] ?? []).map((f) => f({ preventDefault() {}, dataTransfer: { getData: () => e.dragData, setData() {} }, ...ev }))); },
    focus() { e.focused = true; },
    click() { return e.fire("click"); },
    replaceChildren(...n) { e.children = n; },
    append(...n) { e.children.push(...n); },
  };
  return e;
}

export function installDom(ids) {
  const els = Object.fromEntries(ids.map((i) => [i, Object.assign(makeEl(), { id: i })]));
  const root = makeEl("body");
  root.children = Object.values(els);
  const find = (n, id) => { if (n.id === id) return n; for (const c of n.children ?? []) { const r = find(c, id); if (r) return r; } return null; };
  globalThis.document = {
    getElementById: (i) => els[i] ?? find(root, i),
    querySelectorAll: () => [],
    addEventListener() {}, removeEventListener() {},
    createElement: (t) => makeEl(t),
    createTextNode: (t) => ({ textContent: t, children: [] }),
  };
  return els;
}

export const UI_IDS = ["find", "check", "info", "backup", "where", "result", "exfile", "extract", "songs-note", "read-unit", "rescan", "library-note",
  "slotlist", "voices", "liblist", "staged", "cancel", "sync", "restore", "fw-section", "fw-file", "fw-sure", "fw-go", "fw-restore",
  "cat-q", "cat-guitar", "cat-drums", "cat-mic", "cat-old", "cat-search", "cat-status", "cat-list", "cat-prev", "cat-next",
  "mk-section", "mk-chart", "mk-audio", "mk-inst", "mk-level", "mk-auto", "mk-off", "mk-go", "mk-status",
  "ed-section", "ed-h", "ed-note", "ed-src", "ed-part", "ed-open", "ed-new", "ed-title", "ed-artist", "ed-end", "ed-list", "ed-pos", "ed-goto", "ed-go", "ed-unit", "ed-snap", "ed-prev-bar", "ed-next-bar", "ed-prev-beat", "ed-next-beat", "ed-prev-grid", "ed-next-grid", "ed-chord", "ed-add-chord", "ed-add-cue", "ed-pitch", "ed-add-note", "ed-cc", "ed-ccv", "ed-add-mark", "ed-sel-time", "ed-sel-label", "ed-sel-value", "ed-apply", "ed-earlier", "ed-later", "ed-delete", "ed-undo", "ed-redo", "ed-bpm", "ed-set-bpm", "ed-sig", "ed-set-sig", "ed-key", "ed-set-scale", "ed-beats-note", "ed-beats", "ed-tol", "ed-perbar", "ed-first", "ed-use-beats", "ed-bmin", "ed-bmax", "ed-estimate", "ed-text", "ed-startbar", "ed-put-text", "ed-sec-name", "ed-sec-from", "ed-sec-to", "ed-sec-save", "ed-copy", "ed-paste", "ed-replace", "ed-sec-list", "ed-sec-drop", "ed-sec-delete", "ed-arr", "ed-arrange", "ed-audio", "ed-off", "ed-p-audio", "ed-p-beats", "ed-p-chords", "ed-p-cues", "ed-p-notes", "ed-play", "ed-stop", "ed-level", "ed-save", "ed-build", "ed-status", "ed-bl", "ed-bl-report", "ed-bl-mode", "ed-bl-meter", "ed-bl-halve", "ed-bl-double", "ed-bl-repair", "ed-bl-snap", "ed-bl-first", "ed-bl-toggle", "ed-bl-delete", "ed-bl-add", "ed-bl-earlier", "ed-bl-later", "ed-bl-undo", "ed-bl-play", "ed-bl-apply", "ed-bl-discard", "ed-launch", "ed-app", "ed-keys", "ed-bt-status", "ed-bt-variant", "ed-bt-install", "ed-bt-run", "ed-bt-cancel", "ed-bt-log", "ed-close", "ed-arrange-h", "ed-hint", "ed-d-open", "ed-d-open-h", "ed-d-go", "ed-d-go-h", "ed-d-insert", "ed-d-insert-h", "ed-d-event", "ed-d-event-h", "ed-d-tempo", "ed-d-tempo-h", "ed-d-sections", "ed-d-sections-h", "ed-d-chords", "ed-d-chords-h", "ed-d-music", "ed-d-music-h", "ed-d-beat", "ed-d-beat-h", "ed-d-review", "ed-d-review-h", "ed-d-listen", "ed-d-listen-h", "ed-d-file", "ed-d-file-h", "ed-d-help", "ed-d-help-h"];

// Flatten an element's text, children included.
export const textOf = (e) => (e.children?.length ? e.children.map(textOf).join("") : e.textContent ?? "");
export const optionTexts = (sel) => sel.children.map((o) => o.textContent);
