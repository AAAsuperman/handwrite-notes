# -*- coding: utf-8 -*-
"""手写笔记引擎（字体轮廓 + 低频位移场路线）。

为什么不用"骨架提取 + 逐笔重绘"：把字体笔画抽成中线再重画，字形必然走样，
汉字会又丑又抖。**直接用字体轮廓渲染，再叠一个低频位移场**，
字形完整、笔画清晰，"同字不同形"靠位移场实现 —— 这是看着最舒服的路线。

核心规则（都是踩坑换来的）：
  1. 清晰第一：不加高斯模糊、不做逐字旋转插值。
  2. 字体：中文/数字/希腊/符号统一用新叶念体；复杂公式结构用 mathtext + 手写英文字体。
  3. 粗细一致：固定墨色，符号不额外放大/加深。
  4. 同字不同形：低频位移场（汉字 amp 0.42，ASCII/数字 0.18）+ 轻微缩放，不旋转。
  5. 逐字符渲染：含符号的文字绝不能整串 draw.text。
  6. 符号垂直对齐分四类（度分秒贴右上 / 居中类对齐数字中线 / 希腊字母按基线 / 一二三按视觉中线）。
  7. 排版：按语义断行、孤行清零；公式行整行不折行。
  8. 纸张：暖白 (253,252,248)、极轻纹理，不做旧、不加暗角。
"""
import os, io, math, random
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont

from writer_profile import get_profile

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
def make_paper(w, h, seed):
    rng = np.random.default_rng(seed)
    base = np.zeros((h, w, 3), np.float32)
    base[..., 0], base[..., 1], base[..., 2] = PAPER
    small = rng.normal(0, 1.4, (max(2, h // 50), max(2, w // 50))).astype(np.float32)
    tex = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
    tex = cv2.GaussianBlur(tex, (0, 0), 2)[..., None]
    noise = rng.normal(0, 0.7, (h, w)).astype(np.float32)[..., None]
    return Image.fromarray(np.clip(base + tex + noise, 0, 255).astype(np.uint8))


# ----------------------------- 字形 -----------------------------
def char_alpha(ch, size, rng, mild=False, path=FONT_CJK, profile=None):
    """字体轮廓 + 低频位移场（不模糊、不旋转）。"""
    variation = get_profile(profile).variation
    font = _font(size, path)
    pad = int(size * 0.5)
    box = int(size * 2.6)
    tile = Image.new('L', (box, box), 0)
    ImageDraw.Draw(tile).text((pad, pad), ch, font=font, fill=255)
    a = np.array(tile, np.float32) / 255.0
    m = a > 0.30
    if m.any():
        ys, xs = np.nonzero(m)
        a = a[max(0, ys.min() - 2):min(a.shape[0], ys.max() + 3),
              max(0, xs.min() - 2):min(a.shape[1], xs.max() + 3)]
    h, w = a.shape
    # 幅度要小：抖过头会显假、看着不舒服
    amp = variation.latin_warp_px if (mild or ch.isascii()) else variation.cjk_warp_px
    gy, gx = max(2, h // 5), max(2, w // 5)
    fy = cv2.resize(np.array([[rng.gauss(0, 1) for _ in range(gx)] for _ in range(gy)],
                             np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
    fx = cv2.resize(np.array([[rng.gauss(0, 1) for _ in range(gx)] for _ in range(gy)],
                             np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    a = cv2.remap(a, xx + fx * amp, yy + fy * amp, cv2.INTER_LINEAR, borderValue=0)
    if not mild:
        sx = rng.uniform(*variation.scale_x)
        sy = rng.uniform(*variation.scale_y)
        nw, nh = max(2, int(round(w * sx))), max(2, int(round(h * sy)))
        if (nw, nh) != (w, h):
            a = cv2.resize(a, (nw, nh), interpolation=cv2.INTER_LANCZOS4)
    a = a * rng.uniform(*variation.ink_alpha)  # 同一支笔，极轻微浓淡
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


def paste(page, a, px, py, color=INK):
    px, py = int(round(px)), int(round(py))
    h, w = a.shape
    if px < 0 or py < 0 or px + w > page.width or py + h > page.height:
        return
    reg = np.array(page.crop((px, py, px + w, py + h))).astype(np.float32)
    al = np.clip(a, 0, 1)[..., None]
    out = reg * (1 - al) + np.array(color, np.float32) * al
    page.paste(Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)), (px, py))


# ----------------------------- 公式 -----------------------------
def formula_alpha(tex, size, rng, warp=None, profile=None):
    """LaTeX -> alpha。结构（根号/分式/大括号/上下限）用手绘排版器，
    字符交给 mathtext + 手写英文字体。整体再过一遍位移场。"""
    import hw_formula
    if warp is None:
        warp = get_profile(profile).variation.formula_warp_px
    return hw_formula.render_formula(tex, size, rng, warp=warp)


# ----------------------------- 逐字符渲染 -----------------------------
# 全角括号在新叶念体里字形很小、两侧留白很大，单独看像逗号 —— 渲染时换成半角并略放大
CHAR_MAP = {'（': '(', '）': ')', '［': '[', '］': ']', '｛': '{', '｝': '}'}
BRACKET = set('()[]{}')
BRACKET_SCALE = 1.14


def draw_line(page, x, y, text, size, rng, color=INK, profile=None):
    """逐字符渲染一行文字，返回结束 x。y 为基线。"""
    profile = get_profile(profile)
    variation = profile.variation
    cx = float(x)
    x0 = float(x)
    slope = rng.uniform(*variation.line_slope)  # 整行极轻微倾斜

    for ch in text:
        if ch == ' ':
            cx += size * 0.17
            continue
        if ch == '　':
            cx += size * 1.0
            continue
        ch = CHAR_MAP.get(ch, ch)

        # 下标 ₁ ₂：0.78 倍、底边对齐 size*0.90（0.98 会掉到字母下面悬空）
        if ch in ('₁', '₂', '₃', '₄'):
            base = {'₁': '1', '₂': '2', '₃': '3', '₄': '4'}[ch]
            a = char_alpha(base, size, rng, mild=True, profile=profile)
            a = cv2.resize(a, (max(2, int(a.shape[1] * 0.78)),
                               max(2, int(a.shape[0] * 0.78))),
                           interpolation=cv2.INTER_AREA)
            rz, cz = _rows_cols(a)
            py = int(y + (size * 0.90 - rz.max()) if len(rz) else y + size * 0.6)
            paste(page, a, int(cx + rng.uniform(-0.3, 0.3)), py, color)
            cx += a.shape[1] + size * 0.02
            continue

        is_dms = ch in DMS
        a = char_alpha(ch, size, rng, mild=(is_dms or ch.isascii()), profile=profile)
        if a.max() <= 0.02:
            cx += size * 0.5
            continue
        if ch in BRACKET:
            # 新叶念体的括号字形是极小的短撇（半角也一样），单独看像逗号
            # -> 括号改用手写英文字体的字形，视觉高度和汉字对齐
            a = char_alpha(ch, size * 1.02, rng, mild=True, path=FONT_MATH, profile=profile)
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
        yoff = (cx - x0) * slope + math.sin((cx - x0) / 300.0) * variation.line_wave_px
        paste(page, a, int(cx + rng.uniform(*variation.glyph_x_jitter_px)),
              py + int(yoff) + int(rng.uniform(*variation.glyph_y_jitter_px)), color)

        if len(cz):
            ink = cz.max() - cz.min() + 1
            if is_dms:
                cx += ink + size * 0.03          # 0.008 太紧会糊
            elif ch.isascii() or ch in CENTER or ch in LOW:
                cx += ink + size * 0.025
            else:
                cx += ink + size * 0.075 + rng.uniform(*variation.cjk_spacing_jitter_px)
        else:
            cx += size * 0.6
    return cx


def draw_mixed(page, x, y, text, rng, size, color=INK, math_scale=0.37, profile=None):
    """行内混排：$...$ 走公式排版，其余逐字符手写。"""
    profile = get_profile(profile)
    parts = text.split('$')
    cx = float(x)
    for i, part in enumerate(parts):
        if not part:
            continue
        if i % 2 == 1:
            a = formula_alpha('$' + part + '$', max(8, int(size * math_scale)), rng,
                               warp=profile.variation.formula_warp_px)
            paste(page, a, int(cx), int(y + size * 0.30 - a.shape[0] * 0.55), color)
            cx += a.shape[1] + size * 0.14
        else:
            cx = draw_line(page, int(cx), y, part, size, rng, color, profile=profile)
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
    return out


# ----------------------------- 页面 -----------------------------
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
                 wrap_chars=26, profile=None):
        self.page_w = page_w
        self.ml, self.mr = margin_l, margin_r
        self.maxw = page_w - margin_l - margin_r
        self.seed = seed
        self.wrap_chars = wrap_chars
        self.profile = get_profile(profile)
        self.lines = []

    def add(self, kind, text=''):
        self.lines.append((kind, text))
        return self

    # ---- 排版规划 ----
    def _plan(self):
        plan = []
        for kind, text in self.lines:
            if kind in ('f', 'gap', 'h'):
                plan.append((kind, text))
            elif kind == 't':
                for seg in wrap(text, self.wrap_chars):
                    plan.append(('t', seg))
            else:
                # 混排行不自动折行（公式片段不能拆），超宽由渲染时缩放兜底
                plan.append((kind, text))
        return plan

    def _measure(self, plan):
        h = 110
        for kind, text in plan:
            if kind == 'f':
                a = formula_alpha(text, self.FS['f'], random.Random(1), warp=0)
                if a.shape[1] > self.maxw:
                    a = cv2.resize(a, (self.maxw, max(2, int(a.shape[0] * self.maxw / a.shape[1]))),
                                   interpolation=cv2.INTER_AREA)
                h += max(self.LH['f'], a.shape[0] + 46) + 8
            else:
                h += self.LH.get(kind, 80)
        return h + 110

    def render(self, out_path):
        rng = random.Random(self.seed)
        plan = self._plan()
        page = make_paper(self.page_w, int(self._measure(plan)), seed=self.seed)
        y = 70
        last_bottom = 0
        for kind, text in plan:
            if kind == 'gap':
                y += self.LH['gap']
                last_bottom = y
                continue
            # 行与行之间至少留出间隙（公式紧贴上一行会糊成一片）
            y = max(y, last_bottom + (16 if kind in ('t', 'm', 'h') else 20))
            if kind == 'h':
                y += 26
                draw_line(page, self.ml + rng.uniform(-2, 2), y + self.FS['h'] * 0.8,
                          text, self.FS['h'], rng, profile=self.profile)
                last_bottom = y + self.FS['h'] + 4
                y = last_bottom + 10
                continue
            if kind in ('t', 'm'):
                base = y + self.FS[kind] * 0.86 + rng.uniform(-0.6, 0.6)
                x = self.ml + rng.uniform(-1.5, 1.5)
                if kind == 't':
                    draw_line(page, x, base, text, self.FS['t'], rng, profile=self.profile)
                else:
                    draw_mixed(page, x, base, text, rng, self.FS['m'], profile=self.profile)
                last_bottom = base + self.FS[kind] * 0.20
                y = last_bottom + 50 + rng.uniform(-0.8, 0.8)
                continue
            # 整行公式
            a = formula_alpha(text, self.FS['f'], rng,
                               warp=self.profile.variation.formula_warp_px)
            if a.shape[1] > self.maxw:
                s = self.maxw / a.shape[1]
                a = cv2.resize(a, (self.maxw, max(2, int(a.shape[0] * s))),
                               interpolation=cv2.INTER_AREA)
            paste(page, a, self.ml + 6 + int(rng.uniform(-2, 2)),
                  y + int(rng.uniform(-2, 2)))
            last_bottom = y + a.shape[0]
            y = last_bottom + 26 + rng.uniform(-0.8, 0.8)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        page.save(out_path, 'JPEG', quality=95, subsampling=0)
        return page.size
