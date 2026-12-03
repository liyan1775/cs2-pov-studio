"""Prepare a short same-match edit from confirmed gameplay and audible team comms."""
from pathlib import Path

from cs2studio.prep.media import video_sha256
from cs2studio.storage import read_json, write_json
from .timeline import map_interval, merge_intervals, edit_order, subtitles
from .voice_match import source_voice_cues
from .speech_timing import load_activity


def prepare_highlights(bundle, video, selection):
    bundle, video = Path(bundle), Path(video)
    choice = read_json(selection)
    rounds = set(choice["selected_rounds"])
    script = read_json(bundle / "script.json")
    alignment = read_json(bundle / "alignment.json")
    match = read_json(bundle / "match.json")
    if (alignment["match_id"] != match["match_id"] or script["match_id"] != match["match_id"]
            or alignment.get("video_sha256") != video_sha256(video)):
        raise ValueError("The footage, alignment and script must identify the same recording.")
    if not any(p["steamid"] == choice["steamid"] for p in match["players"]):
        raise ValueError("The selected player is missing from this match.")
    segments = alignment["segments"]
    body = []
    for r in read_json(bundle / "rounds.json"):
        if r["round_num"] in rounds:
            start = max(r["start_sec"], (r["freeze_end_sec"] or r["start_sec"]) - 12)
            end = r["official_end_tick"] / match["tickrate"] if r.get("official_end_tick") else r["end_sec"]
            body.extend(map_interval(start, end, segments))
    body = [(a,b) for a,b in merge_intervals(body, tolerance=.025) if b-a >= .25]
    if not body:
        raise ValueError("None of the selected live rounds has aligned footage.")
    cues = [c for c in script["cues"] if c["round_num"] in rounds]
    evidence = source_voice_cues(bundle, video, segments, cues)
    if not evidence:
        raise ValueError("No selected team voice could be confirmed in the source audio.")
    # A reviewer can edit text, timing or the opening while the audio is decoding.
    # Keep the newer editorial state. Recalculate if the translation scope changed.
    latest = read_json(bundle / "script.json")
    if latest["match_id"] != script["match_id"] or {
        c["utt_id"] for c in latest["cues"] if c["round_num"] in rounds
    } != {c["utt_id"] for c in cues}:
        raise ValueError("The translated rounds changed during matching. Run highlights again.")
    script = latest
    activity = load_activity(bundle, script["cues"])
    script["highlight_edit"] = dict(focus_steamid=choice["steamid"], rounds=sorted(rounds),
                                    video_sha256=alignment["video_sha256"], body=body,
                                    source_cues=evidence)
    if not script.get("hook_edited"):
        script["selected_hook"] = None
        for hook in script.get("hooks", []):
            script["selected_hook"] = hook["hook_id"]
            try:
                order = edit_order(script, segments, max(b for _, b in body))
            except ValueError:
                continue
            start, end = hook["match_start_sec"], hook["match_end_sec"]
            window = map_interval(start, end, segments)
            clips = [(max(a, lo), min(b, hi)) for a, b in window for lo, hi in body
                     if max(a, lo) < min(b, hi)]
            covered = {c["cue_id"] for _, _, c in subtitles(script, segments, clips, activity)}
            chain = hook["evidence"]
            required = {chain["decision"], chain.get("reaction")} - {None}
            outcome = chain.get("result_sec") or chain.get("action_sec")
            # Leave a reaction beat after the observed result even at a source jump cut.
            visible = outcome is not None and any(b-a >= .8 for a,b in map_interval(outcome, outcome + 1, segments))
            if required <= covered and visible:
                break
        else:
            script["selected_hook"] = None
    order = edit_order(script, segments, max(b for _, b in body))
    rows = subtitles(script, segments, order, activity)
    if not rows:
        raise ValueError("No audible subtitles within the edited footage.")
    write_json(bundle / "script.json", script)
    print(f"{sum(b-a for a,b in order):.2f}s, {len(rows)} subtitle intervals, hook {script['selected_hook']}")
    return bundle / "script.json"
