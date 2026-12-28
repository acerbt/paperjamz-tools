"""Look for files on the old Paper Jamz Pro download bucket by trying names (HEAD requests only, nothing is downloaded).

The old bucket answers 403 both for "no such file" and "not allowed", and it will not list its contents, so the only signal
is an exact name that answers 200.  This is therefore a *dictionary* search, not a brute force: it tries a bounded list of
names built from patterns the app itself shows, and it can only ever find a name it was told to try.  The size of each
search is printed first (``count``), nothing runs without ``--go``, and the speed is limited.

Tiers
  known  names the app's own files point at: ``app/<version>/releasenotes.html``, the Windows updater and the Mac update for
         versions 1.0 to 1.9, and the Mac and firmware feeds.
  ids    ``<prefix>/<n>.zip`` for n = 1..N, in case the server named song data by its database id (the old server was
         CakePHP, which numbers rows).  A guess; the pattern is unconfirmed.
  names  ``<prefix>/<slug>[_<instrument>].zip`` from a list of song titles YOU supply in a text file.  Also a guess.

Findings are appended to a log file (one JSON object per line) so a stopped run can resume.  Only 200s (and surprises such
as redirects) are reported.  What is found is for you to look at; nothing is saved, and the files are not part of this project.
NOT TESTED AGAINST THE LIVE BUCKET (no access from where this was written); tested against a local fake server.
"""
import itertools
import json
import os
import re
import time
import urllib.error
import urllib.request

HOST = "http://wowwee.pjp.assets.s3.amazonaws.com"
UA = "paperjamz-tools (personal archiving; HEAD only)"
INSTRUMENTS = ["guitar", "microphone", "mic", "drums", "vocal", "vocals"]
PREFIXES = ["app", "app/songs", "app/data", "app/metadata", "songs", "data", "metadata"]


def known_keys(versions=None):
    """Names the app's own files point at.  -> list of keys (no leading slash)."""
    vs = versions or ["1.%d.%d" % (m, p) for m in range(0, 10) for p in range(0, 4)]
    keys = ["app/PaperJamzProAppcast-osx.xml", "app/PaperJamzProAppcast-firmware.xml", "app/PaperJamzProAppcast-win.xml"]
    for v in vs:
        keys += ["app/%s/releasenotes.html" % v, "app/%s/PaperJamzProUpdater.exe" % v,
                 "app/%s/PaperJamzProUpdateOSX.tar.bz2" % v]
    return keys


def id_keys(count, prefixes=None, exts=("zip",)):
    for p in (prefixes or PREFIXES):
        for n in range(1, count + 1):
            for e in exts:
                yield "%s/%d.%s" % (p, n, e)


def slugs(title):
    """Several ways a title could have been turned into a file name."""
    t = re.sub(r"[’']", "", title).strip()
    words = re.findall(r"[A-Za-z0-9]+", t)
    if not words:
        return []
    lower = [w.lower() for w in words]
    out = {"_".join(lower), "-".join(lower), "".join(lower), "".join(w.capitalize() for w in words),
           "_".join(w.capitalize() for w in words), t.replace(" ", "%20")}
    return sorted(out)


def name_keys(titles, prefixes=None, instruments=None, exts=("zip",)):
    for title in titles:
        for s in slugs(title):
            for p in (prefixes or PREFIXES):
                for e in exts:
                    yield "%s/%s.%s" % (p, s, e)
                    for i in (instruments if instruments is not None else INSTRUMENTS):
                        yield "%s/%s_%s.%s" % (p, s, i, e)


def head(url, timeout=15):
    """-> (status, length or None, location or None).  Status 0 means no answer."""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(req, timeout=timeout) as r:
            n = r.headers.get("Content-Length")
            return r.status, int(n) if n and n.isdigit() else None, None
    except urllib.error.HTTPError as e:
        return e.code, None, e.headers.get("Location")
    except (urllib.error.URLError, OSError):
        return 0, None, None


def load_log(path):
    done = {}
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    o = json.loads(line)
                    done[o["key"]] = o
                except (ValueError, KeyError):
                    pass
    return done


def run(keys, host=HOST, rate=4.0, log_path=None, max_requests=None, stop_after_trouble=8, report=print,
        head_fn=head, sleep=time.sleep):
    """Try each key once (HEAD).  Returns dict(tried, found=[...], odd=[...], stopped=reason or None).
    Skips keys already in the log.  Slows down on 429/503 and stops after repeated trouble."""
    done = load_log(log_path)
    gap = 1.0 / rate if rate > 0 else 0
    tried, found, odd, trouble, stopped = 0, [], [], 0, None
    logf = open(log_path, "a", encoding="utf-8") if log_path else None
    try:
        for key in keys:
            if key in done:
                continue
            if max_requests is not None and tried >= max_requests:
                stopped = "reached --max (%d)" % max_requests
                break
            code, n, loc = head_fn("%s/%s" % (host, key))
            tried += 1
            rec = dict(key=key, status=code, length=n, location=loc)
            if logf:
                logf.write(json.dumps(rec) + "\n"); logf.flush()
            if code in (403, 404):
                trouble = 0
            elif code == 200:
                trouble = 0
                found.append(rec); report("FOUND  %s  (%s bytes)" % (key, n if n is not None else "?"))
            elif code in (301, 302, 307, 308):
                odd.append(rec); report("REDIRECT %s -> %s" % (key, loc))
            else:
                trouble += 1
                odd.append(rec)
                if code in (429, 503):
                    report("server says slow down (%s); waiting 30 s" % code)
                    sleep(30)
                elif code == 0:
                    report("no answer for %s" % key)
                else:
                    report("unexpected %s for %s" % (code, key))
                if trouble >= stop_after_trouble:
                    stopped = "%d unexpected answers in a row; stopping so as not to hammer the server" % trouble
                    break
            sleep(gap)
    finally:
        if logf:
            logf.close()
    return dict(tried=tried, found=found, odd=odd, stopped=stopped)
