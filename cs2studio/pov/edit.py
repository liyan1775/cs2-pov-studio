"""Human edits live on the match clock and are only applied to the final script."""
import math
from pathlib import Path

from cs2studio.storage import read_json, write_json
from .review_guard import flag_placeholders
from .translate import publish_comms


def patch(path: Path, cue_id=None, zh=None, keep=None, offset=None, hook=None, raw=None):
    script = read_json(path)
    if all(value is None for value in (zh, raw, keep, offset, hook)):
        raise ValueError("Provide --zh, --raw, --keep, --offset or --hook.")
    if any(value is not None for value in (zh, raw, keep, offset)) and not cue_id:
        raise ValueError("Cue changes need --cue c001.")
    if cue_id:
        cue = next((c for c in script["cues"] if c["cue_id"] == cue_id.lstrip("#")), None)
        if cue is None:
            raise ValueError(f"Unknown cue {cue_id}")
        if zh is not None:
            for item in script.get("hooks", []):
                evidence = item.get("evidence", {})
                if cue["cue_id"] in (evidence.get("decision"), evidence.get("reaction")):
                    old_quote = f'{cue["speaker"]}：“{cue["zh_text"]}”'
                    item["reason"] = item["reason"].replace(old_quote, f'{cue["speaker"]}：“{zh}”')
                if evidence.get("decision") == cue["cue_id"]:
                    prefix, separator, quoted = item["title"].partition(" · ")
                    if separator and quoted == cue["zh_text"][:24]:
                        item["title"] = prefix + separator + zh[:24]
            cue["zh_text"] = zh
        if raw is not None:
            cue["raw_text"] = raw
            cue["en_text"] = raw  # The rendered English line follows this human correction.
        if zh is not None or raw is not None:
            cue["confidence"] = "high"
            cue["human_verified"] = True
            if cue.get("human_keep") is not False:
                cue["keep"] = True
            cue.pop("review_required", None)
        if keep is not None:
            cue["keep"] = keep
            cue["human_keep"] = keep
        if offset is not None:
            if not math.isfinite(offset):
                raise ValueError("Offset must be finite.")
            cue["offset_sec"] = offset
        cue.update(flag_placeholders(cue))
    if hook is not None:
        if hook != "none" and not any(h["hook_id"] == hook for h in script.get("hooks", [])):
            raise ValueError(f"Unknown hook {hook}")
        script["selected_hook"] = None if hook == "none" else hook
        script["hook_edited"] = True
    write_json(path, script)
    publish_comms(path.parent, script)
    return path
