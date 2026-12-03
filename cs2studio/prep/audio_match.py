"""Match speech-band energy envelopes of POV mix and compact player tracks."""
import math
import subprocess
import wave

import numpy as np

from cs2studio.storage import read_json

HZ = 50
RATE = 8000
BLOCK = RATE // HZ
BANDS = [(2, 10), (10, 28), (28, 67)]
WINDOW = np.hanning(BLOCK)


def envelope(pcm):
    count = len(pcm) // BLOCK
    blocks = pcm[:count * BLOCK].reshape(count, BLOCK).astype(np.float32)
    spectrum = np.abs(np.fft.rfft(blocks * WINDOW)) ** 2
    return np.column_stack([np.sqrt(spectrum[:, a:b].mean(axis=1)) for a, b in BANDS])


def video_envelope(video):
    cmd = ["ffmpeg", "-v", "error", "-i", str(video), "-vn", "-map", "0:a:0",
           "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"]
    chunks = []
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        while raw := proc.stdout.read(RATE * 2 * 5):
            chunks.append(envelope(np.frombuffer(raw, dtype="<i2")))
        if proc.wait():
            raise ValueError("无法读取 POV 音轨")
    return np.vstack(chunks) if chunks else np.zeros((0, len(BANDS)))


def match_envelope(bundle, duration):
    timeline = np.zeros((math.ceil(duration * HZ) + 1, len(BANDS)))
    for track in read_json(bundle / "voice_manifest.json")["tracks"]:
        if not track["utterances"]:
            continue
        with wave.open(str(bundle / track["wav_path"]), "rb") as wav:
            rate = wav.getframerate()
            if rate != 24000 or wav.getnchannels() != 1 or wav.getsampwidth() != 2:
                raise ValueError("对齐参考轨应为 24 kHz 单声道 PCM16 WAV")
            for utt in track["utterances"]:
                start = round(utt["wav_start_sec"] * rate)
                stop = round(utt["wav_end_sec"] * rate)
                if not 0 <= start <= stop <= wav.getnframes() + 24:
                    raise ValueError(f"语音索引超出 WAV 长度：{utt['utt_id']}")
                wav.setpos(min(start, wav.getnframes()))
                pcm = np.frombuffer(wav.readframes(stop - start), dtype="<i2")
                ref = envelope(pcm[:len(pcm) // 3 * 3].reshape(-1, 3).mean(axis=1))
                t = round(utt["match_start_sec"] * HZ)
                length = min(len(ref), len(timeline) - t)
                if t >= 0 and length > 0:
                    timeline[t:t + length] += ref[:length]
    return timeline


def correlate(reference, query, cache=None):
    """Per-band normalized cross-correlation; reject near ties at distinct match times."""
    length = len(query)
    if length < HZ or length > len(reference):
        return None, 0.0
    scores = np.zeros(len(reference) - length + 1)
    size = 1 << (len(reference) + length - 2).bit_length()
    bands = 0
    for index in range(len(BANDS)):
        # Square-root compression reduces the influence of gunshots in the POV mix.
        template = np.sqrt(query[:, index])
        template -= template.mean()
        norm = np.linalg.norm(template)
        if norm < 1e-4:
            continue
        key = (index,length)
        if cache is not None and key in cache:
            spectrum, variance = cache[key]
        else:
            x = np.sqrt(reference[:, index])
            if np.max(x,initial=0) < 1e-4:
                continue
            spectrum = np.fft.rfft(x,size)
            sums = np.concatenate(([0.], x.cumsum()))
            squares = np.concatenate(([0.], (x*x).cumsum()))
            variance = squares[length:] - squares[:-length] - (sums[length:] - sums[:-length])**2/length
            if cache is not None:
                cache[key] = spectrum, variance
        xy = np.fft.irfft(spectrum * np.fft.rfft(template[::-1], size), size)[length-1:len(reference)]
        valid = variance > 1e-5
        scores[valid] += xy[valid] / (norm * np.sqrt(variance[valid]))
        bands += 1
    if not bands:
        return None, 0.0
    scores /= bands
    best = int(np.argmax(scores))
    peak = float(np.clip(scores[best], 0, 1))
    scores[max(0, best-HZ//2):best+HZ//2+1] = -1
    margin = peak - float(np.max(scores))
    # Sparse one-word matches can look perfect in a long silent reference.
    active = reference[best:best + length].max(axis=1)
    if (active > max(active.max() * .025, 1.)).sum() < .55 * HZ:
        return None, peak
    if peak < .48 or margin < .055:
        return None, peak
    return best / HZ, peak
