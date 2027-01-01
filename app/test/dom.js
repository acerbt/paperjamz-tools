// A tiny stand-in for the DOM: just what ui/app.js touches. Elements made at run time (the slot and sound pickers)
// are found by id through the tree, like the real getElementById does.
export function makeEl(tag = "div") {
  const listeners = {};
  const e = {
    tag, id: "", children: [], disabled: false, hidden: false, textContent: "", value: "", files: [], dataset: {}, htmlFor: "", draggable: false,
    addEventListener(t, f) { (listeners[t] ??= []).push(f); },
    fire(t) { return Promise.all((listeners[t] ?? []).map((f) => f({ preventDefault() {}, dataTransfer: { getData: () => e.dragData, setData() {} } }))); },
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
    createElement: (t) => makeEl(t),
    createTextNode: (t) => ({ textContent: t, children: [] }),
  };
  return els;
}

export const UI_IDS = ["find", "check", "info", "backup", "where", "result", "exfile", "extract", "songs-note", "read-unit", "rescan", "library-note",
  "slotlist", "voices", "liblist", "staged", "cancel", "sync", "restore", "fw-section", "fw-file", "fw-sure", "fw-go", "fw-restore",
  "cat-q", "cat-guitar", "cat-drums", "cat-mic", "cat-old", "cat-search", "cat-status", "cat-list", "cat-prev", "cat-next",
  "mk-section", "mk-chart", "mk-audio", "mk-inst", "mk-level", "mk-auto", "mk-off", "mk-go", "mk-status"];

// Flatten an element's text, children included.
export const textOf = (e) => (e.children?.length ? e.children.map(textOf).join("") : e.textContent ?? "");
export const optionTexts = (sel) => sel.children.map((o) => o.textContent);
