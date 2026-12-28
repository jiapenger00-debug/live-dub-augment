<div align="center">

<img src="app/public/logo.svg" width="112" alt="声影同传 live-dub">

# 声影同传 · live-dub

**英语直播与视频的中文字幕和原音色中文配音**

字幕、配音与画面逐句对齐 · 直播与点播均可使用

> 本项目参考并修改自 [h5box/live-dub](https://github.com/h5box/live-dub)（声影同传，MIT 许可）。
> 主要增强：VoxCPM-0.5B 配音（6 GB 显存可跑）、批量出片命令行、识别漏句修复等，详见 `git log` 与 `docs/dev/`。


[![Version](https://img.shields.io/github/v/tag/jiapenger00-debug/live-dub-augment?label=version&color=246FD1)](https://github.com/jiapenger00-debug/live-dub-augment/releases)
[![License](https://img.shields.io/badge/license-MIT-246FD1)](LICENSE)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey)
![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![Vue](https://img.shields.io/badge/Vue-3-4FC08D?logo=vuedotjs&logoColor=white)
![Tauri](https://img.shields.io/badge/Tauri-2-24C8DB?logo=tauri&logoColor=white)

[下载安装包](https://github.com/jiapenger00-debug/live-dub-augment/releases) ·
[安装文档](docs/安装.md) ·
[工作原理](docs/原理.md) ·
[配置说明](docs/配置.md) ·
[更新记录](CHANGELOG.md) ·
[参与开发](AGENTS.md)

<br>

<a href="docs/media/demo.mp4"><img src="docs/media/demo.avif" width="760" alt="演示：英语对白的画面上叠着中英字幕，中文配音用原说话人的音色"></a>

<sub>▶ 点图看带声音的完整片段（27 秒，AV1）。素材：<a href="https://mango.blender.org/">Tears of Steel</a>（CC BY 3.0）© Blender Foundation | mango.blender.org。<br>
翻译 DeepSeek，配音 IndexTTS-2.5；字幕和配音都是程序直接输出，没有人工修改。做法见 <a href="docs/2026-10/README演示.md">README演示.md</a>。</sub>

</div>

---

声影同传（live-dub）是一款个人观看用的翻译工具：把英语直播或视频翻译成中文，在画面上叠加中文字幕，
也可以用原说话人的音色念出中文配音。支持 YouTube、Twitch、m3u8 等链接和本地视频。

- **直播**：画面延后播放（默认 30 秒），利用这段时间完成识别、翻译和配音，让每句字幕和配音都对准原话。
  还没开播的直播链接也可以提前打开，开播后自动接上。
- **点播**：先处理再播放，首段字幕就绪即可开始观看；拖到尚未处理的位置时，会优先处理那一段。

> [!NOTE]
> 目前仅支持英语译为简体中文。

## 功能

| | 环节 | 说明 |
| :---: | --- | --- |
| 🎙️ | **识别** | NVIDIA Parakeet 英文识别，带词级时间戳，CPU 即可运行；TitaNet 声纹区分说话人 |
| 🌐 | **翻译** | 线上 DeepSeek 等 OpenAI 兼容接口（轻量、按量计费），或本地 Index-Translate-9B（llama.cpp） |
| 🗣️ | **配音** | MiniMax 云端 API（不占显存、按量计费）或本地 IndexTTS-2.5 / VoxCPM（NVIDIA 显卡）：以说话人原声为参考合成中文，按原句时长对齐；「不同人不同音色」可切换为每个说话人单独克隆 |
| 📺 | **播放** | 字幕叠加在画面上，可切换中英 / 仅中文 / 仅原文 / 关闭；中文配音时原声自动静音（句间原声照常播放）；支持暂停、回看和点击字幕跳转 |
| 🗂️ | **历史** | 回放保留的视频、从上次位置继续，导出中文、原文或双语 SRT，以及带字幕和配音的 mp4 成片 |
| 📡 | **OBS 输出** | 可选，将带字幕和配音的画面输出到本机 OBS |

<p align="center"><img src="docs/media/app.webp" width="860" alt="观看页：左边是叠着中英字幕的画面，右边逐句列出原文、译文和配音状态"></p>
<p align="center"><sub>观看页：右边逐句列出原文、译文和配音状态，点一句就从那句开始播。</sub></p>

## 使用须知

> [!IMPORTANT]
> - 本工具用于个人观看外语内容。请仅处理你有权观看的内容，遵守版权和平台服务条款，不要录制、转载或二次分发他人的内容。
> - 「输出到 OBS」只把画面交给本机的 OBS。是否推流、推往何处由你决定，相应的版权和法律责任由你自行承担。
> - 配音会克隆原说话人的音色，目的只是让译文听起来像原话。请勿用于冒充他人或制作误导性内容。
> - 所用模型各有许可，部分仅限非商业使用（例如配音链路中的 MaskGCT 语义编解码器为 CC BY-NC 4.0），详见 [THIRD_PARTY.md](THIRD_PARTY.md)。

## 工作原理

常见的同声传译工具追求低延迟：听完一句就识别、翻译、上屏、朗读，因此字幕和配音总比说话人晚几秒，而且每句晚的时间都不一样。

声影同传反其道而行：**让整路画面固定延后 D 秒播放**，所有环节都以源视频自身的时间戳计时。

```mermaid
flowchart LR
    SRC["源视频 / 直播"] --> CUT["切块、打时间锚点"]
    CUT --> ASR["识别"] --> SEG["断句、说话人"] --> MT["翻译"] --> TTS["配音"]
    TTS --> PLAY["播放器：按源时间戳<br/>叠字幕、排配音"]
    CUT -.->|画面固定延后 D 秒| PLAY
```

一句话在源视频中从 t0 说到 t1，只要识别、翻译和配音在 t0 + D 之前完成，画面播到 t0 时就能准时显示字幕、开始配音。

| | 低延迟同传 | 声影同传 |
| --- | --- | --- |
| 延迟 | 尽量小，但每句不同 | 固定 D 秒（直播默认 30 秒） |
| 字幕和配音 | 比原话晚几秒出现 | 与原话同时出现 |
| 处理方式 | 必须流式处理 | 整句处理，可利用上下文，按原句时长配音 |

来不及处理的句子会逐级降级：先去掉配音，再退回原文字幕，仍来不及就不叠加，下一句照常处理。**画面从不等待任何环节。**
详细设计见 [docs/原理.md](docs/原理.md)。

## 系统要求

| 使用方式 | 硬件 | 磁盘 |
| --- | --- | --- |
| 中文字幕（线上翻译） | 4 核以上 CPU，16 GB 内存 | 原生识别模型约 0.8 GB；NeMo 识别环境约 6 GB |
| + 中文配音（MiniMax 云端） | 同上，不需要独立显卡 | WSL 2（Linux 不需要）；Python 环境约 0.5 GB；配音按量计费 |
| + 本地翻译 | NVIDIA 显卡，约 5 GB 显存 | 翻译模型约 5.5 GB |
| + 本地配音（IndexTTS-2.5） | NVIDIA 显卡，约 6.5 GB 显存 | 配音环境约 20 GB |
| + 本地配音（VoxCPM-0.5B） | NVIDIA 显卡，约 6 GB 显存 | 环境与模型约 10 GB |

- Windows 默认使用原生 ONNX 识别，无需 WSL；Linux 默认使用 NeMo。中文配音的配音服务跑在 WSL 里（Linux 上就是本机）。
- 本地翻译与本地配音同时开启约需 12 GB 显存，另需为系统和播放器预留余量。
- 开发与实测环境为 Windows 11 + WSL 2（Ubuntu 22.04）+ RTX 2060 6 GB。Linux 可运行同一套代码，但测试较少。

## 安装

### Windows 安装包（推荐）

1. 从 [GitHub Releases](https://github.com/jiapenger00-debug/live-dub-augment/releases) 下载并运行安装程序（仓库还没有 Release 时请用下面的「从源码运行」）。
2. 打开程序，「观看」页会列出还缺少的组件，点击「全部下载」。不下载本地翻译模型时，在「环境」页的「翻译」中填写线上接口的
   API key。没有现成的视频，可以先用内置的英语测试视频试一下。

> [!TIP]
> 仅使用字幕时，不需要 Python、Node.js、WSL 或独立显卡；线上翻译按接口服务商的价格计费，模型的下载位置可在「设置」中更改。
> 原音色配音为可选组件：本地配音需要 NVIDIA 显卡和 WSL 2；MiniMax 云端配音只要 WSL 2，不占显存、按量计费。

### 从源码运行

以下是最简步骤，详细说明和常见问题见 [docs/安装.md](docs/安装.md)。安装过程中可随时运行环境检查，它会列出缺少的组件和补装方法：

```
uv run python -m livedub.doctor
```

<details>
<summary><b>Windows</b></summary>

1. 安装基础工具（在 PowerShell 中执行）：

   ```powershell
   winget install Git.Git
   winget install Gyan.FFmpeg
   winget install DenoLand.Deno
   winget install OpenJS.NodeJS.LTS
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

   安装完成后重新打开 PowerShell，新命令才能生效。

   Deno 供 yt-dlp 通过 YouTube 的播放校验（也可用 Node.js 代替）；Node.js 用于构建界面。

2. 仅配音和 NeMo 识别需要 WSL 2：以管理员身份在 PowerShell 中运行 `wsl --install`，重启后创建 Ubuntu 用户。
   NVIDIA 驱动只需安装在 Windows 中，WSL 内无需另装。

3. 克隆代码并安装 Python 依赖：

   ```powershell
   git clone https://github.com/jiapenger00-debug/live-dub-augment.git
   cd live-dub-augment
   uv sync
   ```

4. Windows 默认使用原生 ONNX 识别，下载模型（约 0.8 GB）：`uv run python -m livedub.install asr`。
   也可以启动程序后在「环境」页的「识别」中下载。
   如需 NeMo 的识别热词增强，先将 `settings.json` 中的 `asr.backend` 设为 `nemo`，再安装：

   ```powershell
   wsl -e bash scripts/linux/setup_asr.sh
   ```

5. 翻译（二选一）：
   - 线上（推荐，轻量）：启动程序后在「环境」页的「翻译」中填写 DeepSeek 或其他 OpenAI 兼容接口的 API key；不用下载本地翻译模型，按量计费；
   - 本地：`uv run python -m livedub.install model:index-9b`，下载 Index-Translate-9B 和 llama.cpp 服务端，约 5.5 GB，需要约 5 GB 显存。

6. 中文配音（可选，二选一）：
   - MiniMax 云端（轻量，不占显存）：`wsl -e bash scripts/linux/setup_minimax.sh`，把 MiniMax 的 API key 写进 `.secret/minimax.json`（内容 `{"api_key": "..."}`），再在 `settings.json` 写
     `"dub": {"backend": "minimax", "python": "{home}/venv-dub/bin/python", "minimax_key": ".secret/minimax.json"}`。按量计费，克隆新音色另收费，详见 [docs/安装.md](docs/安装.md)；
   - 本地（需要 NVIDIA 显卡）：`wsl -e bash scripts/linux/setup_dub.sh`（IndexTTS-2.5，约 20 GB、6.5 GB 显存）；6 GB 显存可用 VoxCPM：`wsl -e bash scripts/linux/setup_voxcpm.sh openbmb/VoxCPM-0.5B`，再在 `settings.json` 把 `dub.backend` 设为 `"voxcpm"`、`dub.python` 设为 `"{home}/venv-voxcpm/bin/python"`、`dub.voxcpm_model` 设为 `"{home}/models/VoxCPM-0.5B"`。

7. 输出到 OBS（可选）：`uv run python -m livedub.install mediamtx`

</details>

<details>
<summary><b>Linux</b></summary>

```bash
sudo apt install git ffmpeg curl                  # 另需 Node.js（构建界面）；观看 YouTube 还需 Deno 或 Node.js
curl -LsSf https://astral.sh/uv/install.sh | sh
git clone https://github.com/jiapenger00-debug/live-dub-augment.git && cd live-dub-augment
uv sync
bash scripts/linux/setup_asr.sh                   # 识别（必需）
uv run python -m livedub.install model:index-9b   # 本地翻译（也可改用线上翻译）
bash scripts/linux/setup_dub.sh                   # 中文配音（可选，需要 NVIDIA 显卡）
```

</details>

> [!TIP]
> **国内网络**：程序和 `livedub.install` 下载模型时，会在 Hugging Face、魔搭 ModelScope 和 hf-mirror 之间自动切换；
> Linux 安装脚本可设置 `HF_ENDPOINT=https://hf-mirror.com`；PyPI 慢可将 `UV_DEFAULT_INDEX` 指向国内镜像；
> GitHub 慢可在 `settings.json` 中填写 `github_mirror`。详见 [docs/安装.md](docs/安装.md)。

## 运行

首次运行前先构建界面（需要 Node.js，只需一次）：

```
cd app
npx pnpm install
npx pnpm build
cd ..
```

然后任选一种方式启动：

| 方式 | 启动 | 说明 |
| --- | --- | --- |
| **浏览器** | `uv run python -m livedub.server --open` | 自动打开 http://127.0.0.1:8090 ；本地视频需粘贴文件路径 |
| **桌面程序** | 在 `app/` 中运行 `npx pnpm tauri build --no-bundle` | 生成 `app/src-tauri/target/release/live-dub(.exe)`，双击即可，后端会自动启动；支持选择或拖入本地视频 |

构建桌面程序需另外准备 [Tauri 构建环境](https://tauri.app/start/prerequisites/)（Rust；Windows 还需 MSVC）。

### 使用方法

1. 首次使用时，「观看」页会列出还缺少的组件，点击「全部下载」。然后粘贴链接或选择视频，点击「开始」，默认只生成字幕。
2. 场景、翻译模型、直播延时和 OBS 输出在「高级选项」中设置。勾选中文配音会自动启动已安装的配音服务。
3. 直播在延时 D 秒后开始播放；点播在首段字幕就绪后播放，进度条上的绿色区域表示已处理的部分。
   播放时可暂停、拖动进度、点击字幕跳转；直播可点击「回到直播位置」恢复按设定延时播放。
4. 「历史」页可回放保留的视频、从上次位置继续、导出中文／原文／双语 SRT，也可查看占用空间、清理缓存（还留着视频或配音缓存时）或删除整场记录。
   清理缓存会保留字幕和统计；删除记录会移除该场的全部文件。两项操作都需要确认。
5. 「不同人不同音色」在勾选中文配音后可用：默认关闭，所有说话人共用 MiniMax 已缓存的音色（按参考音频的男声/女声匹配，不会新建音色）；打开后每个说话人单独复刻一个音色（新音色首次合成收费）。本地配音后端按说话人原声逐句合成，不受这个开关影响。
6. 「历史」页的「导出视频」把一场已结束的录像导出成带字幕和中文配音的 mp4；装了人声分离环境后只静音原声人声、保留背景音乐和音效，否则整条原声一起压低。只有视频分段还在的场次能导出（最近 `keep_media_runs` 场保留分段），人声分离环境的安装见 [docs/安装.md](docs/安装.md)。

快捷键：<kbd>Space</kbd> 暂停 · <kbd>←</kbd> <kbd>→</kbd> 快退 / 快进 5 秒 · <kbd>A</kbd> <kbd>D</kbd> 上一句 / 下一句 · <kbd>C</kbd> 切换字幕 · <kbd>F</kbd> 全屏

### 批量出片（命令行）

把一个目录里的本地视频逐个走完整条链路，各写成一个烧好双语字幕、混好中文配音的 mp4：

```
uv run python -m livedub.batch <输出目录> <视频或目录> [视频或目录 ...] [--no-dub] [--model deepseek-flash] [--preset default] [--force]
```

后端没在运行时会自动启动。两阶段执行：先把所有视频处理完（字幕、翻译、配音），再停掉语音服务统一渲染，
避免语音服务和编码器同抢内存（6 GB 显存 / 16 GB 内存的机器上尤其需要）。成片名 `<原名>_zh.mp4`，
已存在的会跳过，中断后重跑能接着做。如果视频旁边有同名的 `.srt` / `.vtt`，直接翻译字幕文本（不再做语音识别，
音频仍用来取说话人音色）。每个视频的中间文件仍在 `outputs/live/` 里。

## 设置

无需设置文件即可使用，默认路径与安装脚本一致。下载位置、保留几场的视频缓存、关闭窗口后是否继续运行服务和外观，
在程序的「设置」页修改。如需修改其他路径、端口、默认翻译模型、YouTube cookies 等，
请参照 [settings.example.json](settings.example.json) 在项目目录新建 `settings.json`，只写需要修改的项，说明见 [docs/配置.md](docs/配置.md)。
自定义场景（术语表、热词）放在 `configs/local/`。

## 文档

| 文档 | 内容 |
| --- | --- |
| [docs/安装.md](docs/安装.md) | 安装细节和常见问题 |
| [docs/配置.md](docs/配置.md) | `settings.json`、场景预设、线上翻译的 API key |
| [docs/原理.md](docs/原理.md) | 设计与时间轴：固定延时、时间锚点、降级策略 |
| [docs/接口.md](docs/接口.md) | 后端 API，以及识别和配音服务的 HTTP 接口 |
| [AGENTS.md](AGENTS.md) | 参与开发：代码结构，以及如何在没有显卡的机器上修改界面 |
| [docs/dev/](docs/dev/) | 开发过程中的选型调研和实测记录 |

## 路线图

- [ ] 在干净的 Windows 机器上验证安装，邀请非技术用户试用，提高组件下载成功率
- [ ] 在界面中编辑场景的术语表和识别热词
- [ ] 支持更多源语言

## 许可证

本项目自有代码采用 [MIT 许可证](LICENSE)。`dubsvc/engine.py` 等第三方衍生文件沿用各自的原许可，
不在 MIT 授权范围内；完整说明和许可文本见 [THIRD_PARTY.md](THIRD_PARTY.md) 与 [licenses/](licenses/)。
模型权重不随仓库分发，其使用限制也不因本项目采用 MIT 而改变。

## 致谢

| 环节 | 项目 |
| --- | --- |
| 识别 | [NVIDIA NeMo](https://github.com/NVIDIA/NeMo)（Parakeet、TitaNet）、[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) |
| 翻译 | [Index-Translate](https://huggingface.co/IndexTeam/Index-Translate-9B)、[llama.cpp](https://github.com/ggml-org/llama.cpp) |
| 配音 | [IndexTTS](https://github.com/index-tts/index-tts)、[vLLM-Omni](https://github.com/vllm-project/vllm-omni)、[VoxCPM](https://github.com/OpenBMB/VoxCPM)（0.5B 后端） |
| 媒体 | [FFmpeg](https://ffmpeg.org/)、[yt-dlp](https://github.com/yt-dlp/yt-dlp)、[streamlink](https://streamlink.github.io/)、[MediaMTX](https://github.com/bluenviron/mediamtx)、[hls.js](https://github.com/video-dev/hls.js) |
| 界面 | [Tauri](https://tauri.app/)、[Vue](https://vuejs.org/) |
