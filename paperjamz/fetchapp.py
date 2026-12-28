"""Get the original Windows app (version 1.8.x) onto YOUR computer, to read the shipped songs and instruments from it.

Nothing downloaded here is ever part of this project or its repository; the files go to a folder you choose and are only
read.  The program looks for the update feed the old app used, follows the address inside it, checks the size the feed
promises, and prints the SHA-256 so you can compare it with a copy you already hold.  If you already have an installer,
use ``--from FILE`` and it is only hashed and unpacked.

An HTTP 403 from the old bucket means "not there or not allowed" (it cannot tell you which); only a 200 means it exists.
NOT TESTED AGAINST THE LIVE SERVERS from the machine this was written on (no access); the logic is tested against a local
fake server.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

FEEDS = ["http://wowwee.pjp.assets.s3.amazonaws.com/app/PaperJamzProAppcast-win.xml",
         "http://s3.amazonaws.com/wowwee.pjp.assets/app/PaperJamzProAppcast-win.xml"]
SPARKLE = "{http://www.andymatuschak.org/xml-namespaces/sparkle}"
UA = "paperjamz-tools (personal archiving)"


class FetchError(Exception):
    pass


def _open(url, method="GET", timeout=30):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": UA})
    return urllib.request.urlopen(req, timeout=timeout)


def status(url, timeout=20):
    """-> (http status or 0, content length or None)."""
    try:
        with _open(url, "HEAD", timeout) as r:
            n = r.headers.get("Content-Length")
            return r.status, int(n) if n and n.isdigit() else None
    except urllib.error.HTTPError as e:
        return e.code, None
    except (urllib.error.URLError, OSError):
        return 0, None


def parse_feed(xml_bytes):
    """-> [dict(version, url, length)] from a Sparkle-style feed."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        raise FetchError("the update feed is not valid XML: %s" % e)
    out = []
    for item in root.iter("item"):
        enc = item.find("enclosure")
        if enc is None:
            continue
        ln = enc.get(SPARKLE + "length") or enc.get("length")
        out.append(dict(version=enc.get(SPARKLE + "version") or "", url=enc.get("url"),
                        length=int(ln) if ln and ln.isdigit() else None))
    return out


def find_feed(feeds=None, log=print):
    for f in (feeds or FEEDS):
        code, _ = status(f)
        log("%s -> %s" % (f, code if code else "no answer"))
        if code == 200:
            with _open(f) as r:
                return f, r.read()
    raise FetchError("none of the update feed addresses answered 200 (the old servers may be gone; use --from with a copy you have)")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def download(url, dest, expect_len=None, log=print, chunk=1 << 20):
    part = dest + ".part"
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    try:
        with _open(url, timeout=60) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            while True:
                b = r.read(chunk)
                if not b:
                    break
                f.write(b)
                got += len(b)
                if total and got % (8 << 20) < chunk:
                    log("  %d of %d MB" % (got >> 20, total >> 20))
    except (urllib.error.URLError, OSError) as e:
        raise FetchError("download failed: %s" % e)
    if expect_len and os.path.getsize(part) != expect_len:
        raise FetchError("got %d bytes but the feed says %d; kept as %s, not trusted" % (os.path.getsize(part), expect_len, part))
    os.replace(part, dest)
    return dest


def unpack(archive, outdir, find_7z):
    seven = find_7z()
    if not seven:
        raise FetchError("7-Zip is needed to unpack the installer (https://www.7-zip.org/); the file itself was kept")
    os.makedirs(outdir, exist_ok=True)
    r = subprocess.run([seven, "x", "-y", "-o" + outdir, archive], capture_output=True, text=True)
    if r.returncode not in (0, 1):
        raise FetchError("7-Zip failed (%d): %s" % (r.returncode, (r.stderr or r.stdout)[-300:]))


def summarize(folder):
    """What an unpacked installer holds that matters here."""
    exe, songs, insts = None, 0, 0
    for root, _, fs in os.walk(folder):
        for f in fs:
            lo = f.lower()
            if lo == "paperjamzpro.exe":
                exe = os.path.join(root, f)
            elif lo.endswith(".pjs"):
                songs += 1
            elif lo.endswith(".pji"):
                insts += 1
    return exe, songs, insts


def fetch(out, version="1.8", local=None, extract=True, log=print):
    """-> dict(file, sha256, size, unpacked, exe, songs, instruments)"""
    from . import source
    out = os.path.abspath(out)
    if local:
        path = local
        if not os.path.isfile(path):
            raise FetchError("no such file: %s" % path)
    else:
        feed, xml = find_feed(log=log)
        items = [i for i in parse_feed(xml) if i["version"].startswith(version)]
        if not items:
            raise FetchError("the feed lists no version starting with %s" % version)
        it = items[0]
        code, size = status(it["url"])
        log("%s -> %s%s" % (it["url"], code if code else "no answer", " (%d bytes)" % size if size else ""))
        if code != 200:
            raise FetchError("the installer address did not answer 200; nothing downloaded")
        path = download(it["url"], os.path.join(out, os.path.basename(it["url"])), it["length"], log)
    res = dict(file=path, size=os.path.getsize(path), sha256=sha256_file(path), unpacked=None, exe=None, songs=0, instruments=0)
    if extract:
        res["unpacked"] = os.path.join(out, "unpacked")
        unpack(path, res["unpacked"], source.find_7z)
        res["exe"], res["songs"], res["instruments"] = summarize(res["unpacked"])
    return res
