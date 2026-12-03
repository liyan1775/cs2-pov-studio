"""Find individual, unshared speech waveforms in a POV mix near the observed round."""
import subprocess
import wave
from collections import defaultdict

import numpy as np

from cs2studio.storage import read_json

RATE = 1000
FFT_SIZE = 16384
STEP = 15000


def speech_band(pcm, input_rate):
    ratio = input_rate // RATE
    signal = pcm[:len(pcm) // ratio * ratio].reshape(-1, ratio).mean(axis=1, dtype=np.float32)
    signal[1:] -= .92 * signal[:-1]
    return signal


def score_windows(rows):
    by_round = defaultdict(set)
    for t, ct, ts, _ in rows:
        if ct is None or ts is None:
            continue
        # End-of-round score can update while the previous team's comm is still audible.
        for number in (ct + ts + 1, ct + ts):
            by_round[number].add(int(t))
    windows = {}
    for number, seconds in by_round.items():
        runs = []
        for sec in sorted(seconds):
            if runs and sec <= runs[-1][1] + 3:
                runs[-1][1] = sec
            else:
                runs.append([sec, sec])
        windows[number] = [(max(0, a-6), b+7) for a,b in runs if b-a >= 2]
    return windows


class SearchWindow:
    def __init__(self, signal, begin, end):
        self.start = begin * RATE
        self.signal = signal[self.start:end*RATE]
        self.energy = np.r_[0., np.cumsum(self.signal**2, dtype=float)]
        self.spectrum = np.array([np.fft.rfft(self.signal[k:k+FFT_SIZE], n=FFT_SIZE)
                                  for k in range(0, len(self.signal), STEP)])

    def peaks(self, clip):
        length = len(clip)
        if len(self.signal) < length:
            return []
        spectrum = np.fft.rfft(clip, n=FFT_SIZE).conj()
        xy = np.fft.irfft(self.spectrum*spectrum, n=FFT_SIZE)[:, :STEP].ravel()
        xy = xy[:len(self.signal) - length + 1]
        xy /= np.linalg.norm(clip) * np.sqrt(np.maximum(1., self.energy[length:]-self.energy[:-length]))
        result = []
        for _ in range(2):
            k = int(xy.argmax())
            result.append(((self.start+k)/RATE, float(xy[k])))
            xy[max(0,k-350):k+351] = -1.
        return result


def loud_excerpt(data):
    # A short distinctive phrase survives AAC, game sound, and changed channel gain.
    length = min(800, len(data)-16)
    if length < 280:
        return None
    energies = np.r_[0., np.cumsum(data*data, dtype=float)]
    k = int(np.argmax(energies[length:]-energies[:-length]))
    clip = data[k:k+length].copy()
    clip -= clip.mean()
    if np.linalg.norm(clip) < 500:
        return None
    return k, clip


def verify_peak(mix, speech, at):
    # Low-frequency vowel matches can be deceptively strong across different people.
    # Require the same phase and fine structure in multiple parts of the original audio.
    sample = round(at*8000)
    left = max(0, sample-72)
    tail = mix[left:sample+len(speech)+73]
    if len(tail) < len(speech):
        return 0.
    def detail(x):
        y = x.astype(np.float32)
        y[1:] -= .93*y[:-1]
        return y
    ref = detail(speech)
    x = detail(tail)
    k = int(np.correlate(x,ref,"valid").argmax())
    aligned = x[k:k+len(ref)]
    evidence = []
    for a,b in zip(np.array_split(ref,3),np.array_split(aligned,3)):
        evidence.append(float(a@b / max(1.,np.linalg.norm(a)*np.linalg.norm(b))))
    return float(np.median(evidence))


def voice_landmarks(bundle, video, rows):
    cmd = ["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:a:0",
           "-ac", "1", "-ar", "8000", "-f", "s16le", "-"]
    pcm = subprocess.run(cmd, capture_output=True, check=True).stdout
    mix = np.frombuffer(pcm, "<i2")
    signal = speech_band(mix, 8000)
    windows = {r: [SearchWindow(signal, a, b) for a,b in runs if a*RATE < len(signal)]
               for r, runs in score_windows(rows).items()}
    found = []
    for track in read_json(bundle / "voice_manifest.json")["tracks"]:
        with wave.open(str(bundle / track["wav_path"])) as wav:
            for u in track["utterances"]:
                indexes = windows.get(u["round_num"], [])
                if not indexes:
                    continue
                start = round(u["wav_start_sec"] * 24000)
                wav.setpos(start)
                data = wav.readframes(round(u["wav_end_sec"] * 24000) - start)
                original = np.frombuffer(data, "<i2")
                excerpt = loud_excerpt(speech_band(original, 24000))
                if excerpt is None:
                    continue
                k, clip = excerpt
                peaks = sorted((p for window in indexes for p in window.peaks(clip)),
                               key=lambda p: -p[1])
                if not peaks:
                    continue
                v, peak = peaks[0]
                runner = max((p for t,p in peaks if abs(v-t) > .35), default=0.)
                if peak < .42 or peak-runner < .065:
                    continue
                samples = original[k*24:(k+len(clip))*24].reshape(-1,3).mean(axis=1)
                detail = verify_peak(mix, samples, v)
                if detail < .15 or (detail < .30 and peak-runner < .10):
                    continue
                found.append({"video_sec": v, "match_sec": u["match_start_sec"]+k/RATE,
                              "ncc": round(peak, 4), "detail_ncc":round(detail,4),
                              "margin": round(peak-runner, 4),
                              "round_num": u["round_num"], "utt_id": u["utt_id"]})
    return sorted(found, key=lambda a: a["video_sec"])

