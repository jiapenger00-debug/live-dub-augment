"""Keep the YouTube cookies file fresh from the dedicated Chrome profile that is signed in.

A background thread starts the profile's Chrome (DevTools port) when it is not running and copies its
YouTube/Google cookies into the cookies file every few minutes. A sync that finds no sign-in cookie (the
profile logged out) is discarded, so a working file is never overwritten with a logged-out one.
"""
import asyncio
import json
import os
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from . import settings

INTERVAL = 300
LOGIN_COOKIES = ("__Secure-1PSID", "SID", "LOGIN_INFO")


def _chrome_exe() -> str | None:
    paths = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
             r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe")]
    return next((p for p in paths if Path(p).is_file()), None)


def _port_up(port: int) -> bool:
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2).read()
        return True
    except Exception:
        return False


def _cdp(port: int, method: str, params: dict | None = None):
    targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=3))
    page = next((t for t in targets if t.get("type") == "page"), None)
    if page is None:
        raise RuntimeError("no DevTools page target")
    import websockets

    async def go():
        async with websockets.connect(page["webSocketDebuggerUrl"], max_size=128 * 1024 * 1024) as ws:
            await ws.send(json.dumps({"id": 1, "method": method, "params": params or {}}))
            while True:
                msg = json.loads(await ws.recv())
                if msg.get("id") == 1:
                    return msg.get("result", {})

    return asyncio.run(go())


def _keep_alive(port: int):
    """Reload the YouTube page so the browser itself refreshes its sign-in cookies."""
    _cdp(port, "Page.navigate", {"url": "https://www.youtube.com/"})


def netscape(cookies: list[dict]) -> str:
    """The cookies as a Netscape cookies.txt (the format yt-dlp reads)."""
    lines = ["# Netscape HTTP Cookie File", "# exported from the dedicated Chrome profile by livedub", ""]
    for c in cookies:
        dom = c["domain"]
        tail = "TRUE" if dom.startswith(".") else "FALSE"
        secure = "TRUE" if c.get("secure") else "FALSE"
        exp = int(c.get("expires") or 0)
        if exp < 0:
            exp = 0
        prefix = "#HttpOnly_" if c.get("httpOnly") else ""
        lines.append(f"{prefix}{dom}\t{tail}\t/\t{secure}\t{exp}\t{c['name']}\t{c.get('value', '')}")
    return "\n".join(lines) + "\n"


def sync_once() -> bool:
    """Copy the Chrome profile's cookies into the cookies file; True when the file changed."""
    yt = settings.get().get("youtube") or {}
    out, port = yt.get("cookies") or "", int(yt.get("cdp_port") or 0)
    if not out or not port:
        return False
    res = _cdp(port, "Network.getAllCookies")
    cookies = [c for c in res.get("cookies", []) if "youtube" in c["domain"] or "google" in c["domain"]]
    if not {c["name"] for c in cookies} & set(LOGIN_COOKIES):
        return False                      # logged out: never replace a working file
    p = settings.path(out)
    text = netscape(cookies)
    if p.is_file() and p.read_text(encoding="utf-8") == text:
        return False
    tmp = p.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(p)
    print(f"[{time.strftime('%H:%M:%S')}] YouTube cookies 已从 Chrome 配置刷新", flush=True)
    return True


def _ensure_chrome() -> bool:
    """Start the dedicated Chrome profile when its DevTools port is not answering; True when it was started."""
    yt = settings.get().get("youtube") or {}
    port, profile = int(yt.get("cdp_port") or 0), yt.get("chrome_profile") or ""
    if not port or not profile:
        return False
    if _port_up(port):
        return False
    exe = _chrome_exe()
    if not exe:
        return False
    subprocess.Popen([exe, f"--remote-debugging-port={port}", f"--user-data-dir={profile}", "--no-first-run",
                      "--no-default-browser-check", "--start-minimized", "https://www.youtube.com/"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def _is_youtube(src: str):
    host = (urllib.parse.urlparse(src).hostname or "").lower()
    return host == "youtu.be" or host == "youtube.com" or host.endswith(".youtube.com")


def ensure(src: str) -> bool:
    """Sync cookies before a session with a YouTube link starts; start the dedicated Chrome (minimized) if needed.
    Starting the backend does NOT start Chrome: only an actual YouTube session does."""
    yt = settings.get().get("youtube") or {}
    port, profile = int(yt.get("cdp_port") or 0), yt.get("chrome_profile") or ""
    if not port or not profile or not _is_youtube(src):
        return False
    try:
        started = _ensure_chrome()
        for attempt in range(10 if started else 1):
            try:
                sync_once()
                return True
            except Exception:
                if attempt == 9:
                    return False
                time.sleep(2)          # Chrome takes a few seconds to open its DevTools port
    except Exception:
        return False
    return False


def keeper():
    while True:
        try:
            port = int((settings.get().get("youtube") or {}).get("cdp_port") or 0)
            if port and _port_up(port):        # only while the dedicated Chrome is open; never start it here
                try:
                    sync_once()
                except Exception:
                    pass
                try:
                    _keep_alive(port)          # reload YouTube so the browser itself refreshes the sign-in cookies
                except Exception:
                    pass
        except Exception:
            pass
        time.sleep(INTERVAL)


def start():
    threading.Thread(target=keeper, daemon=True).start()
