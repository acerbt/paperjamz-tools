import test from "node:test";
import assert from "node:assert/strict";

// A tiny stand-in for the DOM: just what ui/app.js touches.
function el() {
  const listeners = {};
  return {
    children: [], disabled: false, textContent: "",
    addEventListener(t, f) { (listeners[t] ??= []).push(f); },
    click() { return Promise.all((listeners.click ?? []).map((f) => f())); },
    replaceChildren() { this.children = []; },
    append(c) { this.children.push(c); },
  };
}
const ids = ["find", "check", "info", "backup", "where", "result", "write-status", "file", "target", "bkfile", "plan", "phrase", "write", "restore", "exfile", "extract"];
const els = Object.fromEntries(ids.map((i) => [i, el()]));
globalThis.document = { getElementById: (i) => els[i], createElement: () => ({ textContent: "" }) };
const lines = () => els.result.children.map((c) => c.textContent);

await import("../ui/app.js");

test("the page starts with a sentence for the screen reader", () => {
  assert.match(els.where.textContent, /No instrument looked for yet/);
});

test("find, check and read information work against the simulated unit", async () => {
  await els.find.click();
  assert.match(els.where.textContent, /Found: Paper Jamz Pro guitar/);
  assert.match(els.where.textContent, /simulated/);

  await els.check.click();
  assert.deepEqual(lines().length, 1);
  assert.match(lines()[0], /State 0: appIDLE\. Status OK\./);

  await els.info.click();
  const out = lines().join("\n");
  assert.match(out, /PJPU as expected/);
  assert.match(out, /text: Paper Jamz Pro Guitar/);
  assert.match(out, /Done\. The unit is back in normal mode\./);
  assert.equal(els.info.disabled, false, "buttons are enabled again after a task");
});

test("backup reads twice, verifies, saves and returns the unit to normal mode", async () => {
  els.result.children = [];
  await els.backup.click();
  const out = lines().join("\n");
  assert.match(out, /Read 1 of 2: 100 percent\./);
  assert.match(out, /Read 2 of 2: 100 percent\./);
  assert.match(out, /Backup complete and verified: 8388608 bytes, two reads identical\. SHA-256 [0-9a-f]{64}/);
  assert.match(out, /Saved as backup-\d{8}-\d{6}\.bin in the Backups folder/);
  assert.equal(els.backup.disabled, false);
});
