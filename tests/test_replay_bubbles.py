import pytest

from cs2studio.storage import write_json
from scripts.nuke_replay import START, flagship, project_round, refresh_replay, visible_records


def test_delivery_accepts_only_actual_flagship_listeners():
    assert all(flagship(m) for m in ("qwen3.5-omni-plus", "antigravity-native-audio"))
    assert not any(flagship(m) for m in (None, "gemini-3.5-flash-lite",
                                         "antigravity-native-audio-mock", "legacy-qwen3.5-omni-plus"))


def test_replay_receipt_preserves_actual_canvas_intervals_and_pending_review():
    def cue(label, start, duration, **extra):
        return {"cue_id": label, "steamid": "1", "speaker": "caller", "round_num": 12, "keep": True,
                "raw_text": "Call", "zh_text": "报点", "model": "qwen3.5-omni-plus", "confidence": "high",
                "match_start_sec": START+start, "match_end_sec": START+start+duration, **extra}
    rows = [cue("a", 0, 3.5, offset_sec=.25), cue("b", .5, .1), cue("c", 1, .1),
            cue("muted", 0, 2, human_keep=False), cue("enemy", 0, 3, steamid="2"),
            cue("pending", 3, .5, review_required=True, confidence="low", raw_text="", zh_text="")]
    timing = {"a": {"replay_start_sec": START+.4, "replay_end_sec": START+4.2}}
    view = project_round(rows, {"1"}, timing, True)
    assert view[0]["offset_sec"] == .25 and view[0]["match_start_sec"] == START
    assert view[0]["replay_start_sec"] == START+.4
    intervals = {"a": [[16,20]], "b": [[20,40]], "c": [[40,115]]}
    clock = {c["cue_id"]: c for c in visible_records(view, intervals)}
    assert clock.keys() == {"a","b","c","pending"}
    assert clock["a"]["visible_intervals"] == [[16,20]]
    assert clock["pending"]["visible_intervals"] == [[120,140]] and clock["pending"]["pending"]
    assert rows[0]["match_start_sec"] == START


def test_old_master_cannot_replace_delivered_replay(tmp_path):
    write_json(tmp_path/"match.json", {"players": [{"display_name": "ZywOo", "steamid": "1"}]})
    write_json(tmp_path/"rounds.json", [{"round_num": 12, "t_team_players": ["1"], "ct_team_players": []}])
    write_json(tmp_path/"voice_manifest.json", {"tracks": [{"steamid": "1", "utterances": [
        {"utt_id": "game-clip", "round_num": 12}]}]})
    legacy = {"cues": [{"steamid": "1", "round_num": 12, "utt_id": "game-clip", "model": "gemini-flash-lite"}]}
    for name in ("script.json", "comms_enriched.json"):
        write_json(tmp_path/name, legacy)
    artifact = tmp_path/"replay_2d_post_pov.mp4"
    artifact.write_bytes(b"current release")
    with pytest.raises(ValueError, match="旗舰"):
        refresh_replay(tmp_path, tmp_path)
    assert artifact.read_bytes() == b"current release"
