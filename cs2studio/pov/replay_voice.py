"""Place approved, natural-speed speech on an exported 2D replay's clock."""
from dataclasses import dataclass
import io
import math
from pathlib import Path
import wave

import numpy as np

from cs2studio.storage import read_json
from .review_guard import focus_player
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


def _approved_clips(clock, duration):
    bundle = clock.bundle
    script = read_json(bundle / "script.json")
    focus = clock.focus or focus_player(bundle, script)
    rosters = team_rosters(bundle, focus)[1] if focus else None
    end = clock.start + duration * clock.speed
    cues = {}
    for cue in script["cues"]:
        if (not cue.get("keep") or cue.get("human_keep") is False or cue.get("review_required")
                or not cue.get("utt_id")):
            continue
        if rosters is not None and cue["steamid"] not in rosters.get(cue["round_num"], ()):
            continue
        offset = cue.get("offset_sec", 0.)
        if cue["match_start_sec"]+offset < end and cue["match_end_sec"]+offset > clock.start:
            cues[cue["utt_id"]] = cue
    if not focus:
        for rnd in {c["round_num"] for c in cues.values()}:
            if len({c.get("team") for c in cues.values() if c["round_num"] == rnd}) > 1:
                raise ValueError("复盘窗口同时包含两队字幕，请在复盘元数据指定 focus_steamid。")
    for utt, _, path in _utterances(bundle):
        cue = cues.pop(utt["utt_id"], None)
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
        # The bubble is keyed to the editorial cue. Skip PTT silence there;
        # divide the trigger time by replay speed, never the speech waveform.
        lo = round(activity.active[0][0] * RATE)
        hi = round(activity.active[-1][1] * RATE)
        trigger = cue["match_start_sec"] + cue.get("offset_sec", 0.)
        trigger_sample = round((trigger-clock.start) / clock.speed * RATE)
        lo += max(0, -trigger_sample)
        dest = max(0, trigger_sample)
        hi = min(hi, lo + round(duration * RATE) - dest)
        if hi > lo:
            samples = pcm[lo:hi].astype(np.float32) / 32768.
            ramp = min(round(.005 * RATE), len(samples)//2)
            if ramp:
                fade = np.linspace(0., 1., ramp, dtype=np.float32)
                samples[:ramp] *= fade
                samples[-ramp:] *= fade[::-1]
            yield dest, samples
    if cues:
        raise ValueError("定稿引用了干声清单中不存在的发言。")


def write_replay_voice(clock, frames, target):
    """Write a mono stem, mixing overlapping clips with headroom in short blocks."""
    clips = sorted(_approved_clips(clock, frames/60), key=lambda item: item[0])
    if not clips:
        return False
    length = frames * (RATE // 60)
    with wave.open(str(target), "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        for pos in range(0, length, RATE*5):
            size = min(RATE*5, length-pos)
            mix = np.zeros(size, np.float32)
            voices = np.zeros(size, np.uint16)
            for dest, pcm in clips:
                if dest >= pos+size:
                    break
                lo, hi = max(dest, pos), min(dest+len(pcm), pos+size)
                if hi > lo:
                    mix[lo-pos:hi-pos] += pcm[lo-dest:hi-dest]
                    voices[lo-pos:hi-pos] += 1
            mix /= np.sqrt(np.maximum(1, voices).astype(np.float32))
            # A smooth knee keeps loud overlaps below -1.4 dBFS.
            mag = np.abs(mix)
            mag = np.minimum(mag, .70) + .15*np.tanh(np.maximum(mag-.70, 0.)/.15)
            wav.writeframes((np.copysign(mag, mix)*32767).astype("<i2").tobytes())
    return True
