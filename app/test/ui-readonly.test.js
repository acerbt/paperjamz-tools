import test from "node:test";
import assert from "node:assert/strict";

function el() { const l = {}; return { children: [], disabled: false, textContent: "", value: "", files: [], addEventListener(t, f) { (l[t] ??= []).push(f); }, fire(t) { return Promise.all((l[t] ?? []).map((f) => f())); }, click() { return this.fire("click"); }, replaceChildren() { this.children = []; }, append(c) { this.children.push(c); } }; }
const ids = ["find", "check", "info", "backup", "where", "result", "write-status", "file", "target", "bkfile", "plan", "phrase", "write", "restore", "exfile", "extract"];
const els = Object.fromEntries(ids.map((i) => [i, el()]));
globalThis.document = { getElementById: (i) => els[i], createElement: () => ({ textContent: "" }) };
await import("../ui/app.js");

test("by default writing is off and the write button stays disabled even with the phrase typed", async () => {
  assert.match(els["write-status"].textContent, /Writing is turned off.*--allow-write/);
  els.phrase.value = "WRITE MY UNIT";
  await els.phrase.fire("input");
  assert.equal(els.write.disabled, true);
  assert.equal(els.restore.disabled, true);
});
