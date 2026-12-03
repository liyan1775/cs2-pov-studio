import wave

import numpy as np
import pytest

from cs2studio.pov.edit import patch
from cs2studio.pov.render import caption_files
from cs2studio.pov.replay_voice import RATE, VoiceClip, _mix_stem, _schedule, replay_clock
from cs2studio.pov.review_guard import render_script
from cs2studio.pov.translate import _validate
from cs2studio.storage import read_json, write_json


def editorial_cue():
    return dict(cue_id="c009", steamid="1", speaker="caller", raw_text="Hold it",
                zh_text="架住", en_text="Hold it", confidence="high", importance="key",
                keep=True, speech_act="decision", emotion="urgent", tactical_note="",
                fact_check=dict(claim="", truth="", verdict="not_applicable"))


@pytest.mark.parametrize("field,gap", [("raw_text","[…]"), ("zh_text","［待听校］"),
                                       ("en_text","[...]"), ("en_text","[UNCLEAR]")])
def test_placeholder_detected_in_every_language_and_blocked_when_shown(tmp_path, field, gap):
    cue = {**editorial_cue(), field: "A " + gap}
    data = _validate(cue)
    assert data["confidence"] == "low" and data["review_required"]
    script = {"cues": [cue]}
    master = tmp_path / "script.json"
    write_json(master, script)
    patch(master, "c009", zh=cue["zh_text"])
    saved = read_json(master)["cues"][0]
    assert saved["confidence"] == "low" and saved["review_required"]
    assert read_json(tmp_path / "comms_enriched.json")["cues"][0][field] == saved[field]
    for review in (False, True):
        projected = render_script(tmp_path, {"cues": [saved]}, [], review)["cues"][0]
        rows = [(0., 1., projected)]
        if review:
            ass, _ = caption_files(rows, [], True, 16/9, [])
            assert "[#c009?]" in ass
        else:
            with pytest.raises(ValueError, match="占位符.*c009"):
                caption_files(rows, [], False, 16/9, [])
    patch(master, "c009", raw="[laughter]", zh="[笑声]")
    approved = read_json(tmp_path/"comms_enriched.json")["cues"][0]
    assert approved["confidence"] == "high" and not approved.get("review_required")
    assert "[笑声]" in caption_files([(0.,1.,approved)], [], False, 16/9, [])[1]
    assert "review_required" not in _validate({**cue, field:"[笑]"})


def test_voice_delays_compression_collision_within_budget_and_leaves_simultaneous_calls(tmp_path, monkeypatch):
    write_json(tmp_path/"match.json", {"match_id": "x"})
    clock = replay_clock(tmp_path, start=0., speed=1.5)
    # First call lasts .5 s. The second would overlap by .1 s after compression.
    def source(length):
        return np.ones(round(RATE*length), np.float32)*.1
    calls = [VoiceClip("a",0.,0,source(.5)), VoiceClip("b",.6,round(.4*RATE),source(.3))]
    monkeypatch.setattr("cs2studio.pov.replay_voice._approved_clips", lambda *args: calls)
    first, second = _schedule(clock, 120)
    assert second.dest - first.end == round(.070*RATE)
    assert (second.dest - calls[1].dest)/RATE <= .30
    calls[0] = VoiceClip("a",0.,0,source(1.3))
    calls[1] = VoiceClip("b",1.35,round(.9*RATE),source(.3))
    assert _schedule(clock,120)[1].dest == round(1.20*RATE)
    # The calls already overlapped in the original. Keep their two actual onsets.
    calls[1] = VoiceClip("b",.3,round(.2*RATE),source(.3))
    assert _schedule(clock,120)[1].dest == round(.2*RATE)


def test_gain_follows_20ms_linear_ramps_even_across_a_mix_block(tmp_path):
    out = tmp_path/"ramp.wav"
    first = np.full(6*RATE, .1, np.float32)
    second = np.full(RATE//10, .1, np.float32)
    onset = 5*RATE - RATE//100
    _mix_stem([VoiceClip("a", 0., 0, first), VoiceClip("b", 0., onset, second)], len(first), out)
    with wave.open(str(out), "rb") as wav:
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), "<i2") / 32767.
    width = round(.02*RATE)
    gains = pcm[onset:onset+width]/.2
    assert gains[[0,width//2,-1]] == pytest.approx([1.,(1+2**-.5)/2,2**-.5], abs=.002)
    off = onset+len(second)
    assert pcm[[off,off+width//2,off+width]]/.1 == pytest.approx([2**-.5,(1+2**-.5)/2,1.], abs=.002)
