import os
import pytest
from paperjamz import appfix, cli

PAGE = "<html><body><select id='language' class='styled'><option value=''>L</option><option value='en'>English</option></select>\n</body></html>\n"


def fake_install(tmp_path):
    for lang in ("en", "fr"):
        d = tmp_path / "html" / lang
        d.mkdir(parents=True)
        (d / "2_register.html").write_text(PAGE, encoding="utf-8")
    return str(tmp_path)


def test_patch_is_idempotent_and_reversible(tmp_path):
    inst = fake_install(tmp_path)
    assert len(appfix.register(inst, dict(language="en", year=1990), unhide=True)) == 2
    p = os.path.join(inst, "html", "en", "2_register.html")
    once = open(p).read()
    assert '"language": "en"' in once and "opacity:1" in once and once.count(appfix.BEGIN) == 1
    appfix.register(inst, dict(language="en", year=1990), unhide=True)
    assert open(p).read() == once                              # running twice changes nothing more
    appfix.register(inst, dict(language="fr"))
    assert '"fr"' in open(p).read() and "opacity:1" not in open(p).read()
    assert len(appfix.restore(inst)) == 2 and open(p).read() == PAGE and not os.path.exists(p + ".orig")


def test_bad_answers_are_refused_before_touching_anything(tmp_path):
    inst = fake_install(tmp_path)
    for bad in (dict(month=13), dict(gender="x"), dict(language="xx"), dict(country="USA"), dict(year=2020)):
        with pytest.raises(appfix.FixError):
            appfix.register(inst, bad)
    assert open(os.path.join(inst, "html", "en", "2_register.html")).read() == PAGE


def test_cli_and_missing_folder(tmp_path, capsys):
    inst = fake_install(tmp_path)
    assert cli.main(["appfix", "--install", inst, "--language", "en", "--dry-run"]) == 0
    assert open(os.path.join(inst, "html", "en", "2_register.html")).read() == PAGE
    assert cli.main(["appfix", "--install", str(tmp_path / "nope"), "--language", "en"]) == 2


def test_real_page_gets_the_block_if_data_present():
    real = os.environ.get("PJ_APP_HTML")
    if not real:
        pytest.skip("set PJ_APP_HTML to an extracted html folder")
    text = open(os.path.join(real, "en", "2_register.html"), encoding="utf-8-sig").read()
    out = appfix.patch_text(text, dict(language="en"))
    assert out.count("</body>") == 1 and appfix.BEGIN in out
