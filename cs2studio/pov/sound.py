"""Place compact demo voice on the edited video clock, without repeating replays."""
from contextlib import ExitStack
from pathlib import Path
import wave

import numpy as np

from cs2studio.storage import read_json
from .timeline import _match_pieces


def aligned_voice(bundle, segments, order, target):
    rate = 24000
    elapsed = 0.
    edits = []
    for a, b in order:
        edits.append((a, b, elapsed))
        elapsed += b - a
    entries = []
    with ExitStack() as stack:
        for track in read_json(bundle / "voice_manifest.json")["tracks"]:
            path = (bundle / track["wav_path"]).resolve()
            if not path.is_relative_to(bundle.resolve()):
                raise ValueError("Voice path must be inside the match bundle.")
            wav = stack.enter_context(wave.open(str(path), "rb"))
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, rate):
                raise ValueError("Expected a 24 kHz mono PCM16 voice track.")
            for utt in track["utterances"]:
                start = utt["match_start_sec"]
                end = min(utt["match_end_sec"], start + utt["wav_end_sec"] - utt["wav_start_sec"])
                for m, left, right in _match_pieces(start, end, segments):
                    for a, b, edited in edits:
                        lo, hi = max(left,a), min(right,b)
                        if hi <= lo:
                            continue
                        src = round(rate * (utt["wav_start_sec"] + m-start + lo-left))
                        t = round(rate * (edited + lo-a))
                        length = min(round(rate*(hi-lo)), wav.getnframes()-src)
                        if length > 0:
                            entries.append((t,t+length,src,wav))
        entries.sort(key=lambda item: item[0])
        with wave.open(str(target), "wb") as out:
            out.setparams((1,2,rate,0,"NONE","not compressed"))
            stop = round(rate*elapsed)
            cursor = 0
            for t in range(0,stop,rate*5):
                samples = np.zeros(min(rate*5,stop-t), dtype=np.int32)
                while cursor<len(entries) and entries[cursor][1]<=t:
                    cursor += 1
                for i in range(cursor,len(entries)):
                    left,right,src,wav = entries[i]
                    if left>=t+len(samples):
                        break
                    lo,hi=max(t,left),min(t+len(samples),right)
                    if hi>lo:
                        wav.setpos(src+lo-left)
                        pcm=np.frombuffer(wav.readframes(hi-lo),dtype="<i2")
                        samples[lo-t:lo-t+len(pcm)] += pcm
                out.writeframes(np.clip(samples,-32768,32767).astype("<i2").tobytes())
