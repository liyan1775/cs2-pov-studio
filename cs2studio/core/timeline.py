"""Competitive round windows and event coordinates from demoparser2."""
from bisect import bisect_right
from math import isfinite
from numbers import Integral, Real


RATE = 64  # Source 2 demos use 64 game ticks per second
ALIASES = {"ebule": "donk", "cemen_bakin": "kyousuke"}
SIDES = {2: "T", 3: "CT", "T": "T", "CT": "CT"}
REASONS = {1: "bomb_exploded", 7: "bomb_defused", 8: "t_killed", 9: "ct_killed",
           11: "hostage_rescued", 12: "time_ran_out", 17: "t_surrender", 18: "ct_surrender"}
EVENTS = {"player_death": "kill", "player_hurt": "hurt", "bomb_planted": "bomb_planted",
          "bomb_defused": "bomb_defused", "bomb_begindefuse": "bomb_begindefuse",
          "smokegrenade_detonate": "smoke", "flashbang_detonate": "flash",
          "hegrenade_detonate": "he", "inferno_startburn": "molotov"}


def steamid(value):
    """Nulls, bots and lossy float identifiers cannot safely join player data."""
    if isinstance(value, Integral):
        value = str(value)
    if isinstance(value, str) and len(value) == 17 and value.isascii() and value.isdigit():
        return value
    return None


def clean(value):
    return None if isinstance(value, Real) and not isfinite(value) else value


def point(row, keys):
    values = [clean(row.get(k)) for k in keys]
    return [round(float(v), 3) for v in values] if None not in values else None


def collect(parser, names, **props):
    return {name: sorted(frame.to_dict("records"), key=lambda row: row["tick"])
            for name, frame in parser.parse_events(list(names), **props)}


class Rounds:
    def __init__(self, data):
        self.data = data
        self.starts = [r["start_tick"] for r in data]

    def at(self, tick):
        i = bisect_right(self.starts, tick) - 1
        if i >= 0 and tick <= self.data[i]["official_end_tick"]:
            return self.data[i]
        return None


def rounds_from_events(rows):
    starts = rows.get("round_start", [])
    freezes = rows.get("round_freeze_end", [])
    officials = rows.get("round_officially_ended", [])
    matches = rows.get("cs_win_panel_match", [])
    result = []
    last_end = -1
    for end in rows.get("round_end", []):
        tick = end["tick"]
        side = SIDES.get(end.get("winner"))
        if end.get("is_warmup_period") or not side or end.get("reason") in (10, 16):
            continue
        def live_before(series):
            return [r for r in series if last_end < r["tick"] <= tick and not r.get("is_warmup_period")]
        start = live_before(starts)
        freeze = live_before(freezes)
        if not start and not freeze:
            continue
        # Some Valve files start in warmup and omit the first live round_start.
        # Newer game builds increment total_rounds_played at round_end.
        boundary = start[-1] if start else freeze[-1]
        score = boundary.get("total_rounds_played")
        start_tick = boundary["tick"]
        freeze_tick = freeze[-1]["tick"] if freeze and freeze[-1]["tick"] >= start_tick else None
        if freeze_tick is None and end.get("reason") not in (17, 18, "t_surrender", "ct_surrender"):
            continue
        next_start = next((r["tick"] for r in starts if r["tick"] > tick), float("inf"))
        official = next((r["tick"] for r in officials if tick <= r["tick"] <= next_start), None)
        if official is None:
            official = next((r["tick"] for r in matches if tick <= r["tick"] <= next_start), tick)
        # A scored knife/preamble round can be followed by a server restart at 0:0.
        if score == 0 and result:
            result.clear()
        result.append({"round_num": len(result) + 1, "start_tick": start_tick,
                       "freeze_end_tick": freeze_tick, "end_tick": tick, "official_end_tick": official,
                       "start_sec": start_tick / RATE,
                       "freeze_end_sec": freeze_tick / RATE if freeze_tick is not None else None,
                       "end_sec": tick / RATE, "winner": side,
                       "reason": REASONS.get(end.get("reason"), str(end.get("reason"))),
                       "ct_team_players": [], "t_team_players": [],
                       "score_ct_before": None, "score_t_before": None})
        last_end = tick
    if not result:
        raise ValueError("Demo 中找不到有胜方的正式回合，请检查比赛是否完整。")
    return Rounds(result)


def game_events(parser, rounds, players):
    result = []
    for name, rows in collect(parser, EVENTS, player=["X", "Y", "Z", "team_num", "last_place_name"]).items():
        for row in rows:
            tick = row["tick"]
            rnd = rounds.at(tick)
            if not rnd:
                continue
            kind = EVENTS[name]
            event = {"round_num": rnd["round_num"], "tick": tick, "sec": tick / RATE, "type": kind}
            roles = [("actor", "user")]
            if kind in ("kill", "hurt"):
                roles = [("actor", "attacker"), ("victim", "user")]
                event.update(weapon=clean(row.get("weapon")), headshot=bool(row.get("headshot", False)),
                             damage=clean(row.get("dmg_health")))
                if "health" in row:
                    event["victim_hp"] = clean(row["health"])
            for role, prefix in roles:
                sid = steamid(row.get(prefix + "_steamid"))
                event.update({role + "_steamid": sid,
                              role + "_name": players.get(sid, {}).get("display_name", clean(row.get(prefix + "_name"))),
                              role + "_team": SIDES.get(row.get(prefix + "_team_num")),
                              role + "_place": clean(row.get(prefix + "_last_place_name")),
                              role + "_pos": point(row, [prefix + "_" + axis for axis in "XYZ"])})
            if kind in ("smoke", "flash", "he", "molotov"):
                event["pos"] = point(row, "xyz")  # detonation, distinct from thrower's position
            if "site" in row:
                place = event["actor_place"]
                event["site"] = {"BombsiteA": "A", "BombsiteB": "B"}.get(place)
                event["site_entity"] = clean(row["site"])
            result.append(event)
    return sorted(result, key=lambda event: event["tick"])
