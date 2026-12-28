import pytest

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


def test_cookie_sync_launches_chrome_only_for_a_youtube_link(tmp_path, monkeypatch):
    yt = {"youtube": {"cookies": str(tmp_path / "c.txt"), "cdp_port": 9222, "chrome_profile": "p"}}
    monkeypatch.setattr(settings, "get", lambda: yt)
    calls = []
    monkeypatch.setattr(youtube_auth, "_ensure_chrome", lambda: calls.append("chrome") or False)
    monkeypatch.setattr(youtube_auth, "sync_once", lambda: calls.append("sync") or True)
    assert youtube_auth.ensure("https://www.youtube.com/watch?v=x") is True
    assert calls == ["chrome", "sync"]
    calls.clear()
    assert youtube_auth.ensure("https://www.twitch.tv/foo") is False
    assert calls == []          # another site never starts Chrome


def test_the_background_keeper_does_not_start_chrome(monkeypatch):
    monkeypatch.setattr(settings, "get", lambda: {"youtube": {"cookies": "x", "cdp_port": 9222}})
    monkeypatch.setattr(youtube_auth, "_port_up", lambda port: False)
    monkeypatch.setattr(youtube_auth, "_ensure_chrome",
                        lambda: (_ for _ in ()).throw(AssertionError("must not start Chrome")))

    def stop(_):
        raise StopIteration

    monkeypatch.setattr(youtube_auth.time, "sleep", stop)
    with pytest.raises(StopIteration):
        youtube_auth.keeper()
