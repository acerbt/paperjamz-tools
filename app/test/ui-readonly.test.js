import test from "node:test";
import assert from "node:assert/strict";
import { FakeUnit } from "../core/fake-unit.js";
import { createFakeHost } from "../core/fake-host.js";
import { installDom, UI_IDS } from "./dom.js";
import { makeFlash, makeSong } from "./helpers.js";

const els = installDom(UI_IDS);
const unit = new FakeUnit({ state: 0, image: makeFlash() });
globalThis.__pjSimulatedHost = createFakeHost({ units: [unit], allowWrite: false, library: { "Songs/Fresh.pjs": makeSong({ title: "Fresh" }) } });
await import("../ui/app.js");

test("a read-only copy lines changes up but never enables Sync", async () => {
  await els.find.click();
  const sel = els.slotlist.children[1].children.find((c) => c.tag === "select");
  sel.value = "Songs/Fresh.pjs";
  await sel.fire("change");
  assert.equal(els.sync.disabled, true);
  assert.equal(unit.log.filter((l) => l[0] === 0x21 && l[1] === 1).length, 0);
});
