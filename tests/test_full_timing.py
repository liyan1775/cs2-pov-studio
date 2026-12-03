import numpy as np
import wave

from cs2studio.pov import full_timing
from cs2studio.pov.speech_timing import Speech
from cs2studio.pov.voice_match import band_match, RATE
from cs2studio.storage import write_json


def test_band_match_needs_common_time_and_independent_frequencies():
    rng = np.random.default_rng(21)
    clip = rng.normal(0, 1000, 3200)
    mix = rng.normal(0, 300, 3*RATE)
    first = RATE + 384
    mix[first:first+len(clip)] += clip
    hit = band_match(mix, clip, 1)
    assert hit["method"] == "separate_frequency_bands" and hit["windows"] >= 2
    assert abs(hit["video_sec"] - first/RATE) < .002
    assert not band_match(mix, rng.normal(0, 1000, len(clip)), 1)
    assert not band_match(mix, clip, 1.40)


def test_source_rows_current_text_and_window_cut(tmp_path, monkeypatch):
    bundle = tmp_path/"bundle"
    script = {"match_id": "m", "cues": [
        dict(cue_id="c021", utt_id="u1", match_start_sec=30., match_end_sec=31.,
             round_num=2, raw_text="Now", zh_text="现在", keep=True, confidence="high"),
        dict(cue_id="c022", utt_id="u2", match_start_sec=42., match_end_sec=43.,
             round_num=2, raw_text="B", zh_text="B 点", keep=True, confidence="high")]}
    write_json(bundle/"alignment.json", {"match_id":"m", "video_duration_sec":20.,
        "segments":[{"video_start_sec":0., "video_end_sec":8., "match_start_sec":25.,
                     "confidence":"high"},
                    {"video_start_sec":8., "video_end_sec":18., "match_start_sec":55.,
                     "confidence":"high"}], "low_confidence_cuts":[8.]})
    monkeypatch.setattr(full_timing, "_waveforms", lambda *args: {"u1":[
        dict(video_sec=5.012, duration_sec=1., match_sec=30., expected_video_sec=5.)]})
    monkeypatch.setattr(full_timing, "load_activity", lambda *args: {
        "u1":Speech(30.,31.,((30.1,30.9),)), "u2":Speech(42.,43.,((42.,43.),))})
    args = bundle, tmp_path/"unused", script
    rows, cuts, missing = full_timing.source_rows(*args,review=True)
    assert [row[2]["cue_id"] for row in rows] == ["c021"] and cuts == [(8.,9.6)]
    assert rows[0][0] > 5.01 and missing[0]["cue_id"] == "c022"
    script["cues"][0]["zh_text"] = "改过了"
    opened, _, _ = full_timing.source_rows(*args,review=False,window=(3.,7.))
    assert opened[0][2]["zh_text"] == "改过了"
    assert abs(opened[0][0]-(rows[0][0]-3)) < .001
    clipped, _, _ = full_timing.source_rows(*args,review=True,window=(5.6,8.))
    assert not clipped


def test_unreadable_hud_only_recovers_verified_chronological_voice(tmp_path, monkeypatch):
    rng = np.random.default_rng(29)
    clip = rng.normal(0, 2000, RATE//2).astype("<i2")
    with wave.open(str(tmp_path/"one.wav"), "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        wav.writeframes(np.repeat(clip, 3).tobytes())
    # Same dry clip for the genuine call and a decoy from a later round.
    utterances = [dict(utt_id=uid, match_start_sec=m, match_end_sec=m+.5,
                       wav_start_sec=0., wav_end_sec=.5) for uid,m in (("ok",10.),("decoy",80.))]
    tracks = [{"wav_path":"one.wav","utterances":utterances}]
    mix = rng.normal(0,200,7*RATE)
    mix[2*RATE:2*RATE+len(clip)] += clip
    monkeypatch.setattr(full_timing,"source_pcm",lambda _:mix)
    segments = [dict(video_start_sec=0., video_end_sec=1., match_start_sec=8.,match_end_sec=9.),
                dict(video_start_sec=1., video_end_sec=5., match_start_sec=None),
                dict(video_start_sec=5., video_end_sec=7., match_start_sec=15.,match_end_sec=17.)]
    hits = {}
    full_timing._recover_unreadable_shots(tmp_path, None, tracks, segments, hits)
    assert hits.keys() == {"ok"} and abs(hits["ok"][0]["video_sec"]-2) < .001
    segments[1]["is_replay"] = True
    hits.clear()
    full_timing._recover_unreadable_shots(tmp_path, None, tracks, segments, hits)
    assert not hits
