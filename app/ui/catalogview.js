// The "Song catalog" section: search, filter and browse the catalog. Metadata only; nothing is downloaded from here yet.
import { parseCatalog, searchCatalog, describeSong, pageOf, INSTRUMENTS } from "../core/catalog.js";
import { downloadChart, explainAttempt } from "../core/charts.js";

export function initCatalog({ $, host = null, say = () => {}, onChart = () => {}, load = async () => (await fetch("catalog.json")).json() }) {
  let songs = null, results = [], page = 0, loading = null;
  const SIZE = 25;

  async function ensure() {
    if (songs) return true;
    loading ??= load().then(parseCatalog).then((s) => { songs = s; return true; }).catch((e) => {
      $("cat-status").textContent = `The catalog could not be loaded: ${e.message}`; loading = null; return false;
    });
    return loading;
  }

  function show() {
    const p = pageOf(results, page, SIZE);
    page = p.page;
    const ul = $("cat-list");
    ul.replaceChildren();
    for (const s of p.items) {
      const li = document.createElement("li");
      li.append(document.createTextNode(describeSong(s) + ". "));
      if (host && s.link) {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = `Download chart for ${s.title} by ${s.artist}`;
        b.addEventListener("click", () => download(s));
        li.append(b);
      }
      ul.append(li);
    }
    $("cat-status").textContent = p.total
      ? `Showing ${p.from} to ${p.to} of ${p.total} song${p.total === 1 ? "" : "s"}. Page ${p.page + 1} of ${p.pages}.`
      : "No songs match. Try fewer words, or turn off an instrument filter.";
    $("cat-prev").disabled = p.page <= 0;
    $("cat-next").disabled = p.page >= p.pages - 1;
  }

  // One song's chart zip, on request. Every address tried and what came back is said; nothing is hidden or retried silently.
  async function download(s) {
    say(`Fetching the chart for ${s.title} by ${s.artist}…`);
    let r;
    try { r = await downloadChart(host, s); }
    catch (e) { say(`The download could not be started: ${e.message}`); return; }
    if (r.skipped) { say(`Nothing fetched: ${r.skipped}.`); return; }
    for (const a of r.attempts) say(`${a.url}: ${explainAttempt(a)}.`);
    if (!r.ok) { say(`No chart for ${s.title}: every address failed. Nothing was saved.`); return; }
    onChart();
    say(r.already ? `${r.name} is already in the Charts folder (${r.size} bytes).` : `Saved ${r.saved} (${r.size} bytes, SHA-256 ${r.sha256}).`);
    if (r.files) say(`It holds ${r.files.length} file${r.files.length === 1 ? "" : "s"}: ${r.files.map((f) => `${f.name} (${f.size} bytes)`).join(", ")}.`);
    else if (r.listError) say(`Its contents could not be listed: ${r.listError}.`);
  }

  async function search() {
    if (!(await ensure())) return;
    const instruments = INSTRUMENTS.filter((i) => $(`cat-${i}`).checked);
    results = searchCatalog(songs, { query: $("cat-q").value, instruments, includeGone: $("cat-old").checked });
    page = 0;
    show();
  }

  $("cat-search").addEventListener("click", search);
  $("cat-q").addEventListener("change", search);
  for (const id of ["cat-guitar", "cat-drums", "cat-mic", "cat-old"]) $(id).addEventListener("change", search);
  $("cat-prev").addEventListener("click", () => { page--; show(); });
  $("cat-next").addEventListener("click", () => { page++; show(); });
  $("cat-prev").disabled = true; $("cat-next").disabled = true;
  return { search, ensure, get results() { return results; } };
}
