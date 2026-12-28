import hashlib, http.server, os, threading, pytest
from paperjamz import fetchapp as f

BODY = b"MZ" + bytes(range(256)) * 20

FEED = ('<rss version="2.0" xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle"><channel><item>'
        '<enclosure url="http://HOST/app/1.8.0/Updater.exe" sparkle:version="1.8.0" length="%d"/></item></channel></rss>')


class H(http.server.BaseHTTPRequestHandler):
    wrong_len = False

    def log_message(self, *a): pass

    def do_HEAD(self): self.do_GET(head=True)

    def do_GET(self, head=False):
        if self.path.endswith(".xml"):
            body = (FEED % (len(BODY) + (5 if H.wrong_len else 0))).replace("HOST", "%s:%d" % self.server.server_address).encode()
        elif self.path.endswith("Updater.exe"):
            body = BODY
        else:
            self.send_response(403); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
        if not head:
            self.wfile.write(body)


@pytest.fixture()
def server():
    s = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    H.wrong_len = False
    yield "127.0.0.1:%d" % s.server_address[1]
    s.shutdown()


def test_feed_parsing():
    xml = (FEED % 5).replace("HOST", "h").encode()
    assert f.parse_feed(xml) == [dict(version="1.8.0", url="http://h/app/1.8.0/Updater.exe", length=5)]
    with pytest.raises(f.FetchError):
        f.parse_feed(b"<nope")


def test_download_checks_size_and_hash(server, tmp_path, monkeypatch):
    monkeypatch.setattr(f, "FEEDS", ["http://%s/feed.xml" % server])
    res = f.fetch(str(tmp_path), extract=False, log=lambda *a: None)
    assert res["sha256"] == hashlib.sha256(BODY).hexdigest() and os.path.getsize(res["file"]) == len(BODY)
    H.wrong_len = True
    with pytest.raises(f.FetchError, match="not trusted"):
        f.fetch(str(tmp_path / "b"), extract=False, log=lambda *a: None)
    assert not os.path.exists(tmp_path / "b" / "Updater.exe")           # a wrong-size file is never accepted under its real name


def test_a_403_is_reported_not_downloaded(server, tmp_path, monkeypatch):
    monkeypatch.setattr(f, "FEEDS", ["http://%s/nothing.html" % server])
    with pytest.raises(f.FetchError, match="none of the update feed"):
        f.fetch(str(tmp_path), log=lambda *a: None)


def test_local_file_only_hashed(tmp_path):
    p = tmp_path / "x.exe"; p.write_bytes(BODY)
    res = f.fetch(str(tmp_path / "o"), local=str(p), extract=False)
    assert res["sha256"] == hashlib.sha256(BODY).hexdigest()
