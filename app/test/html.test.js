import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { UI_IDS } from "./dom.js";

const html = readFileSync(new URL("../ui/index.html", import.meta.url), "utf8");
const app = html.slice(html.indexOf('<div id="ed-app"'), html.indexOf("</section>", html.indexOf('<div id="ed-app"')));
const panels = [...app.matchAll(/<fieldset([^>]*)>(.*?)<\/fieldset>/gs)];

test("the chart editor is a hidden application region with a launcher outside it", () => {
  assert.match(app, /^<div id="ed-app" role="application" aria-label="[^"]+" aria-describedby="ed-keys" hidden>/);
  const before = html.slice(0, html.indexOf('<div id="ed-app"'));
  assert.ok(before.includes('id="ed-launch"'));
  assert.ok(!app.includes('id="ed-launch"'));
});

test("every panel can be focused by F6 and is named", () => {
  assert.equal(panels.length, 12);
  for (const [, attrs, body] of panels) {
    assert.match(attrs, /tabindex="-1"/);
    assert.match(attrs, /data-panel/);
    assert.match(body, /^<legend>[^<]+<\/legend>/);
  }
});

test("no control sits outside a panel except the status line", () => {
  const outside = app.replace(/<fieldset.*?<\/fieldset>/gs, "");
  assert.deepEqual([...outside.matchAll(/<(?:button|input|select|textarea)\b/g)], []);
});

test("each label comes immediately before its control", () => {
  const labels = [...html.matchAll(/<label[^>]*for="([^"]+)"/g)].map((m) => m[1]);
  assert.ok(labels.length > 50);
  for (const id of labels) {
    const re = new RegExp(`<label[^>]*for="${id}"[^>]*>[^<]*</label>\\s*<(?:input|select|textarea)[^>]*id="${id}"`);
    assert.match(html, re, `label for ${id} is not immediately followed by its control`);
  }
});

test("ids are unique and all known to the test page", () => {
  const ids = [...html.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]).filter((i) => /^ed-/.test(i));
  assert.equal(new Set(ids).size, ids.length);
  const missing = ids.filter((i) => !UI_IDS.includes(i));
  assert.deepEqual(missing, []);
});
