import http.server, json, threading, pytest
from paperjamz import probe as pr

HAVE = {"/app/1.8.0/releasenotes.html": 200, "/app/songs/7.zip": 200, "/app/old": 302}


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_HEAD(self):
        c = HAVE.get(self.path, 403)
        self.send_response(c)
        if c == 200:
            self.send_header("Content-Length", "123")
        if c == 302:
            self.send_header("Location", "/elsewhere")
        self.end_headers()


@pytest.fixture()
def host():
    s = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield "http://%s:%d" % s.server_address
    s.shutdown()


def test_slugs_cover_common_styles():
    s = pr.slugs("Can't Buy Me Love")
    assert "cant_buy_me_love" in s and "CantBuyMeLove" in s and "cant-buy-me-love" in s


def test_key_counts():
    assert len(list(pr.id_keys(10, ["a", "b"]))) == 20
    ks = list(pr.name_keys(["All Star"], ["x"], ["guitar"]))
    assert "x/all_star.zip" in ks and "x/all_star_guitar.zip" in ks


def test_known_keys_include_feeds_and_notes():
    k = pr.known_keys(["1.8.0"])
    assert "app/1.8.0/releasenotes.html" in k and "app/PaperJamzProAppcast-osx.xml" in k


def test_run_finds_200_reports_redirect_and_resumes(host, tmp_path):
    log = str(tmp_path / "l.jsonl")
    keys = ["app/1.8.0/releasenotes.html", "app/songs/7.zip", "app/old", "app/nothing.zip"]
    r = pr.run(keys, host=host, rate=0, log_path=log, report=lambda m: None)
    assert r["tried"] == 4 and [f["key"] for f in r["found"]] == keys[:2] and r["odd"][0]["location"] == "/elsewhere"
    again = pr.run(keys, host=host, rate=0, log_path=log, report=lambda m: None)
    assert again["tried"] == 0
    assert len(open(log).read().splitlines()) == 4


def test_stops_after_repeated_trouble_and_honours_max():
    calls = []
    fake = lambda u: (calls.append(u), (500, None, None))[1]
    r = pr.run(["k%d" % i for i in range(50)], head_fn=fake, rate=0, sleep=lambda s: None, report=lambda m: None)
    assert r["stopped"] and r["tried"] == 8
    r2 = pr.run(["k%d" % i for i in range(50)], head_fn=lambda u: (403, None, None), rate=0, max_requests=5)
    assert r2["tried"] == 5 and "max" in r2["stopped"]


def test_head_never_follows_redirects(host):
    assert pr.head(host + "/app/old")[0] == 302
