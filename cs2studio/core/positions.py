"""Quarter-second world frames and a small speaker-context index."""
from bisect import bisect_right
from collections import defaultdict
from itertools import groupby
import json

from .timeline import RATE, ALIASES, SIDES, clean, point, steamid


class SpeakerStates:
    def __init__(self):
        self.ticks = defaultdict(list)
        self.values = defaultdict(list)

    def record(self, sid, rnd, tick, state):
        key = (sid, rnd)
        if not self.values[key] or self.values[key][-1] != state:
            self.ticks[key].append(tick)
            self.values[key].append(state)

    def at(self, sid, tick, rnd):
        key = (sid, rnd)
        idx = bisect_right(self.ticks[key], tick) - 1
        return self.values[key][idx] if idx >= 0 else {}


def new_player(sid, name):
    raw = str(name or sid)
    display = ALIASES.get(raw.casefold(), raw)
    aliases = {}
    if sid == "76561199032006224":
        display = "kyousuke"
        aliases["aliases"] = list(dict.fromkeys((raw, "CEMEN_BAKIN", display)))
    return {"steamid": sid, "raw_name": raw, "display_name": display, **aliases,
            "team_initial": None, "kills": 0, "deaths": 0, "assists": 0, "voice_seconds": 0.0}


def write_positions(parser, path, rounds, events, players):
    ticks = sorted({tick for r in rounds.data
                    for tick in range(r["start_tick"], r["official_end_tick"] + 1, RATE // 4)})
    props = ["X", "Y", "Z", "health", "is_alive", "armor_value", "active_weapon_name",
             "balance", "yaw", "last_place_name", "flash_duration", "team_num", "team_rounds_total",
             "inventory", "is_bomb_dropped", "is_bomb_planted", "kills_total", "deaths_total", "assists_total"]
    data = parser.parse_ticks(props, ticks=ticks).sort_values("tick")
    # A dropped C4 has its own world entity. The last carrier may have
    # moved away or thrown it across the site.
    dropped_ticks = data.loc[data["is_bomb_dropped"].eq(True), "tick"].unique().tolist()
    dropped_positions = {}
    if dropped_ticks:
        weapons = parser.parse_weapons(ticks=dropped_ticks)
        for row in weapons.loc[weapons.weapon.isin(["C4", "C4 Explosive"])].itertuples(index=False):
            dropped_positions[int(row.tick)] = point(row._asdict(), "xyz")
        del weapons
    states = SpeakerStates()
    bomb_events = defaultdict(list)
    for e in events:
        if e["type"] in ("bomb_planted", "bomb_defused"):
            bomb_events[e["round_num"]].append(e)
    with path.open("w", encoding="utf-8") as stream:
        for tick, group in groupby(data.itertuples(index=False), key=lambda row: int(row.tick)):
            rnd = rounds.at(tick)
            if rnd is None:
                continue
            number = rnd["round_num"]
            frame = []
            bomb = {"state": "unknown", "pos": None, "site": None}
            dropped = planted = False
            for row in group:
                sid = steamid(row.steamid)
                team = SIDES.get(row.team_num)
                if not sid or not team:
                    continue
                stats = players.setdefault(sid, new_player(sid, row.name))
                stats["team_initial"] = stats["team_initial"] or team
                for field in ("kills", "deaths", "assists"):
                    value = clean(getattr(row, field + "_total"))
                    if value is not None:
                        stats[field] = int(value)
                roster = rnd[team.lower() + "_team_players"]
                if sid not in roster:
                    roster.append(sid)
                score = "score_" + team.lower() + "_before"
                if rnd[score] is None and clean(row.team_rounds_total) is not None and tick <= rnd["end_tick"]:
                    rnd[score] = int(row.team_rounds_total)
                pos = point(row._asdict(), "XYZ")
                if pos is None:
                    continue
                hp = clean(row.health)
                state = {"team": team, "place": clean(row.last_place_name),
                         "hp": int(hp) if hp is not None else None}
                states.record(sid, number, tick, state)
                frame.append({"steamid": sid, **state, "alive": bool(clean(row.is_alive)),
                              "armor": clean(row.armor_value), "weapon": clean(row.active_weapon_name),
                              "money": clean(row.balance), "x": pos[0], "y": pos[1], "z": pos[2],
                              "yaw": clean(row.yaw), "flashed": clean(row.flash_duration)})
                planted = planted or bool(clean(row.is_bomb_planted))
                dropped = dropped or bool(clean(row.is_bomb_dropped))
                if isinstance(row.inventory, (tuple, list)) and any(
                    str(w).casefold() in {"c4", "c4 explosive"} for w in row.inventory
                ):
                    bomb.update(state="carried", pos=pos)
            for e in bomb_events[number]:
                if e["tick"] > tick:
                    break
                bomb.update(state="planted" if e["type"] == "bomb_planted" else "defused",
                            pos=e["actor_pos"], site=e.get("site"))
            if rnd["reason"] == "bomb_exploded" and tick >= rnd["end_tick"]:
                bomb["state"] = "exploded"
            elif bomb["state"] == "unknown":
                bomb["state"] = "planted" if planted else "dropped" if dropped else "unknown"
                if dropped:
                    bomb["pos"] = dropped_positions.get(tick)
            if frame:
                stream.write(json.dumps({"tick": tick, "sec": tick / RATE, "round_num": number,
                                         "bomb": bomb, "players": frame}, ensure_ascii=False,
                                        allow_nan=False, separators=(",", ":")) + "\n")
    if path.stat().st_size == 0:
        raise ValueError("正式回合中未提取到选手位置。")
    return states
