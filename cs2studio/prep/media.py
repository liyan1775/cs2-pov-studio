"""Read stream metadata, frame cuts and content identity from POV footage."""
import hashlib
import json
import math
import re
import subprocess
from pathlib import Path


def video_sha256(video):
    with Path(video).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run_media(args):
    result = subprocess.run(args, capture_output=True, check=False)
    if result.returncode:
        raise ValueError(result.stderr.decode("utf-8", "replace")[-1500:])
    return result


def probe(video):
    data = json.loads(run_media(["ffprobe", "-v", "error", "-show_format", "-show_streams",
                                 "-of", "json", str(video)]).stdout)
    videos = [s for s in data["streams"] if s["codec_type"] == "video"
              and not s.get("disposition", {}).get("attached_pic")]
    if not videos:
        raise ValueError(f"没有找到视频轨道：{video}")
    duration = float(videos[0].get("duration") or data["format"]["duration"])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("视频时长无效")
    return duration, any(s["codec_type"] == "audio" for s in data["streams"])


def scene_scores(video, duration, threshold):
    if not 0 < threshold < 1:
        raise ValueError("scene-threshold 必须在 0 和 1 之间")
    result = run_media(["ffmpeg", "-v", "error", "-nostats", "-threads", "4",
                        "-filter_threads", "1", "-i", str(video),
                        "-t", str(duration), "-an", "-vf",
                        f"scale=240:-2,select='gt(scene,{threshold})',metadata=print:key=lavfi.scene_score:file=-",
                        "-f", "null", "-"])
    pairs = re.findall(r"pts_time:\s*([\d.eE+-]+)\s+lavfi.scene_score=([\d.eE+-]+)",
                       result.stdout.decode("ascii", "replace"))
    return [(float(t),float(score)) for t,score in pairs if .05 < float(t) < duration-.05]


def scene_times(video, duration, threshold):
    return [t for t, _ in scene_scores(video, duration, threshold)]
