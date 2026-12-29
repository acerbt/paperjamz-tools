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
const ids = ["find", "check", "info", "where", "result"];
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
