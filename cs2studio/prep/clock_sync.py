"""Fit fixed-rate POV shots using countdown transitions and individual voice waveforms."""
from collections import defaultdict
from statistics import median
from zlib import crc32


def voice_points(landmarks):
    # Reserve disjoint speakers' utterances for measurement of the mapping after fitting.
    train, held = [], []
    for item in landmarks:
        (held if crc32(item["utt_id"].encode()) % 5 == 0 else train).append(item)
    points = []
    for p in train:
        t, off = p["video_sec"], p["match_sec"]-p["video_sec"]
        others = [q for q in train if q is not p and abs(t-q["video_sec"]) <= 90
                  and abs(off-(q["match_sec"]-q["video_sec"])) < .10]
        # Pitched vowels can correlate by chance with unrelated players or weapons.
        if others or (p["ncc"] >= .70 and p["margin"] >= .13):
            points.append((t, off, "voice", p["ncc"]))
    return points, held


def countdown_runs(rows, rounds):
    previous = None
    groups = []
    for t, ct, ts, clock in rows:
        if None in (ct, ts, clock) or ct+ts >= len(rounds) or not 0 <= clock <= 115:
            continue
        number = ct + ts + 1
        if previous:
            last, r, c = previous
            if number == r and clock == c-1 and t-last <= .24:
                if groups:
                    end, rid, n = groups[-1][-1]
                if (not groups or rid != number or t-end > 6 or
                        abs((n-clock)-(t-end)) > .23):
                    groups.append([])
                groups[-1].append((t, number, clock))
        previous = (t, number, clock)
    return [g for g in groups if len(g) >= 3]


def hud_points(rows, rounds, voices):
    models = []
    for group in countdown_runs(rows, rounds):
        a, number, top = group[0]
        b = group[-1][0]
        r = rounds[number-1]
        freeze = r.get("freeze_end_sec")
        if freeze is None:
            continue
        options = []
        for phase, origin in (("live", freeze+115), ("freeze", freeze)):
            off = median(origin - clock - t for t, _, clock in group)
            if a+off < r["start_sec"]-1 or b+off > r["end_sec"]+1:
                continue
            if phase == "freeze" and top > freeze - r["start_sec"] + 1:
                continue
            diffs = [v-off for t,v,_,_ in voices if a-4 < t < b+4 and abs(v-off)<1.6]
            options.append((phase, off, diffs))
        if not options:
            continue
        supported = [o for o in options if o[2]]
        if supported:
            solution = max(supported, key=lambda o:len(o[2]))
        elif len(options) == 1:
            solution = options[0]
        else:
            continue
        models.append((group, *solution))
    biases = defaultdict(list)
    for _, phase, _, diffs in models:
        biases[phase].extend(diffs)
    # A clock labels a whole second, whereas a visible digit change labels a frame.
    # Calibrate video latency and countdown rounding against independent voice packets.
    corrections = {p:median(ds) for p,ds in biases.items() if len(ds) >= 3}
    points = []
    for group, phase, off, _ in models:
        if phase in corrections:
            points.extend((t, off+corrections[phase], "hud", None) for t,_,_ in group)
    return points, corrections


def merge_clock_continuity(pieces, segment):
    """A flash or spectator switch does not advance time if both clocks agree."""
    merged = []
    for s in pieces:
        last = merged[-1] if merged else None
        if (last and last["offset_sec"] is not None and s["offset_sec"] is not None
                and abs(last["offset_sec"] - s["offset_sec"]) <= .10):
            # The longer measurement is less sensitive to the OCR frame quantization.
            best = max((last,s), key=lambda z:(z["confidence"]=="high",
                                                z["video_end_sec"]-z["video_start_sec"]))
            merged[-1] = segment(last["video_start_sec"],s["video_end_sec"],best["offset_sec"],
                                 best["method"],best["confidence"],best["correlation"])
        else:
            merged.append(s)
    return merged


def fit_shots(rows, rounds, landmarks, hits, duration, threshold, segment):
    voices, held = voice_points(landmarks)
    clocks, calibration = hud_points(rows, rounds, voices)
    points = sorted([*voices, *clocks])
    edges = {0., duration, *(t for t,s in hits if s >= threshold)}
    uncertain = []
    for p,q in zip(points, points[1:]):
        t, off, _, _ = p
        u, nxt, _, _ = q
        if abs(off-nxt) < .24:
            continue
        if any(t < e <= u for e in edges):
            continue
        candidates = [(x,s) for x,s in hits if t < x <= u and s >= .06]
        if candidates:
            edges.add(max(candidates, key=lambda c:c[1])[0])
        elif u-t > .002:
            edges.update((t+.001, u))
            uncertain.append((t+.001, u))
    edges = sorted(edges)
    pieces = []
    for a,b in zip(edges, edges[1:]):
        local = [p for p in points if a <= p[0] < b]
        if any(lo <= (a+b)/2 <= hi for lo,hi in uncertain):
            pieces.append(segment(a,b,None,"unobserved_splice","low"))
            continue
        if not local:
            before = next((p for p in reversed(points) if p[0] < a), None)
            after = next((p for p in points if p[0] >= b), None)
            if (before and after and after[0]-before[0] < 30 and
                    abs(before[1]-after[1]) < .13):
                local = [before, after]
        if not local:
            pieces.append(segment(a,b,None,"unverified_footage","low"))
            continue
        offsets = [off for _,off,_,_ in local]
        mid = median(offsets)
        consistent = [p for p in local if abs(p[1]-mid)<.18]
        if len(consistent) < len(local)*.7:
            pieces.append(segment(a,b,None,"conflicting_evidence","low"))
            continue
        audio = [p for p in consistent if p[2]=="voice"]
        off = median(p[1] for p in (audio or consistent))
        tag = "waveform_and_hud" if audio and len(audio)<len(consistent) else (
            "individual_waveform" if audio else "calibrated_hud")
        # Avoid assigning captions far beyond the last evidence after a death or card.
        start = max(a,min(p[0] for p in consistent)-4)
        end = min(b,max(p[0] for p in consistent)+4)
        if a < start:
            pieces.append(segment(a,start,None,"unverified_footage","low"))
        pieces.append(segment(start,end,off,tag,"high" if audio else "medium",
                              median(p[3] for p in audio) if audio else None))
        if end < b:
            pieces.append(segment(end,b,None,"unverified_footage","low"))
    pieces = merge_clock_continuity(pieces,segment)
    # A footage opener that duplicates later play precedes the first verified round.
    first_round = rounds[0]
    begin = next((s["video_start_sec"] for s in pieces if s["offset_sec"] is not None
                  and first_round["start_sec"]-1 <= s["match_start_sec"] <= first_round["end_sec"]), None)
    if begin is not None:
        for shot in pieces:
            if shot["video_end_sec"] <= begin and shot["offset_sec"] is not None:
                shot.update(segment(shot["video_start_sec"],shot["video_end_sec"],None,
                                    "opening_replay","low",replay=True))
    checks = []
    for p in held:
        v = p["video_sec"]
        shot = next((s for s in pieces if s["video_start_sec"] <= v < s["video_end_sec"]
                     and s["offset_sec"] is not None and not s["is_replay"]), None)
        if shot:
            checks.append({**p,"residual_sec":round(abs(v+shot["offset_sec"]-p["match_sec"]),4)})
    return pieces, {"countdown_calibration_sec":calibration, "waveform_fit_count":len(voices),
                    "countdown_transition_count":len(clocks),"held_out_waveforms":checks}

