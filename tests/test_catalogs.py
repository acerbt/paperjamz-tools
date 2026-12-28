import json, os, pytest
from paperjamz import catalogs as k

def song(i, **kw):
    s = {"id": "id-%d" % i, "verify": "a381ef2d-0b2d-474c-a480-6e31fa81516%d" % i, "title": "Song %d" % i, "artist": "Artist",
         "duration": "1000", "duration_human": "0:01", "duration_human_full": "0:01.000", "explicit": "0", "lang": "en",
         "data_link": "http://cdn.paperjamzpro.com/songs/a381ef2d_0b2d_474c_a480_6e31fa81516%d_20110831_001254z.zip" % i,
         "lyrics_link": None, "itunes_link": None, "amazon_link": None, "works_guitar": "1", "works_drums": "1", "works_mic": "1",
         "created": "2011-01-01 00:00:00", "modified": "2011-01-01 00:00:00"}
    s.update(kw); return s

def cap(songs, cb="jsonp1", now=1, status="ok", count=None, tail=""):
    return ("%s(%s)%s" % (cb, json.dumps({"status": status, "now": now, "results": [{"Song": s} for s in songs],
                                         "count": len(songs) if count is None else count}), tail)).encode()

def put(tmp, ts, data, lang="en"):
    p = tmp / "in"; p.mkdir(exist_ok=True)
    f = p / ("songs_all_%s_%s.txt" % (lang, ts)); f.write_bytes(data); return str(f)

def test_classify_every_status():
    assert k.classify(cap([song(1)]))["status"] == "ok"
    assert k.classify(cap([]))["status"] == "ok_empty"
    assert k.classify(cap([song(1)], status="error"))["status"] == "error_response"
    assert k.classify(b"<html>Not Found</html>")["status"] == "not_catalog"
    assert k.classify(b"")["status"] == "not_catalog"
    assert k.classify(cap([song(1)])[:200])["status"] == "partial"
    assert k.classify(b'jsonp1({"status": "ok", "results": [')["status"] == "partial"
    assert k.classify(b'{"foo": 1}')["status"] == "not_catalog"

def test_warnings_for_odd_but_readable_captures():
    c = k.classify(cap([song(1)], count=5, tail="\nPretty-print\n"))
    assert c["status"] == "ok" and any("count says" in w for w in c["warnings"]) and any("after the closing" in w for w in c["warnings"])
    c = k.classify(cap([dict(song(1), brand_new="x")]))
    assert any("not seen before" in w for w in c["warnings"])
    c = k.classify(cap([song(1, itunes_link="https://web.archive.org/web/2014/http://x")]))
    assert any("not a raw capture" in w for w in c["warnings"])

def test_ingest_is_byte_exact_idempotent_and_refuses_silent_replacement(tmp_path):
    raw = cap([song(1)])
    f = put(tmp_path, "20130602221922", raw)
    k.ingest(str(tmp_path), [f], log=lambda m: None)
    stored = (tmp_path / "catalogs/raw/2013/20130602221922-en.jsonp").read_bytes()
    assert stored == raw
    k.ingest(str(tmp_path), [f], log=lambda m: None)                          # same bytes: nothing changes
    assert len(k.load_sources(str(tmp_path))["snapshots"]) == 1
    f2 = put(tmp_path, "20130602221922", cap([song(1), song(2)]))
    with pytest.raises(k.CatalogsError):
        k.ingest(str(tmp_path), [f2], log=lambda m: None)
    k.ingest(str(tmp_path), [f2], replace=True, log=lambda m: None)
    assert k.load_sources(str(tmp_path))["snapshots"][0]["songs"] == 2

def test_name_without_timestamp_needs_flags(tmp_path):
    p = tmp_path / "whatever.txt"; p.write_bytes(cap([song(1)]))
    with pytest.raises(k.CatalogsError):
        k.ingest(str(tmp_path), [str(p)], log=lambda m: None)
    k.ingest(str(tmp_path), [str(p)], lang="en", timestamp="20140101000000", log=lambda m: None)

def build_repo(tmp):
    r = str(tmp)
    a = cap([song(1), song(2), song(3)], now=10)
    b = cap([song(1), song(2, title="Song 2 renamed"), song(4)], now=20)
    for ts, d in (("20130101000000", a), ("20140101000000", b)):
        k.ingest(r, [put(tmp, ts, d)], log=lambda m: None)
    return r

def test_merge_reports_differences_and_keeps_removed_songs(tmp_path):
    r = build_repo(tmp_path)
    k.build(r, log=lambda m: None)
    m = json.load(open(tmp_path / "catalogs/merged/certified-compatible-songs.json", encoding="utf-8"))
    by = {s["id"]: s for s in m["songs"]}
    assert m["song_count"] == 4 and set(by) == {"id-1", "id-2", "id-3", "id-4"}
    assert by["id-3"]["in_latest"] is False and by["id-3"]["last_seen"] == "en-20130101000000"      # removed later: kept, flagged
    assert by["id-4"]["first_seen"] == "en-20140101000000"
    assert by["id-2"]["record"]["title"] == "Song 2 renamed"                                          # latest record verbatim
    assert [v["value"] for v in by["id-2"]["variants"]["title"]] == ["Song 2", "Song 2 renamed"]
    assert "variants" not in by["id-1"]
    c = json.load(open(tmp_path / "catalogs/merged/conflicts.json", encoding="utf-8"))
    assert [(x["kind"], x["id"], x["field"]) for x in c["conflicts"]] == [("field_differs_between_captures", "id-2", "title")]

def test_failed_or_junk_captures_never_count_as_an_empty_catalog(tmp_path):
    r = build_repo(tmp_path)
    k.ingest(r, [put(tmp_path, "20150101000000", b"<html>503</html>")], log=lambda m: None)
    k.ingest(r, [put(tmp_path, "20150202000000", cap([]))], log=lambda m: None)                       # a real empty answer: recorded, not merged
    k.record_failure(r, "en", "20150303000000", "HTTP 503")
    k.build(r, log=lambda m: None)
    m = json.load(open(tmp_path / "catalogs/merged/certified-compatible-songs.json", encoding="utf-8"))
    assert m["song_count"] == 4 and all(s["in_latest"] == (s["id"] != "id-3") for s in m["songs"])    # id-3 absent only because of the 2014 capture
    c = json.load(open(tmp_path / "catalogs/merged/conflicts.json", encoding="utf-8"))
    assert {n["status"] for n in c["not_used"]} == {"not_catalog", "ok_empty", "fetch_failed"}

def test_build_needs_at_least_one_good_capture(tmp_path):
    k.ingest(str(tmp_path), [put(tmp_path, "20150101000000", b"<html></html>")], log=lambda m: None)
    with pytest.raises(k.CatalogsError):
        k.build(str(tmp_path), log=lambda m: None)

def test_build_is_repeatable_and_verify_catches_changes(tmp_path):
    r = build_repo(tmp_path); k.build(r, log=lambda m: None)
    first = {p: open(p, "rb").read() for p in k.outputs(r)}
    k.build(r, log=lambda m: None)
    assert {p: open(p, "rb").read() for p in first} == first
    assert k.verify(r) == []
    (tmp_path / "catalogs/merged/certified-compatible-songs.json").write_bytes(b"{}")
    assert any("differs" in p for p in k.verify(r))
    k.build(r, log=lambda m: None)
    (tmp_path / "catalogs/raw/2013/20130101000000-en.jsonp").write_bytes(b"x")
    with pytest.raises(k.CatalogsError):
        k.outputs(r)

def test_chart_zip_flags_and_probes(tmp_path):
    a = cap([song(1), song(2, data_link="http://cdn.paperjamzpro.com/songs/4e38646c-c188-40d2-8561-2ee1d10fe8b5.zip"),
             song(3, verify="00000000-0000-0000-0000-000000000000"), song(5, data_link=song(1)["data_link"])])
    r = str(tmp_path); k.ingest(r, [put(tmp_path, "20140101000000", a)], log=lambda m: None)
    os.makedirs(tmp_path / "catalogs/probes")
    url = "http://wowwee.pjp.assets.s3.amazonaws.com/songs/" + song(1)["data_link"].rsplit("/", 1)[1]
    (tmp_path / "catalogs/probes/p.jsonl").write_text(json.dumps(dict(url=url, status=200, length=99, checked="2026-12-28T00:00:00Z")) + "\n")
    k.build(r, log=lambda m: None)
    z = {x["id"]: x for x in json.load(open(tmp_path / "catalogs/chart-zips.json", encoding="utf-8"))["zips"]}
    assert z["id-1"]["stem_matches_verify"] is True and z["id-1"]["probe"]["status"] == 200
    assert "file_name_shared_with_other_songs" in z["id-1"]["flags"] and "file_name_shared_with_other_songs" in z["id-5"]["flags"]
    assert z["id-2"]["flags"] == ["unusual_file_name"] and z["id-2"]["probe"] is None
    assert "name_stem_differs_from_verify" in z["id-3"]["flags"]
    assert z["id-2"]["sha256"] is None

def test_retail_links_made_readable_without_losing_the_original():
    w = ("http://target.georiot.com/Proxy.ashx?grid=411&GR_URL=http%3A%2F%2Fitunes.apple.com%2Fus%2Falbum%2Fwhite-nerdy-parody-of-ridin"
         "%2Fid309731664%3Fi%3D309732001&MATCH=PERFECT")
    u = k.unwrap_retail(w)
    assert u["url"] == "https://itunes.apple.com/us/album/white-nerdy-parody-of-ridin/id309731664?i=309732001"
    assert (u["album_id"], u["track_id"]) == ("309731664", "309732001")
    assert u["affiliate"] == {"service": "georiot", "grid": "411", "match": "PERFECT"} and u["store"] == "apple" and u["storefront"] == "us"
    assert k.unwrap_retail(None)["url"] is None and k.unwrap_retail("http://example.com/x")["store"] is None
    plain = k.unwrap_retail("http://itunes.apple.com/us/album/x/id5?i=6")
    assert plain["url"] == "https://itunes.apple.com/us/album/x/id5?i=6" and plain["affiliate"] is None

def test_retail_file_keeps_originals_and_builds_qobuz_search(tmp_path):
    r = str(tmp_path); k.ingest(r, [put(tmp_path, "20140101000000", cap([song(1, title="A & B", itunes_link="http://example.com/x")]))], log=lambda m: None)
    k.build(r, log=lambda m: None)
    row = json.load(open(tmp_path / "catalogs/derived/retail-links.json", encoding="utf-8"))["links"][0]
    assert row["itunes_original"] == "http://example.com/x" and row["itunes_url"] is None and row["notes"] and row["amazon_url"] is None
    assert row["qobuz_search_url"].startswith("https://www.qobuz.com/") and "A+%26+B" in row["qobuz_search_url"]


def test_an_amazon_link_in_the_itunes_field_is_recognised_and_flagged():
    w = ("http://target.georiot.com/Proxy.ashx?grid=411&GR_URL=https%3A%2F%2Fwww.amazon.com%2Fgp%2Fdmusic%2Forder%2Fhandle-buy-box.html"
         "%2Fref%3Dsr_bb_tr_0%3FisTrack%3D1%26asin.0%3DB0011Z3CQ2%26session-id%3D177-1&MATCH=PERFECT")
    u = k.unwrap_retail(w)
    assert u["store"] == "amazon" and u["asin"] == "B0011Z3CQ2" and u["url"] is None
    assert k.unwrap_retail("http://itunes.apple.com/jp/album/id1?i=2")["storefront"] == "jp"
    m = dict(songs=[dict(id="x", record=dict(title="T", artist="A", itunes_link=w, amazon_link=None))])
    row = k.build_retail(m)["links"][0]
    assert row["amazon_url"] == "https://www.amazon.com/dp/B0011Z3CQ2" and row["itunes_url"] is None
    assert row["notes"] == ["the itunes_link field holds an Amazon link"]


def test_origins_from_a_fetch_report_fill_gaps_without_overwriting(tmp_path):
    r = str(tmp_path); f = put(tmp_path, "20140101000000", cap([song(1)]))
    k.ingest(r, [f], log=lambda m: None)
    assert k.load_sources(r)["snapshots"][0]["original_url"] is None
    rep = tmp_path / "captures_en.json"
    rep.write_text(json.dumps(dict(tried=[dict(timestamp="20140101000000", original="http://api.paperjamzpro.com/en/songs/all?callback=x",
                                               digest="ABC123", statuscode="200", mimetype="application/json"),
                                          dict(timestamp="20150101000000", original=None)])))
    o = k.read_origins(str(rep))
    assert set(o) == {"20140101000000"}
    k.ingest(r, [f], origins=o, log=lambda m: None)
    s = k.load_sources(r)["snapshots"][0]
    assert s["original_url"].endswith("callback=x") and s["archive_digest"] == "ABC123" and s["archive_mimetype"] == "application/json"
    k.ingest(r, [f], origins=dict(o, **{"20140101000000": dict(original_url="http://other")}), log=lambda m: None)
    assert k.load_sources(r)["snapshots"][0]["original_url"].endswith("callback=x")                  # a recorded origin is never overwritten


def _repo(tmp_path):
    r = tmp_path / "repo"; r.mkdir(); return str(r)

def test_repeated_song_lists_are_recorded_but_only_the_earliest_is_kept(tmp_path):
    repo = _repo(tmp_path)
    a = put(tmp_path, "20130101000000", cap([song(1), song(2)], cb="jsonpA", now=10))
    b = put(tmp_path, "20130201000000", cap([song(1), song(2)], cb="jsonpB", now=20))          # same songs, other clock and callback
    c = put(tmp_path, "20130301000000", cap([song(1), song(2), song(3)], now=30))             # a real change
    k.ingest(repo, [c, b, a], log=lambda *_: None)                                              # any order
    src = {s["id"]: s for s in k.load_sources(repo)["snapshots"]}
    assert src["en-20130101000000"]["file"] and not src["en-20130101000000"].get("duplicate_of")
    assert src["en-20130201000000"]["file"] is None and src["en-20130201000000"]["duplicate_of"] == "en-20130101000000"
    assert src["en-20130301000000"]["file"]
    assert not os.path.exists(os.path.join(repo, "catalogs", "raw", "2013", "20130201000000-en.jsonp"))
    k.build(repo, log=lambda *_: None)
    m = json.load(open(os.path.join(repo, "catalogs", "merged", "certified-compatible-songs.json")))
    s1 = [x for x in m["songs"] if x["id"] == "id-1"][0]
    s3 = [x for x in m["songs"] if x["id"] == "id-3"][0]
    assert s1["seen_in"] == 3 and s1["first_seen"] == "en-20130101000000" and s1["last_seen"] == "en-20130301000000"   # counted although not stored
    assert s3["first_seen"] == "en-20130301000000" and s3["seen_in"] == 1
    assert k.verify(repo) == []
    text = open(os.path.join(repo, "catalogs", "redundant-captures.md")).read()
    assert "en-20130201000000" in text and "jsonpB" in text and "en-20130301000000" not in text

def test_keep_all_keeps_every_capture_and_an_earlier_one_takes_over(tmp_path):
    repo = _repo(tmp_path)
    b = put(tmp_path, "20130201000000", cap([song(1)], now=2))
    k.ingest(repo, [b], log=lambda *_: None)
    a = put(tmp_path, "20130101000000", cap([song(1)], now=1))
    k.ingest(repo, [a], log=lambda *_: None)                                                    # earlier copy arrives later
    src = {s["id"]: s for s in k.load_sources(repo)["snapshots"]}
    assert src["en-20130101000000"]["file"] and src["en-20130201000000"]["duplicate_of"] == "en-20130101000000"
    repo2 = str(tmp_path / "repo2"); os.makedirs(repo2)
    k.ingest(repo2, [a, b], keep_all=True, log=lambda *_: None)
    assert all(s["file"] for s in k.load_sources(repo2)["snapshots"])
    k.build(repo, log=lambda *_: None); assert k.verify(repo) == []

def test_a_redundant_capture_whose_keeper_file_is_lost_is_reported(tmp_path):
    repo = _repo(tmp_path)
    k.ingest(repo, [put(tmp_path, "20130101000000", cap([song(1)])), put(tmp_path, "20130201000000", cap([song(1)], now=2))], log=lambda *_: None)
    os.remove(os.path.join(repo, "catalogs", "raw", "2013", "20130101000000-en.jsonp"))
    with pytest.raises(Exception):
        k.build(repo, log=lambda *_: None)
