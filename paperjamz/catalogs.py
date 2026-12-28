"""The historical song catalog store: raw captures, a manifest, a merged catalog, and what can be said about the chart zips.

Paper Jamz Pro's app asked ``api.paperjamzpro.com/<lang>/songs/all`` for its list of "certified compatible" songs.  The
server is gone; the Internet Archive kept captures.  This module keeps those captures as they were, records where each came from,
and builds from them, repeatably, a merged catalog.  The catalog is compatibility metadata (titles, artists, instrument flags,
links); it contains no recordings.

Layout (all under ``<repo>/catalogs``)
  raw/<year>/<timestamp>-<lang>.jsonp   the bytes of each capture, untouched
  redundant-captures.md                 captures recorded but whose bytes are not kept (same songs as an earlier one)
  sources.json                          one entry per capture: file, size, SHA-256, retrieval status, warnings, known origin
  merged/certified-compatible-songs.json  every song ever seen, the latest record verbatim, and every differing value
  merged/conflicts.json                 where captures disagree (reported, never resolved) and other oddities
  chart-zips.json                       per song: the zip link, its name parts, what is odd about it, any recorded probe
  derived/retail-links.json             the retail links made readable; the originals stay in the merged file
  probes/*.jsonl                        optional, written by ``catalog --check --log``: what the old bucket answered, and when

Retrieval statuses: ok (song list read), ok_empty (a valid answer with no songs), error_response (valid answer, status not ok),
not_catalog (HTML or other text), partial (starts like a catalog but does not parse), fetch_failed (nothing was received).
Only ``ok`` captures feed the merge.  A failed retrieval is a gap, never an empty catalog.

Everything built here is deterministic: the same captures give the same bytes (``verify`` checks).
"""
import hashlib
import json
import os
import re
import urllib.parse

KNOWN_FIELDS = ("id", "verify", "title", "artist", "duration", "duration_human", "duration_human_full", "explicit", "lang",
                "data_link", "lyrics_link", "itunes_link", "amazon_link", "works_guitar", "works_drums", "works_mic",
                "created", "modified")
BUCKET = "http://wowwee.pjp.assets.s3.amazonaws.com"
ENDPOINT = "http://api.paperjamzpro.com/<lang>/songs/all"
QOBUZ_SEARCH = "https://www.qobuz.com/us-en/search?q="
FILE_RE = re.compile(r"songs_all_([a-z]{2})_(\d{14})")
ZIP_RE = re.compile(r"^([0-9a-f]{8}(?:_[0-9a-f]{4}){3}_[0-9a-f]{12})_(\d{8})_(\d{6})z\.zip$")


class CatalogsError(Exception):
    pass


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


def _write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _read_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- classifying one capture

def classify(raw):
    """Decide what a saved response is.  -> dict(status, detail, warnings, songs, envelope, callback).  Never raises."""
    out = dict(status="not_catalog", detail="", warnings=[], songs=[], envelope={}, callback=None)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        out["detail"] = "not UTF-8 text"
        return out
    t = text.lstrip("\ufeff")
    if not t.strip():
        out["detail"] = "empty"
        return out
    if t.lstrip()[:1] == "<":
        out["detail"] = "an HTML page"
        return out
    body = t
    m = re.match(r"^([A-Za-z_$][\w$.]*)\(", t)
    if m:
        out["callback"] = m.group(1)
        end = t.rfind(")")
        if end <= m.end():
            out.update(status="partial", detail="the callback wrapper is never closed (cut short?)")
            return out
        if t[end + 1:].strip():
            out["warnings"].append("%d characters of text after the closing bracket" % len(t[end + 1:].strip()))
        body = t[m.end():end]
    try:
        obj = json.loads(body)
    except ValueError as e:
        looks = bool(m) or body.lstrip()[:1] in ("{", "[")
        out.update(status="partial" if looks else "not_catalog", detail="does not parse as JSON: %s" % str(e)[:80])
        return out
    if not isinstance(obj, dict) or "status" not in obj or "results" not in obj:
        out["detail"] = "JSON, but without status and results"
        return out
    out["envelope"] = {k: obj[k] for k in ("now", "count") if k in obj}
    if obj["status"] != "ok":
        out.update(status="error_response", detail="the server said status=%r" % (obj["status"],))
        return out
    if not isinstance(obj["results"], list):
        out["detail"] = "results is not a list"
        return out
    songs = []
    for r in obj["results"]:
        s = r.get("Song") if isinstance(r, dict) else None
        if isinstance(s, dict):
            songs.append(s)
        else:
            out["warnings"].append("a result without a Song record")
    if "count" in obj and obj["count"] != len(obj["results"]):
        out["warnings"].append("count says %s but results holds %d" % (obj["count"], len(obj["results"])))
    keys = {k for s in songs for k in s}
    if keys - set(KNOWN_FIELDS):
        out["warnings"].append("fields not seen before: %s" % ", ".join(sorted(keys - set(KNOWN_FIELDS))))
    short = [k for k in KNOWN_FIELDS if songs and any(k not in s for s in songs)]
    if short:
        out["warnings"].append("known fields missing from some songs: %s" % ", ".join(short))
    if "web.archive.org" in t:
        out["warnings"].append("links rewritten by the Wayback Machine: this is not a raw capture")
    ids = [s.get("id") for s in songs]
    if len(set(ids)) != len(ids):
        out["warnings"].append("the same id appears more than once in this capture")
    out["songs"] = songs
    out["status"] = "ok" if songs else "ok_empty"
    out["detail"] = "%d songs" % len(songs)
    return out


# ---------------------------------------------------------------- the store

def paths(repo):
    root = os.path.join(repo, "catalogs")
    return dict(root=root, sources=os.path.join(root, "sources.json"),
                merged=os.path.join(root, "merged", "certified-compatible-songs.json"),
                conflicts=os.path.join(root, "merged", "conflicts.json"), zips=os.path.join(root, "chart-zips.json"),
                retail=os.path.join(root, "derived", "retail-links.json"), redundant=os.path.join(root, "redundant-captures.md"), probes=os.path.join(root, "probes"))


def load_sources(repo):
    return _read_json(paths(repo)["sources"], dict(format=1, endpoint=ENDPOINT, snapshots=[], failed_retrievals=[]))


def _save_sources(repo, src):
    src["snapshots"].sort(key=lambda s: (s["archive_timestamp"], s["lang"]))
    src["failed_retrievals"].sort(key=lambda s: (s["archive_timestamp"], s["lang"]))
    _write_text(paths(repo)["sources"], dumps(src))


def read_origins(report_path):
    """captures_<lang>.json written by fetch-catalog -> {timestamp: dict(original_url, archive_digest, archive_mimetype, archive_status)}.
    Only what the report holds is returned; a missing field stays missing."""
    with open(report_path, encoding="utf-8") as f:
        data = json.load(f)
    out = {}
    for t in data.get("tried", []):
        o = {k: t.get(a) for k, a in (("original_url", "original"), ("archive_digest", "digest"), ("archive_mimetype", "mimetype"),
                                         ("archive_status", "statuscode")) if t.get(a)}
        if o:
            out[t["timestamp"]] = o
    return out


def ingest(repo, files, lang=None, timestamp=None, replace=False, origin_note=None, origins=None, log=print, keep_all=False):
    """Copy captures into catalogs/raw byte for byte and record them.  The name songs_all_<lang>_<14 digits> gives lang and time;
    otherwise pass them.  Nothing is changed in a capture; one that is not a catalog is still kept, with its status.  -> records."""
    src = load_sources(repo)
    have = {s["id"]: s for s in src["snapshots"]}
    done = []
    for fn in files:
        m = FILE_RE.search(os.path.basename(fn))
        lg, ts = (lang or (m and m.group(1))), (timestamp or (m and m.group(2)))
        if not lg or not ts or not re.fullmatch(r"\d{14}", ts):
            raise CatalogsError("%s: cannot tell the language and the archive timestamp from the name; pass --lang and --timestamp" % fn)
        with open(fn, "rb") as f:
            raw = f.read()
        sid = "%s-%s" % (lg, ts)
        digest = sha256(raw)
        if sid in have:
            if have[sid]["sha256"] == digest:
                new = {k: v for k, v in (origins or {}).get(ts, {}).items() if have[sid].get(k) in (None, "")}
                if new:
                    have[sid].update(new)
                    log("have   %s (same bytes); origin filled in: %s" % (sid, ", ".join(sorted(new))))
                else:
                    log("have   %s (same bytes)" % sid)
                continue
            if not replace:
                raise CatalogsError("%s is already recorded with different bytes; use --replace if the new file is the right one" % sid)
        c = classify(raw)
        rel = "raw/%s/%s-%s.jsonp" % (ts[:4], ts, lg)
        dest = os.path.join(paths(repo)["root"], rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(raw)
        rec = dict(id=sid, lang=lg, archive_timestamp=ts, file=rel, bytes=len(raw), sha256=digest, status=c["status"],
                   detail=c["detail"], songs=len(c["songs"]), envelope=c["envelope"], callback=c["callback"],
                   original_url=None, archive_digest=None,
                   retrieval=origin_note or "supplied as a saved raw response; not fetched by this build",
                   warnings=c["warnings"])
        rec.update((origins or {}).get(ts, {}))
        src["snapshots"] = [s for s in src["snapshots"] if s["id"] != sid] + [rec]
        have[sid] = rec
        done.append(rec)
        log("stored %s: %s (%s)" % (sid, c["status"], c["detail"]))
    _save_sources(repo, src)
    if not keep_all:
        dedupe(repo, log=log)
    return done


def _songs_digest(songs):
    return sha256(json.dumps(songs, sort_keys=True, ensure_ascii=False).encode("utf-8"))


def dedupe(repo, log=print):
    """Keep the bytes of one capture per distinct song list (the earliest).  A later capture with exactly the same songs is
    still recorded (timestamp, size, SHA-256, what differs) but its file is dropped and ``duplicate_of`` names the kept one.
    The merge counts it as seen, so first/last_seen and seen_in are unchanged.  -> number of files dropped."""
    src = load_sources(repo)
    root = paths(repo)["root"]
    for rec in src["snapshots"]:
        if rec["status"] == "ok" and not rec.get("songs_sha256") and rec.get("file"):
            with open(os.path.join(root, rec["file"]), "rb") as f:
                rec["songs_sha256"] = _songs_digest(classify(f.read())["songs"])
    groups = {}
    for rec in src["snapshots"]:
        if rec["status"] == "ok" and rec.get("songs_sha256"):
            groups.setdefault((rec["lang"], rec["songs_sha256"]), []).append(rec)
    dropped = 0
    for recs in groups.values():
        recs.sort(key=lambda r: r["archive_timestamp"])
        holders = [r for r in recs if r.get("file")]
        if not holders:
            continue
        keeper = holders[0]
        for r in recs:
            if r is keeper:
                r.pop("duplicate_of", None)
                continue
            r["duplicate_of"] = keeper["id"]
            if r.get("file"):
                try:
                    os.remove(os.path.join(root, r["file"]))
                except OSError:
                    pass
                r["file"] = None
                dropped += 1
                log("redundant %s: same songs as %s; bytes not kept (SHA-256 %s recorded)" % (r["id"], keeper["id"], r["sha256"][:12]))
    for d, _, files in os.walk(os.path.join(root, "raw"), topdown=False):
        if not os.listdir(d):
            os.rmdir(d)
    _save_sources(repo, src)
    return dropped


def record_failure(repo, lang, timestamp, reason):
    """Note a capture that could not be retrieved.  It is a gap in what we know; it contributes nothing to the merge."""
    src = load_sources(repo)
    src["failed_retrievals"] = [f for f in src["failed_retrievals"] if not (f["lang"] == lang and f["archive_timestamp"] == timestamp)]
    src["failed_retrievals"].append(dict(lang=lang, archive_timestamp=timestamp, status="fetch_failed", reason=reason))
    _save_sources(repo, src)


def _snapshots(repo, src=None):
    """-> [(record, songs)] for every capture whose status is ok.  Stored bytes are checked against the manifest.  A capture whose
    file was dropped as redundant takes the songs of the capture it duplicates."""
    src = src or load_sources(repo)
    byid = {r["id"]: r for r in src["snapshots"]}
    cache = {}

    def songs_of(rec):
        if rec["id"] not in cache:
            if not rec.get("file"):
                raise CatalogsError("%s has no stored file and no kept duplicate" % rec["id"])
            with open(os.path.join(paths(repo)["root"], rec["file"]), "rb") as f:
                raw = f.read()
            if sha256(raw) != rec["sha256"]:
                raise CatalogsError("%s: the stored bytes no longer match the recorded SHA-256" % rec["file"])
            cache[rec["id"]] = classify(raw)["songs"]
        return cache[rec["id"]]

    out = []
    for rec in src["snapshots"]:
        if rec["status"] != "ok":
            continue
        if rec.get("file"):
            out.append((rec, songs_of(rec)))
        else:
            keeper = byid.get(rec.get("duplicate_of"))
            if not keeper or not keeper.get("file"):
                raise CatalogsError("%s has no stored file and no kept duplicate" % rec["id"])
            out.append((rec, songs_of(keeper)))
    return out


def redundant_report(src):
    """Markdown listing of captures whose bytes are not kept, and why that loses nothing the merge uses."""
    by = {r["id"]: r for r in src["snapshots"]}
    red = [r for r in src["snapshots"] if r.get("duplicate_of")]
    L = ["# Captures recorded but not kept", "",
         "Each capture below returned exactly the same song list as the capture named under *Same songs as*, so its bytes are not stored. "
         "It is still recorded in `sources.json` (timestamp, size, SHA-256) and counted by the merge (`first_seen`, `last_seen`, `seen_in`). "
         "What differs from the kept capture is only the server clock (`now`) and the JSONP callback name, listed here. "
         "To get the bytes back, fetch the capture again from the Internet Archive (`fetch-catalog --keep-all`) and compare its SHA-256 with the one here.", ""]
    if not red:
        L.append("None.")
    else:
        L += ["| Capture | Archive timestamp | Bytes | SHA-256 | Same songs as | Differences from it |", "|---|---|---|---|---|---|"]
        for r in red:
            k = by[r["duplicate_of"]]
            diff = []
            if r["sha256"] == k["sha256"]:
                diff.append("none: the bytes are identical")
            else:
                if (r.get("envelope") or {}).get("now") != (k.get("envelope") or {}).get("now"):
                    diff.append("now %s vs %s" % ((r.get("envelope") or {}).get("now"), (k.get("envelope") or {}).get("now")))
                if r.get("callback") != k.get("callback"):
                    diff.append("callback %s vs %s" % (r.get("callback"), k.get("callback")))
                if r["bytes"] != k["bytes"]:
                    diff.append("size %d vs %d" % (r["bytes"], k["bytes"]))
            L.append("| %s | %s | %d | `%s` | %s | %s |" % (r["id"], r["archive_timestamp"], r["bytes"], r["sha256"], k["id"], "; ".join(diff) or "see manifest"))
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- merging

def merge(snaps):
    """snaps: [(record, songs)].  -> (merged dict, conflicts dict).  Deterministic; nothing is resolved, only reported."""
    snaps = sorted(snaps, key=lambda rs: (rs[0]["archive_timestamp"], rs[0]["lang"]))
    order = [r["id"] for r, _ in snaps]
    per = {}
    for rec, songs in snaps:
        for s in songs:
            e = per.setdefault(s.get("id"), dict(seen=[], values={}, record=None))
            e["seen"].append(rec["id"])
            e["record"] = s
            for k, v in s.items():
                e["values"].setdefault(k, {}).setdefault(json.dumps(v, sort_keys=True, ensure_ascii=False), []).append(rec["id"])
    songs_out, conflicts, notes = [], [], []
    for sid in sorted(per, key=str):
        e = per[sid]
        first, last = order.index(e["seen"][0]), order.index(e["seen"][-1])
        absent = [o for o in order[first:last + 1] if o not in e["seen"]]
        item = dict(id=sid, first_seen=e["seen"][0], last_seen=e["seen"][-1], seen_in=len(e["seen"]),
                    in_latest=(e["seen"][-1] == order[-1]))
        if absent:
            item["absent_in"] = absent
        var = {k: [dict(value=json.loads(vk), in_=ids) for vk, ids in vals.items()] for k, vals in e["values"].items() if len(vals) > 1}
        if var:
            item["variants"] = {k: [{"value": x["value"], "in": x["in_"]} for x in v] for k, v in sorted(var.items())}
            for k, v in sorted(var.items()):
                conflicts.append(dict(kind="field_differs_between_captures", id=sid, field=k,
                                      values=[{"value": x["value"], "in": x["in_"]} for x in v]))
        item["record"] = e["record"]
        songs_out.append(item)
    # relations between different songs
    by_verify, by_link, by_name = {}, {}, {}
    for it in songs_out:
        r = it["record"]
        by_verify.setdefault(r.get("verify"), []).append(it["id"])
        by_link.setdefault(r.get("data_link"), []).append(it["id"])
        by_name.setdefault((r.get("title"), r.get("artist")), []).append(it["id"])
    for k, ids in sorted(by_verify.items(), key=lambda x: str(x[0])):
        if k and len(ids) > 1:
            conflicts.append(dict(kind="same_verify_different_ids", verify=k, ids=ids))
    for k, ids in sorted(by_link.items(), key=lambda x: str(x[0])):
        if k and len(ids) > 1:
            conflicts.append(dict(kind="same_data_link_different_ids", data_link=k, ids=ids))
    for k, ids in sorted(by_name.items(), key=lambda x: str(x[0])):
        if len(ids) > 1:
            notes.append(dict(kind="same_title_and_artist", title=k[0], artist=k[1], ids=ids))
    merged = dict(format=1, kind="paperjamz-certified-compatible-songs",
                  about="Compatibility metadata from captures of the old Paper Jamz Pro song list. Contains no recordings. "
                        "See catalogs/README.md for sources, method and known gaps.",
                  captures=[dict(id=r["id"], archive_timestamp=r["archive_timestamp"], sha256=r["sha256"], songs=len(s)) for r, s in snaps],
                  song_count=len(songs_out), songs=songs_out)
    return merged, dict(format=1, conflicts=conflicts, notes=notes)


# ---------------------------------------------------------------- chart zips

def zip_info(rec, probes=None):
    link = rec.get("data_link") or ""
    p = urllib.parse.urlsplit(link)
    base = os.path.basename(p.path)
    m = ZIP_RE.match(base)
    flags = []
    info = dict(data_link=link, bucket_url=(BUCKET + p.path + ("?" + p.query if p.query else "")) if p.path else None, file_name=base)
    if m:
        stem, d, t = m.groups()
        info.update(name_stem=stem, name_date=d, name_time=t, stem_matches_verify=(stem.replace("_", "-") == rec.get("verify")))
        if not info["stem_matches_verify"]:
            flags.append("name_stem_differs_from_verify")
    else:
        flags.append("unusual_file_name")
    if p.netloc and p.netloc.lower() != "cdn.paperjamzpro.com":
        flags.append("link_not_on_the_usual_cdn_host")
    info["flags"] = flags
    pr = (probes or {}).get(info["bucket_url"])
    info["probe"] = pr
    info["sha256"] = None
    return info


def read_probes(repo):
    """probes/*.jsonl lines {url,status,length,checked}: the latest line per url wins."""
    out, d = {}, paths(repo)["probes"]
    if not os.path.isdir(d):
        return out
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".jsonl"):
            continue
        with open(os.path.join(d, fn), encoding="utf-8") as f:
            for line in f:
                try:
                    o = json.loads(line)
                    out[o["url"]] = dict(status=o["status"], length=o.get("length"), checked=o.get("checked"), file=fn)
                except (ValueError, KeyError):
                    pass
    return out


def build_zips(merged, probes):
    rows = []
    seen_name = {}
    for it in merged["songs"]:
        r = it["record"]
        z = zip_info(r, probes)
        seen_name.setdefault(z["file_name"], []).append(it["id"])
        rows.append(dict(id=it["id"], verify=r.get("verify"), title=r.get("title"), artist=r.get("artist"), **z))
    for row in rows:
        if len(seen_name[row["file_name"]]) > 1:
            row["flags"] = row["flags"] + ["file_name_shared_with_other_songs"]
    return dict(format=1,
                about="What the catalog says about each song's chart zip. 'probe' is null unless a recorded check exists; nothing here "
                      "claims a file exists without one. 'sha256' is null unless a local copy was checked. No zips are stored in the repo.",
                zips=rows)


# ---------------------------------------------------------------- readable retail links

def unwrap_retail(link):
    """A GeoRiot affiliate redirect -> the store address inside it; the store, storefront and ids are read from it.  Nothing is
    guessed: -> dict(store, url, storefront, affiliate, album_id, track_id, asin)."""
    out = dict(store=None, url=None, storefront=None, affiliate=None, album_id=None, track_id=None, asin=None)
    if not link:
        return out
    p = urllib.parse.urlsplit(link)
    if p.netloc.lower().endswith("georiot.com"):
        q = urllib.parse.parse_qs(p.query)
        out["affiliate"] = dict(service="georiot", grid=(q.get("grid") or [None])[0], match=(q.get("MATCH") or [None])[0])
        inner = (q.get("GR_URL") or [None])[0]
        if not inner:
            return out
        p = urllib.parse.urlsplit(inner)
    host = p.netloc.lower()
    if host in ("itunes.apple.com", "music.apple.com"):
        out["store"] = "apple"
        out["url"] = urllib.parse.urlunsplit(("https", host, p.path, p.query, ""))
        m = re.match(r"^/([a-z]{2})/", p.path)
        out["storefront"] = m.group(1) if m else None
        m = re.search(r"/id(\d+)", p.path)
        out["album_id"] = m.group(1) if m else None
        t = urllib.parse.parse_qs(p.query).get("i")
        out["track_id"] = t[0] if t else None
    elif host.endswith("amazon.com") or host.endswith("amazon.co.uk") or host.endswith("amazon.de"):
        out["store"] = "amazon"
        q = urllib.parse.parse_qs(p.query)
        m = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", p.path)
        out["asin"] = (q.get("asin.0") or [None])[0] or (m.group(1) if m else None)
    return out


def build_retail(merged):
    rows = []
    for it in merged["songs"]:
        r = it["record"]
        u = unwrap_retail(r.get("itunes_link"))
        a = unwrap_retail(r.get("amazon_link"))
        notes = []
        if r.get("itunes_link") and not u["store"]:
            notes.append("itunes_link is not an address that could be read")
        if u["store"] == "amazon":
            notes.append("the itunes_link field holds an Amazon link")
        if a["store"] == "apple":
            notes.append("the amazon_link field holds an Apple link")
        asin = u["asin"] or a["asin"]
        rows.append(dict(id=it["id"], title=r.get("title"), artist=r.get("artist"),
                         itunes_original=r.get("itunes_link"), amazon_original=r.get("amazon_link"),
                         itunes_store=u["store"], itunes_url=u["url"], apple_storefront=u["storefront"],
                         apple_album_id=u["album_id"], apple_track_id=u["track_id"], affiliate=u["affiliate"] or a["affiliate"],
                         amazon_asin=asin, amazon_url=("https://www.amazon.com/dp/" + asin) if asin else None,
                         qobuz_search_url=QOBUZ_SEARCH + urllib.parse.quote_plus("%s %s" % (r.get("artist") or "", r.get("title") or "")),
                         notes=notes))
    return dict(format=1,
                about="Readable forms of each song's retail links, derived from the catalog (the originals are in the merged file). "
                      "itunes_url is the address inside the affiliate redirect, with https; amazon_url is built from the ASIN in the "
                      "link. Nothing here has been checked against a live store. qobuz_search_url is a search address built from artist "
                      "and title: it does not say the song is on Qobuz, and the locale part of the address is an assumption.",
                links=rows)


# ---------------------------------------------------------------- build and verify

def outputs(repo):
    src = load_sources(repo)
    snaps = _snapshots(repo, src)
    if not snaps:
        raise CatalogsError("no capture with status ok is recorded; nothing to build from")
    merged, conflicts = merge(snaps)
    conflicts["not_used"] = ([dict(id=s["id"], status=s["status"], detail=s["detail"]) for s in src["snapshots"] if s["status"] != "ok"] +
                             [dict(id="%s-%s" % (f["lang"], f["archive_timestamp"]), status="fetch_failed", detail=f["reason"])
                              for f in src["failed_retrievals"]])
    p = paths(repo)
    return {p["merged"]: dumps(merged), p["conflicts"]: dumps(conflicts),
            p["zips"]: dumps(build_zips(merged, read_probes(repo))), p["retail"]: dumps(build_retail(merged)),
            p["redundant"]: redundant_report(src)}


def build(repo, log=print):
    out = outputs(repo)
    for path, text in out.items():
        _write_text(path, text)
        log("wrote %s" % os.path.relpath(path, repo))
    return list(out)


def verify(repo):
    """-> list of problems (empty when the stored outputs are exactly what the raw captures produce)."""
    problems = []
    try:
        want = outputs(repo)
    except CatalogsError as e:
        return [str(e)]
    for path, text in want.items():
        try:
            with open(path, "rb") as f:
                have = f.read()
        except OSError:
            problems.append("missing: %s" % os.path.relpath(path, repo))
            continue
        if have != text.encode("utf-8"):
            problems.append("differs from a rebuild: %s" % os.path.relpath(path, repo))
    return problems
