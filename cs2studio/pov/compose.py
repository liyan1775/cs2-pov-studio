"""Composite a tactical shot on the finished film's 60 Hz playback clock."""
import json
import math
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from cs2studio.prep.media import run_media
from .replay_voice import replay_clock, write_replay_voice

FPS = 60
PIP_BOX = (972, 216, 284, 160)


def register_compose(pov):
    cmd = pov.add_parser("compose-hook", help="先播放第一视角，再接完整战术复盘")
    cmd.add_argument("--video", required=True, type=Path)
    cmd.add_argument("--overlay-video", required=True, type=Path, help="2D 复盘视频")
    cmd.add_argument("--mode", choices=("post-replay", "cutaway", "pip"), required=True)
    cmd.add_argument("--start", type=float, help="片中模式的起点秒数，含首帧")
    cmd.add_argument("--end", type=float, help="片中模式的终点秒数，排除末帧")
    cmd.add_argument("--bundle", type=Path, help="用于复盘配音的 match_bundle")
    cmd.add_argument("--replay-meta", type=Path, help="含 match_start_sec 与 playback_speed 的复盘时间说明")
    cmd.add_argument("--replay-start", type=float, help="2D 首帧对应的比赛秒")
    cmd.add_argument("--replay-speed", type=float, help="2D 播放倍率，默认 1")
    cmd.add_argument("--out", required=True, type=Path)
    cmd.set_defaults(run=compose_command)


def compose_command(args):
    print(compose_hook(args.video, args.overlay_video, args.mode, args.start, args.end, args.out,
                       bundle=args.bundle, replay_meta=args.replay_meta, replay_start=args.replay_start,
                       replay_speed=args.replay_speed))


def _frame_at_or_after(sec):
    return math.ceil(sec * FPS - 1e-8)


def _fit(width, height):
    return (f"scale={width}:{height}:force_original_aspect_ratio=decrease:"
            f"force_divisible_by=2:reset_sar=1,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2")


def _pip_art(work):
    """Draw a single antialiased mask and border; FFmpeg reuses them on each frame."""
    _, _, w, h = PIP_BOX
    size = (w * 4, h * 4)
    box = (0, 0, size[0] - 1, size[1] - 1)
    mask = Image.new("L", size)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=36, fill=255)
    border = Image.new("RGBA", size)
    ImageDraw.Draw(border).rounded_rectangle(box, radius=36, outline=(151, 216, 207, 235), width=7)
    for img, name in ((mask, "mask.png"), (border, "border.png")):
        img.resize((w, h), Image.Resampling.LANCZOS).save(work / name)


def _graph(mode, first, last, captioned):
    frames = last - first
    base = f"[0:V:0]fps={FPS},{_fit(1280, 720)}[base]"
    # Count overlay frames from its first displayed picture, irrespective of file timestamps.
    shot = f"[1:V:0]setpts=PTS-STARTPTS,fps={FPS},trim=end_frame={frames}"
    destination = f"settb=1/{FPS},setpts=N+{first}"
    if mode == "pip":
        x, y, w, h = PIP_BOX
        shot += (f",{_fit(w,h)},format=yuv420p[card];[card][2:v]alphamerge[rounded];"
                 f"[rounded][3:v]overlay=format=yuv420:alpha=straight,format=yuva420p,{destination}")
    else:
        x = y = 0
        shot += f",{_fit(1280,720)},{destination}"
        if captioned:
            # Libass evaluates the original screenplay on the absolute film clock.
            shot += ",ass=captions.ass"
        ramp = min(7, (frames - 1) // 2)
        shot += ",format=yuva420p"
        if ramp:
            shot += (f",fade=t=in:s=0:n={ramp}:alpha=1,"
                     f"fade=t=out:s={frames-ramp-1}:n={ramp}:alpha=1")
    # Use playback time even when the first video frame starts after the first audio packet.
    blend = (f"[base][shot]overlay=x={x}:y={y}:eof_action=pass:repeatlast=0:"
             f"enable='gte(t,{first}/{FPS})*lt(t,{last}/{FPS})'[out]")
    return ";".join((base, shot + "[shot]", blend))


def compose_hook(video, overlay_video, mode, start, end, out, *, bundle=None, replay_meta=None,
                 replay_start=None, replay_speed=None):
    video, overlay, out = (Path(path).resolve() for path in (video, overlay_video, out))
    if out in (video, overlay) or (out.exists() and any(
            path.exists() and path.samefile(out) for path in (video, overlay))):
        raise ValueError("输出必须和原片、战术素材使用不同文件。")
    if mode not in {"post-replay", "cutaway", "pip"} or out.suffix.lower() != ".mp4":
        raise ValueError("请指定有效的合成模式，并输出 .mp4。")
    if mode == "post-replay":
        if start is not None or end is not None:
            raise ValueError("post-replay 播放两段完整视频，请省略 --start 和 --end。")
        clock = replay_clock(bundle, replay_meta, replay_start, replay_speed)
        return post_replay(video, overlay, out, clock)
    if any(x is not None for x in (bundle, replay_meta, replay_start, replay_speed)):
        raise ValueError("复盘配音参数只适用于 post-replay。")
    if start is None or end is None or not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
        raise ValueError("窗口需要有限的成片秒数，且 0 ≤ start < end。")
    info = json.loads(run_media(["ffprobe", "-v", "error", "-show_streams", "-show_format",
                                 "-of", "json", str(video)]).stdout)
    source = next((s for s in info["streams"] if s["codec_type"] == "video"
                   and not s.get("disposition", {}).get("attached_pic")), None)
    if not source:
        raise ValueError("原片缺少视频轨。")
    if not any(s["codec_type"] == "audio" for s in info["streams"]):
        raise ValueError("原片缺少可保留的音轨。")
    origin = float(source.get("start_time", 0)) - float(info["format"].get("start_time", 0))
    finish = (origin + float(source["duration"]) if source.get("duration")
              else float(info["format"]["duration"]))
    first, last = _frame_at_or_after(start), _frame_at_or_after(end)
    if last <= first or first < round(origin*FPS) or end > finish + 1e-6:
        raise ValueError("窗口必须在原画面内，并且至少包含一帧。")
    frames = last - first
    # MP4 duration can describe a longer audio track or a corrupt final GOP.
    # Verify the supply of real frames after the same rate conversion used to compose.
    preflight = run_media(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-threads", "2",
                           "-i", str(overlay), "-map", "0:V:0", "-an", "-sn",
                           "-vf", f"setpts=PTS-STARTPTS,fps={FPS}", "-frames:v", str(frames),
                           "-progress", "pipe:1", "-nostats", "-f", "null", "-"]).stdout
    if f"frame={frames}".encode() not in preflight.splitlines():
        raise ValueError(f"战术素材不足 {frames} 帧，请缩短窗口或提供更长的素材。")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".compose-") as temp:
        work = Path(temp)
        args = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-filter_complex_threads", "2",
                "-threads", "2", "-i", str(video), "-threads", "2", "-i", str(overlay)]
        captions = video.with_suffix(".ass")
        if mode == "pip":
            _pip_art(work)
            args += ["-i", "mask.png", "-i", "border.png"]
        elif captions.is_file():
            shutil.copyfile(captions, work / "captions.ass")
        args += ["-filter_complex", _graph(mode, first, last, captions.is_file()),
                 "-map", "[out]", "-map", "0:a", "-c:a", "copy", "-c:v", "libx264",
                 "-threads", "4", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                 "-fps_mode", "passthrough", "-movflags", "+faststart", "composite.mp4"]
        subprocess.run(args, check=True, cwd=work)
        (work / "composite.mp4").replace(out)
    return out


def _clip_info(path):
    data = json.loads(run_media(["ffprobe", "-v", "error", "-show_streams", "-show_format",
                                 "-of", "json", str(path)]).stdout)
    video = next((s for s in data["streams"] if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if video is None:
        raise ValueError(f"视频素材缺少画面：{path.name}")
    audio = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    origin = float(data["format"].get("start_time", 0))
    # Keep an audio tail or a delayed track on its original playback clock.
    ends = [float(s.get("start_time", origin)) - origin + float(s["duration"])
            if s.get("duration") else float(data["format"]["duration"])
            for s in (video, audio) if s is not None]
    frames = _frame_at_or_after(max(ends) - .000001)
    if frames <= 0:
        raise ValueError(f"视频素材时长无效：{path.name}")
    audio_range = None
    if audio is not None:
        audio_start = float(audio.get("start_time", origin)) - origin
        audio_range = max(0, round(audio_start*48000)), max(0, round(ends[-1]*48000))
    first_picture = max(0, round((float(video.get("start_time", origin))-origin)*FPS))
    return frames, audio_range, (first_picture, _frame_at_or_after(ends[0]-.000001)), (video["width"], video["height"])


def post_replay(video, replay, out, clock=None):
    """Append a 21-frame dip using the last POV frame, then show the first replay frame."""
    transition = 21
    graph = []
    for i, path in enumerate((video, replay)):
        frames, audio_range, picture_range, size = _clip_info(path)
        if i == 0:
            width, height = (1920, 1080) if size[0] >= 1920 and size[1] >= 1080 else (1280, 720)
        samples = frames * 800  # 48 kHz / 60 fps
        extra = transition if i == 0 else 0
        # Hold the final picture if a source audio track extends beyond the video.
        picture = (f"[{i}:V:0]fps={FPS}:start_time=0,{_fit(width,height)},format=yuv420p,"
                   f"tpad=stop=-1:stop_mode=clone,trim=end_frame={frames+extra},"
                   f"settb=1/{FPS},setpts=N")
        if extra:
            picture += f",fade=t=out:s={frames}:n={transition-1}"
        graph.append(picture + f"[v{i}]")
        if audio_range is not None:
            sound = (f"[{i}:a:0]aresample=48000:async=1:first_pts=0,"
                     "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo")
        else:
            sound = "anullsrc=r=48000:cl=stereo"
        # Fade only the 5 ms adjacent to the splice. Keep PCM throughout the filter
        # graph and encode AAC once, so priming never occurs between the two films.
        if audio_range is not None:
            first, last = audio_range
            sound += f",atrim=end_sample={last}"
            if i == 0:
                sound += f",afade=t=out:ss={max(first,last-240)}:ns=240"
            else:
                sound += f",afade=t=in:ss={first}:ns=240"
        graph.append(sound + f",apad,atrim=end_sample={samples+extra*800},asetpts=N/SR/TB[a{i}]")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".post-replay-") as tmp:
        output = Path(tmp) / "release.mp4"
        stem = Path(tmp) / "voice.wav"
        extra_inputs = []
        replay_audio = "[a1]"
        first, last = picture_range  # Match time runs over real replay pictures only.
        if clock and write_replay_voice(clock, last-first, stem):
            extra_inputs = ["-i", str(stem)]
            graph.append(f"[2:a]aresample=48000,pan=stereo|c0=c0|c1=c0,"
                         f"adelay={first*800}S:all=1[voice]")
            graph.append("[a1][voice]amix=inputs=2:normalize=0:duration=first,"
                         "alimiter=limit=0.82:attack=2:release=75:level=0:latency=1[mix]")
            replay_audio = "[mix]"
        graph.append(f"[v0][a0][v1]{replay_audio}concat=n=2:v=1:a=1[v][a]")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-filter_complex_threads", "2",
                        "-threads", "2", "-i", str(video), "-threads", "2", "-i", str(replay),
                        *extra_inputs, "-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]",
                        "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-threads", "4",
                        "-pix_fmt", "yuv420p", "-r", "60", "-c:a", "aac", "-ar", "48000",
                        "-ac", "2", "-b:a", "192k", "-video_track_timescale", "60000",
                        "-movflags", "+faststart", str(output)], check=True)
        output.replace(out)
    return out
