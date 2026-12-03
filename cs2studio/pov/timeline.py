"""Intersect match time with actual camera shots, then apply the opening edit."""
import math

from .speech_timing import Speech, display_interval


def checked_segments(alignment, duration):
    segments = []
    for seg in alignment["segments"]:
        a, b = float(seg["video_start_sec"]), float(seg["video_end_sec"])
        if not all(map(math.isfinite, (a, b))) or a < 0 or b <= a or b > duration + .25:
            raise ValueError("Alignment contains a shot outside this video.")
        if segments and a < segments[-1]["video_start_sec"]:
            raise ValueError("Unordered alignment segments.")
        if segments and a < segments[-1]["video_end_sec"] - .002:
            raise ValueError("Overlapping video shots.")
        segments.append({**seg, "video_end_sec": min(b, duration)})
    return segments


def merge_intervals(intervals, tolerance=.002):
    merged = []
    for a, b in sorted(intervals):
        if merged and a <= merged[-1][1] + tolerance:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def _match_pieces(start, end, segments):
    """Map each portion of match time once, including cues spanning adjacent cuts."""
    used = []
    mapped = []
    for seg in segments:
        origin = seg.get("match_start_sec")
        if seg.get("is_replay") or origin is None:
            continue
        v = seg["video_start_sec"]
        lo, hi = max(start, origin), min(end, origin + seg["video_end_sec"] - v)
        if lo >= hi:
            continue
        cursor = lo
        for left, right in used:
            if left > cursor:
                mapped.append((cursor, v + cursor - origin, v + min(left, hi) - origin))
            cursor = max(cursor, right)
            if cursor >= hi:
                break
        if cursor < hi:
            mapped.append((cursor, v + cursor - origin, v + hi - origin))
        used = merge_intervals([*used, (lo, hi)])
    return sorted(mapped)


def map_interval(start, end, segments):
    return merge_intervals([(a, b) for _, a, b in _match_pieces(start, end, segments)])


def edit_order(script, segments, duration):
    highlight = script.get("highlight_edit")
    body = highlight["body"] if highlight else [(0., duration)]
    selected = script.get("selected_hook")
    if not selected:
        return body
    hook = next((h for h in script.get("hooks", []) if h["hook_id"] == selected), None)
    if not hook:
        raise ValueError(f"Missing selected hook {selected}")
    start, end = hook["match_start_sec"], hook["match_end_sec"]
    clips = []
    for _, a, b in _match_pieces(start, end, segments):
        if clips and abs(clips[-1][1] - a) <= .002:
            clips[-1] = (clips[-1][0], b)
        else:
            clips.append((a, b))
    if highlight:
        clips = merge_intervals([(max(a, lo), min(b, hi)) for a, b in clips
                                 for lo, hi in body if max(a, lo) < min(b, hi)])
        if clips:
            # Preserve a visible payoff near a jump cut by starting the opener earlier.
            a, b = clips[0]
            lo = next(lo for lo, hi in body if lo <= a < hi)
            needed = 15 - sum(end - start for start, end in clips)
            if 0 < needed <= 8:
                clips[0] = (max(lo, a - needed), b)
            # A measured onset can differ from the nominal Demo clock. Move the
            # boundary to a speech gap so a single line isn't split across the edit.
            audible = [(v["video_sec"], v["video_sec"] + v["duration_sec"])
                       for c in script["cues"] if c.get("keep", True)
                       for v in highlight.get("source_cues", {}).get(c["utt_id"], [])]
            for i, (a, b) in enumerate(clips):
                left, right = next((lo, hi) for lo, hi in body if lo <= a < hi)
                for _ in range(len(audible)):
                    earlier = max(left, min([a, *(x-.06 for x,y in audible if x < a < y)]))
                    later = min(right, max([b, *(y+.06 for x,y in audible if x < b < y)]))
                    if (earlier, later) == (a, b):
                        break
                    a, b = earlier, later
                clips[i] = (a,b)
            if sum(b-a for a,b in clips) > 30.001:
                raise ValueError("A complete spoken hook would exceed thirty seconds.")
    length = sum(b - a for a, b in clips)
    if (highlight and length < 14.999) or (not highlight and length < end - start - .1):
        raise ValueError("Selected hook is missing footage in this edit. Select another hook or --hook none.")
    rest = []
    for lo, hi in body:
        cursor = lo
        for a, b in sorted(clips):
            if b <= cursor or a >= hi:
                continue
            if a > cursor + .001:
                rest.append((cursor, a))
            cursor = max(cursor, b)
        if hi > cursor + .001:
            rest.append((cursor, hi))
    return clips + rest


def project(intervals, order):
    result = []
    elapsed = 0.
    for a, b in order:
        for left, right in intervals:
            lo, hi = max(left, a), min(right, b)
            if hi > lo:
                result.append((elapsed + lo - a, elapsed + hi - a))
        elapsed += b - a
    return merge_intervals(result)


def subtitles(script, segments, order, activity=None):
    rows = []
    activity = activity or {}
    sources = script.get("highlight_edit", {}).get("source_cues")
    for cue in script["cues"]:
        if not cue.get("keep", True):
            continue
        start, end = cue["match_start_sec"], cue["match_end_sec"]
        uid = cue.get("utt_id")
        speech = activity.get(uid, Speech(start, end, ((start, end),)))
        if sources is None:
            timed = [(m, a, b, (a+b)/2) for m, a, b in _match_pieces(start, end, segments)]
        else:
            timed = [(x.get("match_sec", start), x["video_sec"], x["video_sec"] + x["duration_sec"],
                      x.get("expected_video_sec", x["video_sec"]) + x["duration_sec"]/2)
                     for x in sources.get(uid, [])]
        pieces = []
        for match, a, b, midpoint in timed:
            shot = next((s for s in segments if s["video_start_sec"] <= midpoint < s["video_end_sec"]
                         and s.get("match_start_sec") is not None and not s.get("is_replay")), None)
            if shot:
                pieces.append((match, a, b, shot["video_start_sec"], shot["video_end_sec"]))
        span = display_interval(speech, pieces, order, cue.get("offset_sec", 0.), measured=uid in activity)
        if span:
            rows.append((*span, cue))
    return sorted(rows, key=lambda row: (row[0], row[1], row[2]["cue_id"]))
