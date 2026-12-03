"""Rank local match bundles for a POV editor before paid translation."""
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from math import hypot
from pathlib import Path
from statistics import median
import time

from cs2studio.storage import read_json, read_lines, write_json
from .score_audio import coverage, read_calls


SILENT = "疑似走游戏外语音（Discord/TS）或静默局，不建议投入翻译"
TACTICAL = {"kill", "he", "flash", "smoke", "molotov", "rotate"}
SITES = {"bombsitea", "bombsiteb", "asite", "bsite", "sitea", "siteb"}


def position_index(bundle):
    # Index live player positions by round and time for six-second site-entry queries.
    positions = defaultdict(lambda: defaultdict(list))
    for row in read_lines(bundle / "positions.jsonl"):
        for p in row["players"]:
            if p.get("alive") and p.get("place") and p.get("x") is not None and p.get("y") is not None:
                positions[row["round_num"]][p["steamid"]].append(
                    (row["sec"], p["x"], p["y"], p["place"].lower()))
    return positions


def site_entry(points, start, end):
    # A teammate traverses 450+ game units into a bombsite after the call.
    # A sector label flickering at a doorway cannot by itself imply a rotation.
    i = bisect_right(points, (start, float("inf"))) - 1
    if i < 0 or start - points[i][0] > .51:
        return False
    _, x, y, place = points[i]
    j = bisect_right(points, (end, float("inf")), lo=i+1)
    return any(dest in SITES and dest != place and hypot(a-x, b-y) >= 450
               for _,a,b,dest in points[i+1:j])


@dataclass
class Player:
    alive_seconds: float = 0.
    live_calls: int = 0
    dead_calls: int = 0
    round_raw: int = 0
    raw_live_ptt: int = 0
    linked: set = field(default_factory=set)
    responses: set = field(default_factory=set)
    evidence: dict = field(default_factory=dict)


def ratio(x, y):
    return x / y if y else 0.


def summarize(rounds, events, positions, calls, focus):
    people = defaultdict(Player)
    total_live = total_round = active = overlap = all_speech = 0.
    noisy, clipped, samples = [], 0, 0
    valid_rounds = []
    for r in rounds:
        number, end, freeze = r["round_num"], r["end_sec"], r.get("freeze_end_sec")
        team = next((r[key] for key in ("ct_team_players", "t_team_players") if focus in r[key]), [])
        if not team or freeze is None or end <= freeze:
            continue
        valid_rounds.append(number)
        total_round += end - r["start_sec"]
        total_live += end - freeze
        deaths = {}
        moves = []
        for e in events[number]:
            if e["type"] == "kill" and e.get("victim_steamid") in team:
                victim = e["victim_steamid"]
                deaths[victim] = min(e["sec"], deaths.get(victim, end))
            if e.get("actor_steamid") in team and e["type"] in TACTICAL:
                moves.append((e["sec"], e["actor_steamid"], e["type"]))
        for sid in team:
            people[sid].alive_seconds += max(0., min(end, deaths.get(sid, end)) - freeze)
        squad = [c for c in calls[number] if c.speaker in team]
        live_speech, whole, live_calls = [], [], []
        for call in squad:
            person = people[call.speaker]
            person.round_raw += 1
            if call.hp != 0 and freeze <= call.start < deaths.get(call.speaker,end) and call.start < end:
                person.raw_live_ptt += 1
            if not call.active:
                continue
            whole.extend((call.speaker, max(r["start_sec"], a), min(end, b)) for a,b in call.active)
            live_speech.extend((call.speaker, max(freeze, a), min(end, b)) for a,b in call.active)
            start = call.active[0][0]
            if not freeze <= start < end:
                continue
            clipped += call.clipped
            samples += call.samples
            if call.snr is not None:
                noisy.append(call.snr)
            if call.hp == 0 or start >= deaths.get(call.speaker, end):
                person.dead_calls += 1
                continue
            person.live_calls += 1
            live_calls.append((start, call.speaker))
        live_calls.sort()
        move_times = [t for t, _, _ in moves]
        for index, (start, sid) in enumerate(live_calls):
            limit = min(end, start+6)
            after = bisect_right(live_calls, (limit, chr(0x10ffff)))
            response = any(t > start and who != sid for t,who in live_calls[index+1:after])
            actions = {kind for t,actor,kind in moves[bisect_right(move_times,start):bisect_right(move_times,limit)]
                       if actor != sid}
            if any(site_entry(positions[number].get(who, []), start, limit) for who in team if who != sid):
                actions.add("rotate")
            if response:
                people[sid].responses.add(number)
                actions.add("reply")
            if actions:
                people[sid].linked.add(number)
                people[sid].evidence.setdefault(number, set()).update(actions)
        voiced, simultaneous = coverage(live_speech)
        active += voiced
        overlap += simultaneous
        all_speech += coverage(whole)[0]
    protagonist = people[focus]
    squad_calls = sum(p.live_calls for p in people.values())
    squad_dead = sum(p.dead_calls for p in people.values())
    dead_share = ratio(squad_dead, squad_calls+squad_dead)
    hero_dead_share = ratio(protagonist.dead_calls, protagonist.live_calls+protagonist.dead_calls)
    simultaneous = ratio(overlap, active)
    snr = round(median(noisy), 2) if noisy else None
    clip_fraction = ratio(clipped, samples)
    hero_rate = ratio(protagonist.live_calls*60, protagonist.alive_seconds)
    squad_rate = ratio(squad_calls*60, total_live)
    linked_ratio = ratio(len(protagonist.linked), len(valid_rounds))
    factors = dict(hero_rate=min(1., hero_rate / 3), hero_linked=linked_ratio,
                   team_rate=min(1., squad_rate / 10))
    # Prioritize an audible protagonist who initiates exchanges across many rounds.
    score = (50*factors["hero_rate"] + 30*linked_ratio + 20*factors["team_rate"])
    score *= (1-.45*max(dead_share, hero_dead_share)) * (1-.35*simultaneous)
    if snr is not None:
        score *= .55 + .45*min(1., snr/15)
    score *= 1 - .5*min(1., clip_fraction/.03)
    flags = []
    # Repeated mic taps can inflate the call count while leaving almost the
    # whole team channel silent. Use occupied time independent of tap rate.
    if valid_rounds and ratio(all_speech,total_round) < .015:
        flags.append(SILENT)
        score = min(score, 10.)
    if valid_rounds and dead_share > .5:
        flags.append("过半实战发言来自已阵亡队员")
    if hero_dead_share > .5:
        flags.append("主角过半实战发言发生在阵亡后")
    if snr is not None and snr < 8:
        flags.append("干声与底噪区分弱，建议试听")
    if clip_fraction > .01:
        flags.append("干声削波过多，建议试听")
    if simultaneous > .35:
        flags.append("多人叠话较多，建议试听")
    if not valid_rounds:
        flags.append("缺少可计分的正式实战时段")
    disposition = "可优先试听"
    if SILENT in flags:
        disposition = "不建议投入翻译"
    elif not valid_rounds or (snr is not None and snr < 8) or clip_fraction > .01:
        disposition = "暂缓翻译，先核查干声与实战记录"
    elif not protagonist.live_calls or hero_dead_share > .5:
        disposition = "优先改选队内视角"
    candidates = sorted((sid for sid in people if people[sid].linked and SILENT not in flags),
                        key=lambda sid: (-len(people[sid].responses), -len(people[sid].linked),
                                         -people[sid].live_calls, sid))
    linked_rounds = sorted(set().union(*(p.linked for p in people.values())))
    return dict(score=round(score,1), flags=flags, recommendation=disposition, scored_rounds=valid_rounds,
                omitted_rounds=[r["round_num"] for r in rounds if r["round_num"] not in valid_rounds],
                raw_team_calls=sum(p.round_raw for p in people.values()), raw_hero_calls=protagonist.round_raw,
                raw_hero_live_ptt=protagonist.raw_live_ptt,
                hero_live_calls=protagonist.live_calls, hero_alive_minutes=round(protagonist.alive_seconds/60,3),
                hero_live_calls_per_alive_min=round(hero_rate,3), hero_dead_calls=protagonist.dead_calls,
                hero_dead_fraction=round(hero_dead_share,4),
                team_live_calls=squad_calls, team_live_minutes=round(total_live/60,3),
                team_live_calls_per_round_min=round(squad_rate,3), team_dead_calls=squad_dead,
                team_dead_fraction=round(dead_share,4), hero_linked_rounds=sorted(protagonist.linked),
                hero_links={str(n):sorted(items) for n,items in sorted(protagonist.evidence.items())},
                team_linked_rounds=linked_rounds, squad_voice_fraction=round(ratio(all_speech,total_round),4),
                dry_snr_estimate_db=snr, snr_utterances=len(noisy), clip_fraction=round(clip_fraction,6),
                overlap_fraction=round(simultaneous,4),
                igl_candidates=[dict(steamid=sid, live_calls=people[sid].live_calls,
                                     replied_rounds=len(people[sid].responses), linked_rounds=len(people[sid].linked))
                                for sid in candidates[:3] if people[sid].live_calls])


def score_bundle(bundle, player=None):
    match = read_json(bundle / "match.json")
    rounds = read_json(bundle / "rounds.json")
    roster = {p["steamid"]:p for p in match["players"]}
    if not roster:
        raise ValueError(f"比赛没有选手名单：{bundle}")
    selection_path = bundle.parent / "round_selection.json"
    selection = read_json(selection_path) if selection_path.is_file() else {}
    selection = selection if selection.get("steamid") in roster else {}
    calls = read_calls(bundle)
    candidates = [p for p in roster.values() if player and player.casefold() in {
        str(name).casefold() for name in [p["steamid"], p.get("display_name"), p.get("raw_name"), *p.get("aliases", [])]
        if name}]
    if player:
        if len(candidates) != 1:
            raise ValueError(f"主角名字须唯一匹配，也可传 SteamID：{player} ({bundle})")
        hero, source = candidates[0]["steamid"], "explicit"
    elif selection:
        hero, source = selection["steamid"], "round_selection"
    else:
        # Newly extracted demos lack a POV identity. Propose a speaker with
        # the most audible live calls; --player can explicitly select either side.
        by_num = {r["round_num"]:r for r in rounds}
        counts = defaultdict(int)
        for n, lines in calls.items():
            rnd = by_num.get(n)
            if not rnd or rnd.get("freeze_end_sec") is None:
                continue
            for c in lines:
                if c.active and c.hp != 0 and rnd["freeze_end_sec"] <= c.active[0][0] < rnd["end_sec"]:
                    counts[c.speaker] += 1
        hero = max(roster, key=lambda sid: counts[sid])
        source = "inferred_most_live_speech"
    events = defaultdict(list)
    for event in read_lines(bundle / "events.jsonl"):
        events[event["round_num"]].append(event)
    positions = position_index(bundle)
    full = summarize(rounds, events, positions, calls, hero)
    selected = set(selection.get("selected_rounds", []))
    scope = summarize([r for r in rounds if r["round_num"] in selected], events, positions, calls, hero) if selected else None
    other_squad = None
    if source == "inferred_most_live_speech":
        # A bare Demo identifies neither the intended POV nor its teammates. A
        # talkative opponent must not hide a silent squad from the editor.
        for rnd in rounds:
            other = next((rnd[key] for key in ("ct_team_players", "t_team_players")
                          if rnd[key] and hero not in rnd[key]), [])
            if other:
                speaker = max((sid for sid in other if sid in roster), key=lambda sid: counts[sid], default=None)
                if speaker:
                    stats = summarize(rounds, events, positions, calls, speaker)
                    other_squad = dict(candidate=roster[speaker]["display_name"], steamid=speaker,
                                       recommendation=stats["recommendation"], flags=stats["flags"],
                                       team_live_calls=stats["team_live_calls"])
                break
    for stats in (full, scope):
        if stats:
            for candidate in stats["igl_candidates"]:
                candidate["display_name"] = roster.get(candidate["steamid"], {}).get("display_name", candidate["steamid"])
    return dict(bundle=str(bundle.resolve()), match_id=match["match_id"], map=match["map_name"], hero=roster[hero]["display_name"],
                steamid=hero, hero_source=source, full_match=full, selected_rounds=scope, other_squad=other_squad)


def discover(folder):
    if (folder / "match.json").is_file():
        return [folder]
    return sorted({p.parent for glob in ("*/match.json", "*/*/match.json") for p in folder.glob(glob)})


def register_score(core):
    cmd = core.add_parser("score", help="离线评估比赛队内沟通，支持批量排名")
    cmd.add_argument("folder", type=Path, help="一个比赛包或包含多场比赛的父目录")
    cmd.add_argument("--player", help="主角昵称、别名或 SteamID；默认读取选轮记录或推举活跃选手")
    cmd.add_argument("--out", type=Path, help="JSON 报告；默认位于输入目录 comms_score.json")
    cmd.set_defaults(run=score_command)


def score_command(args):
    started = time.perf_counter()
    bundles = discover(args.folder)
    if not bundles:
        raise ValueError(f"找不到 match.json：{args.folder}")
    runs = sorted((score_bundle(b, args.player) for b in bundles), key=lambda row: -row["full_match"]["score"])
    path = args.out or args.folder / "comms_score.json"
    if path.exists():
        prior = read_json(path) if path.is_file() and path.suffix.lower() == ".json" else None
        if not isinstance(prior, dict) or prior.get("report_type") != "comms_worthiness":
            raise ValueError("输出路径已被其他文件占用，请使用新的 JSON 报告路径。")
    report = dict(report_type="comms_worthiness", elapsed_seconds=round(time.perf_counter()-started,3),
                  basis="全场排序。有效开麦按干声能量估计。存活率按主角存活分钟、全队实战分钟分别计算。"
                        "死后占比按实战内有效开麦计算。6 秒同队回应或行动表示时间相关，转点取队友移入另一具名包点并移动至少 450 单位。"
                        "叠麦按有效语音并集时长计算。干声 SNR 为非全零窗内 P85/P15 能量估计，剪平样本阈值为 32760。", matches=runs)
    write_json(path, report)
    print("全场排序  主角         得分   主角存活句/分钟   队伍存活句/分钟   主角互动轮   死后占比   干声估计dB   削波/叠麦")
    for i,row in enumerate(runs,1):
        s = row["full_match"]
        snr = s["dry_snr_estimate_db"]
        quality = f"{snr:.1f}" if snr is not None else "缺样"
        print(f"{i:>4}      {row['hero']:<12} {s['score']:>4.1f}   {s['hero_live_calls']:>3} / {s['hero_live_calls_per_alive_min']:.2f}"
              f"            {s['team_live_calls_per_round_min']:>5.2f}       {len(s['hero_linked_rounds'])}/{len(s['scored_rounds'])}"
              f"       {s['team_dead_fraction']:.0%}       {quality:>4}       {s['clip_fraction']:.1%}/{s['overlap_fraction']:.0%}")
        selected = row["selected_rounds"]
        if selected:
            print(f"          精选轮 {selected['scored_rounds']}：主角实战存活开麦 {selected['raw_hero_live_ptt']} 段，"
                  f"有效 {selected['hero_live_calls']} 段，全队各阶段开麦 {selected['raw_team_calls']} 段。")
        if s["igl_candidates"]:
            print("          沟通指挥候选：" + "、".join(p["display_name"] for p in s["igl_candidates"]))
        if row["hero_source"] == "inferred_most_live_speech":
            print("          尚无 POV 主角记录，表中用活跃发言人代选，可用 --player 指定。")
            other = row["other_squad"]
            if other:
                print(f"          另一队 {other['candidate']} 一侧：{other['team_live_calls']} 次存活发言，"
                      + ("；".join(other["flags"]) or other["recommendation"]))
        for warning in s["flags"]:
            print(f"          {'红牌' if warning == SILENT else '提示'} · {warning}")
    print(f"本地耗时 {report['elapsed_seconds']:.2f} 秒，JSON 报告 {path}")
    return path
