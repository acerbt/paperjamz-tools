import test from "node:test";
import assert from "node:assert/strict";
import { createFakeHost } from "../core/fake-host.js";
import { chartAddresses, downloadChart, explainAttempt } from "../core/charts.js";
import { listZip } from "../core/zip.js";

const enc = (s) => new TextEncoder().encode(s);
const le16 = (n) => [n & 255, (n >> 8) & 255], le32 = (n) => [n & 255, (n >> 8) & 255, (n >> 16) & 255, (n >>> 24) & 255];
// A real, tiny zip with two stored files and a folder, built by hand (no compression), so the lister is tested on the format.
function makeZip(entries) {
  const out = [], central = [];
  for (const [name, data] of entries) {
    const nm = [...enc(name)], off = out.length;
    out.push(0x50, 0x4b, 3, 4, ...le16(20), ...le16(0), ...le16(0), ...le16(0), ...le16(0), ...le32(0), ...le32(data.length), ...le32(data.length), ...le16(nm.length), ...le16(0), ...nm, ...data);
    central.push(0x50, 0x4b, 1, 2, ...le16(20), ...le16(20), ...le16(0), ...le16(0), ...le16(0), ...le16(0), ...le32(0), ...le32(data.length), ...le32(data.length), ...le16(nm.length), ...le16(0), ...le16(0), ...le16(0), ...le16(0), ...le32(0), ...le32(off), ...nm);
  }
  const start = out.length;
  out.push(...central, 0x50, 0x4b, 5, 6, ...le16(0), ...le16(0), ...le16(entries.length), ...le16(entries.length), ...le32(central.length), ...le32(start), ...le16(0));
  return Uint8Array.from(out);
}
const LINK = "http://cdn.paperjamzpro.com/songs/1e5fd89f_8e50_491a_a0c1_20ad7482002e_20110531_203013z.zip";
const NAME = "1e5fd89f_8e50_491a_a0c1_20ad7482002e_20110531_203013z.zip";
const BUCKET_URL = `https://s3.amazonaws.com/wowwee.pjp.assets/songs/${NAME}`;
const REGION_URL = `https://s3.us-west-2.amazonaws.com/wowwee.pjp.assets/songs/${NAME}`;
const CDN_URL = `https://cdn.paperjamzpro.com/songs/${NAME}`;

test("the zip lister reads names and sizes and refuses what is not a zip", () => {
  const z = makeZip([["chart/", []], ["chart/notes.mid", [1, 2, 3, 4]], ["info.txt", [...enc("hi")]]]);
  assert.deepEqual(listZip(z).map((e) => [e.name, e.size, e.dir]), [["chart/", 0, true], ["chart/notes.mid", 4, false], ["info.txt", 2, false]]);
  assert.throws(() => listZip(enc("this is certainly not a zip file at all")), /not a zip/);
  assert.throws(() => listZip(new Uint8Array(5)), /too short/);
});

test("catalog addresses become the bucket address first, then the old host over https, and odd ones are refused", () => {
  assert.deepEqual(chartAddresses(LINK), { name: NAME, urls: [BUCKET_URL, CDN_URL] });
  assert.equal(chartAddresses("http://evil.example/songs/a.zip"), null);
  assert.equal(chartAddresses("https://s3.amazonaws.com/other-bucket/songs/a.zip"), null);
  assert.equal(chartAddresses(BUCKET_URL).name, NAME, "an address already in the path form is accepted");
  assert.equal(chartAddresses("http://cdn.paperjamzpro.com/songs/../x.zip"), null);
  assert.equal(chartAddresses("http://cdn.paperjamzpro.com/songs/a.zip?x=1"), null);
  assert.equal(chartAddresses("not a url"), null);
  assert.equal(chartAddresses(""), null);
});

test("a successful download is saved, checked, and its contents listed", async () => {
  const zip = makeZip([["notes.mid", [1, 2, 3]]]);
  const host = createFakeHost({ network: { [BUCKET_URL]: { status: 200, body: zip } } });
  const r = await downloadChart(host, { link: LINK });
  assert.ok(r.ok, JSON.stringify(r));
  assert.equal(r.saved, `Charts/${NAME}`); assert.equal(r.size, zip.length); assert.match(r.sha256, /^[0-9a-f]{64}$/);
  assert.deepEqual(r.files.map((f) => f.name), ["notes.mid"]);
  assert.equal(r.attempts.length, 1);
  assert.ok(host.files.has(`Charts/${NAME}`));
  const again = await downloadChart(host, { link: LINK });   // second time: no network, says so
  assert.ok(again.ok && again.already && again.attempts.length === 0);
});

test("every failure is reported with its meaning, and the second address is tried", async () => {
  const host = createFakeHost({ network: { [BUCKET_URL]: { status: 403, reason: "Forbidden" }, [CDN_URL]: { error: "name not resolved" } } });
  const r = await downloadChart(host, { link: LINK });
  assert.equal(r.ok, false);
  assert.deepEqual(r.attempts.map((a) => [a.url, a.status]), [[BUCKET_URL, 403], [CDN_URL, 0]]);
  assert.match(explainAttempt(r.attempts[0]), /403.*missing or not shared/);
  assert.match(explainAttempt(r.attempts[1]), /could not connect: name not resolved/);
  assert.equal(host.files.has(`Charts/${NAME}`), false, "nothing is saved on failure");
  assert.match(explainAttempt({ status: 404 }), /not found/);
  assert.match(explainAttempt({ status: 302, error: "redirected to example.org (not followed)" }), /redirected/);
});

test("a bucket in another region is followed once, to an s3 address for the same file, and nowhere else", async () => {
  const zip = makeZip([["a", [1]]]);
  const ok = createFakeHost({ network: { [BUCKET_URL]: { status: 301, location: REGION_URL }, [REGION_URL]: { status: 200, body: zip } } });
  const r = await downloadChart(ok, { link: LINK });
  assert.ok(r.ok, JSON.stringify(r));
  assert.deepEqual(r.attempts.map((a) => [a.url, a.status]), [[BUCKET_URL, 301], [REGION_URL, 200]]);
  const evil = createFakeHost({ network: { [BUCKET_URL]: { status: 301, location: "https://evil.example/wowwee.pjp.assets/songs/" + NAME }, [CDN_URL]: { error: "x" } } });
  const e = await downloadChart(evil, { link: LINK });
  assert.equal(e.ok, false);
  assert.deepEqual(e.attempts.map((a) => a.url), [BUCKET_URL, CDN_URL], "a redirect to another site is not followed");
  const other = createFakeHost({ network: { [BUCKET_URL]: { status: 301, location: `https://s3.us-west-2.amazonaws.com/wowwee.pjp.assets/songs/other.zip` }, [CDN_URL]: { error: "x" } } });
  assert.equal((await downloadChart(other, { link: LINK })).attempts.length, 2, "nor to a different file");
});

test("an answer that is not a zip is not saved, and a later address can still work", async () => {
  const zip = makeZip([["a", [1]]]);
  const host = createFakeHost({ network: { [BUCKET_URL]: { status: 200, body: enc("<html>Access denied page, definitely not a zip</html>") }, [CDN_URL]: { status: 200, body: zip } } });
  const r = await downloadChart(host, { link: LINK });
  assert.ok(r.ok);
  assert.match(r.attempts[0].error, /not a zip file, so it was not saved/);
  assert.equal(r.attempts.length, 2);
});

test("offline mode, entries without an address, and wrong requests are refused", async () => {
  const off = createFakeHost({ allowNet: false });
  const r = await downloadChart(off, { link: LINK });
  assert.equal(r.ok, false); assert.match(r.attempts[0].error, /--offline/); assert.equal(r.attempts.length, 1);
  assert.match((await downloadChart(createFakeHost(), { link: "" })).skipped, /no chart address/);
  const host = createFakeHost();
  const bad = (params, re) => assert.rejects(() => host.call("net.download", params), re);
  await bad({ url: "http://s3.amazonaws.com/wowwee.pjp.assets/songs/a.zip", dest: "Charts/a.zip" }, /not one the program may fetch/);
  await bad({ url: "https://s3.amazonaws.com/other-bucket/songs/a.zip", dest: "Charts/a.zip" }, /not one the program may fetch/);
  await bad({ url: "https://example.org/songs/a.zip", dest: "Charts/a.zip" }, /not one the program may fetch/);
  await bad({ url: "https://cdn.paperjamzpro.com/other/a.zip", dest: "Charts/a.zip" }, /not one the program may fetch/);
  await bad({ url: CDN_URL, dest: "Backups/x.zip" }, /Charts folder/);
});
