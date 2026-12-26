#!/usr/bin/env bash
# Vocal separation for exported videos: split the original audio into vocals + accompaniment so the Chinese dub
# mutes only the original speech and leaves music / sound effects. audio-separator in its own venv (CPU or GPU).
# settings.json: "separator": {"python": "{home}/venv-separator/bin/python", "model_dir": "{home}/models/separator"}
source "$(dirname "$0")/common.sh"
need_uv
V=$LIVEDUB_HOME/venv-separator
M=$LIVEDUB_HOME/models/separator
[ -x "$V/bin/python" ] || uv venv --python 3.11 "$V"
uv pip install --python "$V/bin/python" --no-deps audio-separator
uv pip install --python "$V/bin/python" audioread beartype einops julius librosa ml_collections numpy onnx-weekly \
  packaging pydub pyyaml requests resampy samplerate==0.1.0 scipy six soundfile tqdm rotary-embedding-torch \
  imageio-ffmpeg onnx2torch
# torch + onnxruntime must match the NVIDIA driver: CUDA 12.9 wheels work on a 12.8 driver, 13.x does not
uv pip install --python "$V/bin/python" \
  "https://download.pytorch.org/whl/cu129/torch-2.11.0%2Bcu129-cp311-cp311-manylinux_2_28_x86_64.whl" \
  "https://download.pytorch.org/whl/cu129/torchvision-0.26.0%2Bcu129-cp311-cp311-manylinux_2_28_x86_64.whl" \
  "https://download.pytorch.org/whl/cu129/torchaudio-2.11.0%2Bcu129-cp311-cp311-manylinux_2_28_x86_64.whl"
uv pip install --python "$V/bin/python" --no-deps onnxruntime-gpu==1.22.0 \
  nvidia-cuda-runtime-cu12==12.8.90 nvidia-cublas-cu12==12.8.4.1 nvidia-cuda-nvrtc-cu12==12.8.93 \
  nvidia-cudnn-cu12==9.10.2.21 nvidia-cufft-cu12==11.3.3.83 nvidia-curand-cu12==10.3.9.90 \
  nvidia-cusolver-cu12==11.7.3.90 nvidia-cusparse-cu12==12.5.8.93 nvidia-nvjitlink-cu12==12.8.93 \
  nvidia-nvtx-cu12==12.8.90 nvidia-cuda-cupti-cu12==12.8.90
mkdir -p "$M"
"$V/bin/python" - <<PY
from audio_separator.separator import Separator
Separator(model_file_dir="$M").load_model("Kim_Vocal_2.onnx")
PY
log "人声分离模型好了"
