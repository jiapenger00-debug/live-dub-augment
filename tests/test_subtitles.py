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


def test_load_subtitle_youtube_rolling_vtt(tmp_path):
    vtt = tmp_path / "auto.vtt"
    vtt.write_text(
        "WEBVTT\nKind: captions\nLanguage: en\n\n"
        "00:00:01.000 --> 00:00:03.500 align:start position:0%\n \n"
        "hello<00:00:01.200><c> world</c><00:00:02.000><c> how</c>\n\n"
        "00:00:03.500 --> 00:00:03.510 align:start position:0%\nhello world how\n \n\n"
        "00:00:03.510 --> 00:00:05.000 align:start position:0%\nhello world how\n"
        "are<00:00:04.000><c> you</c>\n",
        encoding="utf-8",
    )
    cues = load_subtitle(vtt)
    assert [c["text"] for c in cues] == ["hello world how", "are you"]
    assert cues[0]["s"] == 1.0 and cues[1]["s"] == 3.51


def test_load_subtitle_rolling_speaker_change(tmp_path):
    vtt = tmp_path / "auto2.vtt"
    vtt.write_text(
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:02.000\n \n"
        "one<00:00:01.100><c> two</c><00:00:01.500><c> &gt;&gt;</c><00:00:01.600><c> three</c>\n",
        encoding="utf-8",
    )
    cues = load_subtitle(vtt)
    assert [c["text"] for c in cues] == ["one two", "three"]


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
