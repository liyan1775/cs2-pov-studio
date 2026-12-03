"""Keep audible calls from the living POV player available for human review."""
from cs2studio.storage import read_json
from .timeline import _match_pieces


def focus_player(bundle, script):
    focus = script.get("highlight_edit", {}).get("focus_steamid") or script.get("focus_steamid")
    if not focus:
        selection = bundle.parent / "round_selection.json"
        if selection.is_file():
            focus = read_json(selection).get("steamid")
    return focus


def is_loud_live(utt, focus):
    hp, rms = utt.get("speaker_hp"), utt.get("rms_db")
    return bool(focus and utt.get("steamid") == focus
                and hp is not None and hp > 0 and rms is not None and rms > -28)


def protect(cue, utt, focus):
    """A model can abstain from transcription without removing audible speech."""
    if cue.get("human_keep") is False or cue.get("human_verified") or not is_loud_live(utt, focus):
        return cue
    if cue.get("keep", True) and cue.get("zh_text", "").strip() and cue.get("raw_text", "").strip():
        return cue
    # Preserve partial words and blanks in the master. Placeholders belong to the preview.
    return {**cue, "keep": True, "confidence": "low", "review_required": True}


def listening_label(cue):
    return "［队内发言待听校］" if cue.get("review_cue_kind") == "audible_unresolved" else "［主角发言待听校］"


def render_script(bundle, script, segments, review):
    """Recover old model omissions in memory. The approved master belongs to the editor."""
    focus = focus_player(bundle, script)
    manifest = bundle / "voice_manifest.json"
    utterances = {}
    edit = script.get("highlight_edit", {})
    sources = edit.get("source_cues")
    verified_missing = sources is not None and any(
        c.get("human_verified") and c.get("keep", True) and not sources.get(c.get("utt_id"))
        for c in script["cues"])
    if (review or verified_missing) and focus and manifest.is_file():
        utterances = {u["utt_id"]: u for track in read_json(manifest)["tracks"]
                      if track.get("steamid") == focus for u in track["utterances"]}
    recovered = {}
    verified = [s for s in segments if s.get("confidence") in ("high", "medium")]
    cues = []
    for cue in script["cues"]:
        uid = cue.get("utt_id")
        utt = utterances.get(uid, {})
        if review:
            cue = protect(cue, utt, focus)
        if cue.get("review_required") and not cue.get("human_verified"):
            if not review or cue.get("human_keep") is False:
                cue = {**cue, "keep": False}
            else:
                cue = {**cue, "keep": True, "confidence": "low",
                       "zh_text": cue.get("zh_text", "").strip() or listening_label(cue),
                       "raw_text": cue.get("raw_text", "").strip() or "[unclear]"}
        eligible = cue.get("human_verified") or (review and cue.get("confidence") == "low")
        if (eligible and cue.get("keep", True) and cue.get("human_keep") is not False
                and is_loud_live(utt, focus) and sources is not None and not sources.get(uid)):
            # Only a verified game shot can carry the recovered cue. It still passes
            # ordinary dry-VAD, missing-shot and cross-cut checks in subtitles().
            pieces = _match_pieces(cue["match_start_sec"], cue["match_end_sec"], verified)
            recovered[uid] = [{"video_sec": a, "match_sec": m, "duration_sec": b-a}
                              for m, a, b in pieces]
        cues.append(cue)
    result = {**script, "cues": cues}
    if recovered:
        result["highlight_edit"] = {**edit, "source_cues": {**sources, **recovered}}
    return result
