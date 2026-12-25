from livedub.subs import load_subtitle


def test_load_subtitle_srt(tmp_path):
    srt = tmp_path / "a.srt"
    srt.write_text(
        "1\n00:00:01,000 --> 00:00:03,500\nHello <i>world</i>.\n\n"
        "2\n00:00:04,000 --> 00:00:06,000\nSecond line\nwrapped.\n\n",
        encoding="utf-8",
    )
    cues = load_subtitle(srt)
    assert [c["text"] for c in cues] == ["Hello world.", "Second line wrapped."]
    assert (cues[0]["s"], cues[0]["e"]) == (1.0, 3.5)
    assert (cues[1]["s"], cues[1]["e"]) == (4.0, 6.0)


def test_load_subtitle_vtt(tmp_path):
    vtt = tmp_path / "a.vtt"
    vtt.write_text(
        "WEBVTT\n\nNOTE ignored\n\n00:00:01.000 --> 00:00:02.250\nA &amp; B\n",
        encoding="utf-8",
    )
    cues = load_subtitle(vtt)
    assert len(cues) == 1
    assert cues[0]["text"] == "A & B"
    assert cues[0]["e"] == 2.25
