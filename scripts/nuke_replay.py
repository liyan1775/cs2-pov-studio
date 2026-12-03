"""Refresh the R12 tactical reveal from the public bundle after an editorial patch."""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from cs2studio.pov.render import safe, timestamp
from cs2studio.storage import read_json, read_lines, write_json


ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "workspace_data/real_matches/zywoo_nuke/bundle"
EXPORT = ROOT / "theater/exports/zywoo_nuke_hook"
RENDER = ROOT / "theater/tools/render-cutaway.mjs"
CONTRACT = ("match.json", "rounds.json", "events.jsonl", "positions.jsonl", "voice_manifest.json")
FPS, SPEED, START, END = 60, 1.5, 1081.0, 1096.2
FRAMES = math.ceil((END - START) * FPS / SPEED - 1e-8)


def flagship(model):
    return model == "antigravity-native-audio" or bool(re.fullmatch(r"qwen3\.5-omni-plus(?:-\d{4}-\d{2}-\d{2})?", model or ""))


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def project_round(cues, team):
    selected = []
    for cue in cues:
        if cue["round_num"] != 12 or cue["steamid"] not in team:
            continue
        offset = cue.get("offset_sec", 0)
        # Allow for the director's look-ahead, camera smoothing and held lines.
        # An unrelated change elsewhere in the round cannot affect these frames.
        if cue["match_end_sec"] + offset < START-6 or cue["match_start_sec"] + offset > END+6:
            continue
        selected.append({
            **cue, "match_start_sec": cue["match_start_sec"] + offset,
            "match_end_sec": cue["match_end_sec"] + offset,
            "keep": bool(cue["keep"] and cue.get("human_keep") is not False
                         and not cue.get("review_required")),
            "pending": bool(cue["keep"] and cue.get("human_keep") is not False
                            and cue.get("review_required")),
        })
    return sorted(selected, key=lambda c: c["match_start_sec"])


def bubble_clock(cues):
    """Match the replay canvas' 1.25 s reading hold and its two concurrent cards."""
    output = []
    for frame in range(FRAMES):
        sec = START + frame * SPEED / FPS
        visible = [c for c in cues if c["keep"] and (c["raw_text"] or c["zh_text"])
                   and c["match_start_sec"] <= sec < max(c["match_end_sec"], c["match_start_sec"] + 1.25*SPEED)]
        pending = [c for c in cues if c["pending"] and c["match_start_sec"] <= sec < c["match_end_sec"]]
        output.append((visible[-2:], pending))
    records = {}
    for frame, (cards, pending) in enumerate(output):
        for c in cards + pending:
            key = c["cue_id"]
            if key not in records:
                records[key] = {k: c[k] for k in ("cue_id", "speaker", "raw_text", "zh_text", "confidence",
                                                  "model", "match_start_sec", "match_end_sec", "pending")}
                records[key].update(first_output_frame=frame, visible_intervals=[])
            record = records[key]
            intervals = record["visible_intervals"]
            if intervals and intervals[-1][1] == frame:
                intervals[-1][1] = frame + 1
            else:
                intervals.append([frame, frame+1])
            record["end_output_frame_exclusive"] = frame+1
    return list(records.values())


def review_labels(records, clean, review, work):
    low = [c for c in records if c["confidence"] == "low" or c["pending"]]
    if not low:
        shutil.copyfile(clean, review)
        return
    ass = """[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Check,Microsoft YaHei,21,&H0052C6FF,&H00FFFFFF,&H001D1918,&H00000000,-1,0,0,0,100,100,0,0,3,3,0,8,10,10,28,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    for cue in low:
        words = cue["zh_text"] if cue["pending"] and cue["zh_text"] else "待听校"
        label = safe(f"[#{cue['cue_id']}?]  {cue['speaker']} · {words}")
        for a, b in cue["visible_intervals"]:
            # An ASS start at 0.27s misses the 0.2667s frame; round down to the centisecond.
            ta, tb = (timestamp((i*100//FPS)/100, True) for i in (a,b))
            ass += f"Dialogue: 0,{ta},{tb},Check,,0,0,0,,{label}\n"
    (work/"review.ass").write_text(ass, encoding="utf-8-sig")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(clean), "-vf", "ass=review.ass",
                    "-c:v", "libx264", "-threads", "4", "-preset", "veryfast", "-crf", "16",
                    "-an", "-movflags", "+faststart", str(review)], check=True, cwd=work)


def refresh_replay(bundle=BUNDLE, out_dir=None):
    bundle = Path(bundle).resolve()
    out = Path(out_dir or EXPORT).resolve()
    out.mkdir(parents=True, exist_ok=True)
    clean, review, meta = (out/name for name in ("replay_2d_post_pov.mp4", "replay_2d_review.mp4",
                                                 "replay_2d_post_pov.json"))
    match = read_json(bundle/"match.json")
    script = read_json(bundle/"script.json")
    public = read_json(bundle/"comms_enriched.json")
    if script["cues"] != public["cues"]:
        raise ValueError("共享听译与当前定稿不同。请先从 script.json 刷新 comms_enriched.json。")
    focus = next(p["steamid"] for p in match["players"] if p["display_name"] == "ZywOo")
    rnd = next(r for r in read_json(bundle/"rounds.json") if r["round_num"] == 12)
    team = next(rnd[field] for field in ("ct_team_players", "t_team_players") if focus in rnd[field])
    expected = {u["utt_id"] for track in read_json(bundle/"voice_manifest.json")["tracks"]
                if track["steamid"] in team for u in track["utterances"] if u["round_num"] == 12}
    current = [c for c in public["cues"] if c["round_num"] == 12 and c["steamid"] in team]
    if (not expected or len(expected) != len(current) or expected != {c["utt_id"] for c in current}
            or not all(flagship(c.get("model")) for c in current)):
        raise ValueError("正式导出需要 R12 同队所有发言的旗舰定稿。已有复盘保留。")
    cues = project_round(public["cues"], team)
    hooks = [h for h in public.get("hooks", []) if h["round_num"] == 12]
    if not hooks:
        # A new full-match transcript has no highlight edit. Recover camera evidence
        # from the selected window and real frag; the canvas checks the caller's
        # current fact_check against the actual victim before linking the players.
        window = read_json(bundle.parent/"hook_window.json")
        kills = [e for e in read_lines(bundle/"events.jsonl")
                 if e["type"] == "kill" and e.get("actor_steamid") == focus and START <= e["sec"] < END]
        if len(kills) == 1:
            hooks = [{"hook_id": window["hook_id"], "round_num": 12, "score": 1,
                      "match_start_sec": window["hook"]["demo_start_sec"], "match_end_sec": END,
                      "evidence": {"decision": window["decision_cue"], "reaction": window["reaction_cue"],
                                   "action": "kill", "action_sec": kills[0]["sec"]}}]
    payload = {"schema_version": public.get("schema_version", "1.0"), "cues": cues, "hooks": hooks}
    # Pure metadata/text changes elsewhere in the match do not invalidate this R12 export.
    assets = RENDER.parents[1]/"dist"
    deps = [Path(__file__), RENDER, assets/"cutaway.html", *sorted((assets/"assets").glob("*.js")),
            *sorted((assets/"radars").glob("de_nuke*.png")), *sorted((assets/"fonts").glob("*.ttf"))]
    inputs = [sha(bundle/name) for name in CONTRACT] + [sha(p) for p in deps]
    scope = {"source_rounds": script.get("translated_rounds", []),
             "source_scope": script.get("source_scope", "published_match_master")}
    fingerprint = hashlib.sha256(json.dumps([inputs,payload,scope], sort_keys=True).encode()).hexdigest()
    if meta.is_file() and clean.is_file() and review.is_file():
        cached = read_json(meta)
        if (cached.get("fingerprint") == fingerprint and cached.get("sha256") == sha(clean)
                and cached.get("review_sha256") == sha(review)):
            return clean, review, meta

    records = bubble_clock(cues)
    with TemporaryDirectory(dir=out, prefix=".refresh-") as temporary:
        work = Path(temporary)
        for name in CONTRACT:
            shutil.copyfile(bundle/name, work/name)
        # Only publish the selected round's current shared cues to the isolated local renderer.
        write_json(work/"comms_enriched.json", payload)
        first, second = work/clean.name, work/review.name
        args = ["node", str(RENDER), "--bundle", str(work), "--round", "12", "--start", str(START), "--end",
                str(END), "--focus-steamid", focus, "--mode", "replay", "--speed", str(SPEED), "--out", str(first)]
        env = {**os.environ, "TMP": str(work), "TEMP": str(work), "TMPDIR": str(work)}
        run = subprocess.run(args, check=True, stdout=subprocess.PIPE, env=env)
        receipt = json.loads(run.stdout)
        if receipt["frame_count"] != FRAMES or receipt["fps"] != FPS:
            raise ValueError("战术画面输出帧数与复盘时钟不一致")
        review_labels(records, first, second, work)
        report = {**receipt, **scope, "match_id": match["match_id"], "file": clean.name, "review_file": review.name,
                  "focus_steamid": focus, "playback_speed": SPEED, "fingerprint": fingerprint,
                  "sha256": sha(first), "review_sha256": sha(second),
                  "cues": [c for c in records if not c["pending"]], "review_cues": records}
        first.replace(clean)
        second.replace(review)
        write_json(meta, report)
        # Preserve the provenance of the previously exported comparison clips.
        index = out/"export_meta.json"
        previous = read_json(index) if index.exists() else {}
        older = [f for f in previous.get("files", []) if f["file"] != clean.name]
        write_json(index, {**report, "files": [*older, report]})
    return clean, review, meta


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="用最新定稿刷新 Nuke R12 的 1.5× 复盘")
    parser.add_argument("--bundle", type=Path, default=BUNDLE)
    parser.add_argument("--out", type=Path, default=EXPORT)
    args = parser.parse_args()
    for path in refresh_replay(args.bundle, args.out):
        print(path)
