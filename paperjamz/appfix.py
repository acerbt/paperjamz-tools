"""Accessibility patches for the original Paper Jamz Pro app's pages (it shows local HTML files in an embedded browser).

The registration page draws every drop-down as a picture and makes the real <select> invisible, so a screen reader or
OCR cannot open them. `register` writes the answers you give into the page as pre-selected choices, and can make the
real drop-downs visible. Only the page files in the install folder are touched; the original is kept as 2_register.html.orig
and `restore` puts it back. Nothing is sent anywhere and no program file is changed.
"""
import os

BEGIN, END = "<!-- pjtools:begin -->", "<!-- pjtools:end -->"
FIELDS = ("gender", "country", "language", "year", "month", "day")
CANDIDATES = (r"C:\Program Files (x86)\Paper Jamz Pro", r"C:\Program Files\Paper Jamz Pro",
              r"C:\Program Files (x86)\WowWee\Paper Jamz Pro", r"C:\Program Files\WowWee\Paper Jamz Pro")


class FixError(Exception):
    pass


def find_install(path=None):
    """The folder that contains html/ (the install folder)."""
    for p in ([path] if path else list(CANDIDATES)):
        if p and os.path.isdir(os.path.join(p, "html")):
            return p
    raise FixError("could not find the Paper Jamz Pro install folder%s; pass it with --install" %
                   (" at %s" % path if path else ""))


def pages(install):
    base = os.path.join(install, "html")
    return sorted(os.path.join(base, d, "2_register.html") for d in os.listdir(base)
                  if os.path.isfile(os.path.join(base, d, "2_register.html")))


def block(values, unhide):
    import json
    css = "<style>select.styled{opacity:1 !important;filter:none !important;}</style>" if unhide else ""
    js = ("<script>(function(){var v=%s;function go(){for(var k in v){var s=document.getElementById(k);"
          "if(!s)continue;s.value=v[k];if(s.onchange){try{s.onchange();}catch(e){}}}}"
          "if(window.addEventListener){window.addEventListener('load',function(){setTimeout(go,400);},false);}})();</script>"
          % json.dumps(values, sort_keys=True))
    return "%s\n%s\n%s\n%s\n" % (BEGIN, css, js if values else "", END)


def strip(html):
    while BEGIN in html and END in html:
        a = html.index(BEGIN)
        b = html.index(END, a) + len(END)
        html = html[:a] + html[b:].lstrip("\r\n")
    return html


def patch_text(html, values, unhide=False):
    html = strip(html)
    if "</body>" not in html:
        raise FixError("no </body> in the page; not a page this tool knows")
    return html.replace("</body>", block(values, unhide) + "</body>", 1)


def check_values(values):
    if "month" in values and not 1 <= int(values["month"]) <= 12:
        raise FixError("month must be 1 to 12")
    if "day" in values and not 1 <= int(values["day"]) <= 31:
        raise FixError("day must be 1 to 31")
    if "gender" in values and values["gender"] not in ("m", "f"):
        raise FixError("gender is m or f (the page offers only those)")
    if "language" in values and values["language"] not in ("en", "es", "fr", "de", "nl", "ja", "other"):
        raise FixError("language is one of en es fr de nl ja other")
    if "country" in values and len(values["country"]) != 2:
        raise FixError("country is a two-letter code such as US or CA")
    if "year" in values and not 1900 <= int(values["year"]) <= 2011:
        raise FixError("the page offers years 1900 to 2011")


def register(install, values, unhide=False, dry_run=False):
    """-> list of files patched."""
    values = {k: str(v) for k, v in values.items() if v not in (None, "")}
    check_values(values)
    done = []
    for p in pages(install):
        text = open(p, encoding="utf-8-sig").read()
        new = patch_text(text, values, unhide)
        if dry_run:
            done.append(p)
            continue
        if not os.path.exists(p + ".orig"):
            open(p + ".orig", "w", encoding="utf-8").write(text)
        open(p, "w", encoding="utf-8").write(new)
        done.append(p)
    return done


def restore(install):
    done = []
    for p in pages(install):
        if os.path.exists(p + ".orig"):
            os.replace(p + ".orig", p)
            done.append(p)
    return done
