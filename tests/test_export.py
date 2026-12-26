from livedub.server import session as sess


def test_render_path_needs_the_video_chunks(tmp_path, monkeypatch):
    monkeypatch.setattr(sess, "RUNS", tmp_path)
    run = tmp_path / "20261226-000000-file"
    (run / "buf").mkdir(parents=True)
    (run / "events.jsonl").write_text("", encoding="utf-8")
    assert sess.render_path("20261226-000000-file") is None          # no chunks: nothing to render
    (run / "buf" / "seg_000000.ts").write_bytes(b"x")
    assert sess.render_path("20261226-000000-file") == run / "export.mp4"
    assert sess.render_path("../escape") is None                     # only run names inside RUNS
    assert sess.render_path("missing") is None
    assert sess.export_video_filename("20261226-000000-file").endswith(" - 中文字幕.mp4")
