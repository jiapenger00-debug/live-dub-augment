"""Batch: translate + dub a folder of videos, one after another, each to a finished mp4 beside the others.

usage: uv run python -m livedub.batch OUT_DIR VIDEO_OR_DIR [VIDEO_OR_DIR ...]
       [--dub/--no-dub] [--model deepseek-flash] [--preset default] [--delay 10]
       [--timeout 3600] [--force]

Starts the backend (`livedub.server`, if it is not already listening). It works in two phases so that the speech
services and the renderer never compete for memory on a small machine:
  1. for every video: session/start -> wait until the subtitles are done and every dubbable sentence has a dub
     outcome -> session/stop;
  2. stop the speech services, then playout each run to <OUT_DIR>/<stem>_zh.mp4.
Finished files are skipped, so a rerun resumes where it stopped. When the video has an .srt or .vtt with the same
stem beside it, that subtitle is translated instead of transcribing the audio (the audio still gives the voices).
"""
import argparse
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from . import settings

BASE = "http://127.0.0.1:8090"          # the backend's own port is fixed (livedub/server/__main__.py)
VIDEO_EXT = (".mp4", ".mkv", ".webm", ".mov", ".m4v", ".ts")


def _get(path, timeout=20):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.load(r)


def _post(path, body):
    req = urllib.request.Request(BASE + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def _status():
    return _get("/api/status")


def _server_up() -> bool:
    try:
        _status()
        return True
    except Exception:
        return False


def _wait_server(timeout=120) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if _server_up():
            return True
        time.sleep(2)
    return False


def _read_jsonl(path: Path):
    try:
        return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    except OSError:
        return []


def _units(run: Path):
    """The final sentence events, one per pt0 (the processor writes subtitles first, the dub version later)."""
    last = {}
    for e in _read_jsonl(run / "events.jsonl"):
        last[e["pt0"]] = e
    return [last[k] for k in sorted(last)]


def _dub_records(run: Path):
    return [r for r in _read_jsonl(run / "timing.jsonl") if r.get("dub")]


def _wait_done(run: Path, dub: bool, timeout: float) -> str:
    """'' when the subtitles are done and every sentence that can be dubbed has its dub outcome, else the reason."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = _status()
        sess = st.get("session") or {}
        if sess.get("state") == "failed":
            return "session failed: " + " | ".join(str(x[-1]) for x in (sess.get("log") or [])[-2:])
        prog = (st.get("health") or {}).get("progress") or (sess.get("progress") or {})
        if prog.get("done"):
            if not dub:
                return ""
            need = sum(1 for e in _units(run) if e.get("zh") and (e["pt1"] - e["pt0"]) >= 0.8)
            if len(_dub_records(run)) >= need:
                return ""
        time.sleep(3)
    return f"timeout after {timeout:.0f}s"


def sidecar_subtitle(video: Path):
    """The .srt / .vtt beside the video with the same stem, when there is one."""
    for ext in (".srt", ".vtt"):
        p = video.with_suffix(ext)
        if p.is_file():
            return p
    return None


def prepare(video: Path, args) -> Path:
    """One video through the processing chain; returns its run directory (nothing is rendered yet)."""
    req = {"preset": args.preset, "src": str(video.resolve()), "delay": args.delay,
           "dub": args.dub, "obs": False, "mt_model": args.model}
    sub = sidecar_subtitle(video)
    if sub:
        req["subtitle"] = str(sub.resolve())
        print(f"  subtitle file: {sub.name}", flush=True)
    r = _post("/api/session/start", req)
    name = r["name"]
    run = settings.runs_dir() / name
    why = _wait_done(run, args.dub, args.timeout)
    if why:
        raise RuntimeError(why)
    ev = _units(run)
    dubs = sum(1 for e in ev if e.get("dub"))
    bad = sum(1 for r in _dub_records(run) if r["dub"] in ("failed", "skipped", "late"))
    print(f"  {len(ev)} sentences, {dubs} dubs" + (f", {bad} failed/skipped" if bad else ""), flush=True)
    _post("/api/session/stop", {})
    time.sleep(1)
    return run


def stop_services() -> None:
    """Free the speech services' memory before rendering; a new session starts them again."""
    for name in ("asr", "mt", "dub", "mediamtx"):
        try:
            _post(f"/api/services/{name}/stop", {})
        except Exception as e:
            print(f"  stop {name}: {e}", flush=True)


def render(run: Path, out: Path, delay: float) -> None:
    """One finished file: playout reads the chunks, burns the subtitles and mixes the dubs."""
    cfg = {}
    try:
        cfg = json.loads((run / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    cmd = [sys.executable, "-m", "livedub.playout", str(run / "buf"), str(run / "events.jsonl"), str(out),
           "--delay", str(delay), "--tag", cfg.get("tag", "AI 翻译配音")]
    for k in ("sub_bottom", "sub_box", "tag_corner", "duck_db"):
        if cfg.get(k) is not None:
            cmd += ["--" + k.replace("_", "-"), str(cfg[k])]
    out.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(cmd, cwd=str(settings.ROOT))
    if r.returncode != 0 or not out.exists():
        raise RuntimeError(f"playout failed for {out.name}")


def collect(inputs):
    out = []
    for s in inputs:
        p = Path(s)
        if p.is_dir():
            out += sorted(x for x in p.iterdir() if x.suffix.lower() in VIDEO_EXT and x.is_file())
        elif p.is_file():
            out.append(p)
        else:
            print(f"skip (missing): {s}", flush=True)
    return out


def main():
    ap = argparse.ArgumentParser(description="Batch translate + dub local videos into finished mp4 files")
    ap.add_argument("out_dir", help="where the finished <stem>_zh.mp4 files go")
    ap.add_argument("inputs", nargs="+", help="video files or folders containing videos")
    ap.add_argument("--dub", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--model", default="deepseek-flash", help="mt model key (online) or local gguf key")
    ap.add_argument("--preset", default="default", help="presets in configs/")
    ap.add_argument("--delay", type=float, default=10.0)
    ap.add_argument("--timeout", type=float, default=3600.0, help="seconds allowed per video")
    ap.add_argument("--force", action="store_true", help="re-run even when the output exists")
    a = ap.parse_args()

    videos = collect(a.inputs)
    if not videos:
        sys.exit("no videos found")
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    started = None
    if not _server_up():
        started = subprocess.Popen([sys.executable, "-m", "livedub.server"], cwd=str(settings.ROOT))
        if not _wait_server():
            sys.exit("backend did not come up")

    failed = 0
    todo = []
    for v in videos:
        out = out_dir / (v.stem + "_zh.mp4")
        if out.exists() and not a.force:
            print(f"skip (exists): {out.name}", flush=True)
            continue
        print(f"\n=== {v.name} -> {out.name}", flush=True)
        try:
            run = prepare(v, a)
            todo.append((run, out))
        except Exception as e:
            failed += 1
            print(f"  FAILED {v.name}: {e}", flush=True)

    if todo:
        stop_services()
        for run, out in todo:
            try:
                render(run, out, a.delay)
                print(f"  done: {out.name} ({out.stat().st_size / 1e6:.1f} MB)", flush=True)
            except Exception as e:
                failed += 1
                print(f"  FAILED render {out.name}: {e}", flush=True)

    if started is not None:
        started.terminate()
    print(f"\n{len(videos) - failed}/{len(videos)} done", flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
