"""Export isolated match-clock utterances and import checked answers from a listener."""
import re
import tempfile
from pathlib import Path

from cs2studio.storage import read_json, write_json
from .providers import _require_quality
from .context import MatchContext, REGION_HINTS, glossary
from .translate import (_cut_wav, commit_cues, selected_utterances, validated_cue)


def pack_audio(bundle, out, rounds=None, team_of=None, region_hint="auto"):
    master = bundle / "script.json"
    script = read_json(master) if master.is_file() else {}
    entries, focus = selected_utterances(bundle, script, rounds, team_of)
    known = {cue["utt_id"] for cue in script.get("cues", [])}
    context = MatchContext(bundle)
    brief = {
        "match_id": context.match["match_id"], "focus_steamid": focus,
        "rounds": rounds, "team_of": focus if team_of is not None else None,
        "region_hint": region_hint, "accent_hint": REGION_HINTS[region_hint],
        "map": context.match["map_name"], "glossary": glossary(context.match["map_name"]),
        "instructions": "复制 answer_format，填实际模型名。逐段将 cue_id、utt_id 和全部 answer_fields 填入 cues。按序原速听每个 WAV。只用线索辨别发音相近的词。听不到的词留缺口；"
                        "只有噪声时双语留空、keep=false、confidence=low。同队已结束的前句可参考。",
        "answer_fields": {
            "raw_text": "听到的原语", "en_text": "自然英文", "zh_text": "简短中文队内口令",
            "keep": "布尔值", "confidence": "high|medium|low", "importance": "key|normal|filler",
            "emotion": "calm|urgent|excited|unknown", "speech_act": "decision|response|reaction|other",
            "tactical_note": "简短战术注释", "fact_check": {
                "claim": "可核查主张", "truth": "比赛证据",
                "verdict": "accurate|inaccurate|uncertain|not_applicable"}},
        "clips": [],
    }
    brief["answer_format"] = {k: brief[k] for k in ("match_id", "focus_steamid", "team_of", "rounds", "region_hint")}
    brief["answer_format"].update(model="<实际听音模型或人工听校者>", cues=[])
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "pack"
        stage.mkdir()
        for index, (utt, speaker, path) in entries:
            if utt["utt_id"] in known:
                continue
            label = f"c{index:03d}"
            wav = label + ".wav"
            (stage / wav).write_bytes(_cut_wav(path, utt["wav_start_sec"], utt["wav_end_sec"]))
            brief["clips"].append({
                "cue_id": label, "utt_id": utt["utt_id"], "wav": wav, "speaker": speaker,
                **{k: utt[k] for k in ("steamid", "round_num", "match_start_sec", "match_end_sec")},
                "clues": context.clues(utt, speaker, history=script.get("cues", ())),
            })
        write_json(stage / "listening_brief.json", brief)
        if out.exists() and any(out.iterdir()):
            if not all((out / f.name).is_file() and (out / f.name).read_bytes() == f.read_bytes()
                       for f in stage.iterdir()):
                raise ValueError(f"精听包目录已有其他内容，请换一个空目录：{out}")
        else:
            if out.exists():
                out.rmdir()  # Empty caller-created directory.
            stage.rename(out)
    return out / "listening_brief.json"


def import_transcripts(bundle, answers, allow_lite=False):
    data = read_json(answers)
    match_id = read_json(bundle / "match.json")["match_id"]
    if not isinstance(data, dict) or data.get("match_id") != match_id:
        raise ValueError("精听答卷与当前 match_id 不匹配")
    model = data.get("model")
    if not isinstance(model, str) or not model.strip() or model.strip().startswith("<"):
        raise ValueError("答卷须记录实际听音模型或听校者")
    for name in re.split(r"[\s+,]+", model.strip()):
        _require_quality(name, allow_lite)
    if not isinstance(data.get("cues"), list) or not data["cues"]:
        raise ValueError("答卷 cues 需要至少一条已听校的发言")
    region = data.get("region_hint", "auto")
    rounds = data.get("rounds")
    focus = data.get("focus_steamid")
    team = data.get("team_of", focus)
    if (not isinstance(region, str) or region not in REGION_HINTS
            or (rounds is not None and not isinstance(rounds, str))
            or (team is not None and (not focus or team != focus))
            or "focus_steamid" not in data or (focus is not None and not isinstance(focus, str))):
        raise ValueError("答卷的地区、回合或主角字段无效，请沿用精听包的 answer_format")
    master = bundle / "script.json"
    script = read_json(master) if master.is_file() else {}
    if script.get("provider") == "mock":
        raise ValueError("离线演练稿与正式精听答卷应使用独立比赛包")
    if focus and script.get("focus_steamid") not in (None, focus):
        raise ValueError("答卷主角与定稿不一致")
    entries, actual_focus = selected_utterances(bundle, script, rounds, team)
    if actual_focus != focus:
        raise ValueError("答卷主角与比赛选择不一致")
    selected = {f"c{i:03d}": row for i, row in entries}
    seen, cues = set(), []
    for row in data["cues"]:
        label = row.get("cue_id") if isinstance(row, dict) else None
        if not isinstance(label, str) or label not in selected or label in seen:
            raise ValueError(f"答卷存在重复、未知或超出选择范围的编号：{label}")
        utt, speaker, _ = selected[label]
        if row.get("utt_id") != utt["utt_id"]:
            raise ValueError(f"{label} 的 utt_id 与干声不匹配")
        if not isinstance(row.get("en_text"), str):
            raise ValueError(f"{label} 需要字符串 en_text，听不清时填空字符串")
        cues.append(validated_cue(label, utt, speaker, row, model.strip(), region, focus))
        seen.add(label)
    commit_cues(bundle, match_id, "agent-audio", focus, cues)
    return master


def register_audio(pov):
    cmd = pov.add_parser("pack-audio", help="导出待听的同队干声和逐句战局线索")
    cmd.add_argument("--bundle", type=Path, required=True)
    cmd.add_argument("--rounds")
    cmd.add_argument("--team-of")
    cmd.add_argument("--region-hint", choices=REGION_HINTS, default="auto")
    cmd.add_argument("--out", type=Path, required=True)
    cmd.set_defaults(run=lambda a: print(pack_audio(a.bundle, a.out, a.rounds, a.team_of, a.region_hint)))
    cmd = pov.add_parser("import-transcripts", help="将旗舰听校答卷并入定稿")
    cmd.add_argument("--bundle", type=Path, required=True)
    cmd.add_argument("--in", dest="answers", type=Path, required=True)
    cmd.add_argument("--allow-lite", action="store_true", help="显式接受标记为轻量模型的答卷")
    cmd.set_defaults(run=lambda a: print(import_transcripts(a.bundle, a.answers, a.allow_lite)))
