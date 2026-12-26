import numpy as np

from livedub.playout import SR, mix_audio


class OneEvent:
    def __init__(self, e):
        self.e = e

    def around(self, t0, t1):
        return [(0, self.e)], {0: None}


EV = {"pt0": 0.5, "pt1": 1.5, "audio": np.zeros(100, np.float32)}


def test_mix_audio_ducks_only_vocals_with_stems():
    n = 2 * SR
    pcm = np.zeros((2, n), np.float32)
    vocals = np.full((2, n), 0.5, np.float32)
    accomp = np.full((2, n), 0.1, np.float32)
    mix_audio(pcm, 0.0, OneEvent(EV), -60.0, vocals, accomp)
    quiet, mid = int(0.05 * SR), int(1.0 * SR)
    assert abs(pcm[0, quiet] - 0.6) < 1e-4      # no dub: original unchanged
    assert abs(pcm[0, mid] - 0.1) < 1e-3        # under the dub: vocals muted, accompaniment untouched


def test_mix_audio_without_stems_ducks_the_whole_original():
    n = 2 * SR
    pcm = np.full((2, n), 0.6, np.float32)
    mix_audio(pcm, 0.0, OneEvent(EV), -60.0)
    quiet, mid = int(0.05 * SR), int(1.0 * SR)
    assert abs(pcm[0, quiet] - 0.6) < 1e-4
    assert abs(pcm[0, mid]) < 1e-3
