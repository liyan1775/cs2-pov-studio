"""Reserve lanes below the reticle and page long utterances inside the safe width."""
from functools import lru_cache
import re

from PIL import ImageFont


def lanes(rows):
    """An overlapping group shares fixed lane geometry until its last cue ends."""
    pending, ends = [], []
    for row in rows:
        start, end, _ = row
        if ends and start >= max(ends):
            for item, lane in pending:
                yield item, lane, len(ends)
            pending, ends = [], []
        lane = next((i for i, last in enumerate(ends) if last <= start), len(ends))
        if lane == len(ends):
            ends.append(end)
        else:
            ends[lane] = end
        pending.append((row, lane))
    for item, lane in pending:
        yield item, lane, len(ends)


@lru_cache
def font(size, bold):
    for name in (("msyhbd.ttc" if bold else "msyh.ttc"), "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def wrap(text, size, limit, bold):
    face = font(size, bold)
    lines, line = [], ""
    for token in re.findall(r"[\x21-\x7e]+|[^\x00-\x7f]|\s+", text):
        if face.getlength(token) > limit:
            pieces = token
        else:
            pieces = (token,)
        for piece in pieces:
            if line.strip() and face.getlength(line + piece) > limit:
                lines.append(line.rstrip())
                line = ""
            line = (line + piece) if line else piece.lstrip()
    if line or not lines:
        lines.append(line.rstrip())
    return lines


def pages(speaker, label, chinese, original, width, count, lane_height=302):
    scale = min(1., lane_height / (count * 102))
    zh_size, en_size, name_size = (max(8,round(s*scale)) for s in (40,29,30))
    # ASS can substitute a fallback font for individual glyphs. Leave extra room.
    usable = width * .64
    label_width = font(zh_size, True).getlength(label)
    while speaker and font(name_size,True).getlength(speaker) > usable * .28:
        speaker = speaker[:-2] + "…" if len(speaker)>1 else ""
    reserve = font(name_size,True).getlength(speaker + "   ") + label_width
    zh = wrap(chinese, zh_size, max(zh_size*2,usable - reserve), True)
    en = wrap(original, en_size, usable, False)
    total = max(len(zh),len(en))
    return [(speaker, zh[(i*len(zh))//total], en[(i*len(en))//total],
             zh_size, en_size, name_size) for i in range(total)]
