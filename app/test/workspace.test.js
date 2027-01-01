import test from "node:test";
import assert from "node:assert/strict";
import { createWorkspace } from "../ui/workspace.js";

// A small tree standing in for the page: body > [header, main > [other, section > [launcher, app > [list, box, dialogs]]]]
function node(name, parent = null) {
  const n = { name, parentElement: parent, children: [], inert: false, hidden: false, open: false, listeners: {},
    addEventListener(t, f) { (n.listeners[t] ??= []).push(f); } };
  n.focus = () => { doc.activeElement = n; };
  parent?.children.push(n);
  return n;
}
const doc = { activeElement: null, listeners: new Set(), addEventListener(t, f) { doc.listeners.add(f); }, removeEventListener(t, f) { doc.listeners.delete(f); } };
const key = (ws, k, extra = {}) => { const e = { key: k, prevented: false, preventDefault() { e.prevented = true; }, ...extra }; const handled = ws.onKey(e); return { handled, prevented: e.prevented }; };

function build({ native = false } = {}) {
  doc.activeElement = null; doc.listeners.clear();
  const body = node("body"), header = node("header", body), main = node("main", body), other = node("other", main), section = node("section", main);
  const launcher = node("launcher", section), app = node("app", section);
  app.hidden = true;
  const list = node("list", app), box = node("box", app);
  const mk = (name) => {
    const d = node(name, app);
    const c = node(name + "-field", d);
    if (native) {                                  // the browser's own dialog behaviour: showModal, close, and a "close" event
      d.showModal = () => { d.open = true; c.focus(); };
      d.close = () => { d.open = false; for (const f of d.listeners.close ?? []) f(); d.listeners.close = []; };
    }
    return Object.assign(d, { field: c });
  };
  const tempo = mk("tempo"), insert = mk("insert"), help = mk("help");
  const ws = createWorkspace({ root: app, first: list, launcher, doc, help, dialogs: [{ key: "t", el: tempo }, { key: "I", el: insert }],
    extra: (e) => e.key === "F9" });
  return { body, header, other, section, launcher, app, list, box, tempo, insert, help, ws };
}

test("opening isolates everything else and focuses the arrange view; closing restores", () => {
  const t = build();
  t.ws.open();
  assert.equal(t.app.hidden, false);
  assert.equal(doc.activeElement, t.list);
  assert.deepEqual([t.header.inert, t.other.inert, t.launcher.inert, t.app.inert], [true, true, true, false]);
  t.ws.close();
  assert.deepEqual([t.header.inert, t.other.inert, t.launcher.inert], [false, false, false]);
  assert.equal(t.app.hidden, true);
  assert.equal(doc.activeElement, t.launcher);
  assert.equal(doc.listeners.size, 0);
});

test("a letter in the arrange view opens its dialog; Escape closes it and focus returns to the list", () => {
  const t = build({ native: true });
  t.ws.open();
  assert.equal(key(t.ws, "t").handled, true);
  assert.equal(t.tempo.open, true);
  assert.equal(doc.activeElement, t.tempo.field);
  assert.equal(t.ws.dialogOpen, true);
  t.ws.closeDialog();                              // Escape does this natively in the browser
  assert.equal(t.tempo.open, false);
  assert.equal(doc.activeElement, t.list);
  assert.equal(key(t.ws, "I").handled, true);      // upper-case key names in the list match too
  assert.equal(t.insert.open, true);
});

test("keys are only commands in the arrange view: typing elsewhere, or with modifiers, is left alone", () => {
  const t = build({ native: true });
  t.ws.open();
  t.box.focus();
  assert.equal(key(t.ws, "t").handled, false);
  t.list.focus();
  assert.equal(key(t.ws, "t", { ctrlKey: true }).handled, false);
  assert.equal(key(t.ws, "T", { shiftKey: true }).handled, false);
  assert.equal(key(t.ws, "q").handled, false);
  assert.equal(t.tempo.open, false);
});

test("with a dialog open the workspace leaves keys to the dialog, except the keys that work anywhere", () => {
  const t = build({ native: true });
  t.ws.open();
  key(t.ws, "t");
  assert.equal(key(t.ws, "i").handled, false);
  assert.equal(t.insert.open, false);
  assert.equal(key(t.ws, "F9").handled, true);
  assert.equal(key(t.ws, "F1").handled, false);
});

test("F1 shows the key list; Escape in the arrange view closes the editor", () => {
  const t = build({ native: true });
  t.ws.open();
  assert.equal(key(t.ws, "F1").handled, true);
  assert.equal(t.help.open, true);
  t.ws.closeDialog();
  assert.equal(key(t.ws, "Escape").handled, true);
  assert.equal(t.ws.isOpen, false);
  assert.equal(doc.activeElement, t.launcher);
});

test("closing the editor with a dialog open closes the dialog too; without native dialogs the fallback still works", () => {
  const t = build();
  t.ws.open();
  key(t.ws, "t");
  assert.equal(t.tempo.open, true);
  t.ws.close();
  assert.equal(t.tempo.open, false);
  assert.equal(t.ws.dialogOpen, false);
  assert.equal(doc.activeElement, t.launcher);
});

test("openKey can focus a chosen control (Enter on an event goes straight to its value)", () => {
  const t = build({ native: true });
  t.ws.open();
  const value = node("value", t.tempo);
  t.ws.openDialog(t.tempo, value);
  assert.equal(doc.activeElement, value);
});
