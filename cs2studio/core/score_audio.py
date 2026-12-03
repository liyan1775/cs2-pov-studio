"""Measure compact dry tracks in 20 ms windows, using only local PCM."""
from collections import defaultdict
from dataclasses import dataclass
import math
import wave

import numpy as np

from cs2studio.storage import read_json


@dataclass
class Call:
    speaker: str
    start: float
    end: float
    hp: int | None
    active: list
    snr: float | None
    clipped: int
    samples: int


def measure(samples, rate, start, end, speaker, hp):
    width = rate // 50
    rms = []
    # Keep the final short block without padding it with artificial digital silence.
    full = len(samples) // width * width
    raw = samples.astype(np.float32)
    if full:
        rms = np.sqrt(np.mean(raw[:full].reshape(-1, width)**2, axis=1))
    if full < len(raw):
        rms = np.append(rms, np.sqrt(np.mean(raw[full:]**2)))
    levels = np.asarray(rms)
    # A -60 dBFS floor rejects empty PTT and codec residue. The relative floor
    # separates syllables from low-level noise in a louder recording.
    threshold = max(32.8, levels.max(initial=0) * .04)
    mask = levels >= threshold
    edges = np.diff(np.r_[False, mask, False].astype(int))
    intervals = [(start + i * width / rate, min(end, start + j * width / rate))
                 for i, j in zip(np.where(edges == 1)[0], np.where(edges == -1)[0])]
    intervals = [(a,b) for a,b in intervals if b > a]
    if sum(b-a for a,b in intervals) < .079:
        intervals = []
    # Sparse compact tracks have no continuous noise reference. Estimate in-PTT
    # speech-to-floor contrast and exclude digitally gated zero blocks.
    observed = levels[levels > 1.]
    snr = None
    if intervals and len(observed) >= 10:
        floor, signal = np.percentile(observed, [15, 85])
        snr = round(10 * math.log10(max(1., (signal / floor)**2 - 1.)), 2)
    clipped = int(np.count_nonzero(np.abs(raw) >= 32760))
    return Call(speaker, start, end, hp, intervals, snr, clipped, len(samples))


def read_calls(bundle):
    calls = defaultdict(list)
    for track in read_json(bundle / "voice_manifest.json")["tracks"]:
        if not track["utterances"]:
            continue
        path = (bundle / track["wav_path"]).resolve()
        if not path.is_relative_to(bundle.resolve()):
            raise ValueError("Voice track is outside this bundle.")
        with wave.open(str(path), "rb") as wav:
            rate = wav.getframerate()
            if (rate, wav.getnchannels(), wav.getsampwidth()) != (24000, 1, 2):
                raise ValueError(f"Expected 24 kHz mono PCM16 in {path.name}.")
            for u in track["utterances"]:
                left, right = (round(u[k]*rate) for k in ("wav_start_sec", "wav_end_sec"))
                if not 0 <= left <= right <= wav.getnframes():
                    raise ValueError(f"Invalid utterance bounds in {path.name}.")
                wav.setpos(left)
                samples = np.frombuffer(wav.readframes(right-left), dtype="<i2")
                call = measure(samples, rate, u["match_start_sec"], u["match_end_sec"],
                               track["steamid"], u.get("speaker_hp"))
                calls[u["round_num"]].append(call)
    return calls


def coverage(intervals):
    """Return union and simultaneous *different speakers'* seconds."""
    edges = defaultdict(list)
    for speaker, a, b in intervals:
        if b > a:
            edges[a].append((speaker, 1))
            edges[b].append((speaker, -1))
    speakers = {}
    previous = total = overlap = 0.
    for t in sorted(edges):
        if speakers:
            total += t-previous
        if len(speakers) >= 2:
            overlap += t-previous
        for speaker, delta in edges[t]:
            speakers[speaker] = speakers.get(speaker, 0) + delta
            if not speakers[speaker]:
                del speakers[speaker]
        previous = t
    return total, overlap
