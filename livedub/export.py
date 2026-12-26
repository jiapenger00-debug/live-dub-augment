"""Export one finished run to an mp4: burned-in subtitles + the Chinese dub over the original audio.

The original audio is split into vocals and accompaniment first (scripts/linux/separate.py, Kim_Vocal_2 via
audio-separator in the Linux environment, cached under <run>/stems): playout then mutes only the original speech
under a dub and leaves music / sound effects untouched. Without a usable separator it ducks the whole track.
"""
import argparse
import json
import subprocess
import time
from pathlib import Path

from . import settings
from .settings import sh, to_linux


def _log(msg: str):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def prepare_stems(run: Path) -> tuple[Path, Path] | None:
    """vocals48.wav / accomp48.wav (48 kHz stereo) in <run>/stems, or None when separation is unavailable."""
    stems = run / "stems"
    voc, acc = stems / "vocals48.wav", stems / "accomp48.wav"
    if voc.is_file() and acc.is_file():
        return voc, acc
    sep = settings.get().get("separator") or {}
    py, model_dir, model = sep.get("python"), sep.get("model_dir"), sep.get("model")
    if not (py and model_dir and model):
        return None
    segs = sorted((run / "buf").glob("seg_*.ts"))
    if not segs:
        return None
    stems.mkdir(parents=True, exist_ok=True)
    orig = stems / "original44.wav"
    lst = stems / "list.txt"
    lst.write_text("".join(f"file '{s.resolve().as_posix()}'\n" for s in segs), encoding="utf-8")
    _log("extract original audio")
    subprocess.run([settings.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-vn", "-ac", "2", "-ar", "44100", str(orig)], check=True)
    script = settings.RESOURCES / "scripts" / "linux" / "separate.py"
    _log("separate vocals / accompaniment (takes a while)")
    r = settings.linux_run(f"{sh(py)} {sh(to_linux(script))} {sh(to_linux(orig))} {sh(to_linux(stems))} "
                           f"{sh(model_dir)} {sh(model)}", timeout=7200)
    if r.returncode != 0:
        raise RuntimeError(f"separate failed: {(r.stderr or r.stdout or '')[-300:]}")
    for src, dst in ((stems / "vocals.wav", voc), (stems / "accomp.wav", acc)):
        if not src.is_file():
            raise RuntimeError(f"separate produced no {src.name}")
        subprocess.run([settings.ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-ac", "2",
                        "-ar", "48000", str(dst)], check=True)
    return voc, acc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("out")
    a = ap.parse_args()
    run, out = Path(a.run), Path(a.out)
    cfg = {}
    try:
        cfg = json.loads((run / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    try:
        stems = prepare_stems(run)
    except Exception as e:
        _log(f"vocal separation failed, ducking the whole original: {e}")
        stems = None
    cmd = settings.python_argv("livedub.playout") + [str(run / "buf"), str(run / "events.jsonl"), str(out),
           "--delay", str(cfg.get("delay_s", 10)), "--tag", str(cfg.get("tag", "AI 翻译配音"))]
    for k in ("sub_bottom", "sub_box", "tag_corner", "duck_db"):
        if cfg.get(k) is not None:
            cmd += ["--" + k.replace("_", "-"), str(cfg[k])]
    if stems:
        cmd += ["--vocals", str(stems[0]), "--accomp", str(stems[1])]
    r = subprocess.run(cmd, cwd=str(settings.ROOT))
    raise SystemExit(r.returncode)


if __name__ == "__main__":
    main()
