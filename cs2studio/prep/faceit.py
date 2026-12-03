"""Locate matches exclusively through FACEIT Data API v4 or a supplied room ID."""
import datetime as dt
import json
import os
import re
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen

API = "https://open.faceit.com/data/v4"
ID = re.compile(r"1-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.I)
GUIDE = ("打开返回的官方 FACEIT 比赛房间，使用平台提供的 Demo 下载入口；"
         "如需权限，请使用本人有权访问的账号，或向素材所有者索取授权副本。")


def match_id(value):
    parsed = urlparse(value)
    if parsed.scheme:
        if parsed.scheme != "https" or parsed.hostname not in {"www.faceit.com", "faceit.com"}:
            raise ValueError("请提供 FACEIT 官方比赛房间链接")
        found = re.search(r"/cs2/room/([^/]+)(?:/|$)", parsed.path)
        value = found.group(1) if found else ""
    if not ID.fullmatch(value):
        raise ValueError("需要完整的 CS2 FACEIT match_id 或官方比赛房间链接")
    return value.lower()


def timestamp(value, end=False):
    if value is None:
        return None
    if value.isdigit():
        return int(value)
    instant = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=dt.timezone.utc)
    if len(value) == 10 and end:
        instant += dt.timedelta(days=1, seconds=-1)
    return int(instant.timestamp())


def lookup(endpoint, key, **query):
    params = urlencode({k: v for k, v in query.items() if v is not None})
    req = Request(f"{API}/{endpoint}?{params}", headers={"Authorization": f"Bearer {key}",
                                                         "Accept": "application/json"})
    try:
        with urlopen(req, timeout=25) as response:
            return json.load(response)
    except HTTPError as error:
        raise ValueError(f"FACEIT 官方接口返回 HTTP {error.code}，请检查 API Key、"
                         "访问权限或稍后重试。") from error


def room(identifier):
    return {"match_id": match_id(identifier),
            "room_url": f"https://www.faceit.com/en/cs2/room/{identifier}"}


def find(nickname=None, map_name=None, since=None, until=None, public_match=None):
    key = os.environ.get("FACEIT_API_KEY")
    if public_match:
        candidate = room(match_id(public_match))
        if key:
            detail = lookup("matches/" + candidate["match_id"], key)
            if detail.get("game") != "cs2":
                raise ValueError("比赛所属游戏不是 CS2")
            candidate.update(official_demo_urls=detail.get("demo_url", []),
                             verified_with_api=True)
        else:
            candidate["verified_with_api"] = False
        return {"candidates": [candidate], "guide": GUIDE}
    if not nickname or not key:
        raise ValueError("按昵称检索需要 --nickname 和 FACEIT_API_KEY；"
                         "已知公开比赛可直接使用 --match-id 或 --room-url。")
    begin, end = timestamp(since), timestamp(until, end=True)
    if begin is not None and end is not None and begin > end:
        raise ValueError("--from 必须早于 --to")
    player = lookup("players", key, nickname=nickname, game="cs2")
    pid = quote(str(player["player_id"]), safe="")
    target = (map_name or "").lower().removeprefix("de_")
    found = {}
    capped = False
    for offset in (0, 100, 200):
        params = {"from": None if begin is None else begin * 1000,
                  "to": None if end is None else end * 1000 + 999,
                  "offset": offset, "limit": 100}
        rows = lookup(f"players/{pid}/games/cs2/stats", key, **params)["items"]
        for row in rows:
            stats = row["stats"]
            actual = str(stats.get("Map", "")).lower().removeprefix("de_")
            identifier = stats.get("Match Id")
            if identifier and (not target or target == actual):
                found[identifier] = dict(room(identifier), map=actual, score=stats.get("Score"),
                                         kills=stats.get("Kills"), deaths=stats.get("Deaths"),
                                         finished_at=stats.get("Match Finished At"))
        if len(rows) < 100:
            break
        capped = offset == 200
    return {"player": nickname, "candidates": list(found.values()), "query_capped": capped,
            "guide": GUIDE}
