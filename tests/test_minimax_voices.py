import json

import numpy as np
import soundfile as sf

from dubsvc.minimax_backend import MiniMaxBackend, voice_gender


def _tone(path, f0):
    sr = 24000
    t = np.arange(sr) / sr
    x = 0.3 * (np.sin(2 * np.pi * f0 * t) + 0.4 * np.sin(2 * np.pi * 2 * f0 * t)
               + 0.2 * np.sin(2 * np.pi * 3 * f0 * t))
    sf.write(str(path), x.astype(np.float32), sr)
    return path


def test_gender_from_pitch(tmp_path):
    assert voice_gender(*sf.read(str(_tone(tmp_path / "m.wav", 120)), dtype="float32"))[0] == "male"
    assert voice_gender(*sf.read(str(_tone(tmp_path / "f.wav", 220)), dtype="float32"))[0] == "female"


def test_old_cache_of_plain_voice_ids_still_loads(tmp_path):
    f = tmp_path / "voices.json"
    f.write_text(json.dumps({"sha": "ldold"}), encoding="utf-8")
    assert MiniMaxBackend("key", voices_file=f).cache == {"sha": {"voice_id": "ldold"}}


def test_cached_voice_matches_the_speakers_gender(tmp_path, monkeypatch):
    voices = tmp_path / "voices.json"
    voices.write_text(json.dumps({
        "a": {"voice_id": "vf-old", "gender": "female"},
        "b": {"voice_id": "vm", "gender": "male"},
        "c": {"voice_id": "vf-new", "gender": "female"},
    }), encoding="utf-8")
    b = MiniMaxBackend("key", voices_file=voices)
    male = _tone(tmp_path / "male.wav", 120)
    female = _tone(tmp_path / "female.wav", 220)
    used = []

    def fake_tts(text, vid):
        used.append(vid)
        return np.zeros(2400, dtype=np.float32), 24000

    monkeypatch.setattr(b, "_tts", fake_tts)
    b.synth("你好", str(male), cached_voice=True)
    b.synth("你好", str(female), cached_voice=True)
    assert used == ["vm", "vf-new"]          # newest cached voice of the speaker's gender


def test_a_deleted_cached_voice_falls_through_to_the_next_one(tmp_path, monkeypatch):
    voices = tmp_path / "voices.json"
    voices.write_text(json.dumps({"a": {"voice_id": "vf-old", "gender": "female"},
                                  "b": {"voice_id": "vf-new", "gender": "female"}}), encoding="utf-8")
    b = MiniMaxBackend("key", voices_file=voices)
    female = _tone(tmp_path / "f.wav", 220)
    calls = []

    def fake_tts(text, vid):
        calls.append(vid)
        if vid == "vf-new":
            raise RuntimeError("MiniMax /t2a_v2: 2037 voice not found")
        return np.zeros(2400, dtype=np.float32), 24000

    monkeypatch.setattr(b, "_tts", fake_tts)
    b.synth("你好", str(female), cached_voice=True)
    assert calls == ["vf-new", "vf-old"]
