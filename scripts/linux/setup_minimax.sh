#!/usr/bin/env bash
# Cloud dubbing (MiniMax) Python environment: the dub service's HTTP server plus numpy/soundfile and WSOLA
# time-stretch. No GPU and no model download. settings.json:
#   "dub": {"backend": "minimax", "python": "{home}/venv-dub/bin/python", "minimax_key": ".secret/minimax.json"}
source "$(dirname "$0")/common.sh"
need_uv
V=$LIVEDUB_HOME/venv-dub
[ -x "$V/bin/python" ] || uv venv --python 3.11 "$V"
uv pip install --python "$V/bin/python" numpy soundfile audiotsm requests
log "MiniMax 云端配音环境好了（venv-dub）"
