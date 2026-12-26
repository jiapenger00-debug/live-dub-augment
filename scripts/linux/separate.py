"""Separate one wav into vocals + accompaniment (run by livedub.export with the separator venv).

usage: separate.py IN_WAV OUT_DIR MODEL_DIR MODEL_FILENAME -> OUT_DIR/vocals.wav + OUT_DIR/accomp.wav
"""
import glob
import os
import sys
import sysconfig
from pathlib import Path


def _ensure_cuda_libs():
    """onnxruntime-gpu finds the CUDA/cuDNN libraries only through LD_LIBRARY_PATH (read at process start), so
    re-exec once with the venv's nvidia/*/lib dirs added."""
    sp = sysconfig.get_paths()["purelib"]
    cur = os.environ.get("LD_LIBRARY_PATH", "")
    libs = [p for p in sorted(glob.glob(os.path.join(sp, "nvidia", "*", "lib"))) if "/cu13/" not in p]
    add = [p for p in libs if p not in cur.split(":")]
    if add:
        env = dict(os.environ, LD_LIBRARY_PATH=":".join(add + ([cur] if cur else [])))
        os.execve(sys.executable, [sys.executable] + sys.argv, env)


def main():
    wav, out_dir, model_dir, model = sys.argv[1:5]
    # audio-separator shells out to `ffmpeg`; the venv's bin holds an imageio-ffmpeg symlink named ffmpeg
    os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", "")
    from audio_separator.separator import Separator

    sep = Separator(model_file_dir=model_dir, output_dir=out_dir)
    sep.load_model(model)
    for name in sep.separate(wav):
        p = Path(out_dir) / name
        low = p.name.lower()
        if "instrumental" in low or "accompaniment" in low or "no_vocals" in low:
            p.replace(Path(out_dir) / "accomp.wav")
        elif "vocals" in low:
            p.replace(Path(out_dir) / "vocals.wav")


if __name__ == "__main__":
    _ensure_cuda_libs()
    main()
