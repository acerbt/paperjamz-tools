import test from "node:test";
import assert from "node:assert/strict";
import { createWorkspace } from "../ui/workspace.js";

// A small tree standing in for the page: body > [header, main > [intro, section > [launcher, app > panels]]]
function node(name, parent = null) {
  const n = { name, parentElement: parent, children: [], inert: false, hidden: false, disabled: false, handlers: {},
    contains(x) { for (let c = x; c; c = c.parentElement) if (c === n) return true; return false; } };
  n.focus = () => { doc.activeElement = n; };
  parent?.children.push(n);
  return n;
}
const doc = { activeElement: null, listeners: new Set(), addEventListener(t, f) { doc.listeners.add(f); }, removeEventListener(t, f) { doc.listeners.delete(f); } };
const key = (ws, k, extra = {}) => { const e = { key: k, prevented: false, preventDefault() { e.prevented = true; }, ...extra }; const handled = ws.onKey(e); return { handled, prevented: e.prevented }; };

function build() {
  doc.activeElement = null; doc.listeners.clear();
  const body = node("body"), header = node("header", body), main = node("main", body), other = node("other", main), section = node("section", main);
  const launcher = node("launcher", section), app = node("app", section);
  app.hidden = true;
  const panels = ["events", "insert", "save"].map((n) => node(n, app));
  const ctl = {};
  for (const p of panels) ctl[p.name] = [node(p.name + "-a", p), node(p.name + "-b", p), node(p.name + "-c", p)];
  const ws = createWorkspace({ root: app, panels, launcher, first: ctl.events[0], doc, focusables: (p) => p.children.filter((c) => !c.disabled) });
  return { body, header, other, section, launcher, app, panels, ctl, ws };
}

test("opening isolates everything else and focuses the events list; closing restores", () => {
  const t = build();
  t.ws.open();
  assert.equal(t.app.hidden, false);
  assert.equal(doc.activeElement, t.ctl.events[0]);
  assert.deepEqual([t.header.inert, t.other.inert, t.launcher.inert, t.app.inert, t.section.inert], [true, true, true, false, false]);
  assert.equal(doc.listeners.size, 1);
  t.ws.close();
  assert.deepEqual([t.header.inert, t.other.inert, t.launcher.inert], [false, false, false]);
  assert.equal(t.app.hidden, true);
  assert.equal(doc.activeElement, t.launcher);
  assert.equal(doc.listeners.size, 0);
});

test("F6 and Shift+F6 move between panels and wrap", () => {
  const t = build();
  t.ws.open();
  assert.equal(key(t.ws, "F6").handled, true);
  assert.equal(doc.activeElement, t.panels[1]);
  key(t.ws, "F6"); key(t.ws, "F6");
  assert.equal(doc.activeElement, t.panels[0]);
  key(t.ws, "F6", { shiftKey: true });
  assert.equal(doc.activeElement, t.panels[2]);
});

test("Alt plus a digit goes straight to a panel; a digit past the last panel is left alone", () => {
  const t = build();
  t.ws.open();
  assert.equal(key(t.ws, "3", { altKey: true }).handled, true);
  assert.equal(doc.activeElement, t.panels[2]);
  assert.equal(key(t.ws, "7", { altKey: true }).handled, false);
  assert.equal(doc.activeElement, t.panels[2]);
});

test("Tab stays inside the panel: wraps at the ends, and starts from the panel itself", () => {
  const t = build();
  t.ws.open();
  t.ctl.insert[2].focus();
  assert.equal(key(t.ws, "Tab").prevented, true);
  assert.equal(doc.activeElement, t.ctl.insert[0]);
  assert.equal(key(t.ws, "Tab", { shiftKey: true }).prevented, true);
  assert.equal(doc.activeElement, t.ctl.insert[2]);
  t.ctl.insert[1].focus();
  assert.equal(key(t.ws, "Tab").handled, false);                    // in the middle the browser moves on its own
  t.panels[1].focus();
  key(t.ws, "Tab");
  assert.equal(doc.activeElement, t.ctl.insert[0]);
  t.panels[1].focus();
  key(t.ws, "Tab", { shiftKey: true });
  assert.equal(doc.activeElement, t.ctl.insert[2]);
});

test("Escape returns to the events list, and does nothing there", () => {
  const t = build();
  t.ws.open();
  t.ctl.save[1].focus();
  assert.equal(key(t.ws, "Escape").handled, true);
  assert.equal(doc.activeElement, t.ctl.events[0]);
  assert.equal(key(t.ws, "Escape").handled, false);
});

test("keys do nothing when the workspace is closed, and reopening works again", () => {
  const t = build();
  assert.equal(key(t.ws, "F6").handled, false);
  t.ws.open(); t.ws.close(); t.ws.open();
  assert.equal(t.header.inert, true);
  assert.equal(key(t.ws, "F6").handled, true);
});
