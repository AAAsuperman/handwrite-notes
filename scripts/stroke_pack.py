"""Optional, user-authored stroke assets for digital study-note typography.

The JSON format stores normalized pen paths, not fonts or executable code.
A pack can contain multiple independently drawn variants of the same Han
character. Missing characters always use the selected font.
"""
import json
import math
from pathlib import Path
from types import MappingProxyType

import numpy as np
from PIL import Image, ImageDraw

MAX_BYTES = 8 * 1024 * 1024


def _han(ch):
    return isinstance(ch, str) and len(ch) == 1 and (
        0x3400 <= ord(ch) <= 0x9fff or 0x20000 <= ord(ch) <= 0x323af)


def _number(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError('字形坐标和笔宽必须是数字。')
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError('字形坐标或笔宽超出允许范围。')
    return float(value)


class StrokePack:
    def __init__(self, name, glyphs):
        self.name = name
        self.glyphs = MappingProxyType(glyphs)

    @classmethod
    def load(cls, path):
        with Path(path).open('rb') as stream:
            payload = stream.read(MAX_BYTES + 1)
        if len(payload) > MAX_BYTES:
            raise ValueError('字形库超过 8 MB。')
        raw = json.loads(payload.decode('utf-8-sig'))
        if not isinstance(raw, dict) or raw.get('version') != 1:
            raise ValueError('字形库格式版本必须为 1。')
        name = raw.get('name')
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            raise ValueError('字形库名称无效。')
        glyphs = raw.get('glyphs')
        if not isinstance(glyphs, dict) or not 1 <= len(glyphs) <= 3500:
            raise ValueError('字形库须包含 1 至 3500 个汉字。')
        catalog = {}
        total_points = 0
        for ch, variants in glyphs.items():
            if not _han(ch) or not isinstance(variants, list) or not 1 <= len(variants) <= 32:
                raise ValueError('只接受汉字，每字允许 1 至 32 个写法。')
            parsed = []
            for variant in variants:
                if not isinstance(variant, list) or not 1 <= len(variant) <= 64:
                    raise ValueError('每个写法须包含 1 至 64 笔。')
                strokes = []
                for stroke in variant:
                    if not isinstance(stroke, dict):
                        raise ValueError('笔画格式错误。')
                    width = _number(stroke.get('width'), 0.008, 0.15)
                    points = stroke.get('points')
                    if not isinstance(points, list) or not 1 <= len(points) <= 2048:
                        raise ValueError('每笔须包含 1 至 2048 个坐标点。')
                    xy = []
                    for point in points:
                        if not isinstance(point, list) or len(point) != 2:
                            raise ValueError('坐标点须为 [x, y]。')
                        xy.append(tuple(_number(n, 0, 1) for n in point))
                    total_points += len(xy)
                    if total_points > 200000:
                        raise ValueError('字形库坐标总数过多。')
                    strokes.append((width, tuple(xy)))
                parsed.append(tuple(strokes))
            # Do not treat duplicate drawings as independent variants.
            catalog[ch] = tuple(dict.fromkeys(parsed))
        return cls(name.strip(), catalog)

    @property
    def variant_count(self):
        return sum(len(items) for items in self.glyphs.values())

    def choose(self, ch, rng, last):
        items = self.glyphs.get(ch)
        if not items:
            return None
        candidates = [i for i in range(len(items))
                      if len(items) == 1 or i != last.get(ch)]
        index = candidates[rng.randrange(len(candidates))]
        last[ch] = index
        return items[index]


def render_strokes(strokes, size):
    """Supersampled, round-ended paths; retain original proportions."""
    side = max(8, int(round(size * 0.85)))
    scale = 4
    pad = max(2, int(side * 0.10))
    dim = (side + 2*pad) * scale
    image = Image.new('L', (dim, dim), 0)
    draw = ImageDraw.Draw(image)
    for width, points in strokes:
        px = [(round((pad+x*side)*scale), round((pad+y*side)*scale))
              for x, y in points]
        pen = max(1, round(width*side*scale))
        radius = pen/2
        if len(px) > 1:
            draw.line(px, fill=255, width=pen, joint='curve')
        for x, y in px:
            draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=255)
    image = image.resize((side+2*pad, side+2*pad), Image.Resampling.LANCZOS)
    alpha = np.asarray(image, dtype=np.float32)/255
    yy, xx = np.nonzero(alpha > 0.05)
    if not len(yy):
        return alpha
    return alpha[max(0, yy.min()-2):yy.max()+3,
                 max(0, xx.min()-2):xx.max()+3].copy()
