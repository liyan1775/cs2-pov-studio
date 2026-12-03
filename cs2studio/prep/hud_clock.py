"""Read CS2 spectator scores and the visible round clock at 10 Hz.

Templates contain hexadecimal bitmap rows from two observed HUD scales.
The reference resolution is 1280x720. A hidden or ambiguous field is None.
"""
import json
from pathlib import Path
import subprocess

import numpy as np

from cs2studio.storage import write_json

WIDTH, HEIGHT, FPS = 76, 48, 10
BOXES = {
    "minute": (6, 21, 15, 30),
    "tens": (6, 21, 34, 46),
    "units": (6, 21, 46, 61),
    "score": (29, 45, 1, 36),
}


def _classify(frames, bounds, glyphs):
    y0, y1, x0, x1 = bounds
    width = x1 - x0
    digits = []
    for encoded in glyphs.values():
        words = np.array([int(row, 16) for row in encoded], dtype=np.uint64)
        shifts = np.arange(width - 1, -1, -1, dtype=np.uint64)
        bits = (words[:, None] >> shifts) & 1
        digits.append(bits.ravel())
    templates = np.asarray(digits, dtype=np.float32)
    templates -= templates.mean(axis=1, keepdims=True)
    templates /= np.linalg.norm(templates, axis=1, keepdims=True)
    values = np.array(list(map(int, glyphs)))
    result = []
    for start in range(0, len(frames), 512):
        tile = frames[start:start + 512, y0:y1, x0:x1].astype(np.float32)
        tile -= np.quantile(tile, .12, axis=2, keepdims=True).astype(np.float32)
        tile = tile.reshape(len(tile), -1)
        # The clock can turn red. Normalize contrast per field for comparison.
        amplitude = np.quantile(tile, .96, axis=1, keepdims=True)
        ink = np.clip(tile / np.maximum(amplitude, 1), 0, 1).astype(np.float32)
        ink -= ink.mean(axis=1, keepdims=True)
        ink /= np.maximum(np.linalg.norm(ink, axis=1, keepdims=True), 1e-6)
        quality = ink @ templates.T
        ranking = np.argsort(quality, axis=1)
        best = ranking[:, -1]
        indexes = np.arange(len(tile))
        score = quality[indexes, best]
        margin = score - quality[indexes, ranking[:, -2]]
        clear = (score >= .68) & (margin >= .028) & (amplitude[:, 0] >= 18)
        result.extend(np.where(clear, values[best], -1).tolist())
    return result


def _clock_fields(frames, glyphs):
    return [_classify(frames, BOXES[name], glyphs[name])
            for name in ("minute", "tens", "units")]


def read_hud(frames):
    profiles = json.loads(Path(__file__).with_name("hud_glyphs.json").read_text(encoding="ascii"))
    probe = frames[::max(1, len(frames) // 80)]
    def coverage(glyphs):
        return sum(min(row) >= 0 for row in zip(*_clock_fields(probe, glyphs)))

    glyphs = max(profiles.values(), key=coverage)
    if not len(probe) or coverage(glyphs) < max(1, len(probe) // 20):
        return []
    minute, tens, units = _clock_fields(frames, glyphs)
    y0, y1, x0, x1 = BOXES["score"]
    left = _classify(frames, BOXES["score"], glyphs["score"])
    right = _classify(frames, (y0, y1, x0 + 37, x1 + 37), glyphs.get("score_right", glyphs["score"]))
    rows = []
    for idx, (m, t, u, ct, terr) in enumerate(zip(minute, tens, units, left, right)):
        clock = m * 60 + t * 10 + u if min(m, t, u) >= 0 else None
        rows.append([idx / FPS, ct if ct >= 0 else None, terr if terr >= 0 else None, clock])
    return rows


def sample_hud(video):
    filters = "fps=10:start_time=0:round=up,scale=1280:720,crop=76:48:602:0,format=rgb24,extractplanes=r"
    command = ["ffmpeg", "-nostdin", "-loglevel", "error", "-threads", "4", "-i", str(video),
               "-an", "-vf", filters, "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    raw = subprocess.run(command, capture_output=True, check=True).stdout
    return read_hud(np.frombuffer(raw, dtype=np.uint8).reshape(-1, HEIGHT, WIDTH))


if __name__ == "__main__":
    import argparse
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("video", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    options = cli.parse_args()
    write_json(options.out, sample_hud(options.video))
