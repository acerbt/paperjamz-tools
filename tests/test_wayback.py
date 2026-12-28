import http.server, json, threading, urllib.parse, pytest
from paperjamz import wayback as w

GOOD = lambda n: "jsonp1(" + json.dumps({"status": "ok", "results": [{"Song": {"id": str(i), "title": "t%d" % i, "data_link": "http://cdn.paperjamzpro.com/songs/%d.zip" % i}} for i in range(n)]}) + ")"
ADDR = "http://api.paperjamzpro.com/en/songs/all?callback=cb&_=1"
CAPS = {   # timestamp -> (mimetype, length, body)
    "20140612000000": ("application/json", 3000, GOOD(3)),
    "20141226000000": ("application/json", 4000, GOOD(5)),
    "20180209000000": ("text/html", 500, "<html>x</html>"),
    "20190101000000": ("text/html", 90000, "<html>Not found</html>"),
    "20200101000000": ("application/json", 60, json.dumps({"status": "error"})),
}
FAIL_YEARS = {"2013"}
HITS = []


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path); HITS.append(self.path)
        if u.path == "/cdx/search/cdx":
            q = dict(urllib.parse.parse_qsl(u.query))
            y = q.get("from")
            if y in FAIL_YEARS:
                self.send_response(503); self.end_headers(); return
            rows = [["timestamp", "original", "statuscode", "mimetype", "length"]]
            for ts, (m, ln, _) in sorted(CAPS.items()):
                if y is None or ts.startswith(y):
                    rows.append([ts, ADDR, "200", m, str(ln)])
            body = json.dumps(rows if len(rows) > 1 else []).encode()
        elif "/web/" in u.path and "id_/" in self.path:
            ts = self.path.split("/web/")[1].split("id_/")[0]
            body = CAPS[ts][2].encode()
        else:
            self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)


@pytest.fixture()
def base():
    HITS.clear()
    s = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield "http://%s:%d" % s.server_address
    s.shutdown()


def run(base, tmp_path, **kw):
    return w.find_catalog(str(tmp_path), base=base, years=range(2012, 2021), log=lambda m: None, sleep=lambda s: None, pause=0, **kw)


def test_picks_newest_good_and_skips_junk(base, tmp_path):
    r = run(base, tmp_path)["en"]
    assert r["best"]["timestamp"] == "20141226000000" and "5 songs" in r["best"]["detail"]
    assert [t["timestamp"] for t in r["tried"]] == ["20200101000000", "20190101000000", "20141226000000"]   # newest first: error json, a large error page, then the newest good one
    assert open(r["saved"][0], encoding="utf-8").read().startswith("jsonp1(")
    assert 2013 in r["failed_years"] or "2013" in [str(y) for y in r["failed_years"]]
    assert (tmp_path / "captures_en.json").exists()


def test_tiny_html_capture_is_not_fetched(base, tmp_path):
    run(base, tmp_path)
    assert not any("20180209" in h for h in HITS)


def test_keep_all_saves_every_distinct_good_one(base, tmp_path):
    r = run(base, tmp_path, keep_all=True)["en"]
    assert len(r["saved"]) == 2


def test_falls_back_to_the_rest_when_nothing_plausible_is_good(base, tmp_path, monkeypatch):
    monkeypatch.setitem(CAPS, "20140612000000", ("application/json", 3000, "<html>no</html>"))
    monkeypatch.setitem(CAPS, "20141226000000", ("application/json", 4000, "<html>no</html>"))
    r = run(base, tmp_path)["en"]
    assert r["best"] is None and any(t["timestamp"] == "20190101000000" for t in r["tried"])


def test_max_fetch_limits_requests(base, tmp_path):
    r = run(base, tmp_path, max_fetch=1)["en"]
    assert len(r["tried"]) == 1


def test_get_retries_then_gives_up():
    sleeps = []
    with pytest.raises(w.WaybackError):
        w._get("http://127.0.0.1:1/x", 1, tries=3, waits=(1, 2), sleep=sleeps.append, log=lambda m: None)
    assert sleeps == [1, 2]


def test_rerun_uses_saved_answers_and_only_retries_the_failed_year(base, tmp_path):
    first = run(base, tmp_path)["en"]
    assert first["best"]["timestamp"] == "20141226000000"
    HITS.clear()
    second = w.find_catalog(str(tmp_path), base=base, years=range(2012, 2021), log=lambda m: None, sleep=lambda s: None, pause=0, tries=2)["en"]
    assert second["best"]["timestamp"] == "20141226000000" and second["saved"] == first["saved"]
    cdx_years = {urllib.parse.parse_qs(urllib.parse.urlsplit(h).query).get("from", [""])[0] for h in HITS if "/cdx/" in h}
    assert cdx_years == {"2013"}                      # only the year that failed is asked again (2 tries)
    assert not any("/web/" in h for h in HITS)         # nothing is fetched again
    assert all(t.get("reused") for t in second["tried"])


def test_refresh_asks_everything_again(base, tmp_path):
    run(base, tmp_path)
    HITS.clear()
    w.find_catalog(str(tmp_path), base=base, years=range(2012, 2021), log=lambda m: None, sleep=lambda s: None, pause=0, tries=1, refresh=True)
    assert any("/web/" in h for h in HITS)
