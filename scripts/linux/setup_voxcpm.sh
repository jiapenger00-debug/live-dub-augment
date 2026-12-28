#!/usr/bin/env bash
# Alternative dubbing backend "voxcpm": VoxCPM2 (openbmb, Apache-2.0) in its own venv. Its voices run faster than the
# original and need more time-stretching than IndexTTS; kept as an option. settings.json then needs
#   "dub": {"backend": "voxcpm", "python": "~/live-dub/venv-voxcpm/bin/python"}
# Pass a model repo as the first argument for another size: openbmb/VoxCPM-0.5B runs on 6 GB cards (then also set
# dub.voxcpm_model to the model directory printed at the end).
source "$(dirname "$0")/common.sh"
need_gpu
need_uv
MODEL_REPO=${1:-openbmb/VoxCPM2}
MODEL_NAME=${MODEL_REPO##*/}
V=$LIVEDUB_HOME/venv-voxcpm
[ -x "$V/bin/python" ] || uv venv --python 3.11 "$V"
VIRTUAL_ENV=$V uv pip install voxcpm soundfile audiotsm --torch-backend=auto   # audiotsm: WSOLA time-stretch
hf_repo "$MODEL_REPO" "$LIVEDUB_HOME/models/$MODEL_NAME"
"$V/bin/python" -c "import torch, voxcpm; print('torch', torch.__version__, torch.cuda.get_device_name(0))"
log "$MODEL_NAME 好了（settings.json 的 dub.voxcpm_model 指到 $LIVEDUB_HOME/models/$MODEL_NAME）"
