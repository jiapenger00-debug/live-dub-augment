# 实测：6 GB 显卡上的 VoxCPM-0.5B 配音与端到端出片

日期：2026-12-25。机器：RTX 2060 6 GB（已占约 1.9 GB），16 GB 内存，Windows 11 + WSL 2.6.3。
素材：`demo.mp4`（48.9 秒英文测试片，edge-tts 男女双音色，8 句）。

## 结论

整条链在 6 GB 卡上跑通了：识别（CPU）→ 翻译（mock）→ 说话人分离 → VoxCPM-0.5B 克隆配音 →
烧双语字幕 + 混音出片。`outputs/e2e/demo_zh.mp4`，49.8 秒，1920×1080，h264_nvenc，AAC 48k 立体声。

显存：VoxCPM-0.5B 常驻约 1.7–2.1 GB。IndexTTS-2.5（6.5 GB）和 VoxCPM2（2B，权重 4.6 GB）
都会把 WSL 虚拟机打崩，只有 0.5B 能跑。

## 走通要踩的坑

1. **0.5B 的克隆接口与 VoxCPM2 不同**：VoxCPM2 用 `reference_wav_path` 单参数；0.5B 要
   `prompt_wav_path` + `prompt_text` 成对。`dubsvc/voxcpm_backend.py` 按其模型类别分流；
   `processor.py` 把本句原声对应的英文 `u["en"]` 作为 `prompt_text` 一起发过去。
2. **torch / torchaudio 版本必须配对**：`uv pip install voxcpm` 会装 torch 2.13 而 torchaudio 2.11
   （不匹配）；cu129 索引里 torchaudio 最高 2.11.0，所以钉住 **torch 2.11.0+cu129 + torchaudio 2.11.0+cu129**
   （1.08 GB wheel 直接 curl 下来用 `uv pip install --no-deps` 装，依赖复用已装的 nvidia-*）。
3. **torchcodec 要 libnvrtc.so.13（CUDA 13）**，cu129 环境里加载失败；voxcpm 只用 `torchaudio.load`
   读 prompt wav，改用 soundfile 读（`_patch_torchaudio_load()`）。
4. **WSL2 的 localhost 转发不通**：Windows 连 WSL 里的 8092 被拒（`::1` 返回 502）。
   在 `%USERPROFILE%\.wslconfig` 加 `[wsl2] networkingMode=mirrored` 后，Windows↔WSL 的
   127.0.0.1 双向都通。
5. **VOD 配音截止 120 秒太短**：0.5B 每句约 10–19 秒，排队会超过截止被跳过。改成
   `cfg.get("dub_deadline_s", 600)`，并把 `--vox-steps` 调到 6 提速度。

## 速度

- 模型加载约 75 秒；6 步合成约 10–19 秒/句（3 秒左右的中文）。
- 10 句 48 秒素材：配音约 3 分钟；playout 实时播放约 50 秒出片。
- 识别 CPU 约 10 倍实时。

## 还没解决

- **识别漏句**（已修）：这次丢了「Please pause the video and click a subtitle…」整句（PT 32.5–38.8
  是空洞），印证 `docs/dev/实测-漏句.md` 的窗口切点问题。2026-12-25 用空洞补识别修掉，修复后 11 句全在。
- **没有大模型 API key**：翻译用的是 `.tmp/mock_mt.py`，里面是测试片那 10 句的硬编码译文。
  真实视频要在 `.secret/deepseek.json` 填 key（或别的 OpenAI 兼容接口）。
- **C 盘**：这次 `uv run` 的缓存又写回了 C 盘默认位置（User 级环境变量对已启动的 DSH 进程及其子进程
  不生效），清掉后 C 盘约 33.3 GB。以后在这个会话里跑 uv 要显式带 `UV_CACHE_DIR`。
