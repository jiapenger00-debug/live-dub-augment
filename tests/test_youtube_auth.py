from livedub import settings, youtube_auth


def test_netscape_format():
    txt = youtube_auth.netscape([{"domain": ".youtube.com", "secure": True, "expires": 12345, "name": "SID",
                                  "value": "abc", "httpOnly": True}])
    assert "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t12345\tSID\tabc" in txt


def test_logged_out_cookies_do_not_replace_the_file(tmp_path, monkeypatch):
    f = tmp_path / "cookies.txt"
    f.write_text("working", encoding="utf-8")
    monkeypatch.setattr(settings, "get", lambda: {"youtube": {"cookies": str(f), "cdp_port": 9222}})
    monkeypatch.setattr(youtube_auth, "_cdp", lambda port, method: {"cookies": [
        {"domain": ".google.com", "name": "NID", "value": "x"}]})
    assert youtube_auth.sync_once() is False
    assert f.read_text(encoding="utf-8") == "working"


def test_signed_in_cookies_are_written(tmp_path, monkeypatch):
    f = tmp_path / "cookies.txt"
    monkeypatch.setattr(settings, "get", lambda: {"youtube": {"cookies": str(f), "cdp_port": 9222}})
    monkeypatch.setattr(youtube_auth, "_cdp", lambda port, method: {"cookies": [
        {"domain": ".youtube.com", "name": "SID", "value": "v", "expires": 1}]})
    assert youtube_auth.sync_once() is True
    assert "SID\tv" in f.read_text(encoding="utf-8")
