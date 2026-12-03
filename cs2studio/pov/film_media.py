"""Render captioned 720p60 source footage in reusable, frame-exact sections."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .render import timestamp

FPS = 60
BRIDGE_FRAMES = 30
ENCODE = ["-c:v", "libx264", "-threads", "4", "-preset", "veryfast", "-crf", "19",
          "-pix_fmt", "yuv420p", "-video_track_timescale", "60000"]


def ffmpeg(work, *args):
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y",
                    "-filter_threads", "2", *map(str, args)], cwd=work, check=True)


def streams(path):
    result = subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)])
    return {s["codec_type"]: s for s in json.loads(result)["streams"]}


def frames_with_audio(info):
    return math.ceil(max(float(info[k]["duration"]) for k in ("video", "audio")) * FPS - .0001)


def _seconds(code):
    h, m, s = code.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def ass_slice(captions, start, end):
    """Keep paginated text/lane geometry from the full film when cutting its ASS."""
    output = []
    for line in captions.splitlines():
        if line.startswith("Dialogue:"):
            fields = line.split(",", 3)
            lo, hi = max(start, _seconds(fields[1])), min(end, _seconds(fields[2]))
            if hi <= lo:
                continue
            fields[1:3] = timestamp(lo-start, True), timestamp(hi-start, True)
            line = ",".join(fields)
        output.append(line)
    return "\n".join(output) + "\n"


def body_sections(video, source_hash, info, ass, cache):
    cache.mkdir(parents=True, exist_ok=True)
    total = frames_with_audio(info)
    step = FPS * 30

    def section(start):
        frames = min(step, total-start)
        captions = ass_slice(ass, start/FPS, (start+frames)/FPS)
        key = json.dumps([source_hash, start, frames, ENCODE, captions], ensure_ascii=False)
        token = hashlib.sha256(key.encode()).hexdigest()[:24]
        path = cache / f"{start:06d}-{token}.mp4"
        if not path.exists():
            with TemporaryDirectory(dir=cache) as tmp:
                work = Path(tmp)
                (work / "cue.ass").write_text(captions, encoding="utf-8-sig")
                # Last source picture holds for the sub-frame audio tail.
                ffmpeg(work, "-ss", start/FPS, "-threads", 2, "-i", video, "-an", "-frames:v",
                       frames, "-vf", "setpts=PTS-STARTPTS,ass=cue.ass,tpad=stop_mode=clone:stop=-1",
                       *ENCODE, "part.mp4")
                (work / "part.mp4").replace(path)
        return path

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(section, range(0, total, step)))


def burn_hook(work, video, start, ass):
    """Keep the full 18 seconds of the source shot and original game mix."""
    (work / "hook.ass").write_text(ass, encoding="utf-8-sig")
    ffmpeg(work, "-ss", start, "-i", video, "-t", 18, "-map", "0:v:0", "-map", "0:a:0",
           "-vf", "setpts=PTS-STARTPTS,ass=hook.ass", "-af", "asetpts=PTS-STARTPTS",
           *ENCODE, "-c:a", "aac", "-ar", 48000, "-b:a", "192k", "pov.mp4")
    return work / "pov.mp4"


def assemble(work, hook, video, parts, body_frames, output):
    """Copy encoded pictures. Join audio once on the frame clock, including its last sample."""
    head_frames = frames_with_audio(streams(hook))
    ffmpeg(work, "-i", hook, "-map", "0:v:0", "-c:v", "copy", "-video_track_timescale", 60000,
           "head.mp4")
    ffmpeg(work, "-sseof", "-0.2", "-i", hook, "-an", "-vf",
           "reverse,trim=end_frame=1,tpad=stop_mode=clone:stop=29,setpts=N/(60*TB),fade=out:s=0:n=29",
           "-frames:v", BRIDGE_FRAMES, *ENCODE, "transition.mp4")
    playlist = [work / "head.mp4", work / "transition.mp4", *parts]
    def quote(p):
        return "'" + p.resolve().as_posix().replace("'", "'\\''") + "'"
    # MP4 container duration is rounded to milliseconds; the splice uses exact video frames.
    lengths = [head_frames, BRIDGE_FRAMES, *(min(30 * FPS, body_frames - i * 30 * FPS)
               for i in range(len(parts)))]
    (work / "video.ffconcat").write_text("ffconcat version 1.0\n" +
        "".join(f"file {quote(p)}\nduration {n/FPS:.9f}\n" for p,n in zip(playlist,lengths)), encoding="utf-8")
    audio = (f"[1:a]aresample=48000:async=1:first_pts=0,"
             f"afade=t=out:ss={head_frames*800-240}:ns=240,"
             f"apad,atrim=end_sample={(head_frames+BRIDGE_FRAMES)*800}[head];"
             f"[2:a]aresample=48000:async=1:first_pts=0,afade=t=in:ss=0:ns=240,"
             f"apad,atrim=end_sample={body_frames*800}[body];"
             "[head][body]concat=n=2:v=0:a=1[sound]")
    ffmpeg(work, "-f", "concat", "-safe", 0, "-i", "video.ffconcat", "-i", hook, "-i", video,
           "-filter_complex", audio, "-map", "0:v:0", "-map", "[sound]", "-c:v", "copy",
           "-c:a", "aac", "-ar", 48000, "-ac", 2, "-b:a", "192k", "-movflags", "+faststart", output)
    return head_frames
