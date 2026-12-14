# -*- coding: utf-8 -*-
"""笔画级手写引擎（Python 版，供 handwrite-notes 使用）。

原理和字体轮廓路线完全不同：
  - 汉字的笔画中线来自 hanzi-writer-data（Arphic Public License）
  - 每一笔单独抖动：横向/纵向位移、旋转、缩放、起笔收笔、法向手抖
  - 再用笔压模型把中线"描"成有粗细变化的墨迹轮廓

不依赖 Node / 浏览器，纯 numpy + OpenCV。
"""
from __future__ import annotations

import json
import math
import sys
import os
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Iterable, Sequence

import numpy as np

# PyInstaller 打包后资源在 _MEIPASS；开发时在仓库根
_BASE = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------- 数据

HZ_BASE = 0.88          # 汉字 em 框底部到基线的位置
HZ_ADV = 0.86           # 汉字步进


def _user_data_dir() -> str:
    """可写的用户数据目录（打包后不能往 _MEIPASS 里写）。"""
    appdata = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
    path = os.path.join(appdata, "HandwriteNotes")
    try:
        os.makedirs(path, exist_ok=True)
    except Exception:
        path = os.path.expanduser("~")
    return path


_BUNDLED_CACHE = os.path.join(_BASE, '.stroke-cache')
_CACHE_DIR = os.path.join(_user_data_dir(), '.stroke-cache')
_CDN = 'https://cdn.jsdelivr.net/npm/hanzi-writer-data@2.0.1/{ch}.json'


def is_hanzi(ch: str) -> bool:
    return "\u3400" <= ch <= "\u9fff"


LATIN_FONT = "EMSTech"

# 同字变化强度：0=关，1=预设值，>1 每次出现抖得更不一样
VARIANT = 1.0
LATIN_SCALE = 1.10     # 拉丁字符整体放大系数（和汉字视觉等高）


def _cache_path(ch: str) -> str:
    return os.path.join(_CACHE_DIR, '%s.json' % ch)


def load_medians(ch: str, timeout: float = 20.0) -> list[list[list[float]]] | None:
    """取某个字的笔画中线（0..1024 画布坐标，y 向下）。取不到返回 None。"""
    path = _cache_path(ch)
    if not os.path.isfile(path):
        bundled = os.path.join(_BUNDLED_CACHE, '%s.json' % ch)
        if os.path.isfile(bundled):
            path = bundled
    if os.path.isfile(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f).get('medians')
        except Exception:
            pass
    url = _CDN.format(ch=urllib.parse.quote(ch))
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        raw = urllib.request.urlopen(req, timeout=timeout).read()
        data = json.loads(raw)
    except Exception:
        return None
    os.makedirs(_CACHE_DIR, exist_ok=True)
    try:
        with open(path, 'wb') as f:
            f.write(raw)
    except Exception:
        pass
    return data.get('medians')


def medians_to_em(medians: Sequence[Sequence[Sequence[float]]]) -> list[list[list[float]]]:
    """画布坐标 -> em 坐标（x 向右、y 向上，基线在 0）。

    hanzi-writer-data 的中线是 **y 向上** 的 1024 画布（底部约 1024，基线约 124 处），
    所以要先用 (1024 - y) 翻过来再减基线偏移，直接用 (900 - y) 会把整字上下掰开。
    """
    out = []
    for stroke in medians:
        pts = [[x / 1024.0 - 0.07, (1024.0 - y) / 1024.0 - 0.88] for x, y in stroke]
        if len(pts) >= 2:
            out.append(pts)
    return out




# ---------------------------------------------------------------- 拉丁字母 / 数字

LATIN_DIR = os.path.join(_BASE, "assets", "latin")
LATIN_K = 1.1          # 单线字体 1000 单位 -> em
_LATIN_CACHE: dict[str, dict] = {}


def _parse_svg_font(path: str) -> dict:
    """解析 Hershey/EMS 单线字体 SVG：unicode -> {adv, strokes}（em 坐标，y 向上）。"""
    import re
    with io_open(path) as fh:
        src = fh.read()
    out = {}
    pat = re.compile(r'<glyph\s+unicode="([^"]*)"[^>]*?horiz-adv-x="([\d.]+)"(?:[^>]*?d="([^"]*)")?')
    for m in pat.finditer(src):
        uni, adv, d = m.group(1), float(m.group(2)), (m.group(3) or "")
        strokes, cur = [], None
        for seg in re.finditer(r'([ML])\s*(-?[\d.]+)\s+(-?[\d.]+)', d):
            px, py = float(seg.group(2)) * LATIN_K / 1000.0, -float(seg.group(3)) * LATIN_K / 1000.0
            if seg.group(1) == "M":
                cur = [[px, py]]
                strokes.append(cur)
            elif cur is not None:
                cur.append([px, py])
        strokes = [st for st in strokes if len(st) >= 1]
        if strokes:
            out[uni] = {"adv": adv / 1000.0 * LATIN_K, "strokes": strokes}
    return out


def io_open(path):
    import builtins
    return builtins.open(path, "r", encoding="utf-8")


def load_latin(font: str = "EMSTech") -> dict:
    if font not in _LATIN_CACHE:
        path = os.path.join(LATIN_DIR, font + ".svg")
        _LATIN_CACHE[font] = _parse_svg_font(path) if os.path.isfile(path) else {}
    return _LATIN_CACHE[font]


# ---------------------------------------------------------------- 补充符号（em，y 向上）

def _circle(cx, cy, r, n=12):
    import math as _m
    return [[cx + r * _m.cos(2 * _m.pi * i / n), cy + r * _m.sin(2 * _m.pi * i / n)] for i in range(n + 1)]


SYMBOLS = {
    "×": {"adv": 0.55, "strokes": [[[0.12, -0.42], [0.43, -0.10]], [[0.43, -0.42], [0.12, -0.10]]]},
    "·": {"adv": 0.28, "strokes": [[[0.13, -0.27], [0.16, -0.24], [0.13, -0.27]]]},
    "−": {"adv": 0.62, "strokes": [[[0.08, -0.27], [0.54, -0.27]]]},
    "±": {"adv": 0.60, "strokes": [[[0.08, -0.43], [0.52, -0.43]], [[0.30, -0.63], [0.30, -0.24]], [[0.10, -0.17], [0.50, -0.17]]]},
    "≈": {"adv": 0.62, "strokes": [[[0.08, -0.33], [0.18, -0.40], [0.30, -0.35], [0.42, -0.29], [0.54, -0.36]],
                                   [[0.08, -0.15], [0.18, -0.22], [0.30, -0.17], [0.42, -0.11], [0.54, -0.18]]]},
    "∞": {"adv": 0.78, "strokes": [[[0.38, -0.27], [0.28, -0.40], [0.14, -0.42], [0.06, -0.28], [0.14, -0.13],
                                     [0.28, -0.15], [0.38, -0.27], [0.48, -0.40], [0.62, -0.42], [0.70, -0.28],
                                     [0.62, -0.13], [0.48, -0.15], [0.38, -0.27]]]},
    "√": {"adv": 0.70, "strokes": [[[0.02, -0.38], [0.14, -0.44], [0.30, -0.02], [0.66, -0.95]]]},
    "′": {"adv": 0.20, "strokes": [[[0.14, -0.72], [0.07, -0.50]]]},
    "″": {"adv": 0.34, "strokes": [[[0.12, -0.72], [0.06, -0.50]], [[0.26, -0.72], [0.20, -0.50]]]},
    "°": {"adv": 0.40, "strokes": [_circle(0.20, -0.62, 0.085)]},
    "δ": {"adv": 0.52, "strokes": [[[0.30, -0.60], [0.22, -0.58], [0.17, -0.48], [0.18, -0.36], [0.24, -0.26],
                                     [0.33, -0.14], [0.35, -0.05], [0.28, 0.0], [0.16, -0.01], [0.07, -0.10],
                                     [0.07, -0.24], [0.15, -0.33], [0.26, -0.34]],
                                    [[0.17, -0.40], [0.10, -0.44]]]},
    "γ": {"adv": 0.50, "strokes": [[[0.05, -0.32], [0.12, -0.17], [0.20, -0.03], [0.29, -0.15], [0.36, -0.32]],
                                    [[0.36, -0.32], [0.34, 0.02], [0.28, 0.13], [0.19, 0.11]]]},
    "η": {"adv": 0.52, "strokes": [[[0.10, -0.34], [0.09, 0.03]],
                                    [[0.10, -0.22], [0.18, -0.32], [0.29, -0.31], [0.34, -0.18], [0.34, 0.03], [0.30, 0.14]]]},
    "Σ": {"adv": 0.66, "strokes": [[[0.60, -0.62], [0.07, -0.62], [0.40, -0.31], [0.07, 0.0], [0.60, 0.0]]]},
    "∑": {"adv": 0.66, "strokes": [[[0.60, -0.62], [0.07, -0.62], [0.40, -0.31], [0.07, 0.0], [0.60, 0.0]]]},
    "1": {"adv": 0.40, "strokes": [[[0.26, -0.66], [0.10, -0.56]], [[0.20, -0.62], [0.20, -0.04]]]},
    "…": {"adv": 0.66, "strokes": [_circle(0.14, -0.28, 0.032, 8), _circle(0.33, -0.28, 0.032, 8),
                                     _circle(0.52, -0.28, 0.032, 8)]},
    "→": {"adv": 0.64, "strokes": [[[0.06, -0.28], [0.54, -0.28]], [[0.42, -0.40], [0.56, -0.28], [0.42, -0.16]]]},
    "π": {"adv": 0.58, "strokes": [[[0.06, -0.40], [0.50, -0.40]], [[0.16, -0.40], [0.16, 0.0]],
                                     [[0.40, -0.40], [0.40, 0.0], [0.46, 0.02]]]},
    "θ": {"adv": 0.46, "strokes": [_circle(0.23, -0.24, 0.155, 12), [[0.135, -0.30], [0.325, -0.30]]]},
    "μ": {"adv": 0.56, "strokes": [[[0.12, -0.34], [0.12, 0.10]], [[0.12, -0.12], [0.22, -0.30], [0.38, -0.30]],
                                     [[0.46, -0.34], [0.44, 0.04], [0.50, 0.06]]]},
    "λ": {"adv": 0.54, "strokes": [[[0.34, 0.02], [0.14, -0.40]], [[0.30, -0.16], [0.10, -0.40]]]},
    "σ": {"adv": 0.56, "strokes": [_circle(0.26, -0.22, 0.16, 12), [[0.30, -0.38], [0.50, -0.34]]]},
    "ω": {"adv": 0.60, "strokes": [[[0.05, -0.36], [0.07, -0.10], [0.18, -0.02], [0.28, -0.14], [0.30, -0.36],
                                     [0.32, -0.14], [0.44, -0.02], [0.55, -0.10], [0.57, -0.36]]]},
    "ε": {"adv": 0.44, "strokes": [[[0.36, -0.36], [0.14, -0.34], [0.26, -0.20], [0.12, -0.08], [0.34, -0.02]]]},
    "ζ": {"adv": 0.44, "strokes": [[[0.36, -0.40], [0.16, -0.38], [0.30, -0.22], [0.14, -0.06], [0.30, 0.04],
                                     [0.20, 0.14]]]},
    "χ": {"adv": 0.52, "strokes": [[[0.08, -0.04], [0.44, -0.40]], [[0.44, -0.04], [0.30, -0.24], [0.20, -0.42],
                                     [0.10, 0.06]]]},
    "φ": {"adv": 0.56, "strokes": [_circle(0.28, -0.24, 0.17, 12), [[0.28, -0.02], [0.28, 0.10]]]},
    "ψ": {"adv": 0.58, "strokes": [[[0.10, -0.02], [0.10, -0.24], [0.20, -0.38], [0.30, -0.30], [0.30, 0.10]],
                                     [[0.30, -0.30], [0.40, -0.38], [0.50, -0.24], [0.50, -0.02]]]},
    "β": {"adv": 0.52, "strokes": [[[0.30, -0.02], [0.18, -0.20], [0.16, -0.34]],
                                     [[0.16, -0.02], [0.34, -0.10], [0.36, -0.26], [0.20, -0.36], [0.14, -0.30]]]},
    "ρ": {"adv": 0.50, "strokes": [[[0.14, -0.02], [0.12, -0.34], [0.22, -0.42], [0.38, -0.34], [0.38, -0.14],
                                     [0.20, -0.06]]]},
    "α": {"adv": 0.54, "strokes": [[[0.40, -0.10], [0.30, -0.34], [0.12, -0.30], [0.08, -0.12], [0.20, -0.02],
                                     [0.40, -0.10], [0.46, -0.30]]]},
    "Δ": {"adv": 0.60, "strokes": [[[0.30, 0.0], [0.06, -0.44], [0.54, -0.44], [0.30, 0.0]]]},
    "Ω": {"adv": 0.62, "strokes": [[[0.12, -0.02], [0.10, -0.22], [0.20, -0.40], [0.38, -0.38], [0.48, -0.20],
                                     [0.46, -0.02]], [[0.20, -0.02], [0.20, 0.02]], [[0.38, -0.02], [0.38, 0.02]]]},
    "∫": {"adv": 0.42, "strokes": [[[0.36, -0.74], [0.28, -0.68], [0.26, -0.52], [0.28, -0.18], [0.30, 0.12],
                                     [0.26, 0.25], [0.18, 0.27], [0.12, 0.21]]]},
    "∂": {"adv": 0.50, "strokes": [[[0.34, -0.52], [0.26, -0.60], [0.15, -0.55], [0.10, -0.38], [0.13, -0.16],
                                     [0.24, -0.01], [0.36, -0.06], [0.40, -0.22], [0.38, -0.40], [0.30, -0.50]]]},
}


# ---------------------------------------------------------------- 公式排版用的小工具

_adv_cache: dict = {}


def glyph_advance(ch: str, size_px: float):
    """某个字符的步进（px）；没有字形数据返回 None。"""
    key = ch
    if key in _adv_cache:
        adv_em = _adv_cache[key]
    else:
        adv_em = None
        if is_hanzi(ch):
            adv_em = HZ_ADV
        else:
            g = load_latin(LATIN_FONT).get(ch) or SYMBOLS.get(ch)
            if g:
                adv_em = g["adv"]
        _adv_cache[key] = adv_em
    return None if adv_em is None else adv_em * size_px


def blit(canvas: np.ndarray, alpha: np.ndarray, x: int, y: int) -> None:
    """把 alpha 贴到画布（取最大值），自动裁边。"""
    if alpha is None or alpha.size == 0:
        return
    H, W = canvas.shape
    h, w = alpha.shape
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + w), min(H, y + h)
    if x0 >= x1 or y0 >= y1:
        return
    sub = alpha[y0 - y:y1 - y, x0 - x:x1 - x]
    region = canvas[y0:y1, x0:x1]
    canvas[y0:y1, x0:x1] = np.maximum(region, sub)


def stroke_line(canvas: np.ndarray, pts, width: float, rng) -> None:
    """手画一条直线（带轻微抖动），用于分数线、根号横。"""
    pts = [[float(p[0]), float(p[1])] for p in pts]
    wob = rng.normal(0, width * 0.25, size=(len(pts), 2))
    pts = [[p[0] + w[0], p[1] + w[1]] for p, w in zip(pts, wob)]
    radii = [width * 0.5] * len(pts)
    stamp_stroke(canvas, pts, radii)


# ---------------------------------------------------------------- 手写参数

@dataclass
class Hand:
    """一个"手"的性格。数值都按 em 计，与 handnote 的参数同名。"""
    size: float = 0.035          # 整字大小抖动
    rot: float = 0.03            # 整字旋转抖动（弧度）
    slant: float = 0.06          # 倾斜
    slant_jit: float = 0.025
    base: float = 0.022          # 基线漂移
    dx: float = 0.012            # 横向漂移
    stroke_move: float = 0.011   # 单笔位移
    stroke_rot: float = 0.045    # 单笔旋转
    stroke_scale: float = 0.05   # 单笔缩放
    wobble: float = 0.0045       # 法向低频手抖
    trim_start: float = 0.025    # 起笔收一点（em）
    overshoot: float = 0.02      # 收笔冲出（em）
    adv_jit: float = 0.06        # 字距抖动
    squash: float = 1.0          # 汉字横向压扁
    warp: float = 0.028          # 字内低频形变
    scale: float = 1.0           # 整字缩放（<1 更小）


HANDS = {
    # 名字: (Hand 参数, 笔宽 em, 字宽比例)  —— 三种一起变，风格才拉得开
    "玲珑":   (dict(size=0.012, rot=0.012, slant=0.055, slant_jit=0.012, base=0.014, dx=0.008,
                   stroke_move=0.006, stroke_rot=0.022, stroke_scale=0.028, wobble=0.0035,
                   adv_jit=0.030, warp=0.016, squash=0.94, scale=0.90), 0.030, 0.94),
    "工整":   (dict(size=0.008, rot=0.008, slant=0.015, slant_jit=0.008, base=0.008, dx=0.006,
                   stroke_move=0.004, stroke_rot=0.015, stroke_scale=0.020, wobble=0.002,
                   adv_jit=0.020, warp=0.010), 0.038, 1.00),
    "自然":   (dict(size=0.050, rot=0.045, slant=0.090, slant_jit=0.030, base=0.032, dx=0.022,
                   stroke_move=0.016, stroke_rot=0.055, stroke_scale=0.055, wobble=0.006,
                   adv_jit=0.090, warp=0.036), 0.046, 0.99),
    "标准":   (dict(), 0.045, 1.00),
    "行书":   (dict(size=0.030, rot=0.030, slant=0.150, slant_jit=0.035, base=0.028, dx=0.018,
                   stroke_move=0.014, stroke_rot=0.050, stroke_scale=0.050, adv_jit=0.060,
                   warp=0.026), 0.042, 0.98),
    "松散":   (dict(size=0.045, rot=0.045, slant=0.070, base=0.040, dx=0.025,
                   stroke_move=0.018, adv_jit=0.140, warp=0.034), 0.050, 1.00),
    "潦草":   (dict(size=0.065, rot=0.080, slant=0.110, slant_jit=0.045, base=0.055, dx=0.028,
                   stroke_move=0.024, stroke_rot=0.085, stroke_scale=0.075, wobble=0.008,
                   adv_jit=0.150, warp=0.055), 0.058, 1.00),
    "瘦长":   (dict(size=0.018, rot=0.020, slant=0.060, adv_jit=0.045, squash=1.16, warp=0.020), 0.038, 1.16),
    "扁圆":   (dict(size=0.018, rot=0.020, slant=0.045, adv_jit=0.045, squash=0.84, warp=0.022), 0.058, 0.84),
}


def hand_preset(name: str = "标准"):
    """按名字取一种手，返回 (Hand, 笔宽 em)。未知名字回退到标准。"""
    kw, pen_w, _ = HANDS.get(name) or HANDS["标准"]
    return Hand(**kw), pen_w


@dataclass
class Pen:
    """笔的属性：笔宽、收锋。"""
    width: float = 0.055         # 笔宽（em）
    taper_start: float = 0.9     # 起笔收锋比例
    taper_end: float = 1.1       # 收笔出锋比例
    min_scale: float = 0.55      # 笔画最细处的比例


# ---------------------------------------------------------------- 数学工具

def _catmull(pts: Sequence[Sequence[float]], step: float = 0.012) -> list[list[float]]:
    """Catmull-Rom 重采样（和 handnote 的实现一致）。"""
    if len(pts) < 2:
        return [list(p) for p in pts]
    P = [pts[0]] + list(pts) + [pts[-1]]
    out = []
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        seg = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        n = max(2, int(math.ceil(seg / step)))
        for j in range(n):
            t = j / n
            t2, t3 = t * t, t * t * t
            pt = []
            for k in (0, 1):
                pt.append(0.5 * (2 * p1[k] + (-p0[k] + p2[k]) * t
                                 + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2
                                 + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t3))
            out.append(pt)
    out.append(list(pts[-1]))
    return out


def _centroid(pts: Sequence[Sequence[float]]) -> tuple[float, float]:
    n = len(pts)
    return (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n)


def _smooth_noise(rng: np.random.Generator, n: int, terms: int = 3) -> np.ndarray:
    """低频噪声：几个随机正弦叠加，值域约 [-1, 1]。"""
    t = np.linspace(0.0, 1.0, max(2, n))
    out = np.zeros_like(t)
    for _ in range(terms):
        f = rng.uniform(1.0, 3.0)
        p = rng.uniform(0, 2 * math.pi)
        out += np.sin(f * 2 * math.pi * t + p) / terms
    return out


# ---------------------------------------------------------------- 单字

def write_glyph(em_strokes: Sequence[Sequence[Sequence[float]]],
                rng: np.random.Generator, hand: Hand) -> list[list[list[float]]]:
    """一次"书写"：返回抖动后的笔画折线（em 坐标）。"""
    all_pts = [p for st in em_strokes for p in st]
    xs = [p[0] for p in all_pts]
    ys = [p[1] for p in all_pts]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2

    s = (1 + rng.normal() * hand.size) * hand.squash
    rot = rng.normal() * hand.rot
    sl = hand.slant + rng.normal() * hand.slant_jit
    dy = rng.normal() * hand.base
    dx = rng.normal() * hand.dx
    cr, sr = math.cos(rot), math.sin(rot)

    # 字内低频形变场（两个字方向的正弦）
    w1 = (rng.normal(), rng.normal(), rng.uniform(0, 6.3), rng.uniform(0, 6.3), rng.uniform(2.2, 3.8))
    w2 = (rng.normal(), rng.normal(), rng.uniform(0, 6.3), rng.uniform(0, 6.3), rng.uniform(2.2, 3.8))

    def warp(x, y, i):
        wk = w1 if i == 0 else w2
        return hand.warp * (wk[0] * math.sin(wk[4] * x + wk[2]) * 0.6
                            + wk[1] * math.sin(wk[4] * y + wk[3]) * 0.6)

    out = []
    for st in em_strokes:
        c = _centroid(st)
        a = rng.normal() * hand.stroke_rot
        k = 1 + rng.normal() * hand.stroke_scale
        mx = rng.normal() * hand.stroke_move
        my = rng.normal() * hand.stroke_move
        ca, sa = math.cos(a), math.sin(a)
        pts = []
        for x, y in st:
            ux, uy = (x - c[0]) * k, (y - c[1]) * k
            pts.append([c[0] + ux * ca - uy * sa + mx, c[1] + ux * sa + uy * ca + my])
        pts = _catmull(pts, 0.012)

        # 起笔收一点（按长度剪，不按点数）
        n = len(pts)
        if n > 4:
            max_cut = rng.random() * hand.trim_start * 0.5
            acc, cut = 0.0, 0
            while cut < n - 3:
                d = math.hypot(pts[cut + 1][0] - pts[cut][0], pts[cut + 1][1] - pts[cut][1])
                if acc + d >= max_cut:
                    break
                acc += d
                cut += 1
            pts = pts[cut:]
            if len(pts) >= 2:
                pa, pb = pts[-2], pts[-1]
                L = math.hypot(pb[0] - pa[0], pb[1] - pa[1]) or 1.0
                ex = rng.random() * hand.overshoot
                pts.append([pb[0] + (pb[0] - pa[0]) / L * ex, pb[1] + (pb[1] - pa[1]) / L * ex])

        # 沿法向的低频手抖
        if len(pts) >= 3:
            w = _smooth_noise(rng, len(pts))
            newp = []
            for i, p in enumerate(pts):
                q = pts[min(i + 1, len(pts) - 1)]
                o = pts[max(i - 1, 0)]
                tx, ty = q[0] - o[0], q[1] - o[1]
                L = math.hypot(tx, ty) or 1.0
                off = w[i] * hand.wobble
                newp.append([p[0] - ty / L * off, p[1] + tx / L * off])
            pts = newp

        # 整字形变 + 缩放 + 旋转 + 斜体 + 基线漂移
        final = []
        for x0, y0 in pts:
            x = x0 + warp(x0, y0, 0)
            y = y0 + warp(x0, y0, 1)
            ux, uy = (x - cx) * s, (y - cy) * s
            ux, uy = ux * cr - uy * sr, ux * sr + uy * cr
            ux -= uy * sl
            final.append([cx + ux + dx, cy + uy + dy])
        if len(final) >= 2:
            out.append(final)
    return out


# ---------------------------------------------------------------- 笔

def pen_polygon(pts: Sequence[Sequence[float]], width: float, pen: Pen,
                rng: np.random.Generator) -> np.ndarray | None:
    """中线 -> 墨迹轮廓多边形（模拟笔压：两头细、中间粗）。"""
    n = len(pts)
    if n < 2:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    ext = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
    if ext < width * 2.2:          # 点：句号、撇点
        cx, cy = pts[n // 2]
        r = width * 0.5
        ang = np.linspace(0, 2 * math.pi, 16)
        return np.array([[cx + r * math.cos(a), cy + r * math.sin(a)] for a in ang], np.float32)

    # 每点的半径：两头收、中间满
    radii = []
    for i in range(n):
        t = i / (n - 1)
        taper = min(1.0, 0.55 + t * 3.0) * (1.0 - max(0.0, (t - 0.82)) * pen.taper_end)
        r = width * 0.5 * max(pen.min_scale, taper)
        r *= 0.94 + rng.random() * 0.12
        radii.append(r)

    left, right = [], []
    for i in range(n):
        if i == 0:
            tx, ty = pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]
        elif i == n - 1:
            tx, ty = pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1]
        else:
            tx, ty = pts[i + 1][0] - pts[i - 1][0], pts[i + 1][1] - pts[i - 1][1]
        L = math.hypot(tx, ty) or 1.0
        nx, ny = -ty / L, tx / L
        left.append([pts[i][0] + nx * radii[i], pts[i][1] + ny * radii[i]])
        right.append([pts[i][0] - nx * radii[i], pts[i][1] - ny * radii[i]])

    # 两端加圆头
    def cap(center, r, a0, a1):
        return [[center[0] + r * math.cos(a), center[1] + r * math.sin(a)]
                for a in np.linspace(a0, a1, 8)]

    end_r = radii[-1]
    ang_end = math.atan2(pts[-1][1] - pts[-2][1], pts[-1][0] - pts[-2][0])
    end_cap = cap(pts[-1], end_r, ang_end - math.pi / 2, ang_end + math.pi / 2)
    start_r = radii[0]
    ang_start = math.atan2(pts[0][1] - pts[1][1], pts[0][0] - pts[1][0])
    start_cap = cap(pts[0], start_r, ang_start - math.pi / 2, ang_start + math.pi / 2)

    poly = left + end_cap + list(reversed(right)) + start_cap
    return np.array(poly, np.float32)


# ---------------------------------------------------------------- 成图

def stroke_radii(n: int, width: float, pen: Pen, rng: np.random.Generator) -> list[float]:
    """沿笔画的半径序列：模拟真人下笔的"压力曲线"。

    起笔轻 -> 行笔重 -> 收笔出锋，整笔再叠一点低频起伏。
    这样笔画中间粗、两头细，才不像马克笔画出来的等宽线。
    """
    if n <= 1:
        return [width * 0.5]

    t = np.linspace(0.0, 1.0, n)
    # 压力：两端轻、中间重（sin 曲线，0.45 起，1.15 峰）
    press = 0.45 + 0.70 * np.sin(np.pi * t) ** 0.65
    # 入笔要快（前 12% 就满），收笔拉长出锋（最后 18%）
    head = np.clip(0.55 + t * 5.5, 0.0, 1.0)
    tail = np.clip(1.0 - np.maximum(0.0, t - 0.82) * 3.4, 0.10, 1.0)
    # 整笔的低频起伏 + 每一笔整体粗细略有不同
    wave = 1.0 + 0.05 * np.sin(t * rng.uniform(0.8, 1.6) * 6.283 + rng.uniform(0.0, 6.283))
    stroke_w = width * rng.uniform(0.93, 1.07)

    radius = stroke_w * 0.5 * press * head * tail * wave
    return [float(r) for r in radius]


def stamp_stroke(canvas: np.ndarray, pts_px: Sequence[Sequence[float]],
                 radii_px: Sequence[float]) -> None:
    """沿中线押笔：相邻点之间按半径插值画圆，得到平滑的粗细变化和圆头。"""
    import cv2
    n = len(pts_px)
    for i in range(n - 1):
        x0, y0 = pts_px[i]
        x1, y1 = pts_px[i + 1]
        r0, r1 = radii_px[i], radii_px[i + 1]
        d = math.hypot(x1 - x0, y1 - y0)
        steps = max(1, int(d / max(0.8, min(r0, r1) * 0.45)))
        for j in range(steps + 1):
            t = j / steps
            cv2.circle(canvas, (int(x0 + (x1 - x0) * t), int(y0 + (y1 - y0) * t)),
                       max(2, int(round(r0 + (r1 - r0) * t))), 1.0, -1, lineType=cv2.LINE_AA)


def _variant_hand(hand, rng):
    """按 VARIANT 强度，给这次出现的字换一档抖动参数（只动 Hand 里有的字段）。"""
    if VARIANT <= 0:
        return hand
    import dataclasses
    k = rng.uniform(0.65, 1.40) * VARIANT
    return dataclasses.replace(
        hand,
        size=hand.size * k,
        rot=hand.rot * k,
        slant=hand.slant * k,
        base=hand.base * k,
        dx=hand.dx * k,
        stroke_move=hand.stroke_move * k,
        stroke_rot=hand.stroke_rot * k,
        stroke_scale=hand.stroke_scale * k,
        wobble=hand.wobble * min(2.0, k),
        adv_jit=hand.adv_jit * k,
        warp=hand.warp * k,
        scale=hand.scale * rng.uniform(0.96, 1.04),
    )


def render_char(ch: str, size_px: float, origin_xy: tuple[float, float],
                rng: np.random.Generator, hand: Hand, pen: Pen,
                ss: int = 3) -> tuple[np.ndarray, float] | None:
    """把一个字画到 alpha 图里。返回 (alpha, 步进像素)；取不到笔画数据返回 None。"""
    hand = _variant_hand(hand, rng)
    em = None
    adv_em = None
    if is_hanzi(ch):
        medians = load_medians(ch)
        if medians:
            em = medians_to_em(medians)
        adv_em = HZ_ADV
    if em is None:
        glyph = SYMBOLS.get(ch) or load_latin(LATIN_FONT).get(ch)
        if glyph:
            size_px = size_px * LATIN_SCALE
        if glyph:
            em = [[[p[0], p[1]] for p in st] for st in glyph["strokes"] if len(st) >= 1]
            adv_em = glyph["adv"]
    if not em:
        return None
    strokes = write_glyph(em, rng, hand)
    if not strokes:
        return None

    size_px = size_px * hand.scale
    S = size_px * ss
    width = pen.width  # em

    allp = [p for st in strokes for p in st]
    xs = [p[0] for p in allp]
    ys = [p[1] for p in allp]
    margin = pen.width * 2.0
    x0, x1 = min(xs) - margin, max(xs) + margin
    y0, y1 = min(ys) - margin, max(ys) + margin
    W = max(2, int(math.ceil((x1 - x0) * S)))
    H = max(2, int(math.ceil((y1 - y0) * S)))
    canvas = np.zeros((H, W), np.float32)

    for st in strokes:
        px = [((p[0] - x0) * S, (p[1] - y0) * S) for p in st]   # y 翻转：em 向上，图像向下
        radii = stroke_radii(len(px), width * S, pen, rng)
        stamp_stroke(canvas, px, radii)

    import cv2
    small = cv2.resize(canvas, (max(2, W // ss), max(2, H // ss)), interpolation=cv2.INTER_AREA)
    return np.clip(small, 0, 1), (adv_em or HZ_ADV) * size_px


def cv2fill(canvas: np.ndarray, pts: np.ndarray) -> None:
    import cv2
    cv2.fillPoly(canvas, [pts], 1.0, lineType=cv2.LINE_AA)
