"""Measure voiced frames on the compact speaker WAV, then place a complete line on screen."""
from dataclasses import dataclass
from pathlib import Path
import wave

import numpy as np

from cs2studio.storage import read_json


PADDING = .060
MIN_RETAINED = .55


@dataclass(frozen=True)
class Speech:
    start: float
    end: float
    active: tuple

    def voiced_seconds(self, start, end):
        return sum(max(0., min(end, right) - max(start, left)) for left, right in self.active)


def measure(samples, rate, start):
    """20 ms RMS, including the last partial frame. All returned times use the Demo clock."""
    end = start + len(samples) / rate
    if not len(samples):
        return Speech(start, end, ())
    width = round(.020 * rate)
    frame = np.arange(0, len(samples), width)
    length = np.minimum(width, len(samples) - frame)
    squares = samples.astype(np.float64) ** 2
    power = np.sqrt(np.add.reduceat(squares, frame) / length)
    # The relative floor follows mic gain, and a bounded noise estimate handles
    # PTT hiss without treating a continuously spoken vowel as background.
    peak = power.max()
    gate = max(40., peak * .056, min(3 * np.percentile(power, 10), peak * .14))
    voiced = power > gate
    boundaries = np.flatnonzero(np.diff(np.r_[False, voiced, False]))
    active = tuple((start + a*width/rate, min(end, start + b*width/rate))
                   for a, b in boundaries.reshape(-1, 2))
    return Speech(start, end, active)


def load_activity(bundle, cues):
    """Seek to each utterance's own file offsets, never to its match timestamp."""
    manifest = Path(bundle) / "voice_manifest.json"
    wanted = {c["utt_id"] for c in cues if c.get("utt_id") and c.get("keep", True)}
    if not wanted:  # Hand-authored cues can have editorial timings without an utterance.
        return {}
    if not manifest.exists():
        raise ValueError("Missing voice_manifest.json for the script's recorded utterances.")
    result = {}
    for track in read_json(manifest)["tracks"]:
        utterances = [u for u in track["utterances"] if u.get("utt_id") in wanted]
        if not utterances:
            continue
        path = (Path(bundle) / track["wav_path"]).resolve()
        if not path.is_relative_to(Path(bundle).resolve()):
            raise ValueError("Voice track is outside the match bundle.")
        with wave.open(str(path), "rb") as wav:
            if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (24000, 1, 2):
                raise ValueError("Expected 24 kHz mono PCM16 dry voice.")
            for u in utterances:
                first = round(u["wav_start_sec"] * 24000)
                count = round(u["wav_end_sec"] * 24000) - first
                if first < 0 or count <= 0 or first + count > wav.getnframes():
                    raise ValueError(f"Invalid compact WAV range for {u['utt_id']}.")
                wav.setpos(first)
                pcm = np.frombuffer(wav.readframes(count), "<i2")
                result[u["utt_id"]] = measure(pcm, 24000, u["match_start_sec"])
    if not wanted <= result.keys():
        raise ValueError("A subtitle references a missing utterance in the voice manifest.")
    return result


def display_interval(speech, pieces, order, offset=0., *, measured=True):
    """Return a single readable interval. A whole translation needs one continuous utterance."""
    if not speech.active:
        return None
    first, last = speech.active[0][0], speech.active[-1][1]
    start, end = max(speech.start, first-PADDING), min(speech.end, last+PADDING)
    total = speech.voiced_seconds(first, last)
    groups = []
    elapsed = 0.
    # Each group is continuous in both the original speech and the final edit.
    # Across an actual jump we must not sum unrelated surviving syllables.
    for lo, hi in order:
        for match, src, stop, shot_lo, shot_hi in sorted(pieces, key=lambda p: p[1]):
            left = max(src, lo, shot_lo, src + start-match)
            right = min(stop, hi, shot_hi, src + end-match)
            if right <= left:
                continue
            m0, m1 = match + left-src, match + right-src
            out0, out1 = elapsed + left-lo, elapsed + right-lo
            limit0, limit1 = elapsed + max(lo,shot_lo)-lo, elapsed + min(hi,shot_hi)-lo
            if groups and abs(m0-groups[-1][1]) < .003 and abs(out0-groups[-1][3]) < .003:
                prev = groups.pop()
                groups.append((prev[0], m1, prev[2], out1, prev[4], limit1))
            else:
                groups.append((m0, m1, out0, out1, limit0, limit1))
        elapsed += hi-lo
    for m0, m1, out0, out1, limit0, limit1 in groups:
        kept = speech.voiced_seconds(m0, m1)
        a, b = max(limit0, out0+offset), min(limit1, out1+offset)
        if a > out0+offset or b < out1+offset:
            kept = speech.voiced_seconds(m0+a-(out0+offset), m1+b-(out1+offset))
        # A cropped half-syllable is unreadable. Preserve an intact short call like "B".
        permitted_loss = .040 if kept < .25 else .100
        if kept < total * MIN_RETAINED or (measured and total-kept > permitted_loss):
            continue
        if b-a >= .02:
            return a, b
    return None
