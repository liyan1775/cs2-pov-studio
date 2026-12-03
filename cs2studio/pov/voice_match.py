"""Locate an utterance in the original game mix independently of the HUD clock."""
import wave
from pathlib import Path
import subprocess

import numpy as np

from cs2studio.storage import read_json
from .timeline import _match_pieces


RATE = 8000


def source_pcm(video):
    raw = subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-i", str(video),
                                   "-map", "0:a:0", "-vn", "-ar", str(RATE), "-ac", "1",
                                   "-f", "s16le", "-"])
    return np.frombuffer(raw, "<i2")


def peak_in_mix(mix, query, expected, radius=1.5):
    left = max(0, round((expected - radius) * RATE))
    right = min(len(mix), round((expected + radius) * RATE) + len(query))
    signal = mix[left:right].astype(np.float64)
    if len(signal) < len(query) or len(query) < RATE * .08:
        return None
    query = query.astype(np.float64)
    query -= query.mean()
    energy = np.linalg.norm(query)
    if energy < 1:
        return None
    length = len(query)
    nfft = 1 << (len(signal) + length - 2).bit_length()
    cross = np.fft.irfft(np.fft.rfft(signal, nfft)*np.fft.rfft(query[::-1], nfft),
                         nfft)[length-1:len(signal)]
    sums = np.r_[0.,signal.cumsum()]
    sq = np.r_[0.,(signal*signal).cumsum()]
    variance = sq[length:]-sq[:-length] - (sums[length:]-sums[:-length])**2/length
    corr = np.abs(cross)/(energy*np.sqrt(np.maximum(variance,1)))
    idx = int(corr.argmax())
    peak = float(corr[idx])
    corr[max(0,idx-RATE//12):idx+RATE//12+1] = 0
    return (left+idx)/RATE, peak, peak-float(corr.max())


def locate_voice(mix, pcm, expected):
    """Use distinct parts of an utterance to reject similar syllables or gunshots."""
    duration = len(pcm)/RATE
    if duration < .12:
        return None
    # For short calls, a single long acoustic match must clear a higher threshold.
    pieces = np.array_split(np.arange(len(pcm)), min(10,max(1,int(duration/.30))))
    matches = []
    for piece in pieces:
        audible = pcm[piece]
        local = int(piece[0])/RATE
        hit = peak_in_mix(mix, audible, expected+local)
        if hit and hit[1] >= .23 and hit[2] >= .075:
            matches.append((hit[0]-local, hit[1],hit[2]))
    if not matches:
        return None
    center = max(matches,key=lambda hit:sum(x[1] for x in matches if abs(x[0]-hit[0])<.09))[0]
    agree = [m for m in matches if abs(m[0]-center)<.09]
    strongest = max(agree,key=lambda hit:hit[1])
    if len(agree)<2 and (strongest[1]<.48 or strongest[2]<.20):
        # A quiet call can be masked by a gunshot in all but one syllable.
        # Require the whole phrase to independently give the very same lag.
        whole = peak_in_mix(mix, pcm, expected)
        if not (whole and whole[1] >= .20 and whole[2] >= .10
                and abs(whole[0]-strongest[0]) < .025 and strongest[1] >= .32):
            return None
    onset = float(np.median([m[0] for m in agree]))
    return dict(video_sec=round(onset,4), residual_sec=round(onset-expected,4),
                correlation=round(strongest[1],3), windows=len(agree),
                spread_sec=round(max(m[0] for m in agree)-min(m[0] for m in agree),4))


def masked_speech(mix, pcm, expected):
    """Verify short consonants at a common lag when gunfire masks the vowels."""
    origin = max(0, int((expected - 1) * RATE))
    end = min(len(mix), int((expected + 1) * RATE) + len(pcm))
    def detail(signal):
        x = signal.astype(np.float32)
        x[1:] -= .94 * x[:-1]
        return x
    signal, ref = detail(mix[origin:end]), detail(pcm)
    matches = []
    for k in np.array_split(np.arange(len(ref)), max(1, int(len(ref) / 1440))):
        if not len(k):
            continue
        t = expected + int(k[0]) / RATE - origin / RATE
        hit = peak_in_mix(signal, ref[k], t, .65)
        if hit and hit[1] >= .17 and hit[2] >= .065 and abs(hit[0] - t) <= .15:
            matches.append((hit[0]-t, hit[1]))
    for delta, peak in sorted(matches, key=lambda pair: -pair[1]):
        votes = [d for d, _ in matches if abs(d - delta) < .025]
        if len(votes) >= 2 and peak >= .35:
            off = float(np.median(votes))
            return dict(video_sec=round(expected+off,4), residual_sec=round(off,4),
                        correlation=round(peak,3), windows=len(votes),
                        spread_sec=round(max(votes)-min(votes),4))


def band_match(mix, pcm, expected):
    """Separate frequency bands can confirm a short call under gunfire at the HUD clock."""
    if len(pcm) < .20*RATE:
        return None
    origin = max(0, round((expected-1)*RATE))
    signal = mix[origin:min(len(mix), round((expected+1)*RATE)+len(pcm))]
    if len(signal) < len(pcm):
        return None
    ref, audio = np.fft.rfft(pcm), np.fft.rfft(signal)
    fr = np.fft.rfftfreq(len(pcm), 1/RATE)
    fa = np.fft.rfftfreq(len(signal), 1/RATE)
    votes = []
    for lo, hi in ((150, 720), (750, 1650), (1700, 3600)):
        query = np.fft.irfft(ref*((fr >= lo) & (fr <= hi)), len(pcm))
        band = np.fft.irfft(audio*((fa >= lo) & (fa <= hi)), len(signal))
        hit = peak_in_mix(band, query, expected-origin/RATE, .7)
        if not hit:
            continue
        t, peak, margin = hit
        delta = t + origin/RATE - expected
        if abs(delta) <= .15 and peak >= .22 and margin >= .085:
            votes.append((delta, peak))
    for delta, peak in sorted(votes, key=lambda h: -h[1]):
        agree = [v for v, _ in votes if abs(v-delta) <= .015]
        if len(agree) >= 2:
            offset = float(np.median(agree))
            return dict(video_sec=round(expected+offset,4), residual_sec=round(offset,4),
                        correlation=round(peak,3), method="separate_frequency_bands",
                        windows=len(agree), spread_sec=round(max(agree)-min(agree),4))


def source_voice_cues(bundle, video, segments, cues):
    mix = source_pcm(video)
    wanted = {c["utt_id"] for c in cues}
    result = {}
    for track in read_json(bundle/"voice_manifest.json")["tracks"]:
        path = (bundle/track["wav_path"]).resolve()
        if not path.is_relative_to(Path(bundle).resolve()):
            raise ValueError("Voice track is outside the bundle.")
        with wave.open(str(path), "rb") as wav:
            if (wav.getframerate(),wav.getnchannels(),wav.getsampwidth())!=(24000,1,2):
                raise ValueError("Voice matching needs 24 kHz mono PCM16.")
            for u in track["utterances"]:
                uid = u["utt_id"]
                if uid not in wanted:
                    continue
                a,b = u["match_start_sec"],u["match_end_sec"]
                wav.setpos(round(u["wav_start_sec"]*24000))
                samples = round(u["wav_end_sec"]*24000) - wav.tell()
                pcm = np.frombuffer(wav.readframes(samples),"<i2")
                pcm = pcm[:len(pcm)//3*3].reshape(-1,3).mean(axis=1)
                for m,v,end in _match_pieces(a,b,segments):
                    # Seek only the portion of dry voice that survived the camera cut.
                    i,j = round((m-a)*RATE),round((m-a+end-v)*RATE)
                    clip = pcm[i:j]
                    hit = (locate_voice(mix, clip, v) or masked_speech(mix, clip, v)
                           or band_match(mix, clip, v))
                    if hit:
                        hit.update(match_sec=round(m,4), expected_video_sec=round(v,4),
                                   duration_sec=round(min(end-v,len(pcm[i:j])/RATE),4))
                        result.setdefault(uid,[]).append(hit)
    return result
