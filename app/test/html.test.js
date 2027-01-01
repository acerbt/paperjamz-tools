import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { UI_IDS } from "./dom.js";

const html = readFileSync(new URL("../ui/index.html", import.meta.url), "utf8");
const app = html.slice(html.indexOf('<div id="ed-app"'), html.indexOf("</section>", html.indexOf('<div id="ed-app"')));
const dialogs = [...app.matchAll(/<dialog id="([^"]+)"([^>]*)>(.*?)<\/dialog>/gs)];

test("the chart editor is a hidden application region with a launcher outside it", () => {
  assert.match(app, /^<div id="ed-app" role="application" aria-label="[^"]+" aria-describedby="ed-hint" hidden>/);
  const before = html.slice(0, html.indexOf('<div id="ed-app"'));
  assert.ok(before.includes('id="ed-launch"'));
  assert.ok(!app.includes('id="ed-launch"'));
});

test("every part of the editor except the events list is a named modal dialog with a close button", () => {
  assert.equal(dialogs.length, 13);
  for (const [, id, attrs, body] of dialogs) {
    assert.match(attrs, new RegExp(`aria-labelledby="${id}-h"`));
    assert.match(body, new RegExp(`<h3 id="${id}-h">[^<]+</h3>`));
    assert.match(body, /<button type="button" data-close>/);
  }
  assert.equal(new Set(dialogs.map((d) => d[1])).size, 13);
});

test("the only control outside the dialogs is the events list", () => {
  const outside = app.replace(/<dialog.*?<\/dialog>/gs, "");
  assert.deepEqual([...outside.matchAll(/<(?:button|input|select|textarea)\b[^>]*id="([^"]+)"/g)].map((m) => m[1]), ["ed-list"]);
});

test("the keys that open dialogs are all described in the help", () => {
  const help = dialogs.find((d) => d[1] === "ed-d-help")[3];
  for (const k of ["O open", "G go to", "I put", "Enter the selected", "T tempo", "S copy", "C chords", "M tempo", "B Beat This", "R beats", "L listen", "F save", "F1", "F9"]) assert.ok(help.includes(k), k);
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
