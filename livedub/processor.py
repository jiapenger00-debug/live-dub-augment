"""Live processor: ingest chunks -> ASR windows -> committed sentences -> speaker IDs -> units -> translation -> events.
Translation is the config's mt_model (livedub.mt.models()): a local GGUF through llama-server (default index-9b),
started here if it is not running, or an online chat model through livedub/mt_chat.py (needs the provider's key).

Every STEP seconds the audio from the last commit point to the newest sample (at most WINDOW seconds) goes to the ASR
service. Sentences split at Parakeet's terminal punctuation are committed once they end at least TAIL_GUARD seconds
before the window end (the tail may still grow); an unpunctuated run is force-committed when the window is full.
Each committed sentence gets a TitaNet embedding and an online-clustered speaker ID (sentences under 1 s inherit the
previous speaker). Fragments are glued to the next sentence of the same speaker (livedub.mt rules), then translated
with the previous units (English -> broadcast Chinese) as context and the uncommitted tail as look-ahead.
Each unit's subtitle event is appended to the events JSONL at once; if the dubbing service (settings ports.dub, see
docs/接口.md) is up, the unit is also queued for TTS (earliest air time first) and, when the dub comes back in
time, the same event is appended again with "dub" and "gain" (readers replace an event with the same pt0). Air times
come from the run's anchor.json (written by ingest at the first chunk): PT p airs at T0 + D + (p - p0).
The voice reference per speaker is that speaker's first clip of 3 s or more, replaced by longer ones (up to 12 s)
until one of 6 s is held. Every unit's timing goes to a separate JSONL:
  lag = written - when the unit's end reached us, slack = playout deadline for the unit's start - written.

usage: python -m livedub.processor BUF EVENTS CONFIG [--anchor ANCHOR_JSON] [--log TIMING_JSONL] [--keep-dubs N]
"""
import argparse
import io
import json
import subprocess
import threading
import time
import urllib.request
import wave
from pathlib import Path

import av
import numpy as np

from . import mt, settings
from .playout import ChunkReader
from .subs import load_subtitle

SR, SR_HI = 16000, 24000
STEP, WINDOW, TAIL_GUARD, MIN_WINDOW = 2.0, 30.0, 1.0, 3.0
ASR_URL = settings.url("asr")
DUB_URL = settings.url("dub")
DUB_RMS = 0.08  # playout normalises dubs to this RMS; gain scales it to the original speech level
MIN_REF_S = 1.2  # shortest clip used as a TTS reference (the service rejects < 1 s)
lpath = settings.to_linux   # the speech services run on the Linux side (WSL on Windows) and read our files there


def post(url, obj, timeout=60):
    req = urllib.request.Request(url, json.dumps(obj).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


class AudioRing:
    """Mono PCM of the program at 16 kHz (ASR) and 24 kHz (TTS references), indexed by PT; filled by a thread
    decoding the ingest chunks."""

    def __init__(self, buf, start=0):
        self.buf, self.base, self.lock, self.done = buf, None, threading.Lock(), False
        self.parts, self.n, self.hi = [], 0, []
        self.drop, self.drop_hi = 0, 0  # samples already discarded from the front (see trim)
        self.start, self.stop = start, threading.Event()
        self.processed = None

    def run(self):
        src = av.open(io.BufferedReader(ChunkReader(self.buf, start=self.start, stop=self.stop), buffer_size=1 << 20), format="mpegts")
        rs = av.AudioResampler(format="flt", layout="mono", rate=SR)
        rs_hi = av.AudioResampler(format="flt", layout="mono", rate=SR_HI)
        for fr in src.decode(audio=0):
            while (self.processed is not None and self.base is not None and
                   self.base + self.n / SR - self.processed > 90 and not self.stop.is_set()):
                time.sleep(0.05)
            if self.stop.is_set():
                break
            if self.base is not None and fr.pts is not None:
                gap = float(fr.pts * fr.time_base) - (self.base + self.n / SR)
                if gap > 0.2:  # the source skipped (live restart): silence keeps sample index == PT
                    with self.lock:
                        self.parts.append(np.zeros(int(round(gap * SR)), np.float32)); self.n += int(round(gap * SR))
                        self.hi.append(np.zeros(int(round(gap * SR_HI)), np.float32))
                    print(f"audio gap of {gap:.2f}s at PT {self.base + self.n / SR - gap:.2f}", flush=True)
            hi = [f.to_ndarray().reshape(-1).astype(np.float32) for f in rs_hi.resample(fr)]
            for f in rs.resample(fr):
                x = f.to_ndarray().reshape(-1).astype(np.float32)
                with self.lock:
                    if self.base is None and f.pts is not None:
                        self.base = float(f.pts * f.time_base)
                        self.processed = self.base
                    self.parts.append(x); self.n += len(x)
            with self.lock:
                self.hi += hi
        self.done = True
        src.close()

    @property
    def latest(self):
        with self.lock:
            return None if self.base is None else self.base + self.n / SR

    def get(self, t0, t1, hi=False):
        with self.lock:
            if hi:
                if len(self.hi) > 1:
                    self.hi = [np.concatenate(self.hi)]
                x, sr = (self.hi[0] if self.hi else np.zeros(0, np.float32)), SR_HI
            else:
                if len(self.parts) > 1:
                    self.parts = [np.concatenate(self.parts)]
                x, sr = (self.parts[0] if self.parts else np.zeros(0, np.float32)), SR
            d = self.drop_hi if hi else self.drop
            a, b = int(round((t0 - self.base) * sr)) - d, int(round((t1 - self.base) * sr)) - d
            return x[max(a, 0):max(b, 0)].copy()

    def trim(self, t):
        """Forget audio before PT t (a live run would otherwise keep ~575 MB per hour and re-join it every step)."""
        with self.lock:
            for attr, dattr, sr in (("parts", "drop", SR), ("hi", "drop_hi", SR_HI)):
                parts = getattr(self, attr)
                if not parts:
                    continue
                x = np.concatenate(parts)
                cut = int(round((t - self.base) * sr)) - getattr(self, dattr)
                if cut > 0:
                    x = x[cut:]; setattr(self, dattr, getattr(self, dattr) + cut)
                setattr(self, attr, [x])


def write_wav(path, x, sr):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


class VoiceRefs:
    """Per-speaker voice reference: first clip >= 3 s, replaced by longer ones (<= 12 s) until one >= 6 s is held.
    Each replacement is a new file, so a TTS request never sees a half-written reference. Also accumulates a
    speaker's audio into one >= 10 s clip for cloud cloning (MiniMax rejects shorter references)."""

    ACC = 10.0  # seconds collected before the long reference is written

    def __init__(self, folder):
        self.folder, self.ref, self.last = folder, {}, None
        self.acc, self.long_ref = {}, {}

    def offer(self, spk, x, sr):
        if spk not in self.long_ref:
            buf = self.acc.setdefault(spk, [])
            buf.append(x)
            if sum(len(a) for a in buf) / sr >= self.ACC:
                path = self.folder / f"ref_spk{spk}_long.wav"
                write_wav(path, np.concatenate(buf), sr)
                self.long_ref[spk] = path
                self.acc.pop(spk, None)
        d = len(x) / sr
        cur = self.ref.get(spk)
        if d < 3.0 or d > 12.0 or (cur and (cur[1] >= 6.0 or d <= cur[1])):
            return
        path = self.folder / f"ref_spk{spk}_{len(x)}.wav"
        write_wav(path, x, sr)
        self.ref[spk] = (path, d)
        self.last = path

    def get(self, spk):
        return self.ref.get(spk, (None,))[0]

    def long(self, spk):
        return self.long_ref.get(spk)


class Dubber:
    """One worker feeding the (serial) dubbing service, most urgent unit first; late dubs are dropped."""

    def __init__(self, write_event, log):
        self.write_event, self.log = write_event, log
        self.q, self.cv, self.ok = [], threading.Condition(), False
        try:
            self.ok = bool(json.load(urllib.request.urlopen(f"{DUB_URL}/health", timeout=2)).get("ok"))
        except Exception:
            pass
        if self.ok:
            threading.Thread(target=self.run, daemon=True).start()

    def submit(self, deadline, req, ev, out_win):
        with self.cv:
            self.q.append((deadline, req, ev, out_win)); self.q.sort(key=lambda r: r[0]); self.cv.notify()

    def run(self):
        while True:
            with self.cv:
                while not self.q:
                    self.cv.wait()
                deadline, req, ev, out_win = self.q.pop(0)
            rec = {"pt0": ev["pt0"], "dub": "skipped"}
            left = deadline - time.time()
            if left >= 2.0:
                t = time.time()
                try:
                    # a small model on a busy GPU can take a while; the dub service's own --timeout is 90 s in settings
                    r = post(f"{DUB_URL}/synthesize", req, timeout=min(300.0, left - 0.5))
                    rec.update(dub="late" if time.time() > deadline else "ok", tts_s=round(time.time() - t, 3),
                               natural_s=r.get("natural_s"), factor=r.get("factor"), clamped=r.get("clamped"),
                               audio_s=r.get("audio_s"), target_s=req["target_s"])
                    if rec["dub"] == "ok":
                        self.write_event(dict(ev, dub=out_win))
                except Exception as ex:
                    rec.update(dub="failed", err=str(ex)[:200])
            rec["left_s"] = round(deadline - time.time(), 3)
            self.log(rec)


class Speakers:
    def __init__(self, thr):
        self.thr, self.cent, self.n, self.last = thr, [], [], None

    def assign(self, emb, dur):
        if dur < 1.0 and self.last is not None:
            return self.last
        emb = np.asarray(emb)
        if self.cent:
            sims = [float(emb @ c) for c in self.cent]
            k = int(np.argmax(sims))
            if sims[k] >= self.thr:
                c = self.cent[k] * self.n[k] + emb
                self.cent[k] = c / np.linalg.norm(c); self.n[k] += 1
                self.last = k
                return k
        self.cent.append(emb); self.n.append(1); self.last = len(self.cent) - 1
        return self.last

    def nearest(self, k, usable):
        """The other speaker whose voice is most like speaker k's, among those usable(j) accepts, or None."""
        if k is None or k >= len(self.cent):
            return None
        sims = [(float(self.cent[k] @ c), j) for j, c in enumerate(self.cent) if j != k and usable(j)]
        return max(sims)[1] if sims else None


def split_sentences(words, max_len=12.0, back=4.0, pause=1.2):
    """Cut at sentence-final punctuation; a run of max_len s without any is cut at the longest pause in its last `back`
    s (not right after the word that crossed the limit: that left 1-word orphans like "of sport." dubbed on their own).
    A silence of `pause` s cuts too: windowed ASR sometimes drops the full stop, and two people's lines ran together
    ("I'm sorry" ... "Good ad-lib." came out as one line, ToS climax 10-12); the longest pause inside one sentence in
    the ToS clips was 0.64 s, and a cut-off fragment of the same speaker is joined to what follows anyway."""
    out, cur = [], []
    for w in words:
        if cur and w["s"] - cur[-1]["e"] >= pause:
            out.append(cur); cur = []
        cur.append(w)
        if w["w"].rstrip().endswith((".", "?", "!")):
            out.append(cur); cur = []
        elif cur[-1]["e"] - cur[0]["s"] >= max_len:
            ks = [k for k in range(1, len(cur)) if cur[k]["s"] >= cur[-1]["e"] - back]
            k = max(ks, key=lambda k: cur[k]["s"] - cur[k - 1]["e"]) if ks else len(cur)
            out.append(cur[:k]); cur = cur[k:]
    return out, cur


def is_fragment(ws):
    return ws[-1]["e"] - ws[0]["s"] < 1.5 or len(ws) < 4 or not ws[-1]["w"].rstrip().endswith((".", "?", "!"))


GAP_MIN = 1.5  # a hole longer than this between committed sentences gets a second ASR pass


def _rms(a):
    return float(np.sqrt(np.mean(np.asarray(a, np.float32) ** 2))) if len(a) else 0.0


def recover_holes(x, commit, t1, done, clips, tag):
    """Parakeet can drop a whole sentence depending on where the window starts (docs/dev/实测-漏句.md), and one
    pass per window leaves that content lost for good. Re-run ASR on any gap between committed sentences that is
    long enough to hold a sentence and really has speech in it; hidden silence and breath are skipped by the RMS
    gate. Returns `done` with the recovered sentences spliced back in, sorted by start time."""
    if len(done) < 2:
        return done
    speech = [_rms(x[max(0, int((s[0]["s"] - commit) * SR)):max(0, int((s[-1]["e"] - commit) * SR))]) for s in done]
    floor = max(0.004, 0.25 * float(np.mean(speech))) if speech else 0.004
    out = list(done)
    for i, (a, b) in enumerate(zip(done, done[1:])):
        h0, h1 = a[-1]["e"], b[0]["s"]
        if h1 - h0 < GAP_MIN:
            continue
        seg = x[max(0, int((h0 - commit) * SR)):max(0, int((h1 - commit) * SR))]
        if len(seg) < SR * 0.5 or _rms(seg) < floor:
            continue
        hwav = clips / f"hole_{tag}_{i:02d}.wav"
        write_wav(hwav, seg, SR)
        try:
            r = post(f"{ASR_URL}/asr", {"wav": settings.asr_path(hwav)})
        except Exception as ex:
            print(f"hole rescan failed: {ex}", flush=True)
            continue
        finally:
            hwav.unlink(missing_ok=True)
        got = [{"w": w["w"], "s": h0 + w["s"], "e": h0 + w["e"]} for w in r["words"]]
        sents, _ = split_sentences(got)
        for s in sents:
            if s[0]["s"] >= h0 - 0.3 and s[-1]["e"] <= h1 + 0.3 and s[-1]["e"] <= t1 - TAIL_GUARD:
                out.append(s)
    out.sort(key=lambda s: s[0]["s"])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("buf"); ap.add_argument("events"); ap.add_argument("config")
    ap.add_argument("--anchor", default=None); ap.add_argument("--log", default=None)
    ap.add_argument("--clips", default=".tmp/live/clips")
    ap.add_argument("--keep-dubs", type=int, default=0,
                    help="delete dub clips this many units back (0 = keep all; the app's player can rewind into them)")
    a = ap.parse_args()
    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    mt.TARGET_CPS = float(cfg.get("mt_target_cps", 5.0))
    mt.GLOSSARY = cfg.get("glossary", mt.GLOSSARY)
    mt.NAMES = cfg.get("names", mt.NAMES)
    mt.DOMAIN = cfg.get("domain", mt.DOMAIN)
    # 0.3, not the model card's 0.7: replayed on Sky (bench/mt_replay.py, docs/dev/实测-M2.md) it beat 0.7 on 10 of 58
    # judged lines and lost 2, and the odd one-off mistranslations at 0.7 did not recur
    mt.TEMPERATURE = float(cfg.get("mt_temperature", 0.3))
    # context = the previous 8 units' English only (replayed on Sky 09-30: beat 3 units with their broadcast
    # translations on 10 of 58 judged lines, lost 5; terms stayed as consistent; copying the previous line went away)
    mt.PREV_UNITS = int(cfg.get("mt_context_units", 8))
    key = cfg.get("mt_model") or settings.get()["mt"]["default"]
    model = mt.models()[key]
    mt.STYLE = model["style"]
    ctx_zh = bool(cfg.get("mt_context_zh", False))
    def make_chat():
        if not model.get("api"):
            return None
        from .mt_chat import ChatMT
        return ChatMT(model.get("model", ""), model["api"], domain=mt.DOMAIN, names=mt.NAMES, glossary=mt.GLOSSARY,
                      temperature=float(cfg.get("mt_api_temperature", 1.3)), ctx_window=model.get("ctx", 1_000_000),
                      compact_at=cfg.get("mt_compact_at"), log_path=Path(a.events).with_name("mt_api.jsonl"),
                      thinking=cfg.get("mt_api_thinking", "off"), prompt=cfg.get("mt_api_prompt", "v5"))
    chat = make_chat()
    delay = float(cfg.get("delay_s", 30))
    clips = Path(a.clips); clips.mkdir(parents=True, exist_ok=True)
    anchor_path = Path(a.anchor) if a.anchor else Path(a.events).with_name("anchor.json")
    log = open(a.log or Path(a.events).with_name("timing.jsonl"), "a", encoding="utf-8")

    mt_url = settings.url("mt")
    for _ in range(90):  # services must be up: ASR and llama-server (started here if missing)
        try:
            if json.load(urllib.request.urlopen(f"{ASR_URL}/health", timeout=2)).get("ok"):
                break
        except Exception:
            time.sleep(1)
    try:
        urllib.request.urlopen(f"{mt_url}/health", timeout=2)
        running = True
    except Exception:
        running = False
    if chat:
        print(f"translation: {model['model']} online, thinking {chat.thinking}, compaction at {chat.compact_at} prompt tokens",
              flush=True)
    elif running:  # a server left from another run may hold a different model: say so, don't silently use it
        try:
            path = json.load(urllib.request.urlopen(f"{mt_url}/props", timeout=2)).get("model_path", "")
            if Path(path).name != Path(mt.gguf_path(key)).name:
                print(f"WARNING: llama-server at {mt_url} runs {path}, config wants {mt.gguf_path(key)}; "
                      f"stop it to let the processor start the right one", flush=True)
        except Exception:
            pass
    else:
        subprocess.Popen(mt.llama_argv(key), stdout=subprocess.DEVNULL, stderr=open(clips / "llama.log", "w"))
        for _ in range(120):
            try:
                urllib.request.urlopen(f"{mt_url}/health", timeout=2); break
            except Exception:
                time.sleep(1)

    lock = threading.Lock()

    def log_rec(rec):
        with lock:
            log.write(json.dumps(rec, ensure_ascii=False) + "\n"); log.flush()

    def write_event(ev):
        with lock, open(a.events, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")

    refs = VoiceRefs(clips)
    dubber = Dubber(write_event, log_rec)
    if not cfg.get("dub", True):  # the session turned dubbing off: subtitles only
        dubber.ok = False
    print("dubbing service", "up" if dubber.ok else "not reachable: subtitles only", flush=True)
    ring = AudioRing(a.buf)
    threading.Thread(target=ring.run, daemon=True).start()
    spk = Speakers(float(cfg.get("speaker_threshold", 0.25)))
    units, zh = [], []           # emitted units and their translations (context for the next ones)
    minimax = settings.get().get("dub", {}).get("backend") == "minimax"
    different_voices = bool(cfg.get("different_voices"))   # per-speaker clone (new voice) or one cached voice
    need_long = minimax and different_voices                # a cloud clone needs a >= 10 s reference
    dub_hold = {}                # spk -> units waiting for that reference
    pending, pending_since = [], None
    commit = None
    win_no = 0
    anchor = None
    source_path = Path(a.events).with_name("source.json")
    request_path = Path(a.events).with_name("priority.json")
    progress_path = Path(a.events).with_name("progress.json")
    is_vod = False
    request_id, range_start, coverage, unit_no = None, None, [], 0

    def save_progress(end, done=False):
        nonlocal coverage
        if range_start is not None and end > range_start:
            ranges = sorted(coverage + [[range_start, end]])
            merged = []
            for start, stop in ranges:
                if merged and start <= merged[-1][1] + 0.5:
                    merged[-1][1] = max(merged[-1][1], stop)
                else:
                    merged.append([start, stop])
            coverage = merged
        tmp = progress_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"ranges": coverage, "position": end, "done": done}), encoding="utf-8")
        # Windows: a reader (the backend's /api/status) can hold progress.json open at this instant; retry briefly
        for attempt in range(5):
            try:
                tmp.replace(progress_path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05)

    def arrival(pt):
        return None if not anchor else anchor["T0"] + (pt - anchor["p0"])

    def emit(sent_group, tail_text):
        """Translate one unit built from ASR words and append its event."""
        words = [w for s in sent_group for w in s["words"]]
        emit_unit({"s": words[0]["s"], "e": words[-1]["e"],
                   "en": mt.fix_names(" ".join(w["w"] for w in words)),
                   "spk": sent_group[0]["spk"]}, tail_text, sent_group[-1]["committed"])

    def emit_unit(u, tail_text, committed=None):
        nonlocal unit_no
        """Translate one unit (from ASR words or a subtitle cue) and append its event."""
        seq = units + [u] + ([{"s": u["e"], "e": u["e"] + 3, "en": tail_text}] if tail_text else [])
        t = time.time()
        budget = max(mt.MIN_BUDGET, int((u["e"] - u["s"]) * mt.CPS))
        if chat:  # fix-ups are further turns of the same conversation, so its cached prefix never changes
            try:
                aim = max(4, int((u["e"] - u["s"]) * mt.TARGET_CPS)) if mt.TARGET_CPS else None
                out, _ = chat.translate(u["en"], tail_text, budget, aim, dur=u["e"] - u["s"])
                if mt.echoed(out, u["en"], seq, zh + [""], len(units), latin=False):
                    out, _ = chat.redo_no_repeat()
                if mt.zh_len(out) > budget + chat.slack:
                    new, _ = chat.shorten(budget, mt.zh_len(out))
                    out = new if new and mt.zh_len(new) < mt.zh_len(out) else out
            except Exception as ex:  # API down or too slow: this unit airs with the English line only
                print(f"MT API failed: {type(ex).__name__}: {ex}", flush=True)
                out = ""
        else:
            out = mt.ask_llama(mt.prompt(seq, zh + [""], len(units), with_prev_zh=ctx_zh)[0])
            hits = mt.echoed(out, u["en"], seq, zh + [""], len(units))
            if hits:  # repeats an already-broadcast line: again without that line in the context
                out = mt.ask_llama(mt.prompt(seq, zh + [""], len(units), with_prev_zh=ctx_zh, drop=set(hits),
                                              no_repeat=True)[0])
            if mt.STYLE == "index":
                out = mt.shorten(u["en"], out, budget)
        units.append(u); zh.append(out)
        ev = {"pt0": round(u["s"], 3), "pt1": round(u["e"], 3), "zh": out, "en": u["en"], "dub": None, "spk": u["spk"]}
        write_event(ev)
        now = time.time()
        if dubber.ok and anchor and out.strip() and u["e"] - u["s"] >= 0.8:
            unit_no += 1
            n = unit_no
            (clips / f"unit_{n - 300:05d}.wav").unlink(missing_ok=True)  # long synthesized; voice references are kept
            if a.keep_dubs and not is_vod:
                (clips / f"dub_{n - a.keep_dubs:05d}.wav").unlink(missing_ok=True)
            x_hi = ring.get(u["s"] - 0.05, u["e"] + 0.05, hi=True)
            emo = clips / f"unit_{n:05d}.wav"
            write_wav(emo, x_hi, SR_HI)
            refs.offer(u["spk"], x_hi, SR_HI)
            spk_ref = refs.get(u["spk"]) or emo
            emo_ref = emo
            if len(x_hi) / SR_HI < MIN_REF_S:
                # the service rejects references under 1 s: a short unit borrows this speaker's reference, else that
                # of the speaker who sounds most like it (a short line often opens a cluster of its own; taking the
                # latest reference of anyone gave a man's line the woman's voice), else any (wrong voice beats none)
                near = spk.nearest(u["spk"], lambda j: refs.get(j) is not None)
                emo_ref = spk_ref = refs.get(u["spk"]) or (near is not None and refs.get(near)) or refs.last or emo
            x = ring.get(u["s"], u["e"])
            gain = float(np.clip(np.sqrt(np.mean(x ** 2)) / DUB_RMS, 0.3, 2.0)) if len(x) else 1.0
            out_wav = clips / f"dub_{n:05d}.wav"
            req = {"id": f"unit-{n:05d}", "text": out, "lang": "zhen" if any("a" <= c.lower() <= "z" for c in out) else "zh",
                   "spk_ref": lpath(spk_ref), "emo_ref": lpath(emo_ref), "target_s": round(u["e"] - u["s"], 3),
                   "out": lpath(out_wav),
                   # the 0.5B VoxCPM needs the transcript of the prompt clip; emo_ref is this line's own
                   # English audio, so its ASR text (u["en"]) is that transcript. Any other ref has none.
                   "prompt_text": u["en"] if emo_ref == emo else None,
                   "cached_voice": minimax and not different_voices}
            deadline = anchor["T0"] + delay + (u["s"] - anchor["p0"]) - 1.0  # playout polls events every 0.5 s
            if is_vod:
                # 点播没有直播那种实时截止，慢一点的配音（如 6 GB 卡上的 0.5B 模型）也要等到
                deadline = time.time() + float(cfg.get("dub_deadline_s", 7200))
            out_win = str(out_wav.resolve()).replace("\\", "/")
            long_ref = refs.long(u["spk"]) if need_long else None
            if need_long and long_ref is None:
                # MiniMax voice cloning needs >= 10 s: hold this line until the speaker's audio accumulates
                dub_hold.setdefault(u["spk"], []).append((deadline, req, dict(ev, gain=round(gain, 3)), out_win))
            else:
                if need_long:
                    req["spk_ref"] = lpath(long_ref)
                    for d0, r0, e0, o0 in dub_hold.pop(u["spk"], []):
                        r0["spk_ref"] = lpath(long_ref)
                        dubber.submit(d0, r0, e0, o0)
                dubber.submit(deadline, req, dict(ev, gain=round(gain, 3)), out_win)
        rec = {"pt0": ev["pt0"], "pt1": ev["pt1"], "spk": u["spk"], "committed": round(committed or time.time(), 3),
               "mt_s": round(now - t, 3), "written": round(now, 3)}
        if anchor:
            rec["lag_s"] = round(now - arrival(u["e"]), 3)                       # end of speech -> event written
            rec["slack_s"] = round(anchor["T0"] + delay + (u["s"] - anchor["p0"]) - now, 3)  # time left before air
        log_rec(rec)
        print(f"[{time.strftime('%H:%M:%S')}] spk{u['spk']} {u['s']:.1f}-{u['e']:.1f} lag {rec.get('lag_s')} "
              f"slack {rec.get('slack_s')} | {out}", flush=True)

    def flush_hold():
        """Submit the lines held back for a >= 10 s clone reference (short speakers fall back to what they have)."""
        for sk, items in list(dub_hold.items()):
            ref = refs.long(sk) or refs.get(sk)
            for d0, r0, e0, o0 in items:
                if ref:
                    r0["spk_ref"] = lpath(ref)
                dubber.submit(d0, r0, e0, o0)
            dub_hold.pop(sk, None)

    if cfg.get("subtitle"):
        cues = load_subtitle(settings.path(cfg["subtitle"]))
        print(f"subtitles: {len(cues)} cues from {cfg['subtitle']}", flush=True)
        for _ in range(600):                       # ingest writes the anchor with the first chunk
            if anchor_path.exists():
                break
            time.sleep(0.1)
        if anchor_path.exists():
            anchor = json.loads(anchor_path.read_text(encoding="utf-8"))
        is_vod = bool(cfg.get("ahead", False))
        range_start = 0.0
        for i, cue in enumerate(cues):
            while not ring.done and (ring.latest is None or ring.latest < cue["e"] + 0.05):
                time.sleep(0.1)
            x = ring.get(cue["s"], cue["e"])
            wav = clips / f"cue_{i:05d}.wav"
            write_wav(wav, x, SR)
            try:
                emb = post(f"{ASR_URL}/embed", {"wav": settings.asr_path(wav),
                                                "spans": [[0.0, len(x) / SR]]})["emb"][0]
            except Exception as ex:
                print(f"cue {i} embed failed: {ex}", flush=True)
                emb = None
            finally:
                wav.unlink(missing_ok=True)
            sp = spk.assign(emb, cue["e"] - cue["s"]) if emb is not None else 0
            tail = cues[i + 1]["text"] if i + 1 < len(cues) else ""
            emit_unit({"s": cue["s"], "e": cue["e"], "en": mt.fix_names(cue["text"]), "spk": sp},
                      tail, time.time())
            save_progress(cue["e"])
        if cues:
            flush_hold()
            save_progress(cues[-1]["e"], done=True)
        while True:
            time.sleep(1)

    while True:
        time.sleep(0.05 if is_vod else STEP)
        if source_path.exists():
            try:
                is_vod = cfg.get("ahead", False) and not json.loads(source_path.read_text(encoding="utf-8"))["is_live"]
            except (OSError, ValueError, KeyError):
                pass
        if is_vod and request_path.exists():
            try:
                request = json.loads(request_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                request = {}
            if request.get("id") and request["id"] != request_id:
                request_id = request["id"]
                ring.stop.set()
                ring = AudioRing(a.buf, start=request["segment"])
                threading.Thread(target=ring.run, daemon=True).start()
                commit, range_start, pending = None, None, []
                units.clear(); zh.clear()
                chat = make_chat()
        if anchor is None and anchor_path.exists():
            anchor = json.loads(anchor_path.read_text(encoding="utf-8"))
        latest = ring.latest
        if latest is None:
            continue
        if commit is None:
            assert ring.base is not None
            commit = ring.base
            range_start = commit
        if pending and time.time() - pending_since > 4.0:   # don't hold a fragment forever
            emit(pending, ""); pending = []
        if latest - commit < MIN_WINDOW and not (ring.done and latest - commit > 0.5):
            if ring.done:
                if not is_vod:
                    break
                flush_hold()
                save_progress(latest, done=True)
                time.sleep(0.5)
            continue
        t1 = min(latest, commit + WINDOW)
        x = ring.get(commit, t1)
        win_no += 1
        (clips / f"win_{win_no - 1:05d}.wav").unlink(missing_ok=True)  # ~1 MB a step: gigabytes over a live run
        wav = clips / f"win_{win_no:05d}.wav"
        write_wav(wav, x, SR)
        res = post(f"{ASR_URL}/asr", {"wav": settings.asr_path(wav)})
        words = [{"w": w["w"], "s": commit + w["s"], "e": commit + w["e"]} for w in res["words"]]
        sents, tail = split_sentences(words)
        full = t1 - commit >= WINDOW - 0.5
        if full and not words:  # a whole window of silence / music / gap padding: move past it, or we'd resend it forever
            commit = t1 - TAIL_GUARD
            ring.processed = commit
            save_progress(commit)
            ring.trim(commit - 90)
            continue
        done = [s for s in sents if s[-1]["e"] <= t1 - TAIL_GUARD]
        if full and not done and (sents or tail):  # no punctuation for a whole window: force a cut
            done = sents or [tail[: max(1, len(tail) * 2 // 3)]]
        rest = [w for s in sents[len(done):] for w in s] + ([] if (full and not sents) else tail)
        tail_text = " ".join(w["w"] for w in rest)
        if not done:
            if ring.done and latest - commit < WINDOW:
                done, tail_text = sents + ([tail] if tail else []), ""
                if not done:  # the source ended on silence: nothing left to commit (10-04: done[-1] crashed here)
                    commit = latest
                    ring.processed = commit
                    if is_vod:
                        save_progress(commit, done=True)
                        continue
                    break
            else:
                continue
        done = recover_holes(x, commit, t1, done, clips, f"{win_no:05d}")
        spans = [[s[0]["s"] - commit, s[-1]["e"] - commit] for s in done]
        embs = post(f"{ASR_URL}/embed", {"wav": settings.asr_path(wav), "spans": spans})["emb"]
        now = time.time()
        processed_sents = []
        for s, e in zip(done, embs):
            if is_vod and request_path.exists():
                try:
                    if json.loads(request_path.read_text(encoding="utf-8")).get("id") != request_id:
                        break
                except (OSError, ValueError):
                    pass
            processed_sents.append(s)
            sent = {"words": s, "spk": spk.assign(e, s[-1]["e"] - s[0]["s"]), "committed": now}
            if pending and pending[0]["spk"] == sent["spk"] and s[-1]["e"] - pending[0]["words"][0]["s"] <= 12.0:
                pending.append(sent)
                if not is_fragment(s):
                    emit(pending, tail_text); pending = []
                continue
            if pending:
                emit(pending, tail_text); pending = []
            if is_fragment(s):
                pending, pending_since = [sent], time.time()
            else:
                emit([sent], tail_text)
        if not processed_sents:
            continue
        commit = processed_sents[-1][-1]["e"]
        if is_vod and pending:
            emit(pending, tail_text); pending = []
        ring.processed = commit
        save_progress(commit)
        # every window: units reach back at most ~16 s before commit (held fragments); keeping only ~90 s
        # stops a long VOD from holding the whole decoded audio (the 15-minute video died in a 50 MiB concat)
        ring.trim(commit - 90)
        if ring.done and latest - commit < 0.5:
            if not is_vod:
                break
            flush_hold()
            save_progress(latest, done=True)
    if pending:
        emit(pending, "")
    flush_hold()
    while dubber.ok and dubber.q:
        time.sleep(1)
    time.sleep(5 if dubber.ok else 0)
    print("processor ended", flush=True)


if __name__ == "__main__":
    main()
