import wave

from cs2studio.core.positions import SpeakerStates
from cs2studio.core.timeline import Rounds, rounds_from_events, steamid
from cs2studio.core.voices import write_track


def test_steamid_never_rounds_through_float():
    sid = "76561198386265483"
    assert steamid(sid) == steamid(int(sid)) == sid
    assert steamid(float(sid)) is None


def test_restart_removes_scored_preamble_but_keeps_freeze_surrender():
    def row(tick, score=0, warm=False, **fields):
        return dict(tick=tick, total_rounds_played=score, is_warmup_period=warm, **fields)

    rounds = rounds_from_events({
        "round_start": [row(1, warm=True), row(10), row(20), row(100), row(200, 1)],
        "round_freeze_end": [row(25), row(115)],
        "round_end": [row(48, reason=9, winner=2), row(175, reason=8, winner=3),
                      row(205, 1, reason=18, winner=2)],
        "round_officially_ended": [row(100), row(200)],
        "cs_win_panel_match": [row(216)]})
    assert [r["start_tick"] for r in rounds.data] == [100, 200]
    assert rounds.at(200)["reason"] == "ct_surrender"
    assert rounds.at(20) is None and rounds.at(217) is None


def test_compact_voice_tracks_keep_small_gaps_and_split_rounds(tmp_path):
    rounds = Rounds([{"round_num": 1, "start_tick": 0, "official_end_tick": 100},
                     {"round_num": 2, "start_tick": 120, "official_end_tick": 160}])
    sid = "76561198386265483"
    states = SpeakerStates()
    states.record(sid, 1, 0, {"team": "CT", "hp": 12, "place": "Van"})
    states.record(sid, 2, 120, {"team": "T", "hp": 100, "place": "TSpawn"})
    packets = [(tick, b"pkt") for tick in (0, 16, 64, 123)]
    path = tmp_path / "player.wav"
    cues, seconds, errors = write_track(path, sid, packets, rounds, states, lambda _: b"\x01\x10" * 480)
    assert [(c["round_num"], c["speaker_hp"]) for c in cues] == [(1, 12), (1, 12), (2, 100)]
    assert cues[0]["match_end_sec"] == cues[1]["wav_start_sec"] == 0.27
    assert cues[2]["match_start_sec"] == 123 / 64
    with wave.open(str(path), "rb") as wav:
        assert wav.getframerate() == 24000 and wav.getnchannels() == 1
        assert seconds == wav.getnframes() / 24000
    assert len({c["utt_id"] for c in cues}) == 3 and errors == 0
