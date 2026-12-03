"""Assemble an already translated match, preserving the original POV in full."""
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from cs2studio.prep.media import video_sha256
from cs2studio.storage import read_json, write_json
from .compose import compose_hook
from .film_media import (BRIDGE_FRAMES, FPS, assemble, body_sections, burn_hook,
                         frames_with_audio, streams)
from .review_guard import listening_label
from .render import caption_files, timestamp


def _replay_rows(meta, script, review):
    cues = {c["cue_id"]: c for c in script["cues"]}
    bubbles = meta.get("review_cues", meta["cues"]) if review else meta["cues"]
    rows = []
    for bubble in bubbles:
        cue = cues[bubble["cue_id"]]
        # Replay cards display source-language text, including non-English callouts.
        cue = {**cue, "en_text": cue["raw_text"]}
        if review and cue.get("review_required") and not cue["zh_text"]:
            cue = {**cue, "zh_text": listening_label(cue), "en_text": "[unclear]"}
        for a, b in bubble.get("visible_intervals", [[bubble["first_output_frame"],
                                                       bubble["end_output_frame_exclusive"]]]):
            rows.append((18.35 + a/FPS, 18.35 + b/FPS, cue))
    return sorted(rows, key=lambda r: (r[0], r[1], r[2]["cue_id"]))


def review_list(dest, script, rows, cuts, omitted, body_offset):
    from .translate import _cut_wav, _utterances
    by_round = defaultdict(list)
    for a, b, c in rows:
        if c["confidence"] == "low":
            by_round[c["round_num"]].append((a, b, c))
    models = Counter(c["model"] for c in script["cues"])
    audit = dest / "verification/flagship_translation_audit.json"
    receipt = read_json(audit) if audit.exists() else {}
    rescued = {key for key,record in receipt.get("post_death_second_listen", {}).items()
               if record.get("recovered")}
    questions = {c["utt_id"]: c["cue_id"] for c in script["cues"]
                 if (c["confidence"] == "low" or c["cue_id"] in rescued)
                 and c.get("keep") and c.get("human_keep") is not False}
    audio_dir = dest / "verification/review_audio"
    audio_dir.mkdir(exist_ok=True, parents=True)
    for u, _, path in _utterances(dest/"bundle"):
        if u["utt_id"] in questions:
            (audio_dir / f"{questions[u['utt_id']]}.wav").write_bytes(
                _cut_wav(path, u["wav_start_sec"], u["wav_end_sec"]))
    def cell(value):
        return " ".join(value.split()).replace("|", "｜").replace("<", "＜").replace(">", "＞")
    def entry(a, b, c):
        section = "正片" if a >= body_offset else "开篇"
        raw = cell(c["raw_text"]) or "［未辨出］"
        zh = cell(c["zh_text"]) or "［待听校］"
        reason = "主角响亮，模型弃答" if c.get("review_required") else "旗舰听辨标低"
        if c.get("review_cue_kind") == "audible_unresolved":
            reason = "阵亡后干声有音，旗舰复听仍未辨清"
        elif not c.get("review_required"):
            reason += "，" + cell(c.get("tactical_note", ""))[:80] if c.get("tactical_note") else ""
        cid = c["cue_id"]
        return (f'{timestamp(a)}–{timestamp(b)} {section} [#{cid} 原声](verification/review_audio/{cid}.wav) '
                f'{cell(c["speaker"])} · {raw} / {zh}（{reason}）')
    lines = ["# ZywOo · Nuke 全场审校", "", "[打开整片](full_review_preview.mp4) · "
             "[完整字幕](full_review_preview.srt) · [逐句来源与未上屏原因](verification/full_review_timing.json)",
             "", "## 先看这些时间", "",
             f"以下是成片播放时间。正片从 {timestamp(body_offset)} 起。定稿按最后一次实际听校归属统计为 " +
             "、".join(f"{m} × {n}" for m,n in sorted(models.items())) + "。",
             "", "| 回合 | 琥珀待核台词（同句在开篇和正片出现时分别列出） |", "|---|---|"]
    for rnd, items in sorted(by_round.items()):
        lines.append(f"| R{rnd} | " + "<br>".join(entry(*item) for item in items) + " |")
    if not by_round:
        lines.append("| 全场 | 成片中没有琥珀待核句。 |")
    hidden = [c for c in omitted if c["utt_id"] in questions]
    if hidden:
        lines += ["", "**待听且在正片中没有完整位置**　" + "；".join(
            f'R{c["round_num"]} [#{c["cue_id"]} 干声](verification/review_audio/{c["cue_id"]}.wav) · {c["reason"]}'
            for c in hidden)]
    if rescued:
        lines += ["", "**首听弃收、阵亡后复听救回**　" + "；".join(
            f'{timestamp(a)} [#{c["cue_id"]} 原声](verification/review_audio/{c["cue_id"]}.wav) · {cell(c["zh_text"])}'
            for a,b,c in rows if a >= body_offset and c["cue_id"] in rescued)]
    # The founder uses the film clock to compare newly heard calls, including overlaps.
    native = {c["cue_id"] for c in script["cues"] if c.get("model") == "antigravity-native-audio"}
    body = [(a, c) for a, _, c in rows if a >= body_offset]
    r19 = [(a,c) for a,c in body if c["round_num"] == 19 and c["cue_id"] in native]
    if r19:
        lines.extend(["", f"## R19 新补原声（正片已上屏 {len(r19)} 句）", "",
                      "；".join(f'{timestamp(a)} #{c["cue_id"]} {cell(c["speaker"])}「{cell(c["zh_text"])}」'
                                for a,c in r19)])
    saved = [(a,c) for a,c in body if c["cue_id"] in {"c024","c262","c315","c428"} & native]
    if saved:
        lines += ["", "原生精听救回　" + "；".join(
            f'{timestamp(a)} #{c["cue_id"]}「{cell(c["zh_text"])}」' for a,c in saved)]
    if receipt:
        lines.extend(["", "## 创始人已听校的两句"])
        audible = set(receipt["high_volume_living_focus"])
        body_ids = {c["cue_id"] for a,c in body}
        muted = {c["cue_id"] for c in script["cues"] if c.get("human_keep") is False}
        missing = sorted(audible - body_ids - muted)
        lines.append(f'存活主角高于 −28 dB 的发言共 {len(audible)} 条，上屏 {len(audible & body_ids)} 条。'
                     + ("按审核明确关闭 " + "、".join(sorted(audible & muted)) + "。" if audible & muted else "")
                     + (" 请复核 " + "、".join(missing) + "。" if missing else ""))
        for cue_id, item in receipt["direct_vs_founder"].items():
            direct = item["model_direct"]
            times = "、".join(timestamp(a) for a,b,c in rows if c["cue_id"] == cue_id)
            lines.append(f'- #{cue_id} · {times} · 旗舰直出「{cell(direct["raw_text"])} / '
                         f'{cell(direct["zh_text"])}」；成片沿用人工确认「{cell(item["human_zh"])}」。')
    lines += ["", "## 切口待核", "", "、".join(timestamp(a) for a, _ in cuts) or "无。",
              "", "原视频剪掉、只留下半句或声画证据不足的台词见逐句记录。其中“待核”项可按比赛时刻试听干轨。",
              "", "## 看完后改字、导出", "",
              "在项目根目录执行。替换编号与台词后，终版会刷新钩子、2D 气泡、原声和完整字幕。",
              "", "```powershell", "$r='workspace_data/real_matches/zywoo_nuke'",
              '.\\.venv\\Scripts\\python.exe -m cs2studio pov patch --script "$r/bundle/script.json" --cue c338 --raw "I molly Heaven." --zh "我烧三楼。"',
              ".\\.venv\\Scripts\\python.exe scripts/render_nuke_full.py --mode final", "```", ""]
    (dest / "REVIEW_CHECKLIST.md").write_text("\n".join(lines), encoding="utf-8")
    write_json(dest / "verification/full_review_timing.json", {
        "models": models, "body_start_sec": body_offset, "cuts": cuts, "omitted_source_cues": omitted,
        "rows": [{"start_sec": a, "end_sec": b, "cue_id": c["cue_id"], "round": c["round_num"],
                  "speaker": c["speaker"], "confidence": c["confidence"]} for a,b,c in rows]})


def build_hook(bundle, video, script, roster, start, overlay, meta, review, work):
    from .full_timing import source_rows
    rows, cuts, _ = source_rows(bundle, video, script, review=review, window=(start, start+18.))
    ass, _ = caption_files(rows, cuts, review, 16/9, roster, script["focus_steamid"])
    pov = burn_hook(work, video, start, ass)
    hook = work / "opening.mp4"
    compose_hook(pov, overlay, "post-replay", None, None, hook, bundle=bundle, replay_meta=meta)
    return hook, rows, cuts


def build_film(dest, mode, clean_replay, review_replay, replay_meta, hook_start):
    from .full_timing import source_rows

    dest = Path(dest).resolve()
    bundle, video = dest / "bundle", dest / "pov.mp4"
    master_hash = video_sha256(bundle / "script.json")
    script, match = read_json(bundle / "script.json"), read_json(bundle / "match.json")
    meta = read_json(replay_meta)
    info = streams(video)
    if (info["video"]["width"], info["video"]["height"], info["video"]["avg_frame_rate"]) != (1280,720,"60/1"):
        raise ValueError("本场拼装需要 1280×720、60 fps 的源片")
    if match["match_id"] != meta["match_id"] or script["match_id"] != match["match_id"]:
        raise ValueError("复盘、定稿与视频的比赛身份不一致")
    review = mode == "review"
    name = "full_review_preview" if review else "full_final_release"
    roster, focus = match["players"], script["focus_steamid"]
    def captions(rows, cuts, reviewed):
        return caption_files(rows, cuts, reviewed, 16/9, roster, focus)
    with TemporaryDirectory(prefix=".full-", dir=dest) as tmp:
        work = Path(tmp)
        hook, hook_rows, hook_cuts = build_hook(bundle, video, script, roster, hook_start,
            review_replay if review else clean_replay, replay_meta, review, work)
        body, cuts, omitted = source_rows(bundle, video, script, review=review)
        body_ass, _ = captions(body, cuts, review)
        hash_ = video_sha256(video)
        parts = body_sections(video, hash_, info, body_ass, dest / ".full-film-cache")
        head_frames = assemble(work, hook, video, parts, frames_with_audio(info), work / "film.mp4")
        total_frames = head_frames + BRIDGE_FRAMES + frames_with_audio(info)
        tracks = streams(work / "film.mp4")
        if (int(tracks["video"]["nb_frames"]) != total_frames or
                abs(float(tracks["audio"]["duration"]) - total_frames/FPS) > .002):
            raise ValueError("成片帧数或音轨结束时刻与拼装清单不一致")
        if video_sha256(bundle / "script.json") != master_hash:
            raise RuntimeError("渲染期间定稿已变动，请重新运行；已编码的正片段可复用。")
        offset = (head_frames + BRIDGE_FRAMES)/FPS
        all_rows = [*hook_rows, *_replay_rows(meta, script, review),
                    *((offset+a, offset+b, c) for a,b,c in body)]
        all_cuts = [*hook_cuts, *((offset+a, offset+b) for a,b in cuts)] if review else []
        ass, srt = captions(all_rows, all_cuts, review)
        if not review:
            # Keep the reusable section ASS header stable, omit the unused review style on delivery.
            ass = "\n".join(line for line in ass.splitlines() if not line.startswith("Style: Check,")) + "\n"
        for ext, data in (("ass",ass), ("srt",srt)):
            (work / ext).write_text(data, encoding="utf-8-sig")
            (work / ext).replace(dest / f"{name}.{ext}")
        (work / "film.mp4").replace(dest / f"{name}.mp4")
        write_json(dest / "verification" / f"{name}_build.json", {
            "script_sha256": master_hash, "source_sha256": hash_, "hook_frames": head_frames,
            "transition_frames": BRIDGE_FRAMES, "total_frames": total_frames, "fps": FPS,
            "picture_duration_sec": tracks["video"]["duration"], "audio_duration_sec": tracks["audio"]["duration"],
            "replay_sha256": meta["review_sha256" if review else "sha256"],
            "cached_sections": [path.name for path in parts]})
        if review:
            review_list(dest, script, all_rows, all_cuts, omitted, offset)
        else:
            showcase = dest / "showcase"
            showcase.mkdir(exist_ok=True)
            hook.replace(showcase / "hook_showcase_clean.mp4")
            write_json(dest / "verification/full_final_timing.json", {
                "body_start_sec": offset, "replay_start_sec": 18.35, "omitted_source_cues": omitted,
                "rows": [{"start_sec": a, "end_sec": b, "cue_id": c["cue_id"], "round": c["round_num"],
                          "speaker": c["speaker"], "confidence": c["confidence"]}
                         for a, b, c in all_rows]})
    return dest / f"{name}.mp4"
