import json
import subprocess
import wave

import numpy as np
import pytest

from cs2studio.pov.edit import patch
from cs2studio.pov.render import render
from cs2studio.pov.timeline import edit_order, map_interval
from cs2studio.pov.layout import lanes, pages
from cs2studio.storage import read_json, write_json


def segment(v, m, duration, replay=False):
    return dict(video_start_sec=v, video_end_sec=v+duration,
                match_start_sec=m, match_end_sec=m+duration, is_replay=replay)


def test_nonchronological_camera_edit_and_partial_replay():
    segments = [segment(0,12,2), segment(2,10,2), segment(4,13,4)]
    assert map_interval(11,15,segments) == [(0,2), (3,4), (5,6)]
    script = dict(selected_hook="h", hooks=[dict(hook_id="h",match_start_sec=10,match_end_sec=15)])
    assert edit_order(script,segments,8) == [(2,4),(0,2),(5,6),(4,5),(6,8)]
    with pytest.raises(ValueError, match="missing footage"):
        edit_order(script,segments[:2],4)


@pytest.mark.parametrize("change", [{"raw": "I molly Heaven."}, {"zh": "我烧三楼。"}])
def test_patch_accepts_transcript_and_resolves_review(tmp_path, change):
    path = tmp_path / "script.json"
    cue = dict(cue_id="c338", confidence="low", keep=False, review_required=True,
               raw_text="???", en_text="I'm on [...]", zh_text="待复听")
    write_json(path, {"cues": [cue]})
    patch(path, "#c338", **change)
    corrected, = read_json(path)["cues"]
    assert corrected["human_verified"] and corrected["keep"]
    if "raw" in change:
        assert corrected["confidence"] == "high" and "review_required" not in corrected
        assert corrected["raw_text"] == corrected["en_text"] == change["raw"]
    else:
        assert corrected["zh_text"] == change["zh"] and corrected["raw_text"] == cue["raw_text"]
        assert corrected["confidence"] == "low" and corrected["review_required"]
    patch(path, "c338", keep=False)
    assert read_json(path)["cues"][0]["human_keep"] is False
    patch(path, "c338", zh="复核完毕")
    assert read_json(path)["cues"][0]["keep"] is False


def test_published_movies_have_burned_editorial_changes(tmp_path):
    video = tmp_path/"pov ü.mp4"
    subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i","color=c=black:s=640x360:d=3:r=12",
                    "-f","lavfi","-i","sine=frequency=220:duration=3","-c:v","libx264","-c:a","aac",
                    str(video)],check=True)
    cue = dict(steamid="76561198000000001",cue_id="c001", match_start_sec=.25,match_end_sec=1.3,
               speaker="Kite",raw_text="Hold.",zh_text="架住。",confidence="low",keep=True)
    hook = dict(hook_id="h",evidence={"decision":"c001"},title="配合 · 架住。",reason="Kite：“架住。” → 收尾")
    write_json(tmp_path/"script.json",dict(match_id="m",cues=[cue],hooks=[hook]))
    write_json(tmp_path/"match.json",dict(match_id="m",players=[{"steamid":cue["steamid"]}]))
    write_json(tmp_path/"alignment.json",dict(match_id="m",segments=[segment(0,0,1.5),segment(1.5,0,1.5,True)],
                                               low_confidence_cuts=[]))
    def pixels(path,t):
        raw = subprocess.check_output(["ffmpeg","-v","error","-ss",str(t),"-i",str(path),
                                       "-frames:v","1","-pix_fmt","rgb24","-f","rawvideo","-"])
        return np.frombuffer(raw,np.uint8).reshape(360,640,3).astype("int16")
    review = render(tmp_path,video,"review")
    patch(tmp_path/"script.json","#c001",zh="别拉。",offset=.05)
    state = (tmp_path/"script.json").read_bytes()
    final = render(tmp_path,video,"final")
    assert (tmp_path/"script.json").read_bytes() == state
    assert read_json(tmp_path/"script.json")["hooks"][0]["reason"] == "Kite：“别拉。” → 收尾"
    for movie in (review, final):
        info = json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(movie)]))
        assert {s["codec_type"] for s in info["streams"]} == {"audio","video"}
        img = pixels(movie,.6)
        assert img[260:340].max()>170 and img[120:220].max()<12
        assert pixels(movie,2.1).max()<12
    diff = pixels(review,.6) - pixels(final,.6)
    assert np.abs(diff).sum()>10000
    assert "[#c001?]" in (tmp_path/"review_preview.ass").read_text(encoding="utf-8-sig")
    assert "[#c001?]" not in (tmp_path/"final_release.ass").read_text(encoding="utf-8-sig")
    assert "别拉。" in (tmp_path/"final_release.srt").read_text(encoding="utf-8-sig")


@pytest.mark.parametrize("game_audio", [False, True])
def test_restore_dry_voice_only_in_matching_footage(tmp_path, game_audio):
    source = tmp_path/"source.mp4"
    args = ["ffmpeg","-v","error","-f","lavfi","-i","color=s=160x90:d=3:r=12"]
    if game_audio:
        args += ["-f","lavfi","-i","anullsrc=r=24000:cl=mono:d=3"]
    subprocess.run([*args, "-c:v","libx264",str(source)],check=True)
    time = np.arange(24000)/24000
    with wave.open(str(tmp_path/"compact.wav"),"wb") as f:
        f.setparams((1,2,24000,0,"NONE","not compressed"))
        f.writeframes((np.sin(2*np.pi*300*time)*8000).astype("<i2").tobytes())
    write_json(tmp_path/"voice_manifest.json",dict(tracks=[dict(wav_path="compact.wav",utterances=[
        dict(match_start_sec=11, match_end_sec=12, wav_start_sec=0, wav_end_sec=1)])]))
    write_json(tmp_path/"script.json",dict(match_id="m",cues=[],selected_hook="h",
               hooks=[dict(hook_id="h",match_start_sec=11,match_end_sec=12)]))
    write_json(tmp_path/"match.json",dict(match_id="m",players=[]))
    write_json(tmp_path/"alignment.json",dict(match_id="m",segments=[segment(0,10,2),segment(2,11,1,True)],
                                               low_confidence_cuts=[]))
    final = render(tmp_path, source, "final", mix_voice=game_audio)
    pcm = np.frombuffer(subprocess.check_output(["ffmpeg","-v","error","-i",str(final),"-map","0:a:0",
                         "-ar","24000","-ac","1","-f","s16le","-"]), dtype="<i2").astype(float)
    assert np.std(pcm[2400:21000]) > 2000
    assert np.std(pcm[26000:70000]) < 10


def test_overlap_lanes_and_long_dialogue_paging():
    rows = [(t, 10, {}) for t in range(4)]
    assert [(lane,count) for _,lane,count in lanes(rows)] == [(0,4),(1,4),(2,4),(3,4)]
    long = "回点等闪不要拉。" * 20
    cards = pages("donk", "[#c001?] ", long, "wait for the flash " * 26, 1920, 4)
    assert len(cards) > 1
    assert all(len(c[1]) < len(long) for c in cards)
