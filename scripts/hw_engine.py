# -*- coding: utf-8 -*-
"""手写笔记引擎（字体轮廓 + 低频位移场路线）。

当前默认使用字体轮廓与有界结构变化，优先保留清晰度。
这不是对其他路线的限制：部件布局、原创异形字与逐笔书写可以独立实验，
根据实际整页观感决定是否接入，不预先断言某条路线必然好或坏。

核心规则（都是踩坑换来的）：
  1. 清晰第一：不加高斯模糊、不做逐字旋转插值。
  2. 字体：中文/数字/希腊/符号统一用新叶念体；复杂公式结构用 mathtext + 手写英文字体。
  3. 粗细一致：固定墨色，符号不额外放大/加深。
  4. 同字不同形：汉字采用有界低频结构变形；ASCII/数字沿用原有轻微位移，不旋转。
  5. 逐字符渲染：含符号的文字绝不能整串 draw.text。
  6. 符号垂直对齐分四类（度分秒贴右上 / 居中类对齐数字中线 / 希腊字母按基线 / 一二三按视觉中线）。
  7. 排版：按语义断行、孤行清零；公式行整行不折行。
  8. 纸张：暖白 (253,252,248)、极轻纹理，不做旧、不加暗角。
"""
import os, io, math, random, sys, hashlib, re
from functools import lru_cache
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont
from stroke_pack import StrokePack, render_strokes

# 兼容 PyInstaller 打包：exe 运行时 __file__ 指向临时解压目录，字体需用 _MEIPASS 定位
if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
    HERE = os.path.join(sys._MEIPASS, 'scripts')
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
FONT_CJK = os.path.join(HERE, '..', 'fonts', 'XinYeNianTi.ttf')
FONT_MATH = os.path.join(HERE, '..', 'fonts', 'HWKalam.ttf')

INK = (22, 22, 25)
PAPER = (253, 252, 248)

# 符号垂直对齐分类
DMS = set('°′″')                      # 度分秒：贴数字右上
CENTER = set('=−-+≈<>≤≥/\|()[]∠×÷·')   # 居中类：对齐数字中线（按基线排减号会像下划线）
MID_CJK = set('一二三')                # 横画矮字：按视觉中线（按基线会沉到字底）
LOW = set('φθδλαβγεμπρσΦΣΩ')           # 希腊字母：按基线

_FONT_CACHE = {}
_MT_READY = False


def _font(size, path=FONT_CJK):
    key = (path, int(round(size)))
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(path, key[1])
    return _FONT_CACHE[key]


def _init_mathtext():
    """注册手写英文字体给 mathtext（公式里的字母数字用它，笔形是手写的）。
    字体族名不能有连字符/中文，所以用 fontTools 改过名的 HWKalam.ttf。"""
    global _MT_READY
    if _MT_READY:
        return
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib.font_manager import fontManager
    fontManager.addfont(FONT_MATH)
    matplotlib.rcParams['mathtext.fontset'] = 'custom'
    matplotlib.rcParams['mathtext.rm'] = 'HWKalam'
    matplotlib.rcParams['mathtext.it'] = 'HWKalam'
    matplotlib.rcParams['mathtext.bf'] = 'HWKalam'
    _MT_READY = True


# ----------------------------- 纸张 -----------------------------
def make_paper(w, h, seed, paper=PAPER):
    rng = np.random.default_rng(seed)
    small = rng.normal(0, 1.4, (max(2, h // 50), max(2, w // 50))).astype(np.float32)
    tex = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
    tex = cv2.GaussianBlur(tex, (0, 0), 2, dst=tex)
    result = np.empty((h, w, 3), dtype=np.uint8)
    for start in range(0, h, 256):
        end = min(h, start + 256)
        noise = rng.normal(0, 0.7, (end - start, w)).astype(np.float32)
        for channel, value in enumerate(paper):
            result[start:end, :, channel] = np.clip(value + tex[start:end] + noise, 0, 255)
    return Image.fromarray(result)


def make_image_paper(w, h, path, fit='铺满'):
    """Scale a user image to the final page before drawing any ink."""
    from PIL import ImageOps
    if fit not in {'铺满', '完整显示'}:
        raise ValueError('未知的背景适配方式')
    with Image.open(path) as source:
        source = ImageOps.exif_transpose(source)
        if source.width * source.height > 80_000_000:
            raise ValueError('背景图片过大，请使用不超过 8000 万像素的图片。')
        source = source.convert('RGBA')
        opaque = Image.new('RGBA', source.size, 'white')
        opaque.alpha_composite(source)
        source = opaque.convert('RGB')
        if fit == '铺满':
            return ImageOps.fit(source, (w, h), method=Image.Resampling.LANCZOS)
        return ImageOps.pad(source, (w, h), color=(255, 255, 255),
                            method=Image.Resampling.LANCZOS)


def draw_paper_pattern(page, pattern, color):
    draw = ImageDraw.Draw(page)
    rule = tuple(round(value * 0.86 + tint * 0.14)
                 for value, tint in zip(color, (107, 146, 190)))
    step = 48
    for y in range(step, page.height, step):
        if pattern == '点阵纸':
            for x in range(step, page.width, step):
                draw.ellipse((x, y, x + 3, y + 3), fill=rule)
        else:
            draw.line((0, y, page.width, y), fill=rule, width=1)
    if pattern == '方格纸':
        for x in range(step, page.width, step):
            draw.line((x, 0, x, page.height), fill=rule, width=1)


# ----------------------------- 字形 -----------------------------
def _is_han(ch):
    return len(ch) == 1 and (0x3400 <= ord(ch) <= 0x9fff or
                             0x20000 <= ord(ch) <= 0x323af)


def _natural_han_alpha(a, rng, strength=1.0):
    """Smooth, bounded structural variation, preserving the glyph canvas."""
    h, w = a.shape
    if min(h, w) < 8 or not np.any(a > 0.3):
        return a
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xx / (w - 1) * 2 - 1
    v = yy / (h - 1) * 2 - 1
    limit = min(2.5, max(0.25, min(h, w) * 0.045)) * strength
    dx = cv2.resize(np.array([[rng.uniform(-1, 1) for _ in range(3)]
                              for _ in range(2)], np.float32),
                    (w, h), interpolation=cv2.INTER_CUBIC)
    dy = cv2.resize(np.array([[rng.uniform(-1, 1) for _ in range(2)]
                              for _ in range(3)], np.float32),
                    (w, h), interpolation=cv2.INTER_CUBIC)
    edge = np.clip((1 - np.maximum(np.abs(u), np.abs(v))) * 5, 0, 1)
    dx = np.clip(dx * 0.65 + u * rng.uniform(-0.45, 0.45)
                 + v * rng.uniform(-0.35, 0.35), -1, 1)
    dy = np.clip(dy * 0.65 + v * rng.uniform(-0.45, 0.45)
                 + u * rng.uniform(-0.35, 0.35), -1, 1)
    # Independently alter proportions and lean, rather than only ink opacity.
    # Contract into the existing canvas so marks never spill into neighbours.
    sx = 1 + rng.uniform(0.0, 0.08) * strength
    sy = 1 + rng.uniform(0.0, 0.05) * strength
    lean = rng.uniform(-0.045, 0.045) * strength
    map_x = (xx - (w - 1) / 2) * sx + (w - 1) / 2
    map_y = (yy - (h - 1) / 2) * sy + (h - 1) / 2
    map_x += (yy - (h - 1) / 2) * lean
    out = cv2.remap(a, map_x + dx * edge * limit, map_y + dy * edge * limit,
                    cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                    borderValue=0)
    return np.clip(out * rng.uniform(0.96, 1.0), 0, 1)


def _natural_mark_alpha(a, rng):
    """Vary pen pressure on narrow marks without moving their anchors.

    A dot, minus or subscript must keep its meaning and baseline. Smooth
    pressure changes are safer here than bending or rotating the whole mark.
    The source mask is never modified (formula boxes may cache it).
    """
    if not np.any(a > 0.03):
        return a.copy()
    h, w = a.shape
    axis = w if w >= h else h
    pressure = np.interp(np.linspace(0, 1, axis), [0, 0.5, 1],
                         [rng.uniform(0.015, 0.10) for _ in range(3)])
    pressure = pressure[None, :] if w >= h else pressure[:, None]
    inner = cv2.erode(a, np.ones((3, 3), np.uint8),
                      borderType=cv2.BORDER_CONSTANT, borderValue=0)
    return np.clip(a - (a - inner) * pressure, 0, 1).astype(np.float32)


def _raster_glyph(ch, size, path):
    """Rasterize the original font, with no per-use effects."""
    font = _font(size, path)
    # Allocate from actual font bounds: imported fonts can have negative
    # bearings or unusually tall/wide glyphs. A fixed square can lose ink.
    left, top, right, bottom = font.getbbox(ch)
    pad = 3
    tile = Image.new('L', (max(1, right - left) + 2 * pad,
                           max(1, bottom - top) + 2 * pad), 0)
    ImageDraw.Draw(tile).text((pad - left, pad - top), ch, font=font, fill=255)
    a = np.array(tile, np.float32) / 255.0
    m = a > 0.30
    if m.any():
        ys, xs = np.nonzero(m)
        a = a[max(0, ys.min() - 2):min(a.shape[0], ys.max() + 3),
              max(0, xs.min() - 2):min(a.shape[1], xs.max() + 3)]
    a = a.copy()
    a.setflags(write=False)
    return a


_cached_raster_glyph = lru_cache(maxsize=512)(_raster_glyph)


def char_alpha(ch, size, rng, mild=False, path=FONT_CJK, jitter=True):
    """Cache only the original outline, not a modified output glyph."""
    pixel_size = max(1, int(round(size)))
    raster = _cached_raster_glyph if pixel_size <= 256 else _raster_glyph
    a = raster(ch, pixel_size, os.fspath(path))
    if not jitter:
        return a.copy()
    if min(a.shape) < 8:
        return _natural_mark_alpha(a, rng)
    if not mild and _is_han(ch):
        return _natural_han_alpha(a, rng)
    h, w = a.shape
    # 幅度要小：抖过头会显假、看着不舒服
    amp = 0.18 if (mild or ch.isascii()) else 0.42
    gy, gx = max(2, h // 5), max(2, w // 5)
    fy = cv2.resize(np.array([[rng.gauss(0, 1) for _ in range(gx)] for _ in range(gy)],
                             np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
    fx = cv2.resize(np.array([[rng.gauss(0, 1) for _ in range(gx)] for _ in range(gy)],
                             np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    a = cv2.remap(a, xx + fx * amp, yy + fy * amp, cv2.INTER_LINEAR, borderValue=0)
    if not mild:
        sx = rng.uniform(0.975, 1.025)
        sy = rng.uniform(0.985, 1.015)
        nw, nh = max(2, int(round(w * sx))), max(2, int(round(h * sy)))
        if (nw, nh) != (w, h):
            a = cv2.resize(a, (nw, nh), interpolation=cv2.INTER_LANCZOS4)
    a = a * rng.uniform(0.96, 1.0)        # 同一支笔，极轻微浓淡
    return np.clip(a, 0, 1)


def warp_alpha(a, rng, amp):
    """给一张 alpha 图施加低频位移场（公式图也过这一套，才不会像排版软件）。"""
    h, w = a.shape
    gy, gx = max(2, h // 6), max(2, w // 6)
    fy = cv2.resize(np.array([[rng.gauss(0, 1) for _ in range(gx)] for _ in range(gy)],
                             np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
    fx = cv2.resize(np.array([[rng.gauss(0, 1) for _ in range(gx)] for _ in range(gy)],
                             np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    return cv2.remap(a, xx + fx * amp, yy + fy * amp, cv2.INTER_LINEAR, borderValue=0)


def _rows_cols(a):
    rows = (a > 0.4).sum(axis=1)
    cols = (a > 0.4).sum(axis=0)
    return np.nonzero(rows)[0], np.nonzero(cols)[0]


class _InkRow:
    """Collect ink in local coordinates before it is placed on a page.

    Negative coordinates are legal here: a tall inline fraction can extend
    above the text baseline. The page allocator must reserve that space.
    """
    def __init__(self):
        self.parts = []

    def add(self, alpha, x, y):
        if alpha.size and np.any(alpha > 0.01):
            self.parts.append((alpha, x, y))

    def bounds(self):
        if not self.parts:
            return (0, 0, 0, 0)
        return (min(x for _, x, _ in self.parts),
                min(y for _, _, y in self.parts),
                max(x + a.shape[1] for a, x, _ in self.parts),
                max(y + a.shape[0] for a, _, y in self.parts))

    def alpha(self):
        left, top, right, bottom = self.bounds()
        out = np.zeros((max(1, bottom-top), max(1, right-left)), np.float32)
        for a, x, y in self.parts:
            y, x = y-top, x-left
            dst = out[y:y+a.shape[0], x:x+a.shape[1]]
            dst[:] = 1 - (1-dst) * (1-np.clip(a, 0, 1))
        return out


def paste(page, a, px, py, color=INK, weight=0):
    if weight:
        kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
        shifted = cv2.dilate(a, kernel) if weight > 0 else cv2.erode(a, kernel)
        a = (a + shifted) * 0.5
    px, py = int(round(px)), int(round(py))
    if isinstance(page, _InkRow):
        page.add(a, px, py)
        return
    h, w = a.shape
    # Clip only the region outside the page, never discard a partly visible
    # glyph. Higher-level line checks report horizontal overflow to the user.
    x0, y0 = max(0, px), max(0, py)
    x1, y1 = min(page.width, px + w), min(page.height, py + h)
    if x1 <= x0 or y1 <= y0:
        return
    a = a[y0 - py:y1 - py, x0 - px:x1 - px]
    px, py = x0, y0
    reg = np.array(page.crop((x0, y0, x1, y1))).astype(np.float32)
    al = np.clip(a, 0, 1)[..., None]
    out = reg * (1 - al) + np.array(color, np.float32) * al
    page.paste(Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)), (px, py))


# ----------------------------- 公式 -----------------------------
def formula_alpha(tex, size, rng, warp=0.55, *, font_path=None):
    """LaTeX -> alpha。结构（根号/分式/大括号/上下限）用手绘排版器，
    字符交给 mathtext + 手写英文字体。整体再过一遍位移场。"""
    import hw_formula
    return hw_formula.render_formula(tex, size, rng, warp=warp, font_path=font_path)


# ----------------------------- 逐字符渲染 -----------------------------
# 全角括号在新叶念体里字形很小、两侧留白很大，单独看像逗号 —— 渲染时换成半角并略放大
CHAR_MAP = {'（': '(', '）': ')', '［': '[', '］': ']', '｛': '{', '｝': '}'}
BRACKET = set('()[]{}')
BRACKET_SCALE = 1.14

# 覆盖最全的回退字体（霞鹜漫黑约 1.5 万字），用于当前手写字体缺字时兜底
_FALLBACK_FONT = os.path.join(os.path.dirname(FONT_CJK), 'LXGWManHei.ttf')
_CMAP_CACHE = {}


def _cmap(path):
    """读字体 cmap（缓存）。fontTools 不可用时返回 None（表示不做检测）。"""
    if path in _CMAP_CACHE:
        return _CMAP_CACHE[path]
    cm = None
    try:
        from fontTools.ttLib import TTFont
        with TTFont(path, fontNumber=0, lazy=True) as font:
            cm = set(font.getBestCmap())
    except Exception:
        cm = None
    _CMAP_CACHE[path] = cm
    return cm


def _is_garbage(ch):
    """复制粘贴常见的乱码占位符：不写进图片，避免出现 □ 方框 / 缺字怪符号。

    从图片、网页、PDF「复制文字」时，汉字常被替换成私用区编码、CJK 兼容区
    字符或替换符，信息在复制瞬间已丢失，无法还原，只能跳过。
    这是**渲染与预检共用的唯一判定**，保证程序提示与实际效果一致。
    """
    o = ord(ch)
    if o < 32 and ch not in '\t\n':       # 控制字符
        return True
    if o == 0xFFFD:                       # 替换符（解码失败）
        return True
    if o == 0x25A1 or o == 0x25A0:        # □ ■ 白/黑方框占位
        return True
    if 0xE000 <= o <= 0xF8FF:             # BMP 私用区（PDF/公式编辑器乱码最常见）
        return True
    if 0xF0000 <= o <= 0xFFFFD or 0x100000 <= o <= 0x10FFFD:  # 平面 15/16 私用区
        return True
    if 0xD800 <= o <= 0xDFFF:             # 代理区
        return True
    if 0x200B <= o <= 0x200F or 0x202A <= o <= 0x202E \
            or 0x2060 <= o <= 0x206F or o == 0xFEFF:  # 零宽/方向控制符
        return True
    if 0xFFF0 <= o <= 0xFFFF:             # 特殊区
        return True
    if 0x2E80 <= o <= 0x2EFF or 0x2F00 <= o <= 0x2FDF:  # CJK 部首补充/康熙部首
        return True
    if 0xF900 <= o <= 0xFAFF or 0x2F800 <= o <= 0x2FA1F:  # CJK 兼容表意文字（复制乱码高发）
        return True
    if 0xE0000 <= o <= 0xE0FFF:           # 变体选择符/标签区
        return True
    return False


def is_bad_char(ch):
    """某个字符是否"写不出来"：乱码占位符，或两种字体都没有字形。

    公式路径（mathtext）会为缺字字符画一个带斜线的 dummy 方框，
    所以必须在送进 mathtext 之前就用这个判定把它们剔掉。
    """
    if _is_garbage(ch):
        return True
    return _pick_font(ch, FONT_CJK) is None


def _pick_font(ch, path):
    """当前字体缺字时回退到覆盖率更高的字体；仍缺字返回 None（跳过）。"""
    cm = _cmap(path)
    if cm is None:                        # 无 fontTools，不做检测，沿用原字体
        return path
    if ord(ch) in cm:
        return path
    if os.path.exists(_FALLBACK_FONT):
        cm2 = _cmap(_FALLBACK_FONT)
        if cm2 is None or ord(ch) in cm2:
            return _FALLBACK_FONT
    return None


def draw_line(page, x, y, text, size, rng, color=INK, font_path=FONT_CJK, char_gap=1.0, weight=0, jitter=True, stroke_pack=None, variant_history=None):
    """逐字符渲染一行文字，返回结束 x。y 为字框顶参考线。"""
    cx = float(x)
    x0 = float(x)
    slope = rng.uniform(-0.002, 0.002) if jitter else 0
    baseline_motion = 0.0
    spacing_motion = 0.0
    history = {} if variant_history is None else variant_history

    for ch in text:
        if jitter:
            # Mean reversion creates rhythm without runaway line drift.
            baseline_motion = 0.72 * baseline_motion + rng.uniform(-0.65, 0.65)
            spacing_motion = 0.68 * spacing_motion + rng.uniform(-0.018, 0.018)
        if ch == ' ':
            cx += size * 0.17
            continue
        if ch == '　':
            cx += size * 1.0
            continue
        ch = CHAR_MAP.get(ch, ch)
        if _is_garbage(ch):
            cx += size * 0.30            # 占位留白，但不画方框
            continue
        variant = stroke_pack.choose(ch, rng, history) if stroke_pack is not None and _is_han(ch) else None
        use_font = _pick_font(ch, font_path) if variant is None else font_path
        if use_font is None:
            cx += size * 0.30
            continue

        # 下标 ₁ ₂：0.78 倍、底边对齐 size*0.90（0.98 会掉到字母下面悬空）
        if ch in ('₁', '₂', '₃', '₄'):
            base = {'₁': '1', '₂': '2', '₃': '3', '₄': '4'}[ch]
            a = char_alpha(base, size, rng, mild=True, path=use_font, jitter=jitter)
            a = cv2.resize(a, (max(2, int(a.shape[1] * 0.78)),
                               max(2, int(a.shape[0] * 0.78))),
                           interpolation=cv2.INTER_AREA)
            rz, cz = _rows_cols(a)
            py = int(y + (size * 0.90 - rz.max()) if len(rz) else y + size * 0.6)
            paste(page, a, int(cx + (rng.uniform(-0.3, 0.3) if jitter else 0)), py, color, weight)
            cx += a.shape[1] + size * 0.02
            continue

        is_dms = ch in DMS
        a = (render_strokes(variant, size) if variant is not None else
             char_alpha(ch, size, rng, mild=(is_dms or ch.isascii()), path=use_font, jitter=jitter))
        if a.max() <= 0.02:
            cx += size * 0.5
            continue
        if ch in BRACKET:
            # 新叶念体的括号字形是极小的短撇（半角也一样），单独看像逗号
            # -> 括号改用手写英文字体的字形，视觉高度和汉字对齐
            a = char_alpha(ch, size * 1.02, rng, mild=True, path=FONT_MATH, jitter=jitter)
        rz, cz = _rows_cols(a)
        if len(rz):
            if is_dms:
                py = int(y + size * 0.30 - rz.min())            # 贴数字右上
            elif ch in CENTER:
                py = int(y + size * 0.46 - (rz.min() + rz.max()) / 2.0)   # 数字中线
            elif ch in MID_CJK:
                py = int(y + size * 0.50 - (rz.min() + rz.max()) / 2.0)   # 视觉中线
            else:
                py = int(y + size * 0.82 - rz.max())            # 基线
        else:
            py = int(y)
        yoff = (cx - x0) * slope + math.sin((cx - x0) / 180.0) * 0.65
        # int(uniform(-0.4, 0.4)) was always zero: allow real sub-line drift.
        drift = baseline_motion if jitter else 0
        paste(page, a, cx + (rng.uniform(-0.6, 0.6) if jitter else 0),
              py + (yoff if jitter else 0) + drift, color, weight)

        if len(cz):
            ink = (cz.max() - cz.min() + 1) * char_gap
            if is_dms:
                cx += ink + size * 0.03          # 0.008 太紧会糊
            elif ch.isascii() or ch in CENTER or ch in LOW:
                cx += ink + size * 0.025
            else:
                cx += ink + size * 0.075 + (rng.uniform(-0.35, 0.45) if jitter else 0)
        else:
            cx += size * 0.6 * char_gap
        cx += size * spacing_motion
    return cx


def draw_mixed(page, x, y, text, rng, size, color=INK, math_scale=0.37, font_path=FONT_CJK, char_gap=1.0, weight=0, jitter=True, stroke_pack=None, variant_history=None):
    """行内混排：$...$ 走公式排版，其余逐字符手写。"""
    parts = text.split('$')
    cx = float(x)
    history = {} if variant_history is None else variant_history
    for i, part in enumerate(parts):
        if not part:
            continue
        if i % 2 == 1:
            a = formula_alpha('$' + part + '$', max(8, int(size * math_scale)), rng, warp=0.55 if jitter else 0, font_path=font_path)
            paste(page, a, int(cx), int(y + size * 0.30 - a.shape[0] * 0.55), color, weight)
            cx += a.shape[1] + size * 0.14
        else:
            cx = draw_line(page, int(cx), y, part, size, rng, color, font_path=font_path, char_gap=char_gap,
                           weight=weight, jitter=jitter, stroke_pack=stroke_pack, variant_history=history)
    return cx


def wrap(text, n):
    """按语义断行：数字/角度数值/带下标算式不可拆；行尾不留孤立运算符。"""
    out, cur = [], ''
    i, L = 0, len(text)
    while i < L:
        ch = text[i]
        if ch.isdigit():
            j = i
            while j < L and (text[j].isdigit() or text[j] in '°′″.'):
                j += 1
            unit = text[i:j]; i = j
        elif ch in 'θδλαβφ' and i + 1 < L and text[i + 1] in '₁₂₃₄':
            j = i + 2
            while j < L and text[j] in ' =':
                j += 1
            while j < L and (text[j].isdigit() or text[j] in '°′″.'):
                j += 1
            unit = text[i:j]; i = j
        else:
            unit = ch; i += 1
        if len(cur) + len(unit) > n and cur:
            carry = ''
            while cur and cur[-1] in '=+−-/,;：、':
                carry = cur[-1] + carry; cur = cur[:-1]
            out.append(cur); cur = carry + unit
        else:
            cur += unit
    if cur:
        out.append(cur)
    # Balance a tiny Chinese tail instead of leaving one character alone.
    # Restrict this to prose so mathematical/number units stay untouched.
    if len(out) >= 2 and len(out[-1]) <= 2 and len(out[-2]) >= 8:
        import unicodedata
        tail = out[-2] + out[-1]
        if all(_is_han(ch) or unicodedata.category(ch).startswith('P') for ch in tail):
            middle = (len(tail) + 1) // 2
            out[-2:] = [tail[:middle], tail[middle:]]
    return out


def _layout_units(text, mixed=False):
    """Split at safe boundaries, never inside a dollar-delimited formula,
    ASCII word, or numeric value (including decimal and angle notation).
    """
    chunks = re.split(r'(\$[^$]*\$)', text) if mixed else [text]
    units = []
    for i, chunk in enumerate(chunks):
        if mixed and i % 2:
            units.append(chunk)
        else:
            units.extend(re.findall(r'[0-9][0-9.°′″]*|[A-Za-z_][A-Za-z_0-9]*|.', chunk, re.S))
    return units


# ----------------------------- 页面 -----------------------------
def _at_source(span, draw, *args, **kwargs):
    from hw_formula import FormulaSyntaxError
    try:
        return draw(*args, **kwargs)
    except FormulaSyntaxError as exc:
        if span is not None:
            exc.source_span = span
        raise


class Handwriter:
    """按行类型累积内容，最后渲染成一张图。

    行类型：
      'h'  题号/标题
      't'  纯文字（可含 ₁₂ 下标、°′″、希腊字母）
      'm'  文字 + $公式$ 混排
      'f'  整行公式（LaTeX，不折行）
      'gap' 空行
    """

    FS = {'h': 56, 't': 54, 'm': 54, 'f': 21}
    LH = {'h': 76, 't': 88, 'm': 88, 'f': 70, 'gap': 40}

    def __init__(self, page_w=1650, margin_l=120, margin_r=100, seed=21,
                 wrap_chars=26, cjk_font=None, ink=None, paper=None,
                 font_scale=1.0, line_gap=1.0, char_gap=1.0, paper_pattern="空白纸", weight=0, jitter=True,
                 background_image=None, background_fit='铺满', stroke_pack=None):
        self.page_w = page_w
        self.ml, self.mr = margin_l, margin_r
        self.maxw = page_w - margin_l - margin_r
        if self.maxw <= 0:
            raise ValueError('画布宽度必须大于左右边距之和。')
        self.seed = seed
        self.wrap_chars = wrap_chars
        self.cjk_font = cjk_font or FONT_CJK
        self.ink = ink or INK
        self.paper = paper or PAPER
        self.paper_pattern = paper_pattern
        self.background_image = background_image
        self.background_fit = background_fit
        self.weight = weight
        self.jitter = jitter
        self.stroke_pack = (StrokePack.load(stroke_pack) if isinstance(stroke_pack, (str, os.PathLike)) else stroke_pack)
        self.fs = {k: max(8, int(round(v * font_scale))) for k, v in self.FS.items()}
        self.line_gap = line_gap
        self.char_gap = char_gap
        self.lines = []
        self.source_spans = []

    def add(self, kind, text='', *, source_span=None):
        self.lines.append((kind, text))
        self.source_spans.append(source_span)
        return self

    # ---- 排版规划 ----
    def _row_seed(self, kind, text, span):
        # Identical inputs give identical measurements, including after pagination.
        payload = repr((self.seed, kind, text, span)).encode('utf-8')
        return int.from_bytes(hashlib.blake2b(payload, digest_size=8).digest(), 'big')

    def _layout_row(self, kind, text, span):
        row = _InkRow()
        rng = random.Random(self._row_seed(kind, text, span))
        if kind == 'f':
            a = _at_source(span, formula_alpha, text, self.fs['f'], rng,
                           warp=0.55 if self.jitter else 0, font_path=self.cjk_font)
            if a.shape[1] > self.maxw:
                a = cv2.resize(a, (self.maxw, max(1, int(a.shape[0] * self.maxw / a.shape[1]))),
                               interpolation=cv2.INTER_AREA)
            paste(row, a, 0, 0, weight=self.weight)
            return row, float(a.shape[1])
        fn = draw_mixed if kind == 'm' else draw_line
        args = (rng, self.fs[kind]) if kind == 'm' else (self.fs[kind], rng)
        advance = _at_source(span, fn, row, 0, 0, text, *args,
                             font_path=self.cjk_font, char_gap=self.char_gap,
                             weight=self.weight, jitter=self.jitter, stroke_pack=self.stroke_pack)
        return row, advance

    def _fits(self, kind, text, span):
        row, advance = self._layout_row(kind, text, span)
        left, _, right, _ = row.bounds()
        # Include a leading indent, but ignore trailing inter-character spacing
        # when real ink exists. Empty/mocked rows still respect the advance.
        width = right - min(0, left) if row.parts else advance
        return width <= self.maxw

    def _fit_rows(self, kind, text, span):
        units = _layout_units(text, mixed=(kind == 'm'))
        if not units:
            yield (kind, text, span)
            return
        offset = 0
        # Limit each trial to a plausible row length. This prevents a pasted
        # 10,000-character paragraph from allocating a single huge ink row.
        trial_limit = max(8, int(self.maxw / max(1, self.fs[kind])) * 4)
        while offset < len(units):
            stop = min(len(units), offset+trial_limit)
            whole = ''.join(units[offset:stop])
            if self._fits(kind, whole, span):
                best = stop
            else:
                lo, hi, best = offset+1, stop-1, offset
                while lo <= hi:
                    mid = (lo+hi)//2
                    if self._fits(kind, ''.join(units[offset:mid]), span):
                        best, lo = mid, mid+1
                    else:
                        hi = mid-1
            if best == offset:
                token = units[offset]
                if kind == 'm' and token.startswith('$') and token.endswith('$'):
                    yield ('f', token, span)
                else:
                    raise ValueError('文字单元超出画布：请减小字号或增大画布宽度。')
                offset += 1
                continue
            yield (kind, ''.join(units[offset:best]), span)
            offset = best

    def _plan(self):
        plan = []
        for (kind, text), span in zip(self.lines, self.source_spans):
            if kind in ('f', 'gap'):
                plan.append((kind, text, span))
            elif kind == 't':
                for seg in wrap(text, self.wrap_chars):
                    plan.extend(self._fit_rows(kind, seg, span))
            else:
                plan.extend(self._fit_rows(kind, text, span))
        return plan

    def _row_geometry(self, kind, row):
        _, top, _, bottom = row.bounds()
        if kind != 'f':
            top = min(0, top)
            bottom = max(bottom, math.ceil(self.fs[kind] * 0.82))
        padding = math.ceil((28 if kind == 'f' else 54 if kind == 'h' else 50)
                            * self.line_gap)
        return top, max(1, bottom-top), max(2, padding)

    def _row_heights(self, plan):
        for kind, text, span in plan:
            if kind == 'gap':
                yield math.ceil((self.LH['gap'] + 28) * self.line_gap)
                continue
            row, _ = self._layout_row(kind, text, span)
            _, height, padding = self._row_geometry(kind, row)
            yield height + padding

    def page_plans(self, page_height):
        """Keep an entire paragraph line or display formula on the same page."""
        groups = []
        page = []
        used = 220
        plan = self._plan()
        for row, height in zip(plan, self._row_heights(plan)):
            if page and used + height > page_height:
                groups.append(page)
                page, used = [], 220
            if page or row[0] != 'gap':
                page.append(row)
                used += height
        if page:
            groups.append(page)
        return groups or [plan]

    def render(self, out_path, *, plan=None):
        if plan is None:
            plan = self._plan()
        if self.maxw <= 0:
            raise ValueError('画布宽度必须大于左右边距之和。')
        height = 220 + sum(self._row_heights(plan))
        if os.path.splitext(out_path)[1].lower() in {'.jpg', '.jpeg'} and height > 65000:
            raise ValueError('长图超过 JPG 的高度限制。请开启长文分页或选择 PNG。')
        if self.page_w * height > 80_000_000:
            raise ValueError('单张图片过大。请开启长文分页，或将特长公式拆成多个公式块。')
        page = (make_image_paper(self.page_w, height, self.background_image, self.background_fit)
                if self.background_image else make_paper(self.page_w, height, seed=self.seed, paper=self.paper))
        if not self.background_image and self.paper_pattern != '空白纸':
            draw_paper_pattern(page, self.paper_pattern, self.paper)
        y = 70
        for kind, text, span in plan:
            if kind == 'gap':
                y += math.ceil((self.LH['gap'] + 28) * self.line_gap)
                continue
            row, advance = self._layout_row(kind, text, span)
            left, ink_top, right, _ = row.bounds()
            top, row_height, padding = self._row_geometry(kind, row)
            if row.parts:
                if right-min(0,left) > self.maxw:
                    raise ValueError('正文或行内公式超出画布，请调整字号或画布宽度。')
                # Place using the same exact ink bounds used by pagination.
                # Left/top overhang is retained rather than clipped.
                paste(page, row.alpha(), self.ml + max(0,left), y + ink_top-top,
                      color=self.ink)
            elif advance > self.maxw:
                raise ValueError('正文超出画布，请调整字号或画布宽度。')
            y += row_height + padding
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        if os.path.splitext(out_path)[1].lower() == '.png':
            page.save(out_path, 'PNG')
        else:
            page.save(out_path, 'JPEG', quality=95, subsampling=0)
        return page.size
)
    cx = float(x)
    history = {} if variant_history is None else variant_history
    for i, part in enumerate(parts):
        if not part:
            continue
        if i % 2 == 1:
            a = formula_alpha('$' + part + '$', max(8, int(size * math_scale)), rng, warp=0.55 if jitter else 0, font_path=font_path)
            paste(page, a, int(cx), int(y + size * 0.30 - a.shape[0] * 0.55), color, weight)
            cx += a.shape[1] + size * 0.14
        else:
            cx = draw_line(page, int(cx), y, part, size, rng, color, font_path=font_path, char_gap=char_gap,
                           weight=weight, jitter=jitter)
    return cx


def wrap(text, n):
    """按语义断行：数字/角度数值/带下标算式不可拆；行尾不留孤立运算符。"""
    out, cur = [], ''
    i, L = 0, len(text)
    while i < L:
        ch = text[i]
        if ch.isdigit():
            j = i
            while j < L and (text[j].isdigit() or text[j] in '°′″.'):
                j += 1
            unit = text[i:j]; i = j
        elif ch in 'θδλαβφ' and i + 1 < L and text[i + 1] in '₁₂₃₄':
            j = i + 2
            while j < L and text[j] in ' =':
                j += 1
            while j < L and (text[j].isdigit() or text[j] in '°′″.'):
                j += 1
            unit = text[i:j]; i = j
        else:
            unit = ch; i += 1
        if len(cur) + len(unit) > n and cur:
            carry = ''
            while cur and cur[-1] in '=+−-/,;：、':
                carry = cur[-1] + carry; cur = cur[:-1]
            out.append(cur); cur = carry + unit
        else:
            cur += unit
    if cur:
        out.append(cur)
    # Balance a tiny Chinese tail instead of leaving one character alone.
    # Restrict this to prose so mathematical/number units stay untouched.
    if len(out) >= 2 and len(out[-1]) <= 2 and len(out[-2]) >= 8:
        import unicodedata
        tail = out[-2] + out[-1]
        if all(_is_han(ch) or unicodedata.category(ch).startswith('P') for ch in tail):
            middle = (len(tail) + 1) // 2
            out[-2:] = [tail[:middle], tail[middle:]]
    return out


def _layout_units(text, mixed=False):
    """Split at safe boundaries, never inside a dollar-delimited formula,
    ASCII word, or numeric value (including decimal and angle notation).
    """
    chunks = re.split(r'(\$[^$]*\$)', text) if mixed else [text]
    units = []
    for i, chunk in enumerate(chunks):
        if mixed and i % 2:
            units.append(chunk)
        else:
            units.extend(re.findall(r'[0-9][0-9.°′″]*|[A-Za-z_][A-Za-z_0-9]*|.', chunk, re.S))
    return units


# ----------------------------- 页面 -----------------------------
def _at_source(span, draw, *args, **kwargs):
    from hw_formula import FormulaSyntaxError
    try:
        return draw(*args, **kwargs)
    except FormulaSyntaxError as exc:
        if span is not None:
            exc.source_span = span
        raise


class Handwriter:
    """按行类型累积内容，最后渲染成一张图。

    行类型：
      'h'  题号/标题
      't'  纯文字（可含 ₁₂ 下标、°′″、希腊字母）
      'm'  文字 + $公式$ 混排
      'f'  整行公式（LaTeX，不折行）
      'gap' 空行
    """

    FS = {'h': 56, 't': 54, 'm': 54, 'f': 21}
    LH = {'h': 76, 't': 88, 'm': 88, 'f': 70, 'gap': 40}

    def __init__(self, page_w=1650, margin_l=120, margin_r=100, seed=21,
                 wrap_chars=26, cjk_font=None, ink=None, paper=None,
                 font_scale=1.0, line_gap=1.0, char_gap=1.0, paper_pattern="空白纸", weight=0, jitter=True,
                 background_image=None, background_fit='铺满'):
        self.page_w = page_w
        self.ml, self.mr = margin_l, margin_r
        self.maxw = page_w - margin_l - margin_r
        if self.maxw <= 0:
            raise ValueError('画布宽度必须大于左右边距之和。')
        self.seed = seed
        self.wrap_chars = wrap_chars
        self.cjk_font = cjk_font or FONT_CJK
        self.ink = ink or INK
        self.paper = paper or PAPER
        self.paper_pattern = paper_pattern
        self.background_image = background_image
        self.background_fit = background_fit
        self.weight = weight
        self.jitter = jitter
        self.fs = {k: max(8, int(round(v * font_scale))) for k, v in self.FS.items()}
        self.line_gap = line_gap
        self.char_gap = char_gap
        self.lines = []
        self.source_spans = []

    def add(self, kind, text='', *, source_span=None):
        self.lines.append((kind, text))
        self.source_spans.append(source_span)
        return self

    # ---- 排版规划 ----
    def _row_seed(self, kind, text, span):
        # Identical inputs give identical measurements, including after pagination.
        payload = repr((self.seed, kind, text, span)).encode('utf-8')
        return int.from_bytes(hashlib.blake2b(payload, digest_size=8).digest(), 'big')

    def _layout_row(self, kind, text, span):
        row = _InkRow()
        rng = random.Random(self._row_seed(kind, text, span))
        if kind == 'f':
            a = _at_source(span, formula_alpha, text, self.fs['f'], rng,
                           warp=0.55 if self.jitter else 0, font_path=self.cjk_font)
            if a.shape[1] > self.maxw:
                a = cv2.resize(a, (self.maxw, max(1, int(a.shape[0] * self.maxw / a.shape[1]))),
                               interpolation=cv2.INTER_AREA)
            paste(row, a, 0, 0, weight=self.weight)
            return row, float(a.shape[1])
        fn = draw_mixed if kind == 'm' else draw_line
        args = (rng, self.fs[kind]) if kind == 'm' else (self.fs[kind], rng)
        advance = _at_source(span, fn, row, 0, 0, text, *args,
                             font_path=self.cjk_font, char_gap=self.char_gap,
                             weight=self.weight, jitter=self.jitter)
        return row, advance

    def _fits(self, kind, text, span):
        row, advance = self._layout_row(kind, text, span)
        left, _, right, _ = row.bounds()
        # Include a leading indent, but ignore trailing inter-character spacing
        # when real ink exists. Empty/mocked rows still respect the advance.
        width = right - min(0, left) if row.parts else advance
        return width <= self.maxw

    def _fit_rows(self, kind, text, span):
        units = _layout_units(text, mixed=(kind == 'm'))
        if not units:
            yield (kind, text, span)
            return
        offset = 0
        # Limit each trial to a plausible row length. This prevents a pasted
        # 10,000-character paragraph from allocating a single huge ink row.
        trial_limit = max(8, int(self.maxw / max(1, self.fs[kind])) * 4)
        while offset < len(units):
            stop = min(len(units), offset+trial_limit)
            whole = ''.join(units[offset:stop])
            if self._fits(kind, whole, span):
                best = stop
            else:
                lo, hi, best = offset+1, stop-1, offset
                while lo <= hi:
                    mid = (lo+hi)//2
                    if self._fits(kind, ''.join(units[offset:mid]), span):
                        best, lo = mid, mid+1
                    else:
                        hi = mid-1
            if best == offset:
                token = units[offset]
                if kind == 'm' and token.startswith('$') and token.endswith('$'):
                    yield ('f', token, span)
                else:
                    raise ValueError('文字单元超出画布：请减小字号或增大画布宽度。')
                offset += 1
                continue
            yield (kind, ''.join(units[offset:best]), span)
            offset = best

    def _plan(self):
        plan = []
        for (kind, text), span in zip(self.lines, self.source_spans):
            if kind in ('f', 'gap'):
                plan.append((kind, text, span))
            elif kind == 't':
                for seg in wrap(text, self.wrap_chars):
                    plan.extend(self._fit_rows(kind, seg, span))
            else:
                plan.extend(self._fit_rows(kind, text, span))
        return plan

    def _row_geometry(self, kind, row):
        _, top, _, bottom = row.bounds()
        if kind != 'f':
            top = min(0, top)
            bottom = max(bottom, math.ceil(self.fs[kind] * 0.82))
        padding = math.ceil((28 if kind == 'f' else 54 if kind == 'h' else 50)
                            * self.line_gap)
        return top, max(1, bottom-top), max(2, padding)

    def _row_heights(self, plan):
        for kind, text, span in plan:
            if kind == 'gap':
                yield math.ceil((self.LH['gap'] + 28) * self.line_gap)
                continue
            row, _ = self._layout_row(kind, text, span)
            _, height, padding = self._row_geometry(kind, row)
            yield height + padding

    def page_plans(self, page_height):
        """Keep an entire paragraph line or display formula on the same page."""
        groups = []
        page = []
        used = 220
        plan = self._plan()
        for row, height in zip(plan, self._row_heights(plan)):
            if page and used + height > page_height:
                groups.append(page)
                page, used = [], 220
            if page or row[0] != 'gap':
                page.append(row)
                used += height
        if page:
            groups.append(page)
        return groups or [plan]

    def render(self, out_path, *, plan=None):
        if plan is None:
            plan = self._plan()
        if self.maxw <= 0:
            raise ValueError('画布宽度必须大于左右边距之和。')
        height = 220 + sum(self._row_heights(plan))
        if os.path.splitext(out_path)[1].lower() in {'.jpg', '.jpeg'} and height > 65000:
            raise ValueError('长图超过 JPG 的高度限制。请开启长文分页或选择 PNG。')
        if self.page_w * height > 80_000_000:
            raise ValueError('单张图片过大。请开启长文分页，或将特长公式拆成多个公式块。')
        page = (make_image_paper(self.page_w, height, self.background_image, self.background_fit)
                if self.background_image else make_paper(self.page_w, height, seed=self.seed, paper=self.paper))
        if not self.background_image and self.paper_pattern != '空白纸':
            draw_paper_pattern(page, self.paper_pattern, self.paper)
        y = 70
        for kind, text, span in plan:
            if kind == 'gap':
                y += math.ceil((self.LH['gap'] + 28) * self.line_gap)
                continue
            row, advance = self._layout_row(kind, text, span)
            left, ink_top, right, _ = row.bounds()
            top, row_height, padding = self._row_geometry(kind, row)
            if row.parts:
                if right-min(0,left) > self.maxw:
                    raise ValueError('正文或行内公式超出画布，请调整字号或画布宽度。')
                # Place using the same exact ink bounds used by pagination.
                # Left/top overhang is retained rather than clipped.
                paste(page, row.alpha(), self.ml + max(0,left), y + ink_top-top,
                      color=self.ink)
            elif advance > self.maxw:
                raise ValueError('正文超出画布，请调整字号或画布宽度。')
            y += row_height + padding
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        if os.path.splitext(out_path)[1].lower() == '.png':
            page.save(out_path, 'PNG')
        else:
            page.save(out_path, 'JPEG', quality=95, subsampling=0)
        return page.size
