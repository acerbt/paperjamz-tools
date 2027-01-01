r"""Download every chart zip in the app's catalog, for your own archive.

    python tools\download_charts.py [FOLDER] [--delay 0.3] [--limit N] [--only TEXT]

FOLDER defaults to PaperJamzCharts in the current folder. Run it again any time: files already saved and intact are
skipped, so an interrupted run resumes. Each zip is checked (a valid zip holding exactly one .pjs) before it is kept.
A manifest.csv (title, artist, file, bytes, sha256, result) is rewritten at the end. Files are fetched one at a time,
with a pause between them, from the same address the app uses (path-style S3; certificates are always checked).

Keep the output out of the repository: the chart zips are WowWee's files and are never committed."""
import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile

BASE = "https://s3.amazonaws.com/wowwee.pjp.assets/songs/"
CATALOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "ui", "catalog.json")
NAME = re.compile(r"/songs/([A-Za-z0-9_.-]+\.zip)$")


def intact(path):
    try:
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            return z.testzip() is None and len(names) == 1 and names[0].lower().endswith(".pjs")
    except (zipfile.BadZipFile, OSError):
        return False


def fetch(url, dest, tries=3):
    last = ""
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "paperjamz-tools chart archiver"})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            tmp = dest + ".part"
            with open(tmp, "wb") as f:
                f.write(data)
            if not intact(tmp):
                os.remove(tmp)
                return "not a valid chart zip"
            os.replace(tmp, dest)
            return "ok"
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return "missing on the server (HTTP %d)" % e.code
            last = "HTTP %d" % e.code
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            last = str(e)
        time.sleep(2 * (k + 1))
    return "failed: " + last


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", nargs="?", default="PaperJamzCharts")
    ap.add_argument("--delay", type=float, default=0.3, help="seconds to wait between downloads")
    ap.add_argument("--limit", type=int, default=0, help="stop after this many songs (for a trial run)")
    ap.add_argument("--only", default="", help="only songs whose title or artist contains this text")
    ap.add_argument("--base", default=BASE, help="download address prefix (for testing)")
    a = ap.parse_args()
    songs = json.load(open(CATALOG, encoding="utf-8"))["songs"]
    todo = []
    for s in songs:
        m = NAME.search(s.get("link") or "")
        if m and a.only.lower() in (s["title"] + " " + s["artist"]).lower():
            todo.append((s, m.group(1)))
    if a.limit:
        todo = todo[:a.limit]
    os.makedirs(a.folder, exist_ok=True)
    rows, counts = [], {}
    for i, (s, name) in enumerate(todo, 1):
        dest = os.path.join(a.folder, name)
        if os.path.exists(dest) and intact(dest):
            res = "already saved"
        else:
            res = fetch(a.base + name, dest)
            time.sleep(a.delay)
        size, digest = "", ""
        if os.path.exists(dest) and res in ("ok", "already saved"):
            b = open(dest, "rb").read()
            size, digest = len(b), hashlib.sha256(b).hexdigest()
        counts[res.split(":")[0].split(" (")[0]] = counts.get(res.split(":")[0].split(" (")[0], 0) + 1
        rows.append([s["id"], s["title"], s["artist"], name, size, digest, res])
        print("%d/%d  %s - %s: %s" % (i, len(todo), s["title"], s["artist"], res), flush=True)
    with open(os.path.join(a.folder, "manifest.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "title", "artist", "file", "bytes", "sha256", "result"])
        w.writerows(rows)
    print("\nDone. " + ", ".join("%d %s" % (n, k) for k, n in sorted(counts.items())) + ". Manifest: " + os.path.join(a.folder, "manifest.csv"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
