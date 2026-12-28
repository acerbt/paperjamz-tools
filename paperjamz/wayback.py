"""Find and pull the last good capture of the old song catalog from the Wayback Machine.

The old app got its song list from ``api.paperjamzpro.com/<lang>/songs/all``; the server is gone, but the archive holds hundreds of
captures of that request, and most are junk (error pages).  This asks the archive's index for the captures, picks the ones that could
be real, fetches each in raw form (``.../web/<timestamp>id_/<address>`` returns the original bytes, with no banner and no rewritten
links), tests whether it reads as a catalog (``catalog.parse``), and keeps the newest one that does.

The index is asked one year at a time, with a limit, because one wide query is what times out.  A year that does not answer after
retries is noted and skipped, not fatal.  Requests are spaced out and every request is a plain GET of a public page.

Which captures are tried: those labelled JSON or JavaScript, plus any whose recorded size is large enough to hold a catalog; newest
first.  If none of those is good, the remaining ones are tried, largest first, up to ``max_fetch`` in all.  What was tried, and why
each was rejected or kept, goes into ``captures_<lang>.json`` beside the saved file.

Tested against a local fake archive only; NOT run against the real archive (no access from where this was written).
"""
import datetime
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from . import catalog

BASE = "https://web.archive.org"
API_HOST = "api.paperjamzpro.com"
UA = "paperjamz-tools (personal archiving)"


class WaybackError(Exception):
    pass


def _get(url, timeout, tries=5, waits=(5, 15, 45, 90), sleep=time.sleep, log=print):
    """GET with retries for timeouts, 429 and 5xx.  A 400/403/404 is final.  -> bytes."""
    last = "no answer"
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = "HTTP %d" % e.code
            if e.code in (400, 403, 404):
                break
        except (urllib.error.URLError, OSError) as e:
            last = str(getattr(e, "reason", e))
        if i + 1 < tries:
            w = waits[min(i, len(waits) - 1)]
            log("  %s; trying again in %d s" % (last, w))
            sleep(w)
    raise WaybackError(last)


def cdx(address, base=BASE, match="prefix", year=None, status="200", limit=500, timeout=60, **kw):
    """Captures of an address from the archive's index.  -> list of dicts (timestamp, original, statuscode, mimetype, length)."""
    q = [("url", address), ("matchType", match), ("output", "json"),
         ("fl", "timestamp,original,statuscode,mimetype,length,digest"), ("limit", str(limit))]
    if status:
        q.append(("filter", "statuscode:" + status))
    if year:
        q += [("from", str(year)), ("to", str(year))]
    body = _get(base + "/cdx/search/cdx?" + urllib.parse.urlencode(q), timeout, **kw).decode("utf-8", "replace").strip()
    if not body:
        return []
    try:
        rows = json.loads(body)
    except ValueError:
        raise WaybackError("the index answered with something other than data (a notice or error page?)")
    if not rows:
        return []
    return [dict(zip(rows[0], r)) for r in rows[1:]]


def _write_json(path, obj):
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def list_captures(address, years, base=BASE, log=print, sleep=time.sleep, pause=1.0, cache_path=None, refresh=False, **kw):
    """Ask the index year by year.  Each answered year is saved to cache_path at once, so a rerun does not ask again (the current
    year is never saved: it can still grow).  -> (captures, years that failed)."""
    cache = {} if (refresh or not cache_path) else _read_json(cache_path)
    this_year = datetime.date.today().year
    caps, failed, seen = [], [], set()
    for y in years:
        if str(y) in cache:
            got = cache[str(y)]
            log("%s: %d captures (saved answer from an earlier run)" % (y, len(got)))
        else:
            try:
                got = cdx(address, base=base, year=y, sleep=sleep, log=log, **kw)
            except WaybackError as e:
                log("%s: the index did not answer (%s); skipped, a rerun will try it again" % (y, e))
                failed.append(y)
                continue
            if cache_path and y != this_year:
                cache[str(y)] = got
                _write_json(cache_path, cache)
            log("%s: %d captures" % (y, len(got)))
            sleep(pause)
        new = [c for c in got if (c["timestamp"], c["original"]) not in seen]
        seen.update((c["timestamp"], c["original"]) for c in new)
        caps += new
    return caps, failed


def _length(c):
    n = str(c.get("length", ""))
    return int(n) if n.isdigit() else 0


def _jsonish(c):
    m = (c.get("mimetype") or "").lower()
    return "json" in m or "javascript" in m


def order(caps, min_length=20000):
    """Plausible captures newest first, then the rest largest first."""
    likely = [c for c in caps if _jsonish(c) or _length(c) >= min_length]
    rest = [c for c in caps if c not in likely]
    likely.sort(key=lambda c: c["timestamp"], reverse=True)
    rest.sort(key=lambda c: (_length(c), c["timestamp"]), reverse=True)
    return likely, rest


def raw_url(c, base=BASE):
    return "%s/web/%sid_/%s" % (base, c["timestamp"], c["original"])


def test_capture(c, base=BASE, timeout=120, **kw):
    """Fetch one capture raw and see whether it reads as a catalog.  -> (ok, detail, text)."""
    try:
        text = _get(raw_url(c, base), timeout, **kw).decode("utf-8", "replace")
    except WaybackError as e:
        return False, "could not fetch (%s)" % e, ""
    try:
        sl = catalog.songs(catalog.parse(text))
    except catalog.CatalogError as e:
        return False, str(e)[:120], text
    if not sl:
        return False, "a catalog with no songs", text
    return True, "%d songs" % len(sl), text


def find_catalog(out, langs=("en",), years=None, base=BASE, keep_all=False, max_fetch=40, min_length=20000,
                 log=print, sleep=time.sleep, pause=1.0, tries=5, refresh=False):
    """List, test and save.  Answers are kept in ``out`` so a rerun carries on instead of starting again (refresh=True ignores them).
    -> dict(lang -> dict(saved=[paths], tried=[records], failed_years=[...], best=record or None))."""
    years = list(years) if years else list(range(2011, datetime.date.today().year + 1))
    os.makedirs(out, exist_ok=True)
    result = {}
    for lang in langs:
        address = "%s/%s/songs/all" % (API_HOST, lang)
        log("== %s: asking the archive's index for captures of %s" % (lang, address))
        report_path = os.path.join(out, "captures_%s.json" % lang)
        prev = {} if refresh else {t["timestamp"]: t for t in _read_json(report_path).get("tried", [])}
        caps, failed = list_captures(address, years, base=base, log=log, sleep=sleep, pause=pause, tries=tries,
                                     cache_path=os.path.join(out, "cdx_cache_%s.json" % lang), refresh=refresh)
        likely, rest = order(caps, min_length)
        log("%d captures; %d look plausible" % (len(caps), len(likely)))
        tried, saved, best, digests, fetched = [], [], None, set(), 0
        try:
            for i, c in enumerate(likely + rest):
                if best and (i >= len(likely) or not keep_all):
                    break          # newest-first: once a good one is found nothing newer is left; the rest are only a fallback
                old = prev.get(c["timestamp"])
                if old and ((old["ok"] and os.path.exists(old.get("saved") or "")) or
                            (not old["ok"] and not old["detail"].startswith("could not fetch"))):
                    rec = dict(old, reused=True)       # settled in an earlier run: not fetched again
                    tried.append(rec)
                    log("  %s  %s  %s (from an earlier run)" % (c["timestamp"], "GOOD" if rec["ok"] else "no  ", rec["detail"]))
                    if rec["ok"]:
                        saved.append(rec["saved"])
                        best = best or rec
                    continue
                if fetched >= max_fetch:
                    log("reached --max-fetch (%d); run it again to go on" % max_fetch)
                    break
                ok, detail, text = test_capture(c, base=base, tries=tries, sleep=sleep, log=log)
                fetched += 1
                rec = dict(timestamp=c["timestamp"], original=c.get("original"), digest=c.get("digest"), statuscode=c.get("statuscode"),
                           mimetype=c.get("mimetype"), length=_length(c), ok=ok, detail=detail)
                tried.append(rec)
                log("  %s  %s  %s" % (c["timestamp"], "GOOD" if ok else "no  ", detail))
                if ok:
                    d = hashlib.sha256(text.encode("utf-8")).hexdigest()
                    if d not in digests:
                        digests.add(d)
                        path = os.path.join(out, "songs_all_%s_%s.txt" % (lang, c["timestamp"]))
                        with open(path, "w", encoding="utf-8", newline="") as f:
                            f.write(text)
                        saved.append(path)
                        rec["saved"] = path
                    best = best or rec
                _write_json(report_path, dict(address=address, listed=len(caps), failed_years=failed, tried=tried))
                sleep(pause)
        finally:
            _write_json(report_path, dict(address=address, listed=len(caps), failed_years=failed, tried=tried))
        result[lang] = dict(saved=saved, tried=tried, failed_years=failed, best=best)
    return result
