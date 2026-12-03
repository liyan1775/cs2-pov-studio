"""Rebuild the Nuke review or release from the approved local script, including the radar."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cs2studio.pov.full_film import build_film
from cs2studio.pov.translate import publish_comms, selected_utterances
from cs2studio.storage import read_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("review", "final"), required=True)
    parser.add_argument("--check-only", action="store_true", help="只检查该模式的定稿门禁")
    args = parser.parse_args()
    from scripts.nuke_replay import flagship, refresh_replay
    folder = ROOT / "workspace_data/real_matches/zywoo_nuke"
    bundle = folder / "bundle"
    script = read_json(bundle / "script.json")
    entries, focus = selected_utterances(bundle, script, "1-20", "ZywOo")
    fields = ("utt_id", "steamid", "round_num", "match_start_sec", "match_end_sec")
    expected = {(f"c{i:03d}", *(utt[k] for k in fields)) for i, (utt, _, _) in entries}
    cues = script["cues"]
    if (len(expected) != 318 or len(cues) != 318
            or expected != {(c["cue_id"], *(c[k] for k in fields)) for c in cues}
            or {c["round_num"] for c in cues} != set(range(1,21))
            or focus != script.get("focus_steamid")
            or any(not flagship(c.get("model")) for c in cues)):
        raise SystemExit("需要完整的 20 回合同队旗舰定稿。尚有未听句时请保留断点。")
    if args.check_only:
        print(f"{args.mode} 门禁通过 · {len(cues)}/{len(expected)} 条，20 回合。")
        return
    publish_comms(bundle, script)
    # Match the native source and cached body so HUD text is drawn at its delivery size.
    clean, review, meta = refresh_replay(bundle, review_mode=args.mode == "review", width=1280, height=720)
    start = read_json(folder / "hook_window.json")["hook"]["source_pov_start_sec"]
    print(build_film(folder, args.mode, clean, review, meta, start))


if __name__ == "__main__":
    main()
