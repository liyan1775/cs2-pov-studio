"""Align continuous footage and explicitly mark repeated match-time intervals."""
import math
from pathlib import Path
from statistics import median

from .audio_match import HZ, correlate, match_envelope, video_envelope
from cs2studio.storage import read_json, write_json
from .media import probe, scene_scores, video_sha256


def anchors_from(rows, rounds, duration, match_duration):
    anchors = []
    for row in rows:
        v = float(row["video_sec"])
        if "match_sec" in row:
            m = float(row["match_sec"])
        else:
            choices = rounds
            for field in ("round_num", "score_ct_before", "score_t_before"):
                if field in row:
                    choices = [r for r in choices if r[field] == row[field]]
            if len(choices) != 1:
                raise ValueError("比分或回合锚点必须唯一识别一个正式回合")
            phase = row.get("phase", "freeze_end")
            if phase not in ("start", "freeze_end", "end"):
                raise ValueError("锚点 phase 使用 start、freeze_end 或 end")
            phase_time = choices[0].get(phase + "_sec")
            if phase_time is None:
                raise ValueError(f"该回合缺少 {phase} 时间，请改用 start、end 或精确的 match_sec。")
            m = float(phase_time) + float(row.get("elapsed_sec", 0))
        if not (0 <= v < duration and 0 <= m <= match_duration):
            raise ValueError("锚点超出视频或比赛范围")
        anchors.append((v, m, bool(row.get("cut", False))))
    return anchors


def segment(v, end, offset, method, confidence, score=None, replay=False):
    return {"video_start_sec": round(v, 4), "video_end_sec": round(end, 4),
            "match_start_sec": None if offset is None else round(v + offset, 4),
            "match_end_sec": None if offset is None else round(end + offset, 4),
            "offset_sec": None if offset is None else round(offset, 4),
            "confidence": confidence, "method": method, "is_replay": replay,
            "correlation": None if score is None else round(score, 3)}


def split_replays(segments, match_duration):
    """Split partially repeated shots so new material still receives subtitles."""
    seen = []
    result = []
    for shot in segments:
        offset = shot["offset_sec"]
        if offset is None:
            result.append(shot)
            continue
        lo, hi = shot["match_start_sec"], shot["match_end_sec"]
        bounds = {lo, hi}
        for a, b in [*seen, (0, match_duration)]:
            bounds.update(x for x in (a, b) if lo < x < hi)
        edges = sorted(bounds)
        for a, b in zip(edges, edges[1:]):
            midpoint = (a+b)/2
            if not 0 <= midpoint < match_duration:
                part = segment(a-offset, b-offset, None, "outside_match", "low")
            else:
                repeated = any(p <= midpoint < q for p, q in seen)
                part = segment(a-offset, b-offset, offset, shot["method"], shot["confidence"],
                               shot["correlation"], repeated)
            result.append(part)
        if min(hi, match_duration) > max(lo, 0):
            intervals = sorted([*seen, (max(lo, 0), min(hi, match_duration))])
            seen = []
            for a, b in intervals:
                if seen and a <= seen[-1][1]:
                    seen[-1] = (seen[-1][0], max(b, seen[-1][1]))
                else:
                    seen.append((a, b))
    return result


def audio_cut_candidates(edges, scene_hits, reference, mixed):
    """Find changes of match clock inside shots with similar-looking scenery."""
    extra, uncertain = set(), []
    cache = {}
    for begin, end in zip(edges, edges[1:]):
        if end-begin < 7:
            continue
        last = None
        # Four-second overlapping probes can discriminate a repeated short exchange.
        for index in range(round(begin*HZ), round(end*HZ)-4*HZ+1, 2*HZ):
            match_start, score = correlate(reference, mixed[index:index+4*HZ], cache)
            if match_start is None or score < .82:
                continue
            center = index/HZ + 2
            offset = match_start-index/HZ
            if last and abs(offset-last[1]) > .45:
                left, right = max(begin,last[0]-1), min(end,center+1)
                visual = [(t,s) for t,s in scene_hits if left <= t <= right and begin < t < end]
                if visual:
                    extra.add(max(visual,key=lambda hit: hit[1])[0])
                else:
                    # Multiple clocks, but no observable exact splice. Avoid guessing
                    # which subtitle belongs in the transition.
                    extra.update((left,right))
                    uncertain.append((left,right))
            last = center,offset
    return extra, uncertain


def align(bundle, video, out, anchors_file=None, cuts_file=None, threshold=.32, hud_clock=None):
    bundle, video = Path(bundle), Path(video)
    duration, has_audio = probe(video)
    match = read_json(bundle / "match.json")
    match_duration = float(match["duration_sec"])
    rounds = read_json(bundle / "rounds.json")
    rows = read_json(anchors_file) if anchors_file else []
    anchors = anchors_from(rows, rounds, duration, match_duration)
    manual = read_json(cuts_file) if cuts_file else []
    if any(not math.isfinite(x) or not 0 < x < duration for x in manual):
        raise ValueError("手动切点必须落在视频内部")
    if not 0 < threshold < 1:
        raise ValueError("scene-threshold 必须在 0 和 1 之间")
    hits = scene_scores(video, duration, min(.02, threshold))
    diagnostics = {}
    if not anchors and not manual and has_audio:
        from .clock_sync import fit_shots
        from .hud_clock import sample_hud
        from .voice_landmarks import voice_landmarks

        # A named observation sheet may come from OCR or a human using the same schema.
        # Automatic detection operates on this exact file, never an unrelated sibling video's cache.
        clock_rows = read_json(hud_clock) if hud_clock else sample_hud(video)
        if sum(1 for _,ct,ts,c in clock_rows if None not in (ct,ts,c)) >= 30:
            landmarks = voice_landmarks(bundle, video, clock_rows)
            shots, diagnostics = fit_shots(clock_rows, rounds, landmarks, hits, duration,
                                           threshold, segment)
            if diagnostics["countdown_transition_count"] or diagnostics["waveform_fit_count"] >= 3:
                return alignment_report(video,out,match,duration,shots,diagnostics)
    cuts = {t for t, value in hits if value >= threshold}
    # A supplied cut is more precise than a detector hit one video frame away.
    for v in [*manual, *(v for v, _, cut in anchors if cut)]:
        cuts = {x for x in cuts if abs(x-v) > .12}
        cuts.add(v)
    edges = sorted({0., duration, *cuts})
    reference = match_envelope(bundle, match_duration) if has_audio else None
    mixed = video_envelope(video) if has_audio else None
    uncertain = []
    if mixed is not None:
        extra, uncertain = audio_cut_candidates(edges, hits, reference, mixed)
        edges = sorted({*edges, *extra})
    shots = []
    for v, end in zip(edges, edges[1:]):
        offsets = [m-t for t, m, _ in anchors if v <= t < end]
        if offsets:
            if max(offsets) - min(offsets) > .35:
                raise ValueError(f"视频 {v:.2f}–{end:.2f}s 内的锚点互相矛盾。"
                                 "请在跳剪处补充切点或给新镜头锚点设置 cut=true。")
            shot = segment(v, end, median(offsets), "anchor", "high")
        elif any(a <= (v+end)/2 < b for a,b in uncertain):
            shot = segment(v, end, None, "ambiguous_splice", "low")
        elif mixed is not None:
            start, peak = correlate(reference, mixed[round(v*HZ):round(end*HZ)])
            if start is None:
                shot = segment(v, end, None, "ambiguous_audio", "low", peak)
            else:
                shot = segment(v, end, start-v, "voice_correlation",
                               "high" if peak >= .72 else "medium", peak)
        else:
            shot = segment(v, end, None, "no_audio", "low")
        shots.append(shot)
    return alignment_report(video,out,match,duration,shots,diagnostics)


def alignment_report(video, out, match, duration, shots, diagnostics):
    segments = split_replays(shots, float(match["duration_sec"]))
    report = {"schema_version": "1.0", "match_id": match["match_id"],
              "video": str(video.resolve()), "video_duration_sec": duration,
              "video_size_bytes": video.stat().st_size, "video_sha256": video_sha256(video),
              "offset_definition": "match_sec = video_sec + offset_sec",
              "segments": segments, **diagnostics,
              "low_confidence_cuts": [s["video_start_sec"] for s in segments
                                      if s["confidence"] == "low"],
              "replay_cuts": [s["video_start_sec"] for s in segments if s["is_replay"]]}
    write_json(out, report)
    return report
