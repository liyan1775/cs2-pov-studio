"""Project a spoken location onto living opponents at the time of the call."""
import re

from cs2studio.storage import read_json, read_lines
from .context import Timeline


# Radio names and official demo place names can differ even within the same map.
# The area covers the actual route described, not neighbouring floors or rooms.
AREAS = {
    "de_mirage": [
        ("palace палас|A二楼|A 二楼|宫殿", "PalaceInterior"),
        ("apps apartments house дом доме дома апсы|二楼|屋里", "Apartments House BackAlley"),
        ("kitchen market shop кухня кухне|超市|厨房", "Shop Market"),
        ("window nest окно|狙击窗|中窗|VIP", "SnipersNest"),
        ("van truck машина|白车|货车", "Truck Van"),
        ("short catwalk шорт|B小", "Catwalk"),
        ("connector коннектор|拱门", "Connector"),
        ("underpass андер|下水道", "Underpass"),
    ],
    "de_nuke": [
        ("hell|三楼下", "Hell"),
        ("heaven хевен|三楼", "Heaven"),
        ("main mini мейн|正门", "Mini"),
        ("outside yard улица|外场", "Outside"),
        ("vent vents вент|管道", "Vents"),
        ("hutroof|hut roof|黄房顶", "HutRoof"),
        ("hut будка|黄房", "Hut"),
        ("ramp рампа|铁板", "Ramp"),
        ("secret секрет|K1", "Secret"),
        ("squeaky|铁门", "Squeaky"),
    ],
    "de_dust2": [("long длина|A大", "LongA"), ("short catwalk шорт|A小", "Catwalk ExtendedA"),
                 ("туннель|upper tunnels|B洞", "UpperTunnel")],
    "de_inferno": [("banana банан|香蕉道", "Banana"), ("library библиотека|书房", "Library"),
                   ("apps apartments апсы|二楼", "Apartments")],
    "de_anubis": [("canal water вода|水道|运河", "Canal Water"), ("bridge мост|桥", "Bridge")],
    "de_ancient": [("donut пончик|甜甜圈", "House"), ("cave пещера|洞穴|黑屋", "Cave")],
    "de_vertigo": [("elevator лифт|电梯", "Elevator Elevators"), ("crane кран|吊车", "Crane BigCrane")],
    "de_train": [("ivy зелень|绿通", "Ivy"), ("popdog|狗洞", "PopDog")],
}
COMMON_AREAS = [
    ("|A site|A-site|site A|A点|A 点|плент А", "BombsiteA"),
    ("|B site|B-site|site B|B点|B 点|плент Б", "BombsiteB"),
    ("mid middle мид|中路", "Middle Mid"),
]
NEGATIVE = re.compile(r"\b(clear|nothing|nobody|no[ -]?one|empty|никого|пусто|нет)\b|没人|无人|没有人|空|不对", re.I)
UTILITY = re.compile(r"\b(smoke|flash(?:ing)?|molly|planting|rotate)\b|我封|我烧|给闪|封烟", re.I)
ENEMY_CALL = re.compile(r"\b(one|two|three|enemy|enemies|player|sniper|один|двое|враг)\b|有人|[一两三]个|[一两三]人|敌人", re.I)


def spoken(cue):
    return " ".join(str(cue.get(key) or "") for key in ("raw_text", "en_text", "zh_text"))


def word(text, term):
    if not term:
        return False
    # Chinese has no whitespace boundaries. Keep Latin/Cyrillic nicknames whole.
    if re.search(r"[\u3400-\u9fff]", term):
        return term.casefold() in text.casefold()
    return bool(re.search(r"(?<![a-zа-яё0-9_])" + re.escape(term) + r"(?![a-zа-яё0-9_])", text, re.I))


def reported_places(map_name, text, frames):
    for aliases, places in [*AREAS.get(map_name, ()), *COMMON_AREAS]:
        western, *other = aliases.split("|")
        if any(word(text, term) for term in [*western.split(), *other]):
            return set(places.split())
    # Accept an official name spoken verbatim on any map with observed positions.
    return {p["place"] for f in frames for p in f["players"] if p.get("place") and word(text, p["place"])}


def targets(cue, frames, names, map_name):
    fact = cue.get("fact_check") or {}
    text = spoken(cue)
    if fact.get("verdict") != "accurate" or NEGATIVE.search(text) or UTILITY.search(text) or not frames:
        return []
    areas = reported_places(map_name, text, frames)
    if not areas:
        return []
    team = cue.get("team")
    if team not in ("T", "CT"):
        return []
    route = {p["steamid"] for f in frames for p in f["players"]
             if p.get("alive") and p.get("place") in areas}
    # Commentary can mention a second defender in a different place. Both the
    # spoken area and the reviewer's identified opponent must match.
    truth = fact.get("truth") or ""
    identified = {sid for sid, aliases in names.items() if any(word(truth, alias) for alias in aliases)}
    supplied = cue.get("evidence_steamids")
    if supplied is not None:
        identified = set(supplied)
    positional_call = not identified and supplied is None and ENEMY_CALL.search(f"{text} {fact.get('claim', '')}")
    return [p["steamid"] for p in frames[-1]["players"]
            if p.get("alive") and p.get("team") in ("T", "CT") and p["team"] != team
            and p["steamid"] in route and (p["steamid"] in identified or positional_call)]


def project_evidence(bundle, cues):
    """Add derived evidence to public cues without editing the editorial master."""
    candidates = [(i, c) for i, c in enumerate(cues) if (c.get("fact_check") or {}).get("verdict") in
                  {"accurate", "inaccurate", "false"} or "evidence_steamids" in c or NEGATIVE.search(spoken(c))]
    if not candidates:
        return cues
    match = read_json(bundle / "match.json") if (bundle / "match.json").is_file() else {}
    names = {p["steamid"]: (p.get("raw_name"), p.get("display_name")) for p in match.get("players", ())}
    path = bundle / "positions.jsonl"
    timeline = Timeline(read_lines(path) if path.is_file() else ())
    projected = list(cues)
    for i, cue in candidates:
        start = cue.get("match_start_sec", 0) + (cue.get("offset_sec") or 0)
        frames = timeline.between(cue.get("round_num"), start - 2, start)
        ids = targets(cue, frames, names, match.get("map_name")) if frames and start-frames[-1]["sec"] <= 1 else []
        projected[i] = {**cue, "evidence_steamids": ids}
    return projected
