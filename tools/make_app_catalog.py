"""Make app/ui/catalog.json, the compact song list the app's catalog section reads, from catalogs/merged.

Only compatibility metadata is copied: id, title, artist, length, which instruments a song was certified for, language, explicit
flag, and the chart-zip address as the old catalog gave it (nothing is downloaded by this script). Run from the repository root.
"""
import json
import pathlib

root = pathlib.Path(__file__).resolve().parents[1]
src = json.loads((root / "catalogs/merged/certified-compatible-songs.json").read_text(encoding="utf-8"))
songs = []
for s in src["songs"]:
    r = s["record"]
    songs.append({
        "id": r["id"], "title": r["title"], "artist": r["artist"], "ms": int(r.get("duration") or 0),
        "g": r.get("works_guitar") == "1", "d": r.get("works_drums") == "1", "m": r.get("works_mic") == "1",
        "lang": r.get("lang", ""), "x": r.get("explicit") == "1", "link": r.get("data_link", ""), "gone": not s.get("in_latest", True),
    })
songs.sort(key=lambda s: (s["artist"].casefold(), s["title"].casefold(), s["id"]))
out = {"format": 1, "about": "Compatibility metadata only (see catalogs/README.md). No recordings, no charts.", "count": len(songs), "songs": songs}
(root / "app/ui/catalog.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
print(len(songs), "songs written to app/ui/catalog.json")
