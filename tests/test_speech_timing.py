import wave

import numpy as np
import pytest

from cs2studio.pov.speech_timing import display_interval, load_activity, measure
from cs2studio.pov.timeline import subtitles
from cs2studio.storage import write_json


def audio(seconds, voiced):
    pcm = np.zeros(round(seconds*24000), dtype="<i2")
    for left, right in voiced:
        samples = np.arange(round(left*24000), round(right*24000))
        pcm[samples] = 800 * np.sin(samples * (2*np.pi*520/24000))
    return pcm


def shot(start, end, match_start):
    return {"video_start_sec": start, "video_end_sec": end, "match_start_sec": match_start}


def test_dry_ptt_pad_and_compact_offsets(tmp_path):
    with pytest.raises(ValueError, match="voice_manifest"):
        load_activity(tmp_path, [{"utt_id": "missing"}])
    first = audio(1, [(0, 1)])
    second = audio(2, [(1.30, 1.84)])
    with wave.open(str(tmp_path/"voice.wav"), "wb") as f:
        f.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        f.writeframes(np.r_[first,second].tobytes())
    u = dict(utt_id="u2", match_start_sec=173., wav_start_sec=1., wav_end_sec=3.)
    write_json(tmp_path/"voice_manifest.json", {"tracks":[{"wav_path":"voice.wav","utterances":[u]}]})
    cue = dict(utt_id="u2", cue_id="c502", match_start_sec=173., match_end_sec=175.)
    activity = load_activity(tmp_path, [cue])
    segments = [shot(0,20,170)]
    # Check both ordinary match-clock and previously saved measured highlight edits.
    for script, residual in (({"cues":[cue]}, 0), ({"cues":[cue], "highlight_edit":{"source_cues":{
            "u2":[{"video_sec":3.04, "match_sec":173, "duration_sec":2}]}}}, .04)):
        (a,b,_), = subtitles(script, segments, [(0,20)], activity)
        assert (a,b) == pytest.approx((4.24+residual, 4.90+residual))
        cue["offset_sec"] = .1
        (a,b,_), = subtitles(script, segments, [(0,20)], activity)
        assert a == pytest.approx(4.34+residual)
        del cue["offset_sec"]


def test_silent_tail_and_partial_sentence_hidden_in_both_edit_paths():
    speech = measure(audio(1.84, [(0,.30), (.40,1.0)]), 24000, 100)
    cue = dict(utt_id="u",cue_id="c497",match_start_sec=100, match_end_sec=101.84)
    edits = {"source_cues":{"u":[{"match_sec":100,"video_sec":0,"duration_sec":1.84}]}}
    for script in ({"cues":[cue]}, {"cues":[cue],"highlight_edit":edits}):
        for cut in ([(1.25,1.84)], [(0,.30)], [(0,.72)]):
            assert not subtitles(script, [shot(0,2,100)], cut, {"u":speech})
        assert subtitles(script, [shot(0,2,100)], [(.02,1.10)], {"u":speech})
    assert not subtitles({"cues":[cue]}, [shot(0,.28,100),shot(.28,1.23,100.89)],
                         [(0,1.23)], {"u":speech})


def test_preserve_complete_short_call_and_do_not_duplicate_across_replay():
    cue = dict(utt_id="u",cue_id="c",match_start_sec=32.,match_end_sec=33.)
    speech = measure(audio(1, [(.42,.54)]), 24000, 32)
    segs = [shot(0,.5,32),shot(.5,1,32.5),{**shot(1,2,32),"is_replay":True}]
    (a,b,_), = subtitles({"cues":[cue]},segs,[(0,2)],{"u":speech})
    assert (a,b) == pytest.approx((.36,.60))
    assert not subtitles({"cues":[cue]},segs,[(.47,1)],{"u":speech})
    silence = measure(np.zeros(1000),24000,32)
    assert not subtitles({"cues":[cue]},segs,[(0,2)],{"u":silence})
    # A large editorial shift must not force the whole line into the last few frames.
    assert display_interval(speech,[(32,0,1,0,1)],[(0,1)],.55) is None
