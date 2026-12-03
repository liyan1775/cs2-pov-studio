"""Find an exchange with a decision, a teammate's observed action and a payoff."""
from collections import Counter
from math import hypot
from pathlib import Path

from cs2studio.storage import read_json, write_json
from .context import MatchContext
from .translate import publish_comms, speech_act

ACTIONS = {"kill": "击杀", "flash": "给闪", "smoke": "封烟", "he": "投雷", "molotov": "封火",
           "bomb_planted": "下包", "bomb_begindefuse": "开始拆包", "bomb_defused": "拆掉炸弹",
           "rotate": "转移位置"}
PAYOFFS = {"kill", "bomb_planted", "bomb_defused"}
LIGHT_WEAPONS = {"glock", "hkp2000", "usp_silencer", "p250", "tec9", "fiveseven", "deagle",
                 "revolver", "cz75a", "elite", "ssg08", "mac10", "mp9", "nova", "p2000", "usp-s"}
RIFLES = {"ak47", "m4a1", "m4a1_silencer", "awp", "aug", "sg556", "famas", "galilar"}


def _rotations(frames, call):
    # A movement call plus a teammate actually traversing two named areas.
    words = f"{call['raw_text']} {call['zh_text']}".lower()
    if not any(term in words for term in ("rotate", "转", "回防", "回点", "换点")) or not frames:
        return []
    initial = {p["steamid"]: p for p in frames[0]["players"]}
    moves = []
    for frame in frames[1:]:
        for p in frame["players"]:
            prev = initial.get(p["steamid"])
            if not prev or p["team"] != call["team"] or not p["alive"] or not prev["alive"]:
                continue
            if not (prev.get("place") and p.get("place") and p["place"] != prev["place"]):
                continue
            if hypot(p["x"] - prev["x"], p["y"] - prev["y"]) < 450:
                continue
            moves.append({"type": "rotate", "actor_steamid": p["steamid"], "actor_team": p["team"],
                          "sec": frame["sec"], "actor_place": p["place"]})
            del initial[p["steamid"]]
    return moves


def _round_tags(ctx, call, rnd, moves, finish_sec):
    number, team = call["round_num"], call["team"]
    tags = []
    near = ctx.frames.between(number, call["match_start_sec"] - .5, call["match_start_sec"] + .5)
    if near:
        alive = Counter(p["team"] for p in near[0]["players"] if p["alive"])
        if alive[team] in (1, 2) and alive[team] < alive["T" if team == "CT" else "CT"]:
            tags.append("少打多残局")
    if any(m["type"] == "rotate" for m in moves):
        tags.append("转点配合")
    for start in (m for m in moves if m["type"] == "bomb_begindefuse"):
        if any(m["type"] == "kill" and m.get("actor_steamid") == start.get("actor_steamid")
               and start["sec"] < m["sec"] < start["sec"] + 4.9 for m in moves):
            tags.append("点拆后接枪")
            break
        later_taps = [m for m in moves if m["type"] == "bomb_begindefuse"
                      and m.get("actor_steamid") == start.get("actor_steamid") and m["sec"] > start["sec"]]
        if later_taps and any(m["type"] == "kill" and m.get("actor_team") == team
                              and start["sec"] < m["sec"] < later_taps[0]["sec"] for m in moves):
            tags.append("点拆后队友补枪")
            break
    # Use weapons after purchases, not cash left after buying as an economy proxy.
    freeze = rnd.get("freeze_end_sec")
    opening = ctx.frames.between(number, freeze, freeze + 2) if freeze is not None else []
    if opening and rnd.get("winner") == team and finish_sec + 5 >= rnd["end_sec"]:
        gear = [(p["team"], str(p.get("weapon", "")).lower().removeprefix("weapon_"))
                for p in opening[-1]["players"] if p["alive"]]
        if sum(t == team and w in LIGHT_WEAPONS for t, w in gear) >= 3 and sum(
                t != team and w in RIFLES for t, w in gear) >= 3:
            tags.append("弱枪翻盘")
    return tags


def _candidate(ctx, call, dialogue, rnd):
    start, team, number = call["match_start_sec"], call["team"], call["round_num"]
    if team not in {"CT", "T"} or speech_act(call) != "decision":
        return None
    if call.get("confidence") == "low" and any(mark in call["raw_text"] for mark in ("[", "…", "...", "?")):
        return None
    # Post-round reactions can extend into the official end, capped by the next round.
    next_round = ctx.rounds.get(number + 1, {})
    round_end = min(ctx.match["duration_sec"], next_round.get("start_sec", ctx.match["duration_sec"]),
                    rnd.get("official_end_tick", rnd["end_sec"] * ctx.match["tickrate"]) / ctx.match["tickrate"])
    window_end = min(start + 23, round_end)
    nearby = [c for c in dialogue if start < c["match_start_sec"] <= window_end and c["team"] == team]
    if not any(c["steamid"] != call["steamid"] for c in nearby):
        return None
    events = ctx.events.between(number, start, window_end)
    frames = ctx.frames.between(number, start, window_end)
    moves = sorted([*events, *_rotations(frames, call)], key=lambda e: e["sec"])
    actions = [e for e in moves if e["type"] in ACTIONS and e.get("actor_team") == team
               and e.get("actor_steamid") and e["actor_steamid"] != call["steamid"]
               and start < e["sec"] <= start + 13]
    if not actions:
        return None
    for action in actions:
        participants = {action["actor_steamid"], call["steamid"]}
        reactions = [c for c in nearby if c["match_start_sec"] >= action["sec"]
                     and c["steamid"] in participants and speech_act(c) == "reaction"
                     and c["match_end_sec"] <= window_end]
        results = [e for e in events if action["sec"] < e["sec"] <= window_end and e["type"] in PAYOFFS
                   and (e.get("actor_steamid") in participants or e.get("victim_steamid") == action["actor_steamid"])]
        acknowledged = any(c["steamid"] == action["actor_steamid"] and speech_act(c) == "response"
                           and abs(c["match_start_sec"] - action["sec"]) <= 6 for c in nearby)
        if reactions or (acknowledged and results):
            break
    else:
        return None
    response = reactions[0] if reactions else None
    result = next((e for e in results if response is None or e["sec"] <= response["match_end_sec"]), None)
    conclusion = (f'{response["speaker"]}：“{response["zh_text"]}”' if response else
                  f'{result.get("actor_name") or result.get("actor_team") or "选手"}{ACTIONS[result["type"]]}')
    finish_sec = response["match_end_sec"] if response else result["sec"]
    # Include the teammate's spoken response even when it trails the event payoff.
    teammate = next((c for c in nearby if c["steamid"] == action["actor_steamid"] and
                     c["match_start_sec"] <= finish_sec + 3), None)
    if teammate is None:
        return None
    finish_sec = max(finish_sec, call["match_end_sec"], teammate["match_end_sec"])
    left = max(rnd["start_sec"], start - 2.25)
    right = min(round_end, max(left + 15, finish_sec + 1.8))
    left = max(rnd["start_sec"], min(left, right - 15))
    if not 15 <= right - left <= 30 or finish_sec > right:
        return None
    # Don't sever an overlapping teammate's spoken line at either edge.
    included = [c for c in dialogue if c["match_start_sec"] < right and c["match_end_sec"] > left]
    if included:
        left = max(rnd["start_sec"], min(left, min(c["match_start_sec"] for c in included) - .3))
        right = min(round_end, max(right, max(c["match_end_sec"] for c in included) + .5))
    if right - left > 30:
        return None
    tags = _round_tags(ctx, call, rnd, [m for m in moves if m["sec"] <= right], finish_sec)
    exchange = [c for c in included if c["team"] == team]
    emotion = sum(c.get("emotion") in ("excited", "urgent") for c in exchange)
    density = len(exchange) / (right - left)
    score = 5 + min(1.5, density * 6) + min(1., emotion * .35) + min(1.8, len(tags) * .9)
    score += .5 * bool(response) + .2 * (call.get("importance") == "key")
    names = {p["steamid"]: p["display_name"] for p in ctx.match.get("players", [])}
    actor = names.get(action["actor_steamid"]) or action.get("actor_name") or "队友"
    return {
        "round_num": number, "match_start_sec": round(left, 3), "match_end_sec": round(right, 3),
        "title": (tags[0] if tags else "队内配合") + " · " + call["zh_text"][:24],
        "score": round(score, 2), "tags": tags,
        "reason": f'{call["speaker"]}：“{call["zh_text"]}” → {action["sec"]:.1f}s {actor}{ACTIONS[action["type"]]} → {conclusion}',
        "evidence": {"decision": call["cue_id"], "teammate": teammate["cue_id"], "action_sec": action["sec"],
                     "action": action["type"], "result_sec": None if result is None else result["sec"],
                     "reaction": None if response is None else response["cue_id"]},
    }


def hooks(bundle: Path):
    bundle = Path(bundle)
    script_path = bundle / "script.json"
    script = read_json(script_path)
    if not script.get("hooks"):
        ctx = MatchContext(bundle)
        candidates = []
        for number, rnd in ctx.rounds.items():
            dialogue = sorted((c for c in script["cues"] if c.get("keep") and c["round_num"] == number),
                              key=lambda c: c["match_start_sec"])
            for call in dialogue:
                candidate = _candidate(ctx, call, dialogue, rnd)
                if candidate:
                    candidates.append(candidate)
        chosen = []
        for item in sorted(candidates, key=lambda h: -h["score"]):
            if any(max(item["match_start_sec"], prev["match_start_sec"]) <
                   min(item["match_end_sec"], prev["match_end_sec"]) for prev in chosen):
                continue
            chosen.append({"hook_id": f"h{len(chosen) + 1:02d}", **item})
            if len(chosen) == 8:
                break
        if chosen:
            # Load the latest edits and patch only the candidate list.
            script = read_json(script_path)
            if not script.get("hooks"):
                script["hooks"] = chosen
                write_json(script_path, script)
    publish_comms(bundle, script)
    print(f"{len(script['hooks'])} 个开篇候选 · {script_path}")
    return script["hooks"]
