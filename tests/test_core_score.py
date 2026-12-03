"""Offline editorial scoring: signals, round ownership and temporal causality."""
import json
import wave
from argparse import Namespace
from collections import defaultdict

import numpy as np
import pytest

from cs2studio.core.score import SILENT, score_bundle, score_command, summarize
from cs2studio.core.score_audio import Call, coverage, measure
from cs2studio.storage import read_json, write_json


def round_data(n=1):
    ct, terrorists = (["hero", "mate"], ["enemy"]) if n == 1 else (["enemy"], ["hero", "mate"])
    offset = (n-1)*100
    return dict(round_num=n, freeze_end_sec=10+offset, start_sec=offset, end_sec=70+offset,
                ct_team_players=ct, t_team_players=terrorists)


def utterance(sid, at, hp=100):
    return Call(sid, at, at+1, hp, [(at, at+1)], 20., 0, 24000)


def test_alive_minutes_side_switch_and_six_second_links():
    rounds = [round_data(1), round_data(2)]
    calls = defaultdict(list, {1: [utterance("hero",5), utterance("hero",12), utterance("mate",18),
                                   utterance("hero",45,0), utterance("enemy",50)],
                               2: [utterance("hero",116), utterance("mate",122.01)]})
    events = defaultdict(list, {1:[dict(type="kill", sec=40, actor_steamid="enemy", victim_steamid="hero")],
                                2:[dict(type="flash", sec=116.1, actor_steamid="hero"),
                                   dict(type="smoke", sec=117, actor_steamid="enemy")]})
    stats = summarize(rounds, events, defaultdict(dict), calls, "hero")
    assert stats["hero_alive_minutes"] == 1.5
    assert stats["hero_live_calls"] == 2
    assert stats["raw_team_calls"] == 6
    assert stats["hero_live_calls_per_alive_min"] == 1.333
    assert stats["team_dead_fraction"] == .2
    assert stats["hero_links"] == {"1":["reply"]}
    assert stats["igl_candidates"][0]["steamid"] == "hero"


def test_response_actions_require_a_teammate_and_a_following_site_entry():
    calls = defaultdict(list, {1:[utterance("hero",12)]})
    events = defaultdict(list, {1:[dict(sec=13, type="flash", actor_steamid="mate")]})
    positions = defaultdict(dict, {1:{"mate":[(12.,100,50,"outside"),(15.,700,50,"bombsiteb")]}})
    stats = summarize([round_data()], events, positions, calls, "hero")
    assert stats["hero_links"] == {"1":["flash","rotate"]}
    positions[1]["mate"][1] = (15.,105,50,"bombsiteb")
    stats = summarize([round_data()], events, positions, calls, "hero")
    assert stats["hero_links"] == {"1":["flash"]}


def test_disjoint_speakers_overlap_and_bad_mics():
    assert coverage([("a", 1, 3), ("a", 2, 4), ("b", 2, 5)]) == (4,2)
    zero = measure(np.zeros(24000, dtype="<i2"),24000,1,2,"a",100)
    assert not zero.active and zero.snr is None
    rng = np.random.default_rng(1)
    smooth_noise = rng.normal(0, 1000, 24000).astype("<i2")
    fuzzy = measure(smooth_noise,24000,15,16,"hero",100)
    assert fuzzy.snr < 8
    clipped = measure(np.tile([32767,-32768],12000),24000,16,17,"mate",100)
    assert clipped.clipped == clipped.samples
    stats = summarize([round_data()],defaultdict(list),defaultdict(dict),
                      defaultdict(list,{1:[clipped,fuzzy]}),"hero")
    assert "暂缓翻译" in stats["recommendation"]
    assert any("削波" in w for w in stats["flags"])


def make_quiet_bundle(path):
    path.mkdir(parents=True)
    people = [dict(steamid=s, display_name=s, raw_name=s) for s in ("hero","mate","enemy")]
    write_json(path/"match.json", dict(match_id="silent-fixture",map_name="de_nuke",players=people))
    write_json(path/"rounds.json", [round_data()])
    (path/"events.jsonl").write_text("",encoding="utf-8")
    (path/"positions.jsonl").write_text("",encoding="utf-8")
    with wave.open(str(path/"quiet.wav"), "wb") as wav:
        wav.setparams((1,2,24000,0,"NONE","not compressed"))
        wav.writeframes(bytes(48000))
    write_json(path/"voice_manifest.json",dict(tracks=[dict(steamid="hero",wav_path="quiet.wav",
               utterances=[dict(round_num=1,match_start_sec=20,match_end_sec=21,wav_start_sec=0,wav_end_sec=1)])]))
    return path


def test_silent_external_voice_red_card_cli_batch_and_protect_inputs(tmp_path,capsys):
    bundle = make_quiet_bundle(tmp_path/"new_match"/"bundle")
    args = Namespace(folder=tmp_path,out=None,player="hero")
    output = score_command(args)
    stats = read_json(output)["matches"][0]["full_match"]
    assert stats["flags"] == [SILENT] and stats["score"] == 0
    assert SILENT in capsys.readouterr().out
    args.folder = bundle
    args.out = bundle/"rounds.json"
    with pytest.raises(ValueError):
        score_command(args)
    assert json.loads(args.out.read_text()) == [round_data()]


def test_empty_team_audio_cannot_borrow_opposition_voice():
    calls = defaultdict(list,{1:[utterance("enemy", t) for t in range(10,70)]})
    stats = summarize([round_data()], defaultdict(list),defaultdict(dict),calls,"hero")
    assert stats["flags"] == [SILENT] and not stats["igl_candidates"]


def test_repeated_short_ptt_uses_coverage_and_unanswered_voice_cannot_nominate_an_igl():
    burst = (np.sin(np.arange(1920)*.12) * np.hanning(1920)*10000).astype("<i2")
    calls = [measure(burst, 24000, t, t+.08, "hero", 100) for t in (20,45)]
    stats = summarize([round_data()], defaultdict(list), defaultdict(dict), {1:calls}, "hero")
    assert stats["hero_live_calls"] == 2 and stats["team_live_calls_per_round_min"] == 2
    assert SILENT in stats["flags"] and stats["igl_candidates"] == []
    # Keep a genuine short call eligible on a busy channel. A subsequent teammate
    # response is evidence; an isolated talkative speaker supplies none.
    calls.extend(utterance("hero",t) for t in (25,31,39))
    stats = summarize([round_data()], defaultdict(list), defaultdict(dict), {1:calls}, "hero")
    assert SILENT not in stats["flags"] and not stats["igl_candidates"]
    calls.append(utterance("mate",21))
    stats = summarize([round_data()], defaultdict(list), defaultdict(dict), {1:calls}, "hero")
    assert stats["hero_live_calls"] == 5 and stats["igl_candidates"][0]["steamid"] == "hero"


def test_bare_demo_shows_silent_opponents_even_when_inferred_hero_is_talkative(tmp_path):
    b = make_quiet_bundle(tmp_path/"bundle")
    with wave.open(str(b/"quiet.wav"), "wb") as wav:
        wav.setparams((1,2,24000,0,"NONE","not compressed"))
        wav.writeframes((np.sin(np.arange(24000)*.12)*9000).astype("<i2").tobytes())
    s = score_bundle(b)
    assert s["hero_source"] == "inferred_most_live_speech"
    assert s["hero"] == "hero" and s["other_squad"]["candidate"] == "enemy"
    assert s["other_squad"]["flags"] == [SILENT]
