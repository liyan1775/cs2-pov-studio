import json
from pathlib import Path

import pytest

from cs2studio.pov.context import EVIDENCE_SEPARATOR, MAX_PROMPT_CHARS, MatchContext, REGION_HINTS, Timeline
from cs2studio.storage import read_json, write_json


@pytest.fixture
def context(tmp_path):
    write_json(tmp_path / "match.json", {"map_name": "de_nuke"})
    write_json(tmp_path / "rounds.json", [{"round_num": 1}])
    (tmp_path / "events.jsonl").write_text("", encoding="utf8")
    (tmp_path / "positions.jsonl").write_text("", encoding="utf8")
    return MatchContext(tmp_path)


UTT = {"round_num": 1, "match_start_sec": 10., "match_end_sec": 11., "steamid": "76561198000000001"}


@pytest.mark.parametrize(("map_name", "terms", "off_map"), [
    ("de_ancient", ("黑屋", "甜甜圈", "庙", "中路", "长廊", "水下"), "三楼"),
    ("de_nuke", ("外场", "铁板", "黄房", "红箱", "连接", "K1", "管道", "死门", "三楼"), "锅炉房"),
    ("de_inferno", ("香蕉道", "沙袋", "棺材", "二楼", "书房", "连接", "草车", "A1", "锅炉房"), "甜甜圈"),
])
def test_only_active_map_enters_audio_prompt(context, map_name, terms, off_map):
    context.match["map_name"] = map_name
    prompt = context.prompt(UTT, "player")
    assert all(term in prompt for term in terms)
    assert off_map not in prompt


def test_region_changes_listening_hint_and_preserves_observed_facts(context):
    default = context.prompt(UTT, "player")
    assert default == context.prompt(UTT, "player", "auto")
    _, reference = default.split("\n战局数据：")
    for region, hint in REGION_HINTS.items():
        prompt, evidence = context.prompt(UTT, "player", region).split("\n战局数据：")
        assert hint in prompt and json.loads(evidence) == json.loads(reference)
    with pytest.raises(ValueError):
        context.prompt(UTT, "player", "other")


def test_clues_use_speakers_round_side_and_only_completed_known_dialogue(context):
    hero = UTT["steamid"]
    context.rounds[1].update(ct_team_players=["opponent"], t_team_players=[hero, "ally"])
    def cue(name, end, **extra):
        return dict({"steamid": name, "round_num": 1, "match_end_sec": end, "raw_text": f"line-{end}"}, **extra)

    history = [cue("ally", 4), cue(hero, 7), cue("ally", 9), cue("opponent", 9.8),
               cue("ally", 11), cue("ally", 9.2, keep=False), cue("ally", 9.3, round_num=2),
               cue("ally", 9.5, confidence="low")]
    clues = context.clues(UTT, "player", history)
    assert "line-7" in clues["previous_dialogue"] and "line-9」" in clues["previous_dialogue"]
    assert not any(f"line-{t}" in clues["previous_dialogue"] for t in (4, 9.8, 11, 9.2, 9.3, 9.5))
    assert "没有可靠持械采样" in clues["speaker_action"] and "未观测" in clues["enemy_movement"]


def test_4hz_sample_changes_and_grenade_effect_are_distinct_from_release(context):
    hero, enemy = UTT["steamid"], "76561198000000002"
    context.names[enemy] = "Doch"
    def frame(sec, weapon, place, z):
        return dict(sec=sec, round_num=1, players=[
            dict(steamid=hero, team="T", weapon=weapon, alive=True),
            dict(steamid=enemy, team="CT", place=place, z=z, alive=True)])

    context.frames = Timeline([frame(9.5, "Smoke Grenade", "HutRoof", -300),
                               frame(9.75, "Molotov", "BombsiteA", -339),
                               frame(10.25, "Desert Eagle", "Outside", -390)])
    context.events = Timeline([dict(sec=t, round_num=1, type="molotov", actor_steamid=sid)
                               for t, sid in ((9.5, hero), (10.5, enemy), (12.59, hero), (13.01, hero))])
    clues = context.clues(UTT, "ZywOo")
    assert "Doch 于开口前 0.25 秒从 HutRoof 降至 BombsiteA" in clues["enemy_movement"]
    assert "Outside" not in clues["enemy_movement"]
    action = clues["speaker_action"]
    assert "开口时持 Molotov" in action and "由 Smoke Grenade 切至 Molotov" in action
    assert "2.59 秒其燃烧弹起火" in action and action.count("起火") == 1 and "投出" not in action
    prompt = context.prompt(UTT, "ZywOo")
    prefix, evidence = prompt.split(EVIDENCE_SEPARATOR)
    assert prefix == context.prompt(UTT, "different player").split(EVIDENCE_SEPARATOR)[0]
    assert "ZywOo" not in prefix and json.loads(evidence)["listening_clues"] == clues


def test_real_nuke_drop_and_molotov_clues():
    bundle = Path(__file__).resolve().parents[1] / "workspace_data/real_matches/zywoo_nuke/bundle"
    if not (bundle / "voice_manifest.json").is_file():
        pytest.skip("本地真实 FACEIT 素材未安装")
    ctx = MatchContext(bundle)
    utterances = sorted(((utt, track["display_name"]) for track in read_json(bundle / "voice_manifest.json")["tracks"]
                         for utt in track["utterances"]),
                        key=lambda row: (row[0]["match_start_sec"], row[0]["steamid"], row[0]["utt_id"]))
    facts = {}
    for number in (329, 338):
        prompt = ctx.prompt(*utterances[number - 1], region_hint="eu")
        assert len(prompt) <= MAX_PROMPT_CHARS
        facts[number] = json.loads(prompt.split(EVIDENCE_SEPARATOR)[1])["listening_clues"]
    assert "Doch 于开口前 1.11 秒从 HutRoof 降至 BombsiteA（相邻采样 Δz -38.6）" in facts[329]["enemy_movement"]
    assert "开口前 0.36 秒由 Smoke Grenade 切至 Molotov" in facts[338]["speaker_action"]
    assert "开口后 2.59 秒其燃烧弹起火" in facts[338]["speaker_action"]


def test_long_roster_and_quoted_dialogue_fit_single_request(context):
    ids = [UTT["steamid"], *(str(i) for i in range(1, 10))]
    long_name = '"' * 120
    context.names = {sid: long_name for sid in ids}
    context.rounds[1].update(ct_team_players=ids[:5], t_team_players=ids[5:])
    def frame(sec, place, weapon, z):
        return dict(sec=sec, round_num=1, players=[dict(
            steamid=sid, team="CT" if sid in ids[:5] else "T", alive=True, place=place,
            hp=100, z=z, weapon=weapon) for sid in ids])
    context.frames = Timeline([frame(9.5, long_name, long_name, 0), frame(9.75, long_name+"Q", "Molotov", -50)])
    history = [dict(steamid=ids[0], speaker=long_name, raw_text=long_name, round_num=1,
                    match_end_sec=end) for end in (8., 9.)]
    prompt = context.prompt(UTT, long_name, "eu", history)
    assert len(prompt) <= MAX_PROMPT_CHARS
    evidence = json.loads(prompt.split(EVIDENCE_SEPARATOR)[1])
    assert evidence["alive"] == {"CT": 5, "T": 5}
    assert "Molotov" in evidence["listening_clues"]["speaker_action"]
