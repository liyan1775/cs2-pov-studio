"""Place approved, natural-speed speech on an exported 2D replay's clock."""
from dataclasses import dataclass
import io
import math
from pathlib import Path
import wave

import numpy as np

from cs2studio.storage import read_json
from .review_guard import focus_player, has_placeholder
from .speech_timing import measure
from .translate import _cut_wav, _utterances, team_rosters


RATE = 24000


@dataclass(frozen=True)
class ReplayClock:
    bundle: Path
    start: float
    speed: float
    focus: str | None


def replay_clock(bundle, meta=None, start=None, speed=None):
    if all(x is None for x in (bundle, meta, start, speed)):
        return None
    if bundle is None or (meta is not None and (start is not None or speed is not None)):
        raise ValueError("复盘配音需要 --bundle，并在 --replay-meta 与显式比赛时钟之间选择一种。")
    bundle = Path(bundle)
    match = read_json(bundle / "match.json")
    focus = None
    if meta is not None:
        data = read_json(meta)
        if not isinstance(data, dict) or data.get("match_id", match["match_id"]) != match["match_id"]:
            raise ValueError("复盘元数据必须属于当前比赛。")
        start = data.get("match_start_sec")
        speed = data.get("playback_speed", data.get("speed", 1.))
        if "speed" in data and data["speed"] != speed:
            raise ValueError("复盘元数据中的 speed 与 playback_speed 冲突。")
        focus = data.get("focus_steamid")
        if focus is not None and not isinstance(focus, str):
            raise ValueError("focus_steamid 必须是字符串。")
    if speed is None:
        speed = 1.
    if not all(type(x) in (float, int) and math.isfinite(x) for x in (start, speed)):
        raise ValueError("需要有限的复盘起点 match_start_sec 与倍率 playback_speed。")
    if start < 0 or speed <= 0:
        raise ValueError("复盘起点不能为负数，倍率必须大于零。")
    return ReplayClock(bundle, start, speed, focus)


@dataclass(frozen=True)
class VoiceClip:
    cue_id: str
    source_start: float
    dest: int
    pcm: np.ndarray

    @property
    def end(self):
        return self.dest + len(self.pcm)


def _approved_clips(clock, duration):
    bundle = clock.bundle
    script = read_json(bundle / "script.json")
    focus = clock.focus or focus_player(bundle, script)
    rosters = team_rosters(bundle, focus)[1] if focus else None
    end = clock.start + duration * clock.speed
    cues = {}
    for cue in script["cues"]:
        if (not cue.get("keep", True) or cue.get("human_keep") is False or cue.get("review_required")
                or has_placeholder(cue)
                or not cue.get("utt_id")):
            continue
        if rosters is not None and cue["steamid"] not in rosters.get(cue["round_num"], ()):
            continue
        offset = cue.get("offset_sec", 0.)
        # Include natural-speed tails and the maximum editorial delay before frame zero.
        start = cue["match_start_sec"] + offset
        span = cue["match_end_sec"] - cue["match_start_sec"]
        if start < end and start + span * max(1., clock.speed) + .30*clock.speed > clock.start:
            cues[cue["steamid"], cue["utt_id"]] = cue
    if not focus:
        for rnd in {c["round_num"] for c in cues.values()}:
            if len({c.get("team") for c in cues.values() if c["round_num"] == rnd}) > 1:
                raise ValueError("复盘窗口同时包含两队字幕，请在复盘元数据指定 focus_steamid。")
    for utt, _, path in _utterances(bundle):
        cue = cues.pop((utt["steamid"], utt["utt_id"]), None)
        if cue is None:
            continue
        wav = _cut_wav(path, utt["wav_start_sec"], utt["wav_end_sec"])
        with wave.open(io.BytesIO(wav), "rb") as source:
            if source.getsampwidth() != 2:
                raise ValueError("复盘配音需要 PCM16 单人干声")
            pcm = np.frombuffer(source.readframes(source.getnframes()), "<i2")
        activity = measure(pcm, RATE, 0.)
        if not activity.active:
            continue
        # Trim PTT silence from the waveform and retain its elapsed match time.
        lo = round(activity.active[0][0] * RATE)
        hi = round(activity.active[-1][1] * RATE)
        onset = cue["match_start_sec"] + lo/RATE
        dest = round((onset + cue.get("offset_sec", 0.) - clock.start) / clock.speed * RATE)
        samples = pcm[lo:hi].astype(np.float32) / 32768.
        yield VoiceClip(cue.get("cue_id", utt["utt_id"]), onset, dest, samples)
    if cues:
        raise ValueError("定稿引用了干声清单中不存在的发言。")


def _schedule(clock, frames):
    clips = sorted(_approved_clips(clock, frames/60), key=lambda clip: clip.dest)
    placed = []
    for clip in clips:
        dest = clip.dest
        colliding = [other for other in placed if other.end > dest and other.dest < clip.end]
        if clock.speed > 1 and colliding and all(
                other.source_start + len(other.pcm)/RATE <= clip.source_start + 1/RATE
                for other in colliding):
            dest = min(dest + round(.30*RATE), max(other.end for other in colliding) + round(.07*RATE))
        placed.append(VoiceClip(clip.cue_id, clip.source_start, dest, clip.pcm))

    # Crop after scheduling so a tail that crosses the first frame keeps the
    # same waveform phase it would have had in a longer shot.
    length = frames * (RATE // 60)
    result = []
    for clip in sorted(placed, key=lambda c: c.dest):
        start, end = max(0, clip.dest), min(length, clip.end)
        if end <= start:
            continue
        pcm = clip.pcm[start-clip.dest:end-clip.dest]
        ramp = min(round(.005 * RATE), len(pcm)//2)
        if ramp:
            fade = np.linspace(0., 1., ramp, dtype=np.float32)
            pcm[:ramp] *= fade
            pcm[-ramp:] *= fade[::-1]
        result.append(VoiceClip(clip.cue_id, clip.source_start, start, pcm))
    return result


def write_replay_voice(clock, frames, target=None):
    """Return audible intervals on the absolute match clock and optionally write the stem."""
    clips = _schedule(clock, frames)
    if target is not None and clips:
        _mix_stem(clips, frames * (RATE // 60), target)
    return {clip.cue_id: {"replay_start_sec": clock.start + clip.dest/RATE*clock.speed,
                          "replay_end_sec": clock.start + clip.end/RATE*clock.speed}
            for clip in clips}

def _mix_stem(clips, length, target):
    width = round(.020 * RATE)
    history = np.ones(width-1, np.float32)
    with wave.open(str(target), "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        for pos in range(0, length, RATE*5):
            size = min(RATE*5, length-pos)
            mix = np.zeros(size, np.float32)
            voices = np.zeros(size, np.uint16)
            for clip in clips:
                dest, pcm = clip.dest, clip.pcm
                if dest >= pos+size:
                    break
                lo, hi = max(dest, pos), min(dest+len(pcm), pos+size)
                if hi > lo:
                    mix[lo-pos:hi-pos] += pcm[lo-dest:hi-dest]
                    voices[lo-pos:hi-pos] += 1
            gains = 1/np.sqrt(np.maximum(1, voices).astype(np.float32))
            extended = np.concatenate([history, gains])
            # A causal 20 ms moving average gives every step a linear ramp,
            # including interruptions and transitions straddling two mix blocks.
            sums = np.r_[0., np.cumsum(extended, dtype=np.float64)]
            mix *= (sums[width:] - sums[:-width]) / width
            history = extended[-(width-1):]
            # A smooth knee keeps loud overlaps below -1.4 dBFS.
            mag = np.abs(mix)
            mag = np.minimum(mag, .70) + .15*np.tanh(np.maximum(mag-.70, 0.)/.15)
            wav.writeframes((np.copysign(mag, mix)*32767).astype("<i2").tobytes())
