"""Bilingual subtitle bitmaps (Pillow): Chinese on top (bold, wrapped into even lines of up to ~24 chars at nearby
punctuation), English below (wrapped by measured width), both outlined, anchored to the bottom of a 1920x1080 frame.
Rendered once per event and cached; the playout blends only the returned box. Placement is per stream (news
channels own the bottom ~200 px with their own lower third): see configure(). Fonts come from settings (obs.font_*)
or the first CJK font found on this system (Microsoft YaHei on Windows, Noto Sans CJK on Linux).
"""
from functools import lru_cache
import html
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import settings

_CUE = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[.,](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[.,](\d{1,3})")
_TAG = re.compile(r"<([^>]*)>")
_STAMP = re.compile(r"^(\d{1,2}):(\d{2}):(\d{2})[.,](\d{1,3})$")


def _secs(g):
    h, m, s, ms = g
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")[:3]) / 1000.0


def _rolling_words(raw):
    """YouTube's auto-caption VTT: every cue repeats the line already on screen; only the line with inline
    <hh:mm:ss.mmm> times holds the new words. Returns [(start_s, word), ...] in time order."""
    words, last_t = [], 0.0
    for line in raw.splitlines():
        m = _CUE.search(line)
        if m:
            last_t = _secs(m.groups()[:4])
            continue
        if "<" not in line:
            continue
        cur, pos = last_t, 0
        for tag in _TAG.finditer(line):
            seg = html.unescape(line[pos:tag.start()])
            if seg.strip():
                words += [(cur, w) for w in seg.split()]
            t = _STAMP.match(tag.group(1))
            if t:
                cur = _secs(t.groups())
            pos = tag.end()
        seg = html.unescape(line[pos:])
        if seg.strip():
            words += [(cur, w) for w in seg.split()]
    out = []
    for t, w in words:
        if out and out[-1][1] == w and abs(out[-1][0] - t) < 1e-3:
            continue
        out.append((t, w))
    return out


def _rolling_cues(raw, pause=1.2, max_s=12.0):
    """Group the rolling word stream into sentence-like cues by pauses / a length cap (auto captions have no
    punctuation)."""
    words = _rolling_words(raw)
    if not words:
        return []
    groups, cur = [], []
    for t, w in words:
        if w in (">>", ">>>"):      # the auto captions mark a speaker change with >>
            if cur:
                groups.append(cur)
                cur = []
            continue
        if cur and (t - cur[-1][0] >= pause or t - cur[0][0] >= max_s):
            groups.append(cur)
            cur = []
        cur.append((t, w))
    if cur:
        groups.append(cur)
    cues = []
    for i, g in enumerate(groups):
        e = groups[i + 1][0][0] if i + 1 < len(groups) else g[-1][0] + 2.0
        cues.append({"s": g[0][0], "e": max(e, g[-1][0] + 0.2),
                     "text": html.unescape(" ".join(w for _, w in g))})
    return cues


def load_subtitle(path):
    """English cues from an .srt or .vtt file: [{'s': start_s, 'e': end_s, 'text': '...'}] sorted by start.

    Tags (<i>, <font>, VTT voice spans) and entities are stripped; the lines of one cue are joined. YouTube's
    auto-caption VTT (rolling lines with inline word times) goes through _rolling_cues."""
    raw = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    if re.search(r"<\d{1,2}:\d{2}:\d{2}[.,]\d", raw) or "<c>" in raw:
        cues = _rolling_cues(raw)
        if cues:
            return cues
    cues, lines, i = [], raw.splitlines(), 0
    while i < len(lines):
        m = _CUE.search(lines[i])
        i += 1
        if not m:
            continue
        s, e = _secs(m.groups()[:4]), _secs(m.groups()[4:])
        body = []
        while i < len(lines) and lines[i].strip() and "-->" not in lines[i] and not lines[i].strip().isdigit():
            body.append(lines[i].strip())
            i += 1
        text = html.unescape(re.sub(r"<[^>]*>", "", " ".join(body)))
        text = re.sub(r"\s+", " ", text).strip()
        if text and e > s:
            cues.append({"s": s, "e": e, "text": text})
    cues.sort(key=lambda c: c["s"])
    return cues

W, H = 1920, 1080
ZH_LINE, MARGIN_X, MARGIN_BOTTOM = 24, 80, 40
ZH_MAX = 30  # 58 px glyphs: the most one line holds inside the margins
BOX_ALPHA, BOX_PAD = 0.0, 16  # translucent backing box behind the subtitle block (0 = none)
TAG_CORNER = "tl"  # tl / tr


@lru_cache(maxsize=None)
def load_font(kind):
    """zh (bold, 58 px), en (36 px) or tag (26 px); loaded on first use, so importing this module needs no fonts."""
    src, size = {"zh": ("zh_bold", 58), "en": ("en", 36), "tag": ("zh", 26)}[kind]
    f = settings.font(src)
    if not f:
        raise RuntimeError(f"no font for the burnt-in subtitles ({src}): install a CJK font (e.g. Noto Sans CJK) "
                           f"or set obs.font_{src} in settings.json")
    return ImageFont.truetype(f, size)


def wrap_zh(t: str, n: int | None = None) -> list[str]:
    """n even lines (default: as many as ZH_LINE needs; two halves used to run off the frame). Each cut goes to the
    punctuation nearest its share, else the nearest spot outside a Latin word, within half a share and with no line
    over ZH_MAX."""
    if n is None:
        n = -(-len(t) // ZH_LINE)
    if n <= 1:
        return [t] if t else []
    share = len(t) / n
    ok = lambda i: abs(i - share) < share / 2 and i <= ZH_MAX and len(t) - i <= (n - 1) * ZH_MAX
    word = lambda c: c.isascii() and (c.isalnum() or c in ".-'")
    cuts = ([i + 1 for i, c in enumerate(t) if c in "，、；：,;" and ok(i + 1)]
            or [i for i in range(1, len(t)) if ok(i) and not (word(t[i - 1]) and word(t[i]))])  # not inside "UltraFast"
    cut = min(cuts, key=lambda i: abs(i - share)) if cuts else round(share)
    return [t[:cut].rstrip("，、；：,; ")] + wrap_zh(t[cut:].lstrip(), n - 1)


def wrap_en(t: str, width=W - 2 * MARGIN_X) -> list[str]:
    lines, cur = [], ""
    for w in t.split():
        nxt = f"{cur} {w}".strip()
        if cur and load_font("en").getlength(nxt) > width:
            lines.append(cur); cur = w
        else:
            cur = nxt
    return lines + ([cur] if cur else [])


def configure(bottom=None, box=None, tag_corner=None):
    """Per-stream placement: bottom margin in px, backing box opacity 0..1, tag corner "tl" / "tr"."""
    global MARGIN_BOTTOM, BOX_ALPHA, TAG_CORNER
    if bottom is not None:
        MARGIN_BOTTOM = int(bottom)
    if box is not None:
        BOX_ALPHA = float(box)
    if tag_corner:
        TAG_CORNER = tag_corner
    render.cache_clear(); render_tag.cache_clear()


@lru_cache(maxsize=8)  # a block is ~8 MB of float32; only the current and next few matter
def render(zh: str, en: str):
    """Returns (x0, y0, rgb float32 [h,w,3], alpha float32 [h,w,1]) for the subtitle block, or None."""
    lines = [(l, load_font("zh"), 3, (255, 255, 255)) for l in wrap_zh(zh.strip().rstrip("。"))]
    lines += [(l, load_font("en"), 2, (224, 224, 224)) for l in wrap_en(en)]
    if not lines:
        return None
    heights = [f.getbbox("国Ay")[3] + 10 for _, f, _, _ in lines]
    block_h = int(sum(heights)) + 8
    img = Image.new("RGBA", (W, block_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if BOX_ALPHA > 0:
        half = max(f.getlength(t) for t, f, _, _ in lines) / 2 + BOX_PAD
        d.rounded_rectangle((W / 2 - half, 0, W / 2 + half, block_h - 1), radius=10, fill=(0, 0, 0, int(255 * BOX_ALPHA)))
    y = 4
    for (text, font, stroke, color), h in zip(lines, heights):
        d.text((W / 2, y), text, font=font, fill=color + (255,), anchor="ma", stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
        y += h
    a = np.asarray(img, dtype=np.float32) / 255.0
    ys, xs = np.nonzero(a[..., 3] > 0)
    x0, x1 = xs.min(), xs.max() + 1
    a = a[:, x0:x1]
    return int(x0), H - MARGIN_BOTTOM - block_h, a[..., :3] * 255.0, a[..., 3:4]


@lru_cache(maxsize=4)
def render_tag(text: str):
    tw = int(load_font("tag").getlength(text)) + 4
    img = Image.new("RGBA", (tw, 44), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((0, 4), text, font=load_font("tag"), fill=(255, 255, 255, 190), stroke_width=1, stroke_fill=(0, 0, 0, 120))
    a = np.asarray(img, dtype=np.float32) / 255.0
    x0 = 36 if TAG_CORNER == "tl" else W - 36 - tw
    return x0, 26, a[..., :3] * 255.0, a[..., 3:4]


def blend(rgb: np.ndarray, item) -> None:
    """In-place alpha blend of a rendered item onto an HxWx3 uint8 frame."""
    if item is None:
        return
    x0, y0, color, alpha = item
    h, w = alpha.shape[:2]
    region = rgb[y0:y0 + h, x0:x0 + w].astype(np.float32)
    rgb[y0:y0 + h, x0:x0 + w] = (region * (1 - alpha) + color * alpha).astype(np.uint8)
