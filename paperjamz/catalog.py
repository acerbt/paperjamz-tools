"""Read a saved copy of the old song catalog (the response of ``/<lang>/songs/all``) and list what it points at.

The old app loaded that address as a script, so the response is JSON wrapped in a call such as ``jQuery123_456({...})``.  This
module accepts that, or bare JSON, strips the wrapper, and lists every song with its ``data_link``.  It can rewrite the dead
``cdn.paperjamzpro.com`` host to the old S3 bucket (the same files, as the bucket is what the CDN name pointed to), test with HEAD
whether each link still answers 200, and, only when asked, save the files to a folder you choose (never inside this repository).

The record layout is what the app's own code reads: ``{"status": "ok", "now": ..., "results": [{"Song": {...}}]}`` with fields
id, title, artist, duration, data_link, lyrics_link, itunes_link, amazon_link, works_guitar/drums/mic, lang.
Not tested against a real capture (none seen yet); tested on a synthetic one shaped like the app's own mock records.
"""
import json
import os
import re
import urllib.parse

BUCKET = "wowwee.pjp.assets.s3.amazonaws.com"
DEAD_HOSTS = ("cdn.paperjamzpro.com", "www.paperjamzpro.com", "paperjamzpro.com")


class CatalogError(Exception):
    pass


def parse(text):
    """Strip a callback wrapper and return the decoded object."""
    t = text.strip().lstrip("\ufeff")
    if t[:1] == "<":
        raise CatalogError("this is an HTML page, not the raw response (a saved web page, or an error page).  Fetch it in raw form: "
                           "put id_ after the date in the web.archive.org address, or use curl.exe -L -o songs_all.txt <address>")
    if not t:
        raise CatalogError("the file is empty")
    m = re.match(r"^[A-Za-z_$][\w$.\[\]]*\s*\(", t)
    if m:                                    # callback wrapper; ignore anything after the last ) (e.g. "Pretty-print" lines)
        end = t.rfind(")")
        if end > m.end():
            t = t[m.end():end]
    try:
        return json.loads(t)
    except ValueError as e:
        raise CatalogError("not a catalog (could not read it as JSON, with or without a callback wrapper): %s" % e)


def songs(obj):
    if not isinstance(obj, dict) or obj.get("status") != "ok" or not isinstance(obj.get("results"), list):
        raise CatalogError('not a catalog: expected {"status": "ok", "results": [...]}')
    out = []
    for r in obj["results"]:
        s = r.get("Song") if isinstance(r, dict) else None
        if isinstance(s, dict):
            out.append(s)
    return out


WAYBACK = re.compile(r"^https?://web\.archive\.org/web/\d+[a-z_]*/", re.I)


def unwrap(url):
    """A saved capture has its links rewritten to go through the Wayback Machine; give back the original address."""
    return WAYBACK.sub("", url or "", count=1)


def to_bucket(url, host=BUCKET):
    """Point a link on the dead site at the bucket; links that are already elsewhere are left alone."""
    url = unwrap(url)
    p = urllib.parse.urlsplit(url)
    if p.scheme in ("http", "https") and p.netloc.lower() in DEAD_HOSTS:
        return urllib.parse.urlunsplit(("http", host, p.path, p.query, ""))
    return url


def links(song_list, host=BUCKET, field="data_link"):
    """-> [(title, artist, original link, bucket link)] for songs that have one; duplicates removed."""
    seen, out = set(), []
    for s in song_list:
        u = unwrap((s.get(field) or "").strip())
        if not u or u in seen:
            continue
        seen.add(u)
        out.append((s.get("title", ""), s.get("artist", ""), u, to_bucket(u, host)))
    return out


def summary(song_list):
    n = len(song_list)
    have = sum(1 for s in song_list if (s.get("data_link") or "").strip())
    return dict(songs=n, with_data_link=have, with_lyrics=sum(1 for s in song_list if (s.get("lyrics_link") or "").strip()),
                languages=sorted({s.get("lang", "") for s in song_list}))


def check(link_list, head, report=print, pilot=5, force=False):
    """HEAD each bucket link.  head(url) -> (status, length, location).  -> list of (title, link, status, length).
    The first ``pilot`` links are tried alone; if none answers 200 the rest are not sent (unless force), so a bucket that no
    longer serves these files is not asked about every one of them."""
    out = []
    for i, (title, artist, orig, url) in enumerate(link_list):
        code, n, _ = head(url)
        out.append((title, url, code, n))
        report("%s  %s  %s" % (code if code else "---", ("%d bytes" % n) if n is not None else "", url))
        if not force and i + 1 == pilot and not any(r[2] == 200 for r in out):
            report("none of the first %d answered 200; stopping (the bucket may not serve these any more, or uses other names).  "
                   "Use --force to test the rest anyway." % pilot)
            break
    return out


def index_rows(song_list):
    """One row per song for a plain index file: id, artist, title, guitar, drums, mic, lang, created, data_link, lyrics_link."""
    rows = [("id", "artist", "title", "guitar", "drums", "mic", "lang", "created", "data_link", "lyrics_link")]
    for s in song_list:
        rows.append((s.get("id", ""), s.get("artist", ""), s.get("title", ""), s.get("works_guitar", ""), s.get("works_drums", ""),
                     s.get("works_mic", ""), s.get("lang", ""), s.get("created", ""), unwrap(s.get("data_link") or ""),
                     unwrap(s.get("lyrics_link") or "")))
    return rows


def save_all(link_list, folder, download, report=print):
    """Save each link (that answers) into folder, named after the last part of the address.  -> list of saved paths."""
    folder = os.path.abspath(folder)
    if os.path.commonpath([folder, os.path.abspath(os.getcwd())]) == os.path.abspath(os.getcwd()) and \
            os.path.exists(os.path.join(os.getcwd(), ".git")):
        raise CatalogError("choose a folder outside the repository (files from the old servers do not belong in it)")
    saved = []
    for title, artist, orig, url in link_list:
        name = os.path.basename(urllib.parse.urlsplit(url).path) or "file"
        dest = os.path.join(folder, name)
        if os.path.exists(dest):
            report("have   %s" % name)
            continue
        try:
            download(url, dest, log=lambda m: None)
            saved.append(dest); report("saved  %s" % name)
        except Exception as e:
            report("failed %s (%s)" % (name, e))
    return saved


DIFF_FIELDS = ("title", "artist", "data_link", "lyrics_link", "works_guitar", "works_drums", "works_mic", "lang", "modified")


def diff(old, new):
    """Compare two song lists by song id.  -> dict(added=[song], removed=[song], changed=[(old, new, [field names])])."""
    o = {s.get("id"): s for s in old}
    n = {s.get("id"): s for s in new}
    changed = []
    for i in sorted(o.keys() & n.keys(), key=str):
        fields = [f for f in DIFF_FIELDS if unwrap(str(o[i].get(f) or "")) != unwrap(str(n[i].get(f) or ""))]
        if fields:
            changed.append((o[i], n[i], fields))
    return dict(added=[n[i] for i in sorted(n.keys() - o.keys(), key=str)],
                removed=[o[i] for i in sorted(o.keys() - n.keys(), key=str)], changed=changed)


def merge(song_lists):
    """Combine several catalogs, oldest first, keyed by song id; a song seen again is replaced by the later copy, but a song only an
    older catalog had is kept (its file may still exist).  -> list of songs."""
    seen = {}
    for lst in song_lists:
        for s in lst:
            seen[s.get("id") or s.get("data_link") or id(s)] = s
    return list(seen.values())
