"""Place current editorial cues on the original, uninterrupted POV movie."""
from pathlib import Path
import wave

import numpy as np

from cs2studio.prep.media import video_sha256
from cs2studio.storage import read_json, write_json
from .review_guard import render_script
from .speech_timing import load_activity
from .timeline import checked_segments, map_interval, project, subtitles
from .voice_match import RATE, band_match, locate_voice, peak_in_mix, source_pcm, source_voice_cues


def _recover_unreadable_shots(bundle, video, tracks, segments, hits):
    """HUD unreadable needn't mean the source editor removed the voice.

    Only search a cue absent from the mapped game and in chronological order
    between the surrounding shots. Accept a complete, distinctive acoustic match
    inside that shot, never a clock extrapolation into a freeze or replay.
    """
    gaps = []
    for i, shot in enumerate(segments):
        if shot.get("match_start_sec") is not None or shot.get("is_replay"):
            continue
        left = next((s["match_end_sec"] for s in reversed(segments[:i])
                     if s.get("match_start_sec") is not None and not s.get("is_replay")), 0.)
        right = next((s["match_start_sec"] for s in segments[i+1:]
                      if s.get("match_start_sec") is not None and not s.get("is_replay")), float("inf"))
        gaps.append((left, right, shot["video_start_sec"], shot["video_end_sec"]))
    if not gaps:
        return
    mix = source_pcm(video)
    for track in tracks:
        with wave.open(str(bundle/track["wav_path"]), "rb") as wav:
            for utt in track["utterances"]:
                uid, start, end = utt["utt_id"], utt["match_start_sec"], utt["match_end_sec"]
                if uid in hits or map_interval(start, end, segments) or end-start < .20:
                    continue
                for left, right, a, b in gaps:
                    if start < left or end > right or b-a < end-start:
                        continue
                    wav.setpos(round(utt["wav_start_sec"]*24000))
                    pcm = np.frombuffer(wav.readframes(round(utt["wav_end_sec"]*24000)-wav.tell()), "<i2")
                    ref = pcm[:len(pcm)//3*3].reshape(-1,3).mean(axis=1)
                    clip = mix[round(a*RATE):round(b*RATE)]
                    peak = peak_in_mix(clip, ref, (b-a)/2, (b-a)/2)
                    if not peak:
                        continue
                    pos = peak[0]
                    # A weak syllable may have a small peak margin. Require
                    # independent band votes AND continuity with a known edge.
                    edge = min(abs(pos-(start-left)), abs(pos-(b-a+start-right)))
                    if peak[1] < .20 or (peak[2] < .10 and edge > .09):
                        continue
                    local = band_match(clip, ref, pos)
                    if not local and peak[1] >= .48 and peak[2] >= .20:
                        local = locate_voice(clip, ref, pos)
                    if not local or abs(local["video_sec"]-pos) > .025:
                        continue
                    onset = round(a+local["video_sec"], 4)
                    hits[uid] = [dict(video_sec=onset, match_sec=start, duration_sec=len(ref)/RATE,
                                      expected_video_sec=onset, method="waveform_in_unreadable_shot",
                                      correlation=round(peak[1],3), windows=local["windows"],
                                      spread_sec=local["spread_sec"])]
                    break


def _waveforms(bundle, video, alignment, segments):
    """Cache waveform measurements only. Editing a translation never invalidates audio."""
    manifest_path = bundle / "voice_manifest.json"
    tracks = read_json(manifest_path)["tracks"]
    fingerprint = {"version": 4, "video": video_sha256(video),
                   "alignment": video_sha256(bundle / "alignment.json"),
                   "voice_manifest": video_sha256(manifest_path), "wavs": {}}
    if fingerprint["video"] != alignment["video_sha256"]:
        raise ValueError("对齐记录与实际 POV 文件不匹配")
    for track in tracks:
        path = (bundle / track["wav_path"]).resolve()
        if not path.is_relative_to(bundle.resolve()):
            raise ValueError("干声音轨超出比赛包")
        fingerprint["wavs"][track["steamid"]] = video_sha256(path)
    cache = bundle.parent / "verification" / "full_voice_matches.json"
    if cache.is_file():
        saved = read_json(cache)
        if fingerprint == saved.get("inputs"):
            return saved["source_cues"]
    utterances = [u for track in tracks for u in track["utterances"]]
    hits = source_voice_cues(bundle, video, segments, utterances)
    _recover_unreadable_shots(bundle, video, tracks, segments, hits)
    write_json(cache, {"inputs": fingerprint, "source_cues": hits})
    return hits


def source_rows(bundle, video, script, *, review, window=None):
    """Return subtitle rows and warning intervals relative to the chosen POV window.

    The omission ledger includes cut voice, silent tracks and explicit editorial
    exclusions. Its IDs refer to the current master. It stores no legacy text.
    """
    bundle = Path(bundle)
    alignment = read_json(bundle / "alignment.json")
    if alignment["match_id"] != script["match_id"]:
        raise ValueError("对齐记录与当前字幕定稿不属于同一场比赛")
    duration = alignment["video_duration_sec"]
    if window is None:
        window = (0., duration)
    lo, hi = window
    if not (0 <= lo < hi <= duration+.001):
        raise ValueError("完整 POV 的剪辑窗口超出源片时长")
    order = [(lo, min(hi, duration))]
    segments = checked_segments(alignment, duration)
    evidence = _waveforms(bundle, video, alignment, segments)
    edit = {**script.get("highlight_edit", {}), "source_cues": evidence}
    master = render_script(bundle, {**script, "highlight_edit": edit}, segments, review)
    activity = load_activity(bundle, master["cues"])
    rows = subtitles(master, segments, order, activity)
    # These utterances have independently established picture spans of their
    # own. Keep the original unknown segment unknown for every other cue.
    for cue in master["cues"]:
        for hit in evidence.get(cue["utt_id"], ()):
            if hit.get("method") == "waveform_in_unreadable_shot":
                onset = hit["video_sec"]
                gap = next(s for s in segments if s["video_start_sec"] <= onset < s["video_end_sec"])
                anchor = {**gap, "match_start_sec":hit["match_sec"] + gap["video_start_sec"]-onset}
                rows.extend(subtitles({**master, "cues":[cue]}, [anchor], order, activity))
    rows.sort(key=lambda row: (row[0], row[1], row[2]["cue_id"]))
    warnings = project([(t, min(duration, t+1.6)) for t in alignment["low_confidence_cuts"]], order)
    shown = {cue["cue_id"] for _, _, cue in rows}
    omitted = []
    for cue in master["cues"]:
        if cue["cue_id"] in shown:
            continue
        uid = cue["utt_id"]
        pieces = map_interval(cue["match_start_sec"], cue["match_end_sec"], segments)
        if not cue.get("keep", True):
            reason = "定稿关闭或仅供审校"
        elif not pieces:
            reason = "比赛时段在源片被跳过或画面未配准"
        elif not any(a < hi and b > lo for a,b in pieces):
            reason = "位于剪辑窗口外"
        elif not activity[uid].active:
            reason = "干声无有效音节"
        elif not evidence.get(uid):
            reason = "原片混音中未匹配到该句干声"
        else:
            reason = "切口、窗口或人工偏移截断有效音节"
        omitted.append({**{k: cue[k] for k in ("cue_id", "utt_id", "round_num")}, "reason": reason})
    return rows, warnings, omitted
