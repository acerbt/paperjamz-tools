// The "Song catalog" section: search, filter and browse the catalog. Metadata only; nothing is downloaded from here yet.
import { parseCatalog, searchCatalog, describeSong, pageOf, INSTRUMENTS } from "../core/catalog.js";

export function initCatalog({ $, load = async () => (await fetch("catalog.json")).json() }) {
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
    for (const s of p.items) { const li = document.createElement("li"); li.textContent = describeSong(s); ul.append(li); }
    $("cat-status").textContent = p.total
      ? `Showing ${p.from} to ${p.to} of ${p.total} song${p.total === 1 ? "" : "s"}. Page ${p.page + 1} of ${p.pages}.`
      : "No songs match. Try fewer words, or turn off an instrument filter.";
    $("cat-prev").disabled = p.page <= 0;
    $("cat-next").disabled = p.page >= p.pages - 1;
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
