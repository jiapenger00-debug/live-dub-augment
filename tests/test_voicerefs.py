import numpy as np

from livedub.processor import VoiceRefs


def test_voicerefs_accumulates_long_reference(tmp_path):
    refs = VoiceRefs(tmp_path)
    # three 4 s clips per speaker: the ref (>= 3 s) is kept, but the long clone reference needs >= 10 s
    for i in range(3):
        refs.offer(0, np.zeros(4 * 24000, np.float32), 24000)
        if i < 2:
            assert refs.long(0) is None
    long = refs.long(0)
    assert long is not None and long.exists()
    assert refs.get(0) is not None
    # another speaker never gets the first one's long reference
    assert refs.long(1) is None


def test_voicerefs_long_keeps_first_clip(tmp_path):
    refs = VoiceRefs(tmp_path)
    refs.offer(0, np.zeros(12 * 24000, np.float32), 24000)
    first = refs.long(0)
    refs.offer(0, np.zeros(12 * 24000, np.float32), 24000)
    assert refs.long(0) == first          # written once (the clone voice is reused)
