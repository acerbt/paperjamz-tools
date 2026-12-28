import json, os, pytest
from paperjamz import catalog as c

SONG = {"id": "1", "title": "Made Up", "artist": "Nobody", "data_link": "http://cdn.paperjamzpro.com/app/data/madeup.zip",
        "lyrics_link": "http://cdn.paperjamzpro.com/app/lyrics2/x.pdf", "lang": "en"}
OBJ = {"status": "ok", "now": "2012-01-01", "results": [{"Song": SONG}, {"Song": dict(SONG, id="2", data_link="")},
                                                       {"Song": dict(SONG, id="3")}]}


def test_parses_jsonp_and_bare_json():
    assert c.parse("jQuery152_1({})".replace("{}", json.dumps(OBJ)))["status"] == "ok"
    assert c.parse(json.dumps(OBJ) )["status"] == "ok"
    assert c.parse("cb(" + json.dumps(OBJ) + ");")["status"] == "ok"


def test_rejects_error_pages():
    with pytest.raises(c.CatalogError):
        c.parse("<html>Not Found</html>")
    with pytest.raises(c.CatalogError):
        c.songs({"status": "error"})


def test_links_dedupe_and_rewrite_host():
    ls = c.links(c.songs(OBJ))
    assert len(ls) == 1 and ls[0][3] == "http://wowwee.pjp.assets.s3.amazonaws.com/app/data/madeup.zip"
    assert c.to_bucket("http://example.org/a.zip") == "http://example.org/a.zip"
    assert c.summary(c.songs(OBJ))["with_data_link"] == 2


def test_check_and_save(tmp_path, monkeypatch):
    ls = c.links(c.songs(OBJ))
    res = c.check(ls, lambda u: (200, 5, None), report=lambda m: None)
    assert res[0][2] == 200
    monkeypatch.chdir(tmp_path)
    out = tmp_path.parent / "elsewhere"
    got = c.save_all(ls, str(out), lambda url, dest, log=None: (os.makedirs(os.path.dirname(dest), exist_ok=True), open(dest, "wb").write(b"x")), report=lambda m: None)
    assert got and got[0].endswith("madeup.zip")


def test_refuses_to_save_inside_a_git_repo(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    with pytest.raises(c.CatalogError):
        c.save_all(c.links(c.songs(OBJ)), str(tmp_path / "x"), lambda *a, **k: None)


def test_html_page_gets_a_helpful_error():
    with pytest.raises(c.CatalogError, match="id_"):
        c.parse("<html><body>Internet Archive</body></html>")
    with pytest.raises(c.CatalogError, match="empty"):
        c.parse("  ")


def test_wayback_wrapped_links_and_trailing_junk():
    wrapped = dict(SONG, data_link="https:\/\/web.archive.org\/web\/20141226230646\/http:\/\/cdn.paperjamzpro.com\/songs\/a_b.zip".replace("\\/", "/"))
    text = "jsonp1419635198504(" + json.dumps({"status": "ok", "results": [{"Song": wrapped}]}) + ")\nPretty-print\nPretty-print\n"
    sl = c.songs(c.parse(text))
    assert c.links(sl)[0][3] == "http://wowwee.pjp.assets.s3.amazonaws.com/songs/a_b.zip"
    assert c.unwrap("https://web.archive.org/web/20141226230646id_/http://x/y") == "http://x/y"


def test_pilot_stops_when_nothing_answers_and_force_overrides():
    ls = [("t%d" % i, "a", "u%d" % i, "http://h/%d" % i) for i in range(20)]
    calls = []
    res = c.check(ls, lambda u: (calls.append(u), (403, None, None))[1], report=lambda m: None)
    assert len(calls) == 5
    calls.clear()
    c.check(ls, lambda u: (calls.append(u), (403, None, None))[1], report=lambda m: None, force=True)
    assert len(calls) == 20
    calls.clear()
    c.check(ls, lambda u: (calls.append(u), (200 if len(calls) == 2 else 403, 1, None))[1], report=lambda m: None)
    assert len(calls) == 20


def test_index_rows_header_and_unwrapped_links():
    rows = c.index_rows([dict(SONG, data_link="https://web.archive.org/web/2014/http://cdn.paperjamzpro.com/songs/x.zip")])
    assert rows[0][0] == "id" and rows[1][8] == "http://cdn.paperjamzpro.com/songs/x.zip"


def test_diff_added_removed_changed_ignoring_wayback_wrapping():
    a = [dict(SONG, id="1"), dict(SONG, id="2", title="Old"), dict(SONG, id="3")]
    b = [dict(SONG, id="1", data_link="https://web.archive.org/web/2014/" + SONG["data_link"]), dict(SONG, id="2", title="New"),
         dict(SONG, id="4")]
    d = c.diff(a, b)
    assert [s["id"] for s in d["added"]] == ["4"] and [s["id"] for s in d["removed"]] == ["3"]
    assert [(o["id"], f) for o, n, f in d["changed"]] == [("2", ["title"])]       # id 1 differs only by the archive's wrapping


def test_merge_keeps_songs_only_an_older_catalog_had_and_prefers_the_later_copy():
    old = [dict(SONG, id="1", title="A"), dict(SONG, id="2", title="gone later")]
    new = [dict(SONG, id="1", title="A renamed"), dict(SONG, id="3")]
    m = {s["id"]: s for s in c.merge([old, new])}
    assert set(m) == {"1", "2", "3"} and m["1"]["title"] == "A renamed"
