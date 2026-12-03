from pathlib import Path

import pytest

from cs2studio.pov.call_evidence import project_evidence, targets
from cs2studio.storage import read_json


def test_recent_route_needs_live_enemy_and_positive_call():
    def player(sid, place, team="CT", alive=True):
        return {"steamid": sid, "place": place, "team": team, "alive": alive}
    frames = [{"players": [player("1", "Apartments"), player("2", "Shop")]},
              {"players": [player("1", "BombsiteB"), player("2", "Shop"), player("3", "House", "T"),
                           player("4", "BackAlley", alive=False)]}]
    cue = {"raw_text": "One apps", "team": "T", "fact_check": {"verdict": "accurate", "truth": "CT seen."}}
    assert targets(cue, frames, {}, "de_mirage") == ["1"]
    for phrase in ("clear apps", "no one apps", "二楼没人", "二楼是空的"):
        assert not targets({**cue, "raw_text": phrase}, frames, {}, "de_mirage")
    assert not targets({**cue, "evidence_steamids": []}, frames, {}, "de_mirage")


@pytest.mark.parametrize("match,expected", [
    ("wonderful_jl_mirage", {"c968": ["kiy0o"], "c952": []}),
    ("zywoo_nuke", {"c064": [], "c123": []}),
])
def test_actual_call_readback(match, expected):
    bundle = Path(__file__).resolve().parents[1] / "workspace_data/real_matches" / match / "bundle"
    if not (bundle / "script.json").is_file():
        pytest.skip("requires the local real-match bundle")
    names = {p["steamid"]: p["display_name"] for p in read_json(bundle / "match.json")["players"]}
    source = [c for c in read_json(bundle / "script.json")["cues"] if c["cue_id"] in expected]
    projected = project_evidence(bundle, source)
    assert {c["cue_id"]: [names[sid] for sid in c["evidence_steamids"]] for c in projected} == expected
