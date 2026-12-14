# -*- coding: utf-8 -*-
"""手写公式排版器。

为什么不用 mathtext 直接出图：**根号、分数线、大括号是印刷体几何形状**
（直斜线 + 等宽细横线，线宽只有字母笔画的一半），一眼就假。
这里把结构拆出来自己画 —— 根号一笔连写（小钩→斜下→斜上→横线略上扬且末端略超出）、
分数线略带弧度且两端不等长、大括号随手一画，线宽和字母笔画一致。
字符使用 mathtext + 手写字体，绘制时按墨迹片段生成轻微结构变化。

支持：\\frac{}{}  \\sqrt{}  _  ^  \\sum/\\lim/\\prod 上下限  \\left( \\right)
      \\quad  \\mathrm{}  常用符号（\\Phi \\rho \\lambda \\varepsilon \\to \\infty
      \\times \\approx \\leq \\geq \\sim \\cdot \\{ \\} 等）
"""
import io
import math
import random
import re
from contextvars import ContextVar

import cv2
import numpy as np
from PIL import Image

import hw_engine as he

DPI = 160
SS = 3                      # 笔刷超采样
LW_K = 0.215                # 线宽 = size * LW_K（size=21 -> 4.5px，和字母竖笔 5px 接近）

_PARSER = None
_ATOM_CACHE = {}
_FORMULA_FONT = ContextVar('_FORMULA_FONT', default=None)


def _font_atom(text, size):
    """Typeset simple math with the selected writer's actual glyphs.

    Font baseline metrics keep descenders and small subscripts attached.
    Missing mathematical glyphs use the existing handwriting fonts, never a
    silent blank square. Returns None if mathtext must handle the fragment.
    """
    selected = _FORMULA_FONT.get()
    if selected is None:
        return None
    px = size * DPI / 72.0
    boxes = []
    for ch in text:
        if ch.isspace():
            boxes.append(_space(px * 0.18))
            continue
        path = next((p for p in (selected, he.FONT_CJK, he.FONT_MATH)
                     if he._cmap(p) is None or ord(ch) in he._cmap(p)), None)
        if path is None:
            return None
        font = he._font(px, path)
        # Handwriting fonts reserve very different em-box margins. Match ink
        # heights rather than assuming equal point sizes look equally large.
        reference, target = ('x', 0.64) if ch.isascii() and ch.islower() else ('H', 0.74)
        if ch.isdigit():
            reference, target = '0', 0.68
        elif ch in '∑∏∫':
            reference, target = ch, 0.95
        elif he._is_han(ch):
            reference, target = '国', 0.90
        elif not ch.isascii():
            reference, target = 'θ', 0.70
        _, ref_top, _, ref_bottom = font.getbbox(reference, anchor='ls')
        scale = min(1.7, max(0.8, px * target / max(1, ref_bottom-ref_top)))
        glyph_px = px * scale
        a = he.char_alpha(ch, glyph_px, random.Random(1), path=path, jitter=False)
        font = he._font(glyph_px, path)
        left, top, right, bottom = font.getbbox(ch, anchor='ls')
        # char_alpha crops the ink with a two-pixel antialiasing border.
        asc = max(0.0, -top + 2)
        desc = max(0.0, a.shape[0] - asc)
        boxes.append(Box(a.shape[1], asc, desc,
                         lambda x, y, a=a, asc=asc: _blit_atom(a, x, y-asc)))
    return _hbox(boxes, size, gap=px * 0.035)


def _parser():
    global _PARSER
    if _PARSER is None:
        he._init_mathtext()
        from matplotlib.mathtext import MathTextParser
        _PARSER = MathTextParser('path')
    return _PARSER


# ----------------------------- 画布 -----------------------------
class _Cv:
    def __init__(self, w, h):
        self.w, self.h = int(w), int(h)
        self.u8 = np.zeros((self.h * SS, self.w * SS), np.uint8)

    def result(self):
        a = cv2.resize(self.u8, (self.w, self.h), interpolation=cv2.INTER_AREA)
        return a.astype(np.float32) / 255.0


_CV = [None]


def _blit(a, x, y):
    """把一张 alpha 贴到当前画布（取最大值，不叠加变黑）。"""
    cv = _CV[0]
    px, py = int(round(x)), int(round(y))
    h, w = a.shape
    x0, y0 = max(0, px), max(0, py)
    x1, y1 = min(cv.w, px + w), min(cv.h, py + h)
    if x1 <= x0 or y1 <= y0:
        return
    sub = (a[y0 - py:y1 - py, x0 - px:x1 - px] * 255).astype(np.uint8)
    reg = cv.u8[y0 * SS:y1 * SS, x0 * SS:x1 * SS]
    big = cv2.resize(sub, ((x1 - x0) * SS, (y1 - y0) * SS),
                     interpolation=cv2.INTER_LINEAR)
    np.maximum(reg, big, out=reg)


# Cached boxes retain only the source mask and metrics, never a randomized mask.
# The active RNG belongs to one render; each drawing occurrence samples anew.
_DRAW_VARIATION = ContextVar('_DRAW_VARIATION', default=None)


def _vary_atom_mask(a, rng):
    """Vary separated ink spans without changing layout or baseline.

    Connected/touching glyphs remain together. Narrow marks vary in pressure.
    No stroke extraction, rotation, or changes to the mathematical tokens.
    """
    if rng is None:
        return a
    out = a.copy()
    occupied = np.any(a > 0.03, axis=0)
    edges = np.flatnonzero(np.diff(np.r_[False, occupied, False]))
    for left, right in zip(edges[::2], edges[1::2]):
        tile = a[:, left:right]
        rows = np.flatnonzero(np.any(tile > 0.03, axis=1))
        if not len(rows):
            continue
        top, bottom = int(rows[0]), int(rows[-1]) + 1
        glyph = tile[top:bottom]
        if min(glyph.shape) < 8:
            out[top:bottom, left:right] = he._natural_mark_alpha(glyph, rng)
        else:
            # Math anchors stay fixed; use less variation than body text.
            out[top:bottom, left:right] = he._natural_han_alpha(glyph, rng, strength=0.55)
    return out


def _blit_atom(a, x, y):
    rng = _DRAW_VARIATION.get()
    _blit(_vary_atom_mask(a, rng), x, y)


def _poly(pts, w, rng, profile=None, strength=0.10):
    """沿路径 stamping 变宽圆点画一笔（无接缝、线宽连续变化）。
    profile: 归一化弧长 -> 线宽倍率（None 则用默认压力曲线）。"""
    cv = _CV[0]
    p = np.asarray(pts, np.float32)
    if len(p) < 2:
        return
    seg = np.hypot(*(p[1:] - p[:-1]).T)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    L = float(cum[-1])
    if L < 1e-3:
        return
    n = max(2, int(L * SS * 1.6))
    t = np.linspace(0, L, n)
    xs = np.interp(t, cum, p[:, 0])
    ys = np.interp(t, cum, p[:, 1])
    u = t / L
    if profile is None:
        k = max(2, int(L / 26) + 1)
        kx = np.linspace(0, 1, k)
        wv = 1 + np.interp(u, kx, [rng.gauss(0, strength) for _ in range(k)])
    else:
        wv = profile(u)
    wv = np.clip(wv, 0.55, 1.45)
    rad = np.maximum(0.6, w * wv * SS / 2.0)
    for i in range(n):
        cv2.circle(cv.u8, (int(round(xs[i] * SS)), int(round(ys[i] * SS))),
                   int(round(rad[i])), 255, -1, cv2.LINE_AA)


def _spline(p, n=14):
    """Catmull-Rom 样条。"""
    p = np.asarray(p, np.float32)
    if len(p) < 3:
        return p
    out = []
    P = np.vstack([p[0], p, p[-1]])
    for i in range(len(p) - 1):
        p0, p1, p2, p3 = P[i], P[i + 1], P[i + 2], P[i + 3]
        for t in np.linspace(0, 1, n, endpoint=False):
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t
                              + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                              + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    out.append(p[-1])
    return np.array(out, np.float32)


# ----------------------------- Box 模型 -----------------------------
class Box:
    __slots__ = ('w', 'asc', 'desc', 'draw')

    def __init__(self, w, asc, desc, draw):
        self.w, self.asc, self.desc, self.draw = w, asc, desc, draw

    def __repr__(self):
        return f'Box(w={self.w:.0f},asc={self.asc:.0f},desc={self.desc:.0f})'


# HWKalam 缺希腊字母/大算子，mathtext 会悄悄回退到 Computer Modern 印刷衬线体
# （Cmr10 / Cmmi10 / Cmsy10）—— 印刷体混进手写笔记，一眼就假。
# 这些字形新叶念体都有，直接用它渲染，和正文同一套笔形。
_GREEK = {
    r'\Phi': 'Φ', r'\Psi': 'Ψ', r'\Omega': 'Ω', r'\Sigma': 'Σ', r'\Delta': 'Δ',
    r'\Pi': 'Π', r'\Lambda': 'Λ', r'\Theta': 'Θ', r'\Gamma': 'Γ',
    r'\alpha': 'α', r'\beta': 'β', r'\gamma': 'γ', r'\delta': 'δ',
    r'\varepsilon': 'ε', r'\epsilon': 'ε', r'\zeta': 'ζ', r'\eta': 'η',
    r'\theta': 'θ', r'\iota': 'ι', r'\kappa': 'κ', r'\lambda': 'λ',
    r'\mu': 'μ', r'\nu': 'ν', r'\xi': 'ξ', r'\pi': 'π', r'\rho': 'ρ',
    r'\sigma': 'σ', r'\tau': 'τ', r'\upsilon': 'υ', r'\varphi': 'φ',
    r'\phi': 'φ', r'\chi': 'χ', r'\psi': 'ψ', r'\omega': 'ω',
    r'\to': '→', r'\leftarrow': '←', r'\Rightarrow': '⇒', r'\in': '∈',
}


def _cjk_atom(frag, size):
    """希腊字母/箭头 -> 用新叶念体字形（和正文同一套笔形），避免回退到印刷体。"""
    ch = _GREEK.get(frag.strip(), frag.strip())
    px = size * DPI / 72.0                      # mathtext 字号 pt -> 像素
    # The selected font's Greek glyph may be a formal upright symbol even when
    # its Han glyphs look handwritten. Keep the proven writer glyph here.
    # Greek ink needs the same visual x-height as adjacent handwritten digits.
    glyph_px = px * (1.28 if ch in 'θφϕαβγδπσμω' else 1.0)
    a = he.char_alpha(ch, glyph_px, random.Random(1), jitter=False)
    # 新叶念体的大写希腊字母/求和号偏宽，和 Kalam 数字放一起会顶到旁边 -> 横向收窄
    if ch in 'ΦΨΩΣΔΠΛΘΓ':
        a = cv2.resize(a, (max(2, int(a.shape[1] * 0.80)),
                           max(2, int(a.shape[0] * 0.92))),
                       interpolation=cv2.INTER_AREA)
    h, w = a.shape
    # 新叶念体按基线排：墨迹底在基线下 0.18*字号
    desc = px * 0.18
    asc = max(0.0, h - desc)
    return Box(w, asc, desc, lambda x, y, a=a, asc=asc: _blit_atom(a, x, y - asc))


def _strip_garbage(body):
    """把复制粘贴带进来的乱码/缺字字符从公式里剔掉（连续一串压成一个空格）。

    这一步必须在 mathtext 之前做：mathtext 遇到字体里没有的 Unicode 字符会画一个
    带斜线的 dummy 方框，正是用户看到的「汉字变成奇怪符号」。
    判定与 GUI 预检、draw_line 完全共用 he.is_bad_char()，保证提示与实际一致。
    """
    out, in_bad = [], False
    for ch in body:
        if he.is_bad_char(ch):
            if not in_bad:
                out.append(' ')
                in_bad = True
        else:
            out.append(ch)
            in_bad = False
    return ''.join(out)


def _atom_plain(frag, size):
    """mathtext 解析失败时的兜底：逐字符用 CJK 字体直出。

    复制粘贴常带进 \\^{} \\{^ 之类断裂残骸，mathtext 会抛 ParseFatalException
    让整张图渲染失败。这里退化为逐字符渲染，保证「能写出来」优先于「结构完美」。
    """
    key = ('plain', _FORMULA_FONT.get(), frag, round(size, 2))
    if key in _ATOM_CACHE:
        return _ATOM_CACHE[key]
    import re as _re
    px = size * DPI / 72.0
    # 兜底只画"看得见的字"：去掉 LaTeX 命令名、花括号等控制符，
    # 绝不把 \\stackrel / \\to 之类源码字母写到图片上
    visible = _re.sub(r'\\[a-zA-Z]+', '', frag)
    visible = visible.replace('\\', '').replace('{', '').replace('}', '')
    visible = visible.replace('$', '').replace('&', '')
    hand = _font_atom(visible, size)
    if hand is not None:
        _ATOM_CACHE[key] = hand
        return hand
    boxes = []
    for ch in visible:
        if ch in ' \t\n':
            boxes.append(_space(size * 0.25))
            continue
        if he.is_bad_char(ch):       # 兜底层同样不画乱码/缺字方框
            boxes.append(_space(size * 0.25))
            continue
        try:
            a = he.char_alpha(ch, px, random.Random(1), jitter=False)
        except Exception:
            continue
        h, w = a.shape
        desc = px * 0.18
        asc = max(0.0, h - desc)
        boxes.append(Box(w, asc, desc,
                         lambda x, y, a=a, asc=asc: _blit_atom(a, x, y - asc)))
    b = _hbox(boxes, size, random.Random(1)) if boxes else _space(size * 0.3)
    _ATOM_CACHE[key] = b
    return b


# 中文/全角标点：mathtext 的 rm 字体没有这些字形，会画成带斜线的 dummy 方框
# （用户看到的「汉字变成很诡异的符号」）。遇到就改用手写中文字体逐字符直出。
_CJK_ANY = re.compile(r'[\u2e80-\u9fff\u3000-\u303f\uff00-\uffef]')


def _atom(frag, size):
    """一段不含结构的字符 -> Box（用 mathtext + 手写英文字体）。"""
    key = (_FORMULA_FONT.get(), frag, round(size, 2))
    if key in _ATOM_CACHE:
        return _ATOM_CACHE[key]
    hand_text = {'\\sum': '∑', '\\prod': '∏', '\\int': '∫',
                 '\\infty': '∞', '\\sin': 'sin', '\\cos': 'cos',
                 '\\tan': 'tan', '\\log': 'log', '\\ln': 'ln'}.get(frag.strip())
    if hand_text is None and re.fullmatch(r'[A-Za-z0-9.,:;()\[\]|]+', frag):
        hand_text = frag
    roman = re.fullmatch(r'\\mathrm\{([A-Za-z0-9 ]+)\}', frag.strip())
    if roman:
        hand_text = roman.group(1)
    if hand_text is not None:
        hand = _font_atom(hand_text, size)
        if hand is not None:
            _ATOM_CACHE[key] = hand
            return hand
    if frag.strip() in _GREEK or frag.strip() in _GREEK.values():
        b = _cjk_atom(frag, size)
        _ATOM_CACHE[key] = b
        return b
    if _CJK_ANY.search(frag):
        # 含中文/全角字符的片段不能交给 mathtext，逐字符用中文字体写
        return _atom_plain(frag, size)
    from matplotlib.font_manager import FontProperties
    from matplotlib import figure
    tex = '$' + frag + '$'
    pr = FontProperties(size=size)
    try:
        w, h, d, _, _ = _parser().parse(tex, dpi=72, prop=pr)
    except Exception:
        # 断裂/残缺 LaTeX：退化为逐字符直出，不再让整张图崩掉
        return _atom_plain(frag, size)
    if h <= 0 or w <= 0:
        b = Box(size * 0.3, size * 0.1, size * 0.1, lambda x, y: None)
        _ATOM_CACHE[key] = b
        return b
    fig = figure.Figure(figsize=(w / 72.0, h / 72.0))
    fig.text(0, d / h, tex, fontproperties=pr, color=(0.09, 0.09, 0.10))
    buf = io.BytesIO()
    fig.savefig(buf, dpi=DPI, format='png')
    buf.seek(0)
    arr = np.array(Image.open(buf).convert('L'), dtype=np.float32)
    a = np.clip((255.0 - arr) / (255.0 - 23.0), 0, 1)
    base = (h - d) * DPI / 72.0            # 基线距顶
    # 裁掉左右/上下全空行列，baseline 同步平移
    m = a > 0.10
    if m.any():
        ys = np.nonzero(m.any(1))[0]
        xs = np.nonzero(m.any(0))[0]
        a = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        base = base - float(ys.min())
    hh, ww = a.shape
    asc = max(0.0, base)
    desc = max(0.0, hh - base)
    b = Box(ww, asc, desc, lambda x, y, a=a, asc=asc: _blit_atom(a, x, y - asc))
    _ATOM_CACHE[key] = b
    return b


def _space(w):
    return Box(w, 0, 0, lambda x, y: None)


def _pen_symbol(symbol, size, rng):
    """Draw common operators as a few confident pen movements.

    Small endpoint and lean differences replace pixel-scale displacement.
    Geometry and symbol identity stay fixed; this is not font substitution.
    """
    scale = size * DPI / 72
    width, height = scale * 0.64, scale * 0.44
    lean = rng.uniform(-0.035, 0.035)
    rise = rng.uniform(-0.025, 0.025)
    def draw(x, y):
        def stroke(points):
            points = np.asarray(points, np.float32)
            u, v = points[:, 0], points[:, 1]
            pts = np.stack([x + (u + lean*v)*width,
                            y - scale*0.28 + (v + rise*u)*height], axis=1)
            _poly(pts, scale*0.065, rng,
                  profile=lambda t: 0.86 + 0.14*np.sin(np.pi*t))
        if symbol in ('=', r'\approx', r'\leq', r'\geq'):
            if symbol == r'\approx':
                t = np.linspace(0, 1, 24)
                for level in (-0.27, 0.27):
                    stroke(np.stack([t, level + 0.12*np.sin(t*np.pi*2)], 1))
            elif symbol == '=':
                stroke([(0,-0.27),(1,-0.27)])
                stroke([(0,0.27),(1,0.27)])
            else:
                path = [(1,-0.55),(0,-0.05),(1,0.4)]
                if symbol == r'\geq':
                    path = [(1-u,v) for u,v in path]
                stroke(path)
                stroke([(0,0.72),(1,0.72)])
        elif symbol in ('+', '-', r'\times'):
            if symbol == r'\times':
                stroke([(0,-0.5),(1,0.5)])
                stroke([(0,0.5),(1,-0.5)])
            else:
                stroke([(0,0),(1,0)])
                if symbol == '+':
                    stroke([(0.5,-0.65),(0.5,0.65)])
        elif symbol == r'\to':
            stroke([(0,0),(1,0)])
            stroke([(0.68,-0.4),(1,0),(0.68,0.4)])
    return Box(width + scale*0.12, scale*0.65, scale*0.12, draw)


def _hbox(items, size, rng=None, gap=None):
    """横向拼接，基线对齐。items: [(Box, sub, sup)] 或 Box"""
    if gap is None:
        gap = size * 0.12
    boxes = []
    for it in items:
        if isinstance(it, (tuple, list)):
            b, sub, sup = it[0], it[1], it[2]
        else:
            b, sub, sup = it, None, None
        boxes.append((b, sub, sup))
    w = 0.0
    asc = 0.0
    desc = 0.0
    for i, (b, sub, sup) in enumerate(boxes):
        if i:
            w += gap
        # 下标/上标会超出本体宽度，必须计入，否则会和下一个符号挤在一起
        ext = b.w
        if sub:
            ext = max(ext, b.w + sub.w - size * 0.04)
            desc = max(desc, b.desc + size * 0.16 + sub.desc)
        if sup:
            ext = max(ext, b.w + sup.w - size * 0.04)
            asc = max(asc, b.asc * 0.62 + sup.asc + size * 0.06)
        w += ext
        asc = max(asc, b.asc)
        desc = max(desc, b.desc)
    w += size * 0.04

    def draw(x, y, boxes=boxes):
        cx = x
        for i, (b, sub, sup) in enumerate(boxes):
            if i:
                cx += gap
            b.draw(cx, y)
            if sup:
                sup.draw(cx + b.w - size * 0.03, y - b.asc * 0.62 - size * 0.06)
            if sub:
                sub.draw(cx + b.w - size * 0.02, y + b.desc + size * 0.16)
            ext = b.w
            if sub:
                ext = max(ext, b.w + sub.w - size * 0.04)
            if sup:
                ext = max(ext, b.w + sup.w - size * 0.04)
            cx += ext
    return Box(w, asc, desc, draw)


# ----------------------------- 结构 -----------------------------
def _frac(num, den, size, rng):
    lw = size * LW_K * 0.92
    pad = size * 0.24
    gap = size * 0.17
    w = max(num.w, den.w) + pad * 2
    # Both sides need full child heights, including subscripts/large operators.
    # Otherwise a nested fraction advertises a smaller box than it draws.
    asc = size * 0.30 + num.asc + num.desc + gap + lw * 0.5
    desc = max(0, -size * 0.30 + den.asc + den.desc + gap + lw * 0.5)
    # 分子略偏左、分母略偏右（真人不会居中得那么准）
    ndx = rng.uniform(-0.10, 0.10) * pad
    ddx = rng.uniform(-0.10, 0.10) * pad
    e0 = rng.uniform(-0.05, 0.05) * size          # 两端不等长
    e1 = rng.uniform(0.02, 0.14) * size
    tilt = rng.uniform(-0.03, 0.03) * size
    bow = rng.uniform(-0.035, 0.035) * size

    def draw(x, y):
        ry = y - size * 0.30
        x0 = x + pad * 0.30 + e0
        x1 = x + w - pad * 0.30 + e1
        t = np.linspace(0, 1, 12)
        pts = np.stack([x0 + (x1 - x0) * t,
                        ry + tilt * (t - 0.5) + bow * np.sin(np.pi * t)], 1)
        _poly(pts, lw, rng,
              profile=lambda u: 1 + 0.12 * np.exp(-((u - 0.0) / 0.10) ** 2)
              + 0.10 * np.exp(-((u - 1.0) / 0.12) ** 2))
        num.draw(x + (w - num.w) / 2 + ndx, ry - gap - lw * 0.5 - num.desc)
        den.draw(x + (w - den.w) / 2 + ddx, ry + gap + lw * 0.5 + den.asc)
    return Box(w, asc, desc, draw)


def _sqrt(body, size, rng):
    """手写根号：左小钩 → 斜下 → 斜上 → 横线略上扬、末端略超出。一笔连写。
    用折线（不样条）—— 真人写根号的斜线和横线是直的，只有转角处圆滑。"""
    lw = size * LW_K
    pad_t = size * 0.15
    pad_b = size * 0.10
    over = size * rng.uniform(0.06, 0.16)
    lead = max(size * 0.56, (body.asc + body.desc + pad_t + pad_b) * 0.42)
    lgap = size * 0.10
    w = lgap + lead + body.w + over
    asc = body.asc + pad_t + lw
    desc = body.desc + pad_b + lw * 0.5
    hook = rng.uniform(0.20, 0.30) * lead
    hookdrop = rng.uniform(0.05, 0.11) * size
    rise = rng.uniform(0.03, 0.08) * size        # 横线向右上抬
    bow1 = rng.uniform(-0.03, 0.03) * size       # 斜线微弯
    bow2 = rng.uniform(-0.02, 0.02) * size       # 横线微弯

    def draw(x, y):
        x = x + lgap
        y_top = y - body.asc - pad_t
        y_bot = y + body.desc + pad_b
        ym = (y_top + y_bot) / 2 - size * 0.12
        k = [(x + lead * 0.04, ym),
             (x + hook, ym + hookdrop),
             (x + lead * 0.55, y_bot),
             (x + lead * 0.97, y_top + size * 0.015),
             (x + lead + body.w + over, y_top - rise)]
        # 每段细分成若干点，段内加轻微弧度
        pts = []
        for a, b, bw in ((k[0], k[1], 0.0), (k[1], k[2], bow1),
                         (k[2], k[3], -bow1), (k[3], k[4], bow2)):
            m = max(2, int(math.hypot(b[0] - a[0], b[1] - a[1]) / 3))
            t = np.linspace(0, 1, m, endpoint=False)
            nx = -(b[1] - a[1])
            ny = (b[0] - a[0])
            nl = math.hypot(nx, ny) or 1.0
            off = bw * np.sin(np.pi * t)
            pts.extend([(a[0] + (b[0] - a[0]) * ti + nx / nl * o,
                         a[1] + (b[1] - a[1]) * ti + ny / nl * o)
                        for ti, o in zip(t, off)])
        pts.append(k[4])
        _poly(np.array(pts, np.float32), lw, rng,
              profile=lambda u: (1 + 0.22 * np.exp(-((u - 0.04) / 0.08) ** 2)
                                 + 0.08 * np.exp(-((u - 0.82) / 0.16) ** 2)
                                 - 0.16 * np.clip((u - 0.93) / 0.07, 0, 1)))
        body.draw(x + lead, y)
    return Box(w, asc, desc, draw)


def _paren(body, size, rng, lch='(', rch=')'):
    """大括号：按内容高度随手一画（弧线），不是拉伸印刷字形。"""
    lw = size * LW_K
    bw = size * 0.62
    asc = body.asc + size * 0.07
    desc = body.desc + size * 0.07
    w = body.w + bw * 2 + size * 0.44
    lean = rng.uniform(-0.04, 0.04) * size
    op_l = rng.uniform(0.96, 1.08)       # 括号开口端外撇程度
    op_r = rng.uniform(0.96, 1.08)
    mid_l = rng.uniform(0.02, 0.10)      # 中段内收
    mid_r = rng.uniform(0.02, 0.10)

    def draw(x, y):
        y_t, y_b = y - body.asc - size * 0.06, y + body.desc + size * 0.06
        ym = (y_t + y_b) / 2
        # 左括号 "("：开口端靠右、中段靠左
        pl = [(x + bw * op_l + lean, y_t),
              (x + bw * (mid_l + 0.10), y_t + (y_b - y_t) * 0.26),
              (x + bw * mid_l, ym),
              (x + bw * (mid_l + 0.10), y_b - (y_b - y_t) * 0.26),
              (x + bw * op_l - lean, y_b)]
        _poly(_spline(pl, n=10), lw, rng,
              profile=lambda u: 1 + 0.14 * np.exp(-((u - 0.0) / 0.10) ** 2)
              - 0.20 * np.clip((u - 0.86) / 0.14, 0, 1))
        body.draw(x + bw + size * 0.22, y)
        x2 = x + bw + size * 0.22 + body.w
        pr = [(x2 + bw * (1 - op_r) - lean, y_t),
              (x2 + bw * (1 - mid_r - 0.10), y_t + (y_b - y_t) * 0.26),
              (x2 + bw * (1 - mid_r), ym),
              (x2 + bw * (1 - mid_r - 0.10), y_b - (y_b - y_t) * 0.26),
              (x2 + bw * (1 - op_r) + lean, y_b)]
        _poly(_spline(pr, n=10), lw, rng,
              profile=lambda u: 1 + 0.14 * np.exp(-((u - 0.0) / 0.10) ** 2)
              - 0.20 * np.clip((u - 0.86) / 0.14, 0, 1))
    return Box(w, asc, desc, draw)


def _bigop(op, sub, sup, size, rng, limits_below=True):
    """求和/极限：算子 + 上下限。lim 的下限放右下（真人写法），不放正下方。"""
    lw = size * LW_K
    s = size * 0.78
    gap = size * 0.10
    if limits_below:
        w = max(op.w, sub.w if sub else 0, sup.w if sup else 0) + size * 0.10
        asc = op.asc + (gap + sup.asc + sup.desc if sup else 0)
        desc = op.desc + (gap + sub.asc + sub.desc if sub else 0)

        def draw(x, y):
            op.draw(x + (w - op.w) / 2, y)
            if sup:
                sup.draw(x + (w - sup.w) / 2, y - op.asc - gap - sup.desc)
            if sub:
                sub.draw(x + (w - sub.w) / 2, y + op.desc + gap + sub.asc)
    else:
        w = op.w + max(sub.w if sub else 0, sup.w if sup else 0) + size * 0.22
        asc = max(op.asc, op.asc * 0.55 + sup.asc if sup else 0)
        desc = max(op.desc, op.desc + size * 0.26 + sub.desc if sub else 0)

        def draw(x, y):
            op.draw(x, y)
            cx = x + op.w + size * 0.16
            if sup:
                sup.draw(cx, y - op.asc * 0.55)
            if sub:
                sub.draw(cx, y + op.desc + size * 0.26)
    return Box(w, asc, desc, draw)


# ----------------------------- 解析 -----------------------------
_STRUCT = {'frac', 'sqrt', 'left', 'right', 'sum', 'lim', 'prod', 'int',
           'quad', 'qquad', 'widetilde', 'overline'}
_WRAP = {'mathrm', 'text', 'mathbf', 'mathit', 'operatorname', 'mathsf',
         'bar', 'hat', 'widehat', 'vec', 'dot', 'ddot', 'tilde', 'widetilde', 'overline'}
_SINGLE_TOKEN_WRAP = {'mathrm', 'mathbf', 'mathit', 'mathsf'}


class FormulaSyntaxError(ValueError):
    """A formula could not be read without changing its meaning."""

    source_span = None


_BIG = {'sum': r'\sum', 'lim': r'\lim', 'prod': r'\prod', 'int': r'\int'}


def _cmd_at(s, i):
    j = i + 1
    while j < len(s) and s[j].isalpha():
        j += 1
    return s[i + 1:j], j


def _parse_seq(s, i, size, rng, stop=None):
    items = []
    frag = []

    def flush():
        if frag:
            items.append([_atom(''.join(frag), size), None, None])
            frag.clear()

    n = len(s)
    while i < n:
        ch = s[i]
        if stop == '}' and ch == '}':
            flush()
            return items, i + 1
        if stop == 'right' and s.startswith(r'\right', i):
            flush()
            return items, i + 6
        if ch == '\\':
            name, j = _cmd_at(s, i)
            if not name:                       # \{ \} \, 等
                frag.append(s[i:i + 2] + ' ')
                i += 2
                continue
            if name in _WRAP:
                k = _skip_space(s, j)
                if k < n and s[k] == '{':
                    e = _match_brace(s, k)
                    frag.append(s[i:j] + s[k:e + 1])
                    i = e + 1
                elif k < n and name in _SINGLE_TOKEN_WRAP and s[k].isalnum():
                    # TeX allows one token without braces: \mathrm dx = \mathrm{d}x.
                    frag.append(s[i:j] + '{' + s[k] + '}')
                    i = k + 1
                else:
                    raise FormulaSyntaxError(f'命令 {s[i:j]} 缺少 {{内容}}。')
                continue
            if name in ('times', 'approx', 'leq', 'geq', 'to'):
                flush()
                items.append([_pen_symbol('\\' + name, size, rng), None, None])
                i = j
                continue
            if name == 'frac':
                flush()
                num, i = _group(s, j, size * 0.82, rng)
                den, i = _group(s, i, size * 0.82, rng)
                items.append([_frac(num, den, size, rng), None, None])
                continue
            if name == 'sqrt':
                flush()
                body, i = _group(s, j, size * 0.90, rng)
                items.append([_sqrt(body, size, rng), None, None])
                continue
            if name in _BIG:
                flush()
                op = _atom(_BIG[name], size * (1.25 if name != 'lim' else 1.0))
                sub = sup = None
                i = j
                while i < n and s[i] in '_^':
                    isup = s[i] == '^'
                    b, i = _group(s, i + 1, size * 0.70, rng)
                    if isup:
                        sup = b
                    else:
                        sub = b
                items.append([_bigop(op, sub, sup, size, rng,
                                      limits_below=(name != 'lim')), None, None])
                continue
            if name == 'left':
                flush()
                j = _skip_space(s, j)
                if j >= n:
                    raise FormulaSyntaxError(r'命令 \left 缺少括号或分隔符。')
                lch = s[j]
                i = j + 1
                inner, i = _parse_seq(s, i, size, rng, stop='right')
                rch = s[i] if i < n else ')'
                i += 1
                body = _hbox(inner, size, rng)
                items.append([_paren(body, size, rng, lch, rch),
                              None, None])
                continue
            if name in ('quad', 'qquad'):
                flush()
                items.append([_space(size * (0.85 if name == 'quad' else 1.6)),
                              None, None])
                i = j
                continue
            # 其它符号（\Phi \to \infty \approx ...）交给 mathtext
            # 后面必须补一个空格，否则 \leq X 会被拼成 \leqX 报 Unknown symbol
            frag.append(s[i:j] + ' ')
            i = j
            continue
        if ch in '=+-':
            flush()
            items.append([_pen_symbol(ch, size, rng), None, None])
            i += 1
            continue
        if ch in '_^':
            flush()
            if not items:
                frag.append(ch)
                i += 1
                continue
            b, i = _group(s, i + 1, size * 0.70, rng)
            if ch == '^':
                items[-1][2] = b
            else:
                items[-1][1] = b
            continue
        if ch == ',':
            frag.append(',')
            flush()
            items.append([_space(size * 0.20), None, None])
            i += 1
            continue
        if ch in ' \t\n':
            i += 1
            continue
        frag.append(ch)
        i += 1
    flush()
    return items, i


def _skip_space(s, i):
    while i < len(s) and s[i].isspace():
        i += 1
    return i


def _match_brace(s, k):
    depth = 0
    i = k
    while i < len(s):
        if s[i] == '\\' and i + 1 < len(s):
            i += 2
            continue
        if s[i] == '{':
            depth += 1
        elif s[i] == '}':
            depth -= 1
            if not depth:
                return i
        i += 1
    raise FormulaSyntaxError('公式缺少右花括号 }。')


def _group(s, i, size, rng):
    """读一个 {...} 或单个 token -> Box。"""
    i = _skip_space(s, i)
    if i < len(s) and s[i] == '{':
        items, j = _parse_seq(s, i + 1, size, rng, stop='}')
        return _hbox(items, size, rng), j
    if i < len(s) and s[i] == '\\':
        name, j = _cmd_at(s, i)
        if name:
            return _hbox([[_atom(s[i:j] + ' ', size), None, None]], size, rng), j
        return _hbox([[_atom(s[i:i + 2] + ' ', size), None, None]], size, rng), i + 2
    if i < len(s):
        return _hbox([[_atom(s[i], size), None, None]], size, rng), i + 1
    return _space(size * 0.2), i


# ----------------------------- 逆推降级 -----------------------------
def _read_group(s, i):
    """从 s[i]=='{' 读一个平衡 {...}，返回 (内容, 结束下标)。"""
    if i >= len(s) or s[i] != '{':
        return '', i
    d = 0
    for j in range(i, len(s)):
        if s[j] == '{':
            d += 1
        elif s[j] == '}':
            d -= 1
            if d == 0:
                return s[i + 1:j], j + 1
    return s[i + 1:], len(s)


def _downgrade(tex):
    """把复制粘贴常带、但 mathtext/本排版器不支持的命令，逆推降级成等价写法。

    避免不支持的命令触发兜底层、把 \\stackrel 之类源码逐字写到图片上。
    """
    import re as _re
    s = tex
    # \stackrel{上}{下} / \overset{上}{下} -> 下^{上}（上方标注转上标）
    for cmd in ('stackrel', 'overset', 'underset'):
        pat = '\\' + cmd
        while True:
            k = s.find(pat)
            if k < 0:
                break
            j = k + len(pat)
            a, j = _read_group(s, j)
            b, j = _read_group(s, j)
            if cmd == 'underset':
                rep = (b or '{}') + '_{' + a + '}' if a else b
            else:
                rep = (b or '{}') + '^{' + a + '}' if a else b
            s = s[:k] + rep + s[j:]
    # \xrightarrow{...} / \xleftarrow{...} -> 箭头 + 上标
    s = _re.sub(r'\\xrightarrow\s*(?:\[[^\]]*\])?\s*\{([^{}]*)\}', r'\\to^{\1}', s)
    s = _re.sub(r'\\xleftarrow\s*(?:\[[^\]]*\])?\s*\{([^{}]*)\}', r'\\leftarrow^{\1}', s)
    s = s.replace(r'\xrightarrow', r'\to').replace(r'\xleftarrow', r'\leftarrow')
    # \binom{a}{b} -> C_{a}^{b}（本排版器无二项式结构）
    while r'\binom' in s:
        k = s.find(r'\binom')
        a, j = _read_group(s, k + 6)
        b, j = _read_group(s, j)
        s = s[:k] + 'C_{' + b + '}^{' + a + '}' + s[j:]
    # 常见的无害控制命令，直接去掉
    for cmd in ('displaystyle', 'textstyle', 'scriptstyle', 'limits', 'nolimits',
                'nonumber', 'notag', 'bigl', 'bigr', 'Bigl', 'Bigr'):
        s = s.replace('\\' + cmd, '')
    for sp in ('\\!', '\\,', '\\;', '\\:', '\\ '):
        s = s.replace(sp, ' ')
    s = s.replace('\\boldsymbol', '\\mathbf').replace('\\bm', '\\mathbf')
    # 只降级"明确已知不支持"的命令；其余命令（\frac \sqrt \mathrm \alpha …）
    # 必须原样保留，交给排版器/mathtext 处理，否则分式、根号结构会塌陷。
    # 真正未知的命令由 _atom_plain 兜底过滤控制符，不会把源码写进图片。
    return s


# ----------------------------- 入口 -----------------------------
def render_formula(tex, size, rng, warp=0.55, *, font_path=None):
    """Render within a per-call font context; caches include the font path."""
    token = _FORMULA_FONT.set(str(font_path) if font_path is not None else None)
    try:
        return _render_formula(tex, size, rng, warp)
    finally:
        _FORMULA_FONT.reset(token)


def _render_formula(tex, size, rng, warp=0.55):
    """LaTeX（可带 $...$）-> alpha 图。"""
    body = tex.strip()
    if body.startswith('$'):
        body = body[1:]
    if body.endswith('$'):
        body = body[:-1]
    body = _strip_garbage(body)
    body = _downgrade(body)
    try:
        items, _ = _parse_seq(body, 0, size, rng)
    except FormulaSyntaxError as exc:
        excerpt = body[:100] + ('…' if len(body) > 100 else '')
        raise FormulaSyntaxError(f'{exc}\n公式片段：{excerpt}') from exc
    box = _hbox(items, size, rng)
    pad = int(size * 1.4)
    W = int(box.w + pad * 2)
    H = int(box.asc + box.desc + pad * 2)
    _CV[0] = _Cv(W, H)
    token = _DRAW_VARIATION.set(rng if warp else None)
    try:
        box.draw(pad, pad + box.asc)
        a = _CV[0].result()
    finally:
        _DRAW_VARIATION.reset(token)
        _CV[0] = None
    m = a > 0.10
    if m.any():
        ys = np.nonzero(m.any(1))[0]
        xs = np.nonzero(m.any(0))[0]
        a = a[max(0, ys.min() - 2):ys.max() + 3, max(0, xs.min() - 2):xs.max() + 3]
    if warp:
        # Structural pen paths already vary. Fine raster warping made clean
        # lines and small superscripts visibly tremble.
        greek_ink = (any(token in _GREEK for token in re.findall(r'\\[A-Za-z]+', body))
                     or any(ch in body for ch in 'θφϕαβγδπσμω'))
        a = he.warp_alpha(a, rng, min(warp, 0.55) if greek_ink else min(warp * 0.15, 0.10))
    return np.clip(a * rng.uniform(0.95, 1.0), 0, 1)
