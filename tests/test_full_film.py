from cs2studio.pov.film_media import (ass_slice, assemble, body_sections, ffmpeg,
                                      frames_with_audio, streams)
from cs2studio.pov.full_film import _replay_rows
from cs2studio.pov.render import caption_files


def test_chunk_boundaries_keep_page_and_replay_visibility():
    script = {"cues": [{"cue_id": "c003", "raw_text": "Oui."}]}
    meta = {"cues": [{"cue_id": "c003", "first_output_frame": 1, "end_output_frame_exclusive": 20,
                      "visible_intervals": [[1, 6], [12, 20]]}]}
    rows = _replay_rows(meta, script, False)
    assert [round((a-18.35)*60) for a,b,c in rows] == [1, 12]
    ass = ("[Events]\nDialogue: 0,0:00:29.91,0:00:30.32,Caption,,0,0,0,,text, with comma\n"
           "Dialogue: 0,0:00:26.00,0:00:30.00,Caption,,0,0,0,,earlier\n")
    result = ass_slice(ass, 30, 60)
    assert "0:00:00.00,0:00:00.32" in result and "text, with comma" in result and "earlier" not in result


def test_cached_body_preserves_frame_clock_and_audio(tmp_path):
    video = tmp_path / "video.mp4"
    ffmpeg(tmp_path, "-f", "lavfi", "-i", "color=c=blue:s=1280x720:r=60:d=0.5",
           "-f", "lavfi", "-i", "sine=d=0.55:r=48000", "-c:v", "libx264", "-threads", 2,
           "-pix_fmt", "yuv420p", "-c:a", "aac", video)
    info = streams(video)
    ass, _ = caption_files([], [], False, 16/9, [])
    def render():
        return body_sections(video, "fixture", info, ass, tmp_path / "cache")
    parts = render()
    first_write = parts[0].stat().st_mtime_ns
    assert parts == render() and parts[0].stat().st_mtime_ns == first_write
    # The hook contract has equal picture and sound durations.
    hook = tmp_path / "hook.mp4"
    ffmpeg(tmp_path, "-i", video, "-t", 0.5, "-c:v", "copy", "-c:a", "aac", hook)
    n = frames_with_audio(info)
    out = tmp_path / "full.mp4"
    head = assemble(tmp_path, hook, video, parts, n, out)
    result = streams(out)
    assert int(result["video"]["nb_frames"]) == head + 30 + n
    assert abs(float(result["audio"]["duration"])-(head+30+n)/60) < .001


def test_human_patch_only_invalidates_affected_section(tmp_path, monkeypatch):
    from cs2studio.pov import film_media
    rendered = []
    def fake_encode(work, *args):
        rendered.append((work / "cue.ass").read_text(encoding="utf-8-sig"))
        (work / "part.mp4").write_bytes(b"fixture")
    monkeypatch.setattr(film_media, "ffmpeg", fake_encode)
    info = {k: {"duration": 61} for k in ("video", "audio")}
    ass = "[Events]\nDialogue: 0,0:00:35.00,0:00:36.00,Caption,,0,0,0,,first\n"
    paths = body_sections(tmp_path/"source.mp4", "same-source", info, ass, tmp_path/"cache")
    patched = body_sections(tmp_path/"source.mp4", "same-source", info, ass.replace("first","patch"),
                            tmp_path/"cache")
    assert [a == b for a,b in zip(paths,patched)] == [True, False, True]
    assert len(rendered) == 4 and "patch" in rendered[-1]
