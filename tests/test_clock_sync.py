import numpy as np
import pytest

from cs2studio.prep.alignment import segment
from cs2studio.prep.clock_sync import fit_shots, merge_clock_continuity
from cs2studio.prep.voice_landmarks import verify_peak


def test_clock_after_skipped_footage_stays_unknown_until_observed():
    rounds = [{"start_sec": 0, "freeze_end_sec": 20, "end_sec": 130}]
    rows = []
    for tick in range(240):
        t = tick / 10
        if 10 <= t < 13:
            continue
        elapsed = int(t) + (15 if t >= 13 else 0)
        rows.append([t, 0, 0, 110-elapsed])
    marks = [{"utt_id": f"speech{i}", "match_sec": t+25+(15 if t>=13 else 0),
              "video_sec": t, "round_num": 1,"ncc": .85,"margin": .4}
             for i,t in enumerate([1., 2., 4., 6., 8., 15., 17., 19., 21.])]
    shots, diagnostics = fit_shots(rows,rounds,marks,[],24,.32,segment)
    assert diagnostics["countdown_transition_count"] >= 12
    def at(t):
        return next(s["offset_sec"] for s in shots if s["video_start_sec"] <= t < s["video_end_sec"])
    assert at(5) == pytest.approx(25)
    assert at(11.5) is None
    assert at(18) == pytest.approx(40)


def test_flash_cut_does_not_become_subframe_replay():
    shots = [segment(0, 8, 23.011, "individual_waveform", "high", .70),
             segment(8, 16, 23.004, "individual_waveform", "high", .65),
             segment(16, 20, 28., "calibrated_hud", "medium")]
    merged = merge_clock_continuity(shots,segment)
    assert [(s["video_start_sec"],s["video_end_sec"]) for s in merged] == [(0,16),(16,20)]


def test_fine_waveform_rejects_accidental_vowel_peak():
    rng = np.random.default_rng(2048)
    phrase = rng.normal(0.,100.,6400)
    mix = rng.normal(0.,130.,18000)
    mix[8000:14400] += phrase
    assert verify_peak(mix,phrase,1.) > .4
    assert verify_peak(mix,rng.normal(0.,100.,6400),1.) < .12

