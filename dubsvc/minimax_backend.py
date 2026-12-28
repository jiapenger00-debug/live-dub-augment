"""MiniMax cloud TTS backend for dubsvc: voice cloning + speech synthesis over the REST API (no GPU, no model
download).

A speaker's reference clip (spk_ref; MiniMax rejects clips under 10 s, the processor accumulates one) is uploaded
once and cloned into a voice_id (billed once per voice when first used, 9.9 CNY); each line is synthesized with
speech-2.8-turbo. With cached_voice (the shared-voice mode) no clone is made: the newest cached voice whose
gender matches the speaker's reference pitch is reused. Duration control is the same as the VoxCPM path:
synthesize at natural pace, trim, factor = target_s / natural length (clamped 0.85-1.10), then WSOLA time-stretch
(audiotsm).
"""
import hashlib
import io
import json
import time
from pathlib import Path

import numpy as np
import requests

from dubsvc.audio import trim_silence
from dubsvc.voxcpm_backend import stretch

BASE = "https://api.minimax.cn/v1"
FMIN, FMAX = 0.85, 1.10
F0_SPLIT = 165.0   # Hz: a median pitch below this is a male voice (female speech is roughly 165-255 Hz)


def pitch_median(x, sr, fmin=70.0, fmax=350.0, thresh=0.15):
    """Median fundamental frequency of the voiced frames (YIN), None when nothing was voiced."""
    x = np.asarray(x, dtype=np.float32).reshape(-1)
    x = x - x.mean()
    frame, hop = int(0.04 * sr), int(0.02 * sr)
    tau_min, tau_max = max(1, int(sr / fmax)), int(sr / fmin)
    if len(x) <= frame + 2:
        return None
    f0s = []
    for i in range(0, len(x) - frame, hop):
        seg = x[i:i + frame]
        if float(np.sqrt(np.mean(seg ** 2))) < 0.01:
            continue
        w = frame
        nfft = 2 * w
        s = np.fft.rfft(seg, nfft)
        r = np.fft.irfft(s * np.conj(s))[:tau_max + 1]      # sum seg[j]*seg[j+tau]
        c = np.concatenate([[0.0], np.cumsum(seg.astype(np.float64) ** 2)])
        t = np.arange(tau_max + 1)
        d = c[w - t] + (c[w] - c[t]) - 2 * r                  # difference function of YIN
        d[0] = 0.0
        run = np.cumsum(d[1:])
        cm = np.ones_like(d)
        cm[1:] = d[1:] * np.arange(1, tau_max + 1) / np.maximum(run, 1e-12)
        sub = cm[tau_min:tau_max]
        below = np.nonzero(sub < thresh)[0]
        tau = tau_min + (int(below[0]) if len(below) else int(np.argmin(sub)))
        f0s.append(sr / tau)
    return float(np.median(f0s)) if f0s else None


def voice_gender(x, sr):
    """'male' / 'female' from the median pitch, None when no voiced frames were found."""
    f0 = pitch_median(x, sr)
    if f0 is None:
        return None, None
    return ("female" if f0 >= F0_SPLIT else "male"), round(f0, 1)


class MiniMaxBackend:
    def __init__(self, api_key, model="speech-2.8-turbo", clone_model="speech-2.8-hd", voices_file=None):
        self.key = api_key
        self.model = model
        self.clone_model = clone_model
        self.h = {"Authorization": f"Bearer {api_key}"}
        self.voices = {}          # spk_ref path -> voice_id
        self.voices_file = Path(voices_file) if voices_file else None
        self.cache = self._load_cache()   # sha1 of the upload audio -> {"voice_id", "gender", "f0"}
        self._refs = {}                   # ref path -> (gender, f0), estimated once per reference clip
        self.sr = 24000           # we request 24 kHz mono wav

    def _load_cache(self):
        try:
            raw = json.loads(self.voices_file.read_text(encoding="utf-8")) if self.voices_file else {}
        except (OSError, ValueError):
            return {}
        # older files stored just the voice_id string; entries from now on carry the voice's gender
        return {k: (v if isinstance(v, dict) else {"voice_id": v}) for k, v in raw.items()}

    def _ref_info(self, ref):
        key = str(ref)
        if key not in self._refs:
            try:
                import soundfile as sf
                x, sr = sf.read(key, dtype="float32")
                if x.ndim > 1:
                    x = x[:, 0]
                self._refs[key] = voice_gender(x[: int(12 * sr)], sr)
            except Exception:
                self._refs[key] = (None, None)
        return self._refs[key]

    def _cached_voices(self, spk_ref):
        """Cached voice ids, newest first, the speaker's gender ahead of the rest."""
        entries = list(self.cache.values())
        g = self._ref_info(spk_ref)[0]
        same = [e for e in entries if g and e.get("gender") == g]
        return [e["voice_id"] for e in reversed(same)] + [e["voice_id"] for e in reversed(entries) if e not in same]

    def _save_cache(self):
        if self.voices_file:
            try:
                self.voices_file.parent.mkdir(parents=True, exist_ok=True)
                self.voices_file.write_text(json.dumps(self.cache, ensure_ascii=False, indent=1), encoding="utf-8")
            except OSError:
                pass

    def _post(self, path, body):
        r = requests.post(BASE + path, headers={**self.h, "Content-Type": "application/json"}, json=body,
                          timeout=180)
        r.raise_for_status()
        j = r.json()
        br = j.get("base_resp") or {}
        if br.get("status_code") not in (0, None):
            raise RuntimeError(f"MiniMax {path}: {br.get('status_code')} {br.get('status_msg')}")
        return j

    def _clone_audio(self, ref):
        """MiniMax rejects references under 10 s (2037): zero-pad a shorter clip to 10 s and upload that."""
        import soundfile as sf
        x, sr = sf.read(str(ref), dtype="float32")
        if x.ndim > 1:
            x = x[:, 0]
        if len(x) / sr >= 10.0:
            return Path(ref)
        x = np.concatenate([x, np.zeros(int(round(10.0 * sr)) - len(x), np.float32)])
        out = Path(str(ref)).with_suffix(".pad10.wav")
        sf.write(str(out), x, sr, subtype="PCM_16")
        return out

    def _voice(self, ref, refresh=False):
        key = str(ref)
        if not refresh and key in self.voices:
            return self.voices[key]
        up = self._clone_audio(ref)
        digest = hashlib.sha1(up.read_bytes()).hexdigest()
        if not refresh and digest in self.cache:
            vid = self.cache[digest]["voice_id"]
            self.voices[key] = vid
            return vid
        with open(up, "rb") as f:
            r = requests.post(BASE + "/files/upload", headers=self.h, data={"purpose": "voice_clone"},
                              files={"file": (up.name, f)}, timeout=120)
        r.raise_for_status()
        j = r.json()
        br = j.get("base_resp") or {}
        if br.get("status_code") not in (0, None):
            raise RuntimeError(f"MiniMax upload: {br.get('status_code')} {br.get('status_msg')}")
        fid = j["file"]["file_id"]
        vid = "ld" + hashlib.sha1(f"{key}{time.time()}".encode()).hexdigest()[:16]
        self._post("/voice_clone", {"file_id": fid, "voice_id": vid, "model": self.clone_model, "text": "你好。"})
        self.voices[key] = vid
        g, f0 = self._ref_info(up)
        self.cache[digest] = {"voice_id": vid, "gender": g, "f0": f0}
        self._save_cache()
        return vid

    def _tts(self, text, voice_id):
        j = self._post("/t2a_v2", {
            "model": self.model, "text": text, "stream": False,
            "voice_setting": {"voice_id": voice_id, "speed": 1.0, "vol": 1.0, "pitch": 0},
            "audio_setting": {"sample_rate": self.sr, "bitrate": 128000, "format": "wav", "channel": 1}})
        audio_hex = (j.get("data") or {}).get("audio")
        if not audio_hex:
            raise RuntimeError("MiniMax t2a returned no audio")
        import soundfile as sf
        x, sr = sf.read(io.BytesIO(bytes.fromhex(audio_hex)), dtype="float32")
        if x.ndim > 1:
            x = x[:, 0]
        return x.astype(np.float32), int(sr)

    def synth(self, text, spk_ref, emo_ref=None, target_s=None, lang="zh", keep_ms=30, prompt_text=None,
              cached_voice=False):
        t0 = time.time()
        x = None
        sr = 0
        if cached_voice and self.cache:
            # reuse an already-cloned voice (no new clone charge): a speaker's gender first, newest voice first;
            # a voice deleted after 7 days unused ("not found") is skipped for the next cached one
            last = None
            for vid in self._cached_voices(spk_ref):
                try:
                    x, sr = self._tts(text, vid)
                    break
                except RuntimeError as ex:
                    if "not found" not in str(ex):
                        raise
                    last = ex
            if x is None:
                raise last or RuntimeError("no usable cached voice")
        else:
            vid = self._voice(spk_ref)
            # a freshly cloned voice takes a few seconds before /t2a_v2 accepts it ("voice not found"): re-clone
            # once and retry
            for attempt in range(6):
                try:
                    x, sr = self._tts(text, vid)
                    break
                except RuntimeError as ex:
                    if "not found" not in str(ex) or attempt == 5:
                        raise
                    if attempt == 3:
                        vid = self._voice(spk_ref, refresh=True)
                    else:
                        time.sleep(2)
        gen_s = time.time() - t0
        x = np.asarray(x, dtype=np.float32).reshape(-1)
        raw_s = len(x) / sr
        x, lead = trim_silence(x, sr, keep_ms=keep_ms)
        natural = len(x) / sr
        factor, clamped = 1.0, False
        if target_s and natural > 0:
            f = float(target_s) / natural
            factor = min(max(f, FMIN), FMAX)
            clamped = factor != f
            if abs(factor - 1.0) > 0.01:
                x = stretch(x, factor)
        return dict(wav=x, sr=sr, natural_s=round(natural, 3), factor=round(factor, 3), clamped=clamped,
                    raw_s=round(raw_s, 3), audio_s=round(len(x) / sr, 3), lead_cut_s=round(lead, 3),
                    gen_s=round(gen_s, 3))
