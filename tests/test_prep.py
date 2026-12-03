import json
import hashlib
from pathlib import Path
import subprocess
import wave

import numpy as np
import pytest

from cs2studio.prep import faceit
from cs2studio.prep.alignment import align, anchors_from, segment, split_replays
from cs2studio.prep.audio_match import correlate
from cs2studio.prep.inspection import inspect


def put(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def wav(path, pcm):
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        output.writeframes(pcm.astype("<i2").tobytes())


def test_jump_cut_and_replay_on_encoded_video(tmp_path):
    # Two distinctive bursts of speech-band energy; the editor repeats the first shot.
    rng = np.random.default_rng(4)
    rate = 24000
    time = np.arange(rate * 8) / rate
    amplitude = np.interp(time, np.arange(82) / 10, rng.uniform(.01, 1., 82))
    original = (np.sin(2*np.pi*720*time) * amplitude * 14000).astype(np.int16)
    wav(tmp_path / "compact.wav", original)
    wav(tmp_path / "video.wav", np.r_[original, original[:rate*4]])
    put(tmp_path / "voice_manifest.json", {"tracks": [{"wav_path": "compact.wav", "utterances": [
        {"utt_id": "a", "wav_start_sec": 0, "wav_end_sec": 4, "match_start_sec": 3},
        {"utt_id": "b", "wav_start_sec": 4, "wav_end_sec": 8, "match_start_sec": 12}]}]})
    put(tmp_path / "match.json", {"duration_sec": 20, "match_id": "test"})
    put(tmp_path / "rounds.json", [])
    video = tmp_path / "edited.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=white:s=160x90:r=10:d=12,drawbox=color=0xd7d7d7:t=fill:"
                    "enable='gte(t,4)*lt(t,8)'", "-i", str(tmp_path / "video.wav"),
                    "-c:v", "libx264", "-c:a", "aac", str(video)], check=True)
    data = align(tmp_path, video, tmp_path / "alignment.json")
    assert data["video_sha256"] == hashlib.sha256(video.read_bytes()).hexdigest()
    assert data["replay_cuts"] == [8.]
    assert data["low_confidence_cuts"] == []
    assert [x["match_start_sec"] for x in data["segments"]] == pytest.approx([3, 12, 3], abs=.04)
    assert data["segments"][2]["is_replay"]
    card = inspect(video, tmp_path / "frames", intro_seconds=3, offline=True)
    assert card["status"] == "agent_review"
    assert all(Path(frame["path"]).read_bytes().startswith(b"\xff\xd8") for frame in card["frames"])
    assert "kills" in card["prompt"] and "score" in card["prompt"]


def test_partial_replay_and_outside_match_are_split():
    shots = [segment(0, 9, -2, "anchor", "high"), segment(9, 16, -6, "anchor", "high")]
    result = split_replays(shots, 20)
    assert [(s["video_start_sec"], s["video_end_sec"], s["is_replay"])
            for s in result] == [(0, 2, False), (2, 9, False), (9, 13, True), (13, 16, False)]
    assert result[0]["match_start_sec"] is None


def test_ambiguous_audio_and_round_score_anchors():
    pattern = np.random.default_rng(42).random((150, 3))*100
    reference = np.concatenate([pattern, np.zeros((50, 3)), pattern])
    assert correlate(reference, pattern)[0] is None
    assert correlate(reference, np.zeros_like(pattern))[0] is None
    rounds = [{"round_num": 2, "score_ct_before": 1, "score_t_before": 0, "freeze_end_sec": 87}]
    rows = [{"video_sec": 5, "score_ct_before": 1, "score_t_before": 0, "elapsed_sec": 3}]
    assert anchors_from(rows, rounds, 10, 120) == [(5, 90, False)]
    with pytest.raises(ValueError):
        anchors_from(rows, rounds*2, 10, 120)


def test_faceit_public_room_and_map_search(monkeypatch):
    ident = "1-12345678-abcd-abcd-abcd-123456789abc"
    monkeypatch.delenv("FACEIT_API_KEY", raising=False)
    direct = faceit.find(public_match=f"https://www.faceit.com/en/cs2/room/{ident}/scoreboard")
    assert direct["candidates"][0]["verified_with_api"] is False
    monkeypatch.setenv("FACEIT_API_KEY", "fixture")
    calls = []

    def fake(endpoint, key, **query):
        calls.append((endpoint, query))
        if endpoint == "players":
            return {"player_id": "1"}
        return {"items": [{"stats": {"Match Id": ident, "Map": "de_dust2", "Kills": "12"}},
                          {"stats": {"Match Id": ident, "Map": "de_mirage"}}]}

    monkeypatch.setattr(faceit, "lookup", fake)
    data = faceit.find("sample", "dust2", "2024-01-01", "2024-01-02")
    assert [candidate["map"] for candidate in data["candidates"]] == ["dust2"]
    assert calls[-1][1]["from"] == 1704067200000
    assert calls[-1][1]["to"] == 1704239999999
