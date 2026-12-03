"""Burn the approved script onto the source, with optional shot reordering."""
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from cs2studio.storage import read_json
from cs2studio.prep.media import video_sha256
from .timeline import checked_segments, edit_order, project, subtitles
from .layout import lanes, pages
from .speech_timing import load_activity
from .review_guard import render_script, require_clean


def timestamp(sec, ass=False):
    rate = 100 if ass else 1000
    total = max(0, round(sec * rate))
    whole, fraction = divmod(total, rate)
    minutes, seconds = divmod(whole, 60)
    hours, minutes = divmod(minutes, 60)
    if ass:
        return f"{hours}:{minutes:02}:{seconds:02}.{fraction:02}"
    return f"{hours:02}:{minutes:02}:{seconds:02},{fraction:03}"


def safe(text):
    return " ".join(str(text).split()).replace("\\", "＼").replace("{", "｛").replace("}", "｝")


COLORS = ["F6D675", "9BDB91", "C2A6FF", "78BDFF", "F2B7BA", "E9CE92",
          "B7DAF4", "E0AEAA", "9CC9FE", "CDDD9F"]


def caption_files(rows, cuts, review, aspect, roster, focus=None):
    if not review:
        require_clean(cue for _, _, cue in rows)
    width = max(320, round(1080 * aspect))
    margin = round(width * .19)
    font = "Microsoft YaHei"
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes
Collisions: Normal

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},40,&H00FFFFFF,&H00FFFFFF,&H241B1613,&HAA000000,-1,0,0,0,100,100,0,0,3,4,0,2,{margin},{margin},104,1
Style: Check,{font},25,&H0057CDFF,&H00FFFFFF,&H241B1613,&HAA000000,0,0,0,0,100,100,0,0,3,3,0,9,50,52,190,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines, srt = [], []
    palette = {p["steamid"]: COLORS[i % len(COLORS)] for i, p in enumerate(roster)}
    if focus:
        palette[focus] = "EDAEFF"
    for (a, b, cue), lane, count in lanes(rows):
        speaker, raw, zh = (safe(cue[k]) for k in ("speaker", "raw_text", "zh_text"))
        raw = safe(cue.get("en_text") or raw)
        low = review and cue["confidence"] == "low"
        color = palette.get(cue["steamid"], COLORS[int(hashlib.sha1(cue["steamid"].encode()).hexdigest(), 16) % len(COLORS)])
        label = f"[#{safe(cue['cue_id'])}?]  " if low else ""
        primary = "52C6FF" if low else "FFFFFF"
        # The broadcast has a keyboard overlay above health/ammo. Keep the whole
        # bilingual stack between the reticle and the top of that overlay.
        available = 197 if focus else 302
        y = (786 if focus else 976) - lane * min(104, available // count)
        cards = pages(speaker, label, zh, raw, width, count, available)
        for j, (name, translation, original, zh_size, en_size, name_size) in enumerate(cards):
            line = (rf"{{\an2\pos({width//2},{y})\q2\fs{name_size}\1c&H{color}&}}{name}   " +
                    rf"{{\fs{zh_size}\1c&H{primary}&}}{label}{translation}\N" +
                    rf"{{\b0\fs{en_size}\1c&HDFDFDF&}}{original}")
            begin = a + (b-a)*j/len(cards)
            end = a + (b-a)*(j+1)/len(cards)
            lines.append(f"Dialogue: 0,{timestamp(begin,True)},{timestamp(end,True)},Caption,,0,0,0,,{line}")
        srt.append((a, b, f"{speaker} · {label}{zh}\n{raw}"))
    if review:
        for a, b in cuts:
            lines.append(f"Dialogue: 1,{timestamp(a,True)},{timestamp(b,True)},Check,,0,0,0,,切口待核")
            srt.append((a, b, "切口待核"))
    numbered = [f"{i}\n{timestamp(a)} --> {timestamp(b)}\n{text}\n"
                for i,(a,b,text) in enumerate(sorted(srt, key=lambda item: item[:2]), 1)]
    return header + "\n".join(lines) + "\n", "\n".join(numbered)


def render(bundle, video, mode, alignment=None, out=None, mix_voice=False):
    bundle, video = Path(bundle), Path(video).resolve()
    dest = Path(out or bundle).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    script = read_json(bundle / "script.json")
    mapping = read_json(alignment or bundle / "alignment.json")
    match = read_json(bundle / "match.json")
    if mapping["match_id"] != match["match_id"] or script["match_id"] != match["match_id"]:
        raise ValueError("Script, alignment and bundle refer to different matches.")
    if mapping.get("video_sha256") and video_sha256(video) != mapping["video_sha256"]:
        raise ValueError("Alignment belongs to different footage. Align this video first.")
    info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_format",
                         "-show_streams", "-of", "json", str(video)]))
    stream = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    if not stream:
        raise ValueError("Source has no video track.")
    duration = float(stream.get("duration") or info["format"]["duration"])
    segments = checked_segments(mapping, duration)
    order = edit_order(script, segments, duration)
    script = render_script(bundle, script, segments, mode == "review")
    rows = subtitles(script, segments, order, load_activity(bundle, script["cues"]))
    cuts = project([(float(t), min(duration, float(t) + 1.6)) for t in mapping["low_confidence_cuts"]], order)
    review = mode == "review"
    name = "review_preview" if review else "final_release"
    aspect = stream["width"] / stream["height"]
    dar = stream.get("display_aspect_ratio", "").split(":")
    if len(dar) == 2 and all(s.isdigit() and int(s) > 0 for s in dar):
        aspect = int(dar[0]) / int(dar[1])
    ass, srt = caption_files(rows, cuts, review, aspect, match["players"],
                             script.get("highlight_edit", {}).get("focus_steamid"))
    audio = any(s["codec_type"] == "audio" for s in info["streams"])
    with TemporaryDirectory(prefix=".render-", dir=dest) as tmp:
        work = Path(tmp)
        (work / "captions.ass").write_text(ass, encoding="utf-8-sig")
        (work / "captions.srt").write_text(srt, encoding="utf-8-sig")
        args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
        for a, b in order:
            args += ["-threads", "1", "-ss", f"{a:.6f}", "-t", f"{b-a:.6f}", "-i", str(video)]
        if not audio or mix_voice:
            from .sound import aligned_voice
            aligned_voice(bundle, segments, order, work / "voices.wav")
            args += ["-i", "voices.wav"]
        aud = "0:a:0" if audio else f"{len(order)}:a:0"
        filters = []
        if len(order) == 1:
            filters.append("[0:v:0]ass=captions.ass[o]")
        else:
            for i, (a, b) in enumerate(order):
                filters.append(f"[{i}:v:0]setpts=PTS-STARTPTS[v{i}]")
                if audio:
                    filters.append(f"[{i}:a:0]asetpts=PTS-STARTPTS[a{i}]")
            inputs = "".join(f"[v{i}]" + (f"[a{i}]" if audio else "") for i in range(len(order)))
            audio_out = "[a]" if audio else ""
            filters.extend([f"{inputs}concat=n={len(order)}:v=1:a={int(audio)}[v]{audio_out}", "[v]ass=captions.ass[o]"])
            aud = audio_out or aud
        if audio and mix_voice:
            audio_label = aud if aud.startswith("[") else f"[{aud}]"
            filters.append(f"{audio_label}[{len(order)}:a:0]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.97[m]")
            aud = "[m]"
        args += ["-filter_complex", ";".join(filters), "-map", "[o]", "-map", aud]
        args += ["-fps_mode", "cfr", "-r", stream["r_frame_rate"], "-c:v", "libx264", "-threads", "4", "-crf", "21" if review else "18", "-preset", "veryfast",
                 "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                 "output.mp4"]
        subprocess.run(args, check=True, cwd=work)
        (work / "captions.ass").replace(dest / f"{name}.ass")
        (work / "captions.srt").replace(dest / f"{name}.srt")
        (work / "output.mp4").replace(dest / f"{name}.mp4")
    return dest / f"{name}.mp4"
