"""Decode only the recorded player voice channel; store compact, seekable WAV tracks."""
from collections import defaultdict
from contextlib import contextmanager
import ctypes as ct
import math
import wave

import numpy as np

from .timeline import RATE, steamid

HZ = 24000


@contextmanager
def opus_decoder():
    from pyogg.opus import libopus as lib

    lib.opus_decoder_create.argtypes = [ct.c_int, ct.c_int, ct.POINTER(ct.c_int)]
    lib.opus_decoder_create.restype = ct.c_void_p
    lib.opus_decoder_destroy.argtypes = [ct.c_void_p]
    lib.opus_decoder_destroy.restype = None
    lib.opus_decode.argtypes = [ct.c_void_p, ct.c_char_p, ct.c_int32,
                                ct.POINTER(ct.c_int16), ct.c_int, ct.c_int]
    lib.opus_decode.restype = ct.c_int
    err = ct.c_int()
    decoder = lib.opus_decoder_create(HZ, 1, ct.byref(err))
    if not decoder or err.value:
        raise RuntimeError(f"libopus 解码器初始化失败 ({err.value})")
    buf = (ct.c_int16 * 2880)()  # Opus maximum packet duration: 120ms at 24kHz
    def decode(payload):
        if not payload:
            return b""
        size = lib.opus_decode(decoder, payload, len(payload), buf, len(buf), 0)
        return ct.string_at(buf, size * 2) if size > 0 else b""
    try:
        yield decode
    finally:
        lib.opus_decoder_destroy(decoder)


def write_track(path, sid, packets, rounds, states, decode):
    utterances = []
    pending = bytearray()
    skipped = 0
    wav_sample = 0
    start_sample = 0
    context = None

    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, HZ, 0, "NONE", "not compressed"))

        def flush():
            nonlocal wav_sample
            if not pending:
                return
            rnd, state = context
            count = len(pending) // 2
            values = np.frombuffer(pending, dtype="<i2").astype(float) / 32768
            db = 10 * math.log10(max(1e-12, float(np.mean(values * values))))
            utterances.append({"utt_id": f"r{rnd:02}_s{sid}_u{len(utterances) + 1:03}",
                               "steamid": sid, "round_num": rnd, "team": state.get("team"),
                               "speaker_hp": state.get("hp"), "speaker_place": state.get("place"),
                               "match_start_sec": start_sample / HZ, "match_end_sec": (start_sample + count) / HZ,
                               "wav_start_sec": wav_sample / HZ, "wav_end_sec": (wav_sample + count) / HZ,
                               "rms_db": round(db, 2)})
            wav.writeframes(pending)
            wav_sample += count
            pending.clear()

        for tick, data in sorted(packets, key=lambda p: p[0]):
            pcm = decode(bytes(data))
            if not pcm:
                skipped += 1
                continue
            rnd = rounds.at(tick)
            if not rnd:
                continue
            n = rnd["round_num"]
            sample = round(tick * HZ / RATE)
            gap = sample - (start_sample + len(pending) // 2)
            if pending and (context[0] != n or gap > 0.55 * HZ or sample - start_sample >= 24 * HZ):
                flush()
            if not pending:
                start_sample = sample
                context = n, states.at(sid, tick, n)
            elif gap > HZ * 0.06:
                pending.extend(bytes(2 * gap))
            pending.extend(pcm)
        flush()
    return utterances, wav_sample / HZ, skipped


def voice_tracks(parser, directory, players, rounds, states):
    directory.mkdir()
    packets = parser.parse_voice()
    grouped = defaultdict(list)
    for pkt in packets:
        sid = steamid(pkt["steamid"])
        if sid in players:
            grouped[sid].append((int(pkt["tick"]), pkt["bytes"]))
    tracks = []
    errors = 0
    for sid, frames in sorted(grouped.items()):
        path = directory / (sid + ".wav")
        with opus_decoder() as decode:
            utt, seconds, bad = write_track(path, sid, frames, rounds, states, decode)
        if bad == len(frames):
            raise ValueError(f"{sid} 的全部 {bad} 个语音包无法用 Opus 解码")
        errors += bad
        if not utt:
            path.unlink()
            continue
        players[sid]["voice_seconds"] = round(seconds, 4)
        tracks.append({"steamid": sid, "display_name": players[sid]["display_name"],
                       "wav_path": "voice/" + path.name, "total_speech_sec": round(seconds, 4),
                       "utterances": utt})
    return {"sample_rate": HZ, "channels": 1, "tracks": tracks, "source_packets": len(packets),
            "undecodable_packets": errors}
