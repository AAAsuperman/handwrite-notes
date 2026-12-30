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
import os, io, math, random, sys
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont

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

# ---- 笔画引擎开关（默认关闭，保持原行为）----
# True 时：汉字走 hw_stroke 的笔画中线渲染；ASCII / 公式仍走原字体轮廓
STROKE_MODE = False
STROKE_HAND = None      # hw_stroke.Hand 实例；None 用默认
STROKE_PEN = None       # hw_stroke.Pen 实例；None 用默认
_HS = None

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


def detect_rules(page, min_gap=28, max_gap=260):
    """从纸张图里找横线：返回 (首线 y, 线距) 或 None。

    做法：按行求"比整页中位数暗"的像素比例，取比例高的行做候选，
    再按间距聚类求中位间距。
    """
    import numpy as np
    g = np.asarray(page.convert("L"), dtype=np.float32)
    h, w = g.shape
    if h < 40 or w < 40:
        return None
    # 只看中间 70% 宽度，避开装订线/边缘
    band = g[:, int(w * 0.15):int(w * 0.85)]
    row = band.mean(axis=1)
    med = float(np.median(row))
    dark = (row < med - 6.0).astype(np.float32)
    # 3 行滑动平均，避免噪点
    k = np.ones(3, dtype=np.float32) / 3.0
    score = np.convolve(dark, k, mode="same")
    idx = np.nonzero(score > 0.55)[0]
    if len(idx) < 3:
        return None
    # 聚类成线（相邻行合并）
    groups, cur = [], [idx[0]]
    for v in idx[1:]:
        if v - cur[-1] <= 3:
            cur.append(v)
        else:
            groups.append(int(np.mean(cur)))
            cur = [v]
    groups.append(int(np.mean(cur)))
    if len(groups) < 3:
        return None
    gaps = np.diff(groups)
    gaps = gaps[(gaps >= min_gap) & (gaps <= max_gap)]
    if len(gaps) < 2:
        return None
    spacing = int(round(float(np.median(gaps))))
    # 首线：能整除到线距上的第一根
    return int(groups[0]), int(spacing)


def load_paper_image(path, w, h):
    """用自己的纸张照片当背景：按页面宽度缩放，高度不够就纵向平铺。"""
    from PIL import Image as _Image
    src = _Image.open(path).convert("RGB")
    # cover：等比放大到铺满，再居中裁切 —— 不平铺、不出接缝
    scale = max(w / float(src.width), h / float(src.height))
    sw, sh = max(w, int(round(src.width * scale))), max(h, int(round(src.height * scale)))
    big = src.resize((sw, sh), _Image.LANCZOS)
    left = (sw - w) // 2
    top = (sh - h) // 2
    return big.crop((left, top, left + w, top + h))


# ----------------------------- 字形 -----------------------------
def _is_hanzi(ch):
    return '\u3400' <= ch <= '\u9fff'


def _stroke_alpha(ch, size, rng):
    """用笔画引擎渲染一个汉字；取不到数据返回 None（调用方回退到字体）。"""
    global _HS
    if _HS is None:
        import hw_stroke
        _HS = hw_stroke
    import numpy as _np
    seed = int(rng.random() * 2_000_000_000)
    g = _np.random.default_rng(seed)
    res = _HS.render_char(ch, size, (0.0, 0.0), g,
                          STROKE_HAND or _HS.Hand(), STROKE_PEN or _HS.Pen())
    return None if res is None else res[0]


def char_alpha(ch, size, rng, mild=False, path=FONT_CJK, jitter=True):
    """字体轮廓 + 低频位移场（不模糊、不旋转）。

    STROKE_MODE 打开时，汉字改走笔画中线渲染（每笔单独抖动 + 笔压），
    字形不再来自字体文件；ASCII 与公式保持原路线。
    """
    if STROKE_MODE:
        a = _stroke_alpha(ch, size, rng)
        if a is not None:
            return a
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
    if not jitter:
        return a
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


def paste(page, a, px, py, color=INK, weight=0):
    if weight:
        kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
        shifted = cv2.dilate(a, kernel) if weight > 0 else cv2.erode(a, kernel)
        a = (a + shifted) * 0.5
    px, py = int(round(px)), int(round(py))
    h, w = a.shape
    if px < 0 or py < 0 or px + w > page.width or py + h > page.height:
        return
    reg = np.array(page.crop((px, py, px + w, py + h))).astype(np.float32)
    al = np.clip(a, 0, 1)[..., None]
    out = reg * (1 - al) + np.array(color, np.float32) * al
    page.paste(Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)), (px, py))


# ----------------------------- 公式 -----------------------------
GREEK_MAP = {
    "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta", "ε": r"\epsilon",
    "η": r"\eta", "θ": r"\theta", "λ": r"\lambda", "μ": r"\mu", "π": r"\pi",
    "ρ": r"\rho", "σ": r"\sigma", "τ": r"\tau", "φ": r"\phi", "ω": r"\omega",
    "Δ": r"\Delta", "Σ": r"\Sigma", "Ω": r"\Omega", "Φ": r"\Phi", "Λ": r"\Lambda",
    "≈": r"\approx", "×": r"\times", "÷": r"\div", "≤": r"\leq", "≥": r"\geq",
    "≠": r"\neq", "±": r"\pm", "∞": r"\infty", "→": r"\rightarrow",
}
FUNC_NAMES = ("arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
              "sin", "cos", "tan", "cot", "sec", "csc", "log", "ln", "exp", "max", "min", "lim")


def _strip_box_cmds(t: str) -> str:
    """去掉 \\boxed{..}/\\fbox{..}/\\framebox{..} 的方框，内容保留。"""
    for cmd in ("boxed", "fbox", "framebox"):
        key = "\\" + cmd
        i = 0
        while True:
            i = t.find(key, i)
            if i < 0:
                break
            j = i + len(key)
            while j < len(t) and t[j] == " ":
                j += 1
            if j < len(t) and t[j] == "{":
                depth, start = 0, j
                while j < len(t):
                    if t[j] == "{":
                        depth += 1
                    elif t[j] == "}":
                        depth -= 1
                        if depth == 0:
                            j += 1
                            break
                    j += 1
                t = t[:i] + t[start + 1:j - 1] + t[j:]
            else:
                t = t[:i] + t[j:]
    # 表格/边框命令直接去掉，但不删内容
    for junk in ("\\hline", "\\cline", "\\toprule", "\\midrule", "\\bottomrule"):
        t = t.replace(junk, "")
    return t


def normalize_overline(text):
    """Canonicalize pasted one-letter means; preserve wide accents."""
    import re
    text = re.sub(r'([A-Za-z])[\u0304\u0305]',r'\\bar{\1}',text)
    text = re.sub(r'[＼﹨\\]+(?:overline|bar)(?=[ \t{A-Z]|$)',lambda m: '\\'+m[0].lstrip('＼﹨\\'),text)
    text = re.sub(r'(?<![a-zA-Z\\])overline(?=[ \t]*\{|[ \t]+[A-Za-z]\b|[A-Z]\b)',lambda _: r'\overline',text)
    text = re.sub(r'\\(?:overline|bar)[ \t]*(?:\{[ \t]*([a-zA-Z])[ \t]*\}|([A-Za-z])(?![a-zA-Z]))',
                  lambda m: r'\bar{'+(m[1] or m[2])+'}',text)
    return text


def _read_tex_arg(s: str, i: int):
    """Read one TeX argument: a balanced {group}, a \\command, or one char."""
    n = len(s)
    while i < n and s[i].isspace():
        i += 1
    if i >= n:
        return None, i
    if s[i] == '{':
        depth = 0
        start = i
        while i < n:
            ch = s[i]
            if ch == '\\' and i + 1 < n:
                i += 2
                continue
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    return s[start:i + 1], i + 1
            i += 1
        return None, i
    if s[i] == '\\':
        start = i
        i += 1
        if i < n and s[i].isalpha():
            while i < n and s[i].isalpha():
                i += 1
        elif i < n:
            i += 1
        return s[start:i], i
    return s[i], i + 1


def _unwrap_tex_arg(arg: str) -> str:
    arg = arg.strip()
    if len(arg) >= 2 and arg[0] == '{' and arg[-1] == '}':
        return arg[1:-1]
    return arg


def _normalize_frac_args(tex: str) -> str:
    """Brace unbraced frac arguments and fold \\dfrac/\\tfrac to \\frac.

    matplotlib's mathtext mis-sizes shorthand such as \\frac1\\lambda (the
    numerator comes out full size), so normalise before layout.  Nested
    fractions are handled recursively.
    """
    import re
    pattern = re.compile(r'\\(frac|dfrac|tfrac)(?![A-Za-z])')
    out = []
    i, n = 0, len(tex)
    while i < n:
        if tex[i] == '\\':
            if i + 1 < n and tex[i + 1] == '\\':
                out.append('\\\\')
                i += 2
                continue
            match = pattern.match(tex, i)
            if match:
                first, j = _read_tex_arg(tex, match.end())
                if first is not None:
                    second, k = _read_tex_arg(tex, j)
                    if second is not None:
                        def inner(arg):
                            return _normalize_frac_args(_unwrap_tex_arg(arg))
                        out.append('\\frac{' + inner(first) + '}{' + inner(second) + '}')
                        i = k
                        continue
        out.append(tex[i])
        i += 1
    return ''.join(out)


def _sanitize_tex(tex: str) -> str:
    """把用户手写的 TeX 变成 matplotlib 认的写法。"""
    import re
    t = normalize_overline(tex.strip())
    if t.startswith("$") and t.endswith("$"):
        t = t[1:-1]
    t = _strip_box_cmds(t)
    # 全角 -> 半角
    trans = {"（": "(", "）": ")", "，": ",", "：": ":", "＝": "=", "＋": "+",
             "－": "-", "／": "/", "　": " ", "。": ".", "；": ";",
             "！": "!", "？": "?", "、": ",", "…": "..."}
    for k, v in trans.items():
        t = t.replace(k, v)
    # Unicode 希腊字母/运算符 -> 命令
    # 注意：命令后面紧跟字母会被粘成一个非法命令（ρxy -> \rhoxy），必须补空格
    for k, v in GREEK_MAP.items():
        t = re.sub(re.escape(k) + r"(?=[A-Za-z])", lambda m, _v=v: _v + " ", t)
        t = t.replace(k, v)
    # 函数名加反斜杠（没加的才加）
    for name in FUNC_NAMES:
        t = re.sub(r"(?<![\\a-zA-Z])" + name + r"(?![a-zA-Z])", lambda m: "\\" + m.group(0), t)
    # 分数参数统一补花括号（含 \frac1\lambda 这种省略写法），避免 mathtext
    # 把未加括号的分子排成正文大小。
    t = _normalize_frac_args(t)
    return t


def _warp_alpha(a, rng, amp=2.6):
    """给公式 alpha 加低频位移 + 微旋转 + 微缩放（人写同一式子不会完全重合）。"""
    import numpy as np
    import cv2
    h, w = a.shape
    if h < 6 or w < 6:
        return a
    # 传进来的是 random.Random，这里另开一个 numpy 生成器
    rng = np.random.default_rng(int(rng.random() * 2_000_000_000))
    # 低频位移场
    gh, gw = max(2, h // 28), max(2, w // 28)
    fy = rng.normal(0.0, amp, size=(gh + 1, gw + 1)).astype(np.float32)
    fx = rng.normal(0.0, amp, size=(gh + 1, gw + 1)).astype(np.float32)
    fy = cv2.resize(fy, (w, h), interpolation=cv2.INTER_CUBIC)
    fx = cv2.resize(fx, (w, h), interpolation=cv2.INTER_CUBIC)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    out = cv2.remap(a.astype(np.float32), xx + fx, yy + fy, cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    # 微旋转 + 微缩放
    ang = rng.uniform(-1.1, 1.1)
    sc = rng.uniform(0.985, 1.015)
    M = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), ang, sc)
    out = cv2.warpAffine(out, M, (w, h), flags=cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return np.clip(out, 0.0, 1.0)


_MATH_SIZE_CACHE = {}


def _text_glyph_h(ch: str, size: float, font_path: str = None) -> float:
    """汉字字体里某个字的实际墨高（px）。"""
    try:
        f = ImageFont.truetype(font_path or FONT_CJK, max(8, int(round(size))))
        x0, y0, x1, y1 = f.getbbox(ch)
        return float(y1 - y0)
    except Exception:
        return size * 0.88


def _match_math_size(size: float, font_path: str = None) -> float:
    """返回让 mathtext 里的 X 和汉字 X 视觉等高的字号。"""
    key = (round(size, 1), font_path or FONT_CJK)
    if key in _MATH_SIZE_CACHE:
        return _MATH_SIZE_CACHE[key]
    # 目标：公式里的 E/X 高度 ≈ 汉字字符高度的 85%（手写笔记里变量和汉字差不多大）
    want = 0.79 * _text_glyph_h('国', size, font_path)
    probe = size
    got = 0.0
    try:
        a = _mathtext_alpha('$X$', probe, _no_warp=True)
        if a is not None:
            got = float(a.shape[0])
    except Exception:
        got = 0.0
    if got <= 0:
        factor = 1.0
    else:
        factor = want / got
    factor = max(0.55, min(1.9, factor))
    _MATH_SIZE_CACHE[key] = size * factor
    return _MATH_SIZE_CACHE[key]


def _mathtext_alpha(tex, size, _no_warp=False):
    """用 matplotlib mathtext 官方排版渲染公式，返回 alpha（位置不会错乱）。"""
    import numpy as np
    from matplotlib.mathtext import MathTextParser
    from matplotlib.font_manager import FontProperties
    _init_mathtext()
    body = "$" + _sanitize_tex(tex).strip("$") + "$"
    dpi = 100
    parser = MathTextParser('agg')
    try:
        res = parser.parse(body, dpi=dpi, prop=FontProperties(size=size))
        # matplotlib >= 3.9 返回 4 个值（width, height, depth, image），更早是 5 个
        image = res[-1]
    except Exception:
        return None
    a = np.asarray(image, dtype=np.float32) / 255.0
    if _no_warp:
        a = a.astype(np.float32)
    if a.size == 0 or a.max() < 0.02:
        return None
    ys, xs = np.nonzero(a > 0.06)
    if len(ys) == 0:
        return None
    return np.clip(a[ys.min():ys.max() + 1, xs.min():xs.max() + 1], 0, 1)


FRAC_STYLE = "竖式"      # "竖式" = 分数线上下；"横式" = a/b


import re as _re_mod


def _need_paren(s: str) -> bool:
    """分子/分母需要额外加括号吗？单个原子、函数调用、已带括号的都不需要。"""
    import re
    t = s.strip()
    if not t:
        return False
    if len(t) == 1 or re.fullmatch(r"[A-Za-z0-9]+", t):
        return False
    if _re_mod.match(r"\\?(sin|cos|tan|cot|log|ln|exp|max|min|sqrt)\b", t):
        return False
    return not _wrapped(t)


def _wrapped(s: str) -> bool:
    """整个式子已经被一对括号包住（或只有一个字符）就不用再加括号。"""
    t = s.strip()
    if len(t) <= 1:
        return True
    if not (t.startswith("(") and t.endswith(")")):
        return False
    depth = 0
    for i, ch in enumerate(t):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0 and i != len(t) - 1:
                return False
    return True


def _frac_to_inline(tex: str) -> str:
    """把 \\frac{A}{B} 改写成 (A)/(B)，嵌套也处理。"""
    out = []
    i = 0
    n = len(tex)
    while i < n:
        if tex.startswith("\\frac", i):
            j = i + 5
            while j < n and tex[j] == " ":
                j += 1
            args = []
            for _ in range(2):
                if j < n and tex[j] == "{":
                    depth = 0
                    start = j
                    while j < n:
                        if tex[j] == "{":
                            depth += 1
                        elif tex[j] == "}":
                            depth -= 1
                            if depth == 0:
                                j += 1
                                break
                        j += 1
                    args.append(tex[start + 1:j - 1])
                elif j < n:
                    args.append(tex[j])
                    j += 1
                else:
                    args.append("")
            a = _frac_to_inline(args[0])
            b = _frac_to_inline(args[1])
            if _need_paren(a):
                a = "\\left(" + a + "\\right) "
            if _need_paren(b):
                b = "\\left(" + b + "\\right) "

            out.append(a + "/" + b)
            i = j
            continue
        out.append(tex[i])
        i += 1
    return "".join(out)


def erase_frame_lines(a, thr=0.55):
    """把公式渲染结果里"贴边的长直线"（方框/表格线）抹掉，内容不动。"""
    import numpy as np
    if a is None or a.ndim != 2 or a.shape[0] < 8 or a.shape[1] < 8:
        return a
    out = a.copy()
    h, w = out.shape
    ink = out > 0.35

    def row_cov(y):
        return ink[y].sum() / float(w)

    def col_cov(x):
        return ink[:, x].sum() / float(h)

    # 上下各扫 4 像素，找横线
    for y in list(range(0, min(4, h))) + list(range(max(0, h - 4), h)):
        if row_cov(y) > thr:
            out[y, :] = 0.0
    # 左右各扫 4 像素，找竖线
    for x in list(range(0, min(4, w))) + list(range(max(0, w - 4), w)):
        if col_cov(x) > thr:
            out[:, x] = 0.0
    return out


def _vary_math_marks(alpha, generator, strength, size):
    """Vary each isolated mark within its bounds, grouping paired equals strokes."""
    import cv2
    import numpy as np

    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        (alpha > .06).astype(np.uint8), connectivity=8)
    height, width = alpha.shape
    result = alpha.copy()
    bars = {}
    for label in range(1, count):
        x, y, w, h, area = map(int, stats[label])
        if area < 5 or max(w, h) > size * 1.65:
            continue
        if w > 2.5 * h:
            # Only vary short horizontal strokes when they form an equals sign.
            key = (x, w)
            previous = bars.get(key)
            bars[key] = (label, y, h)
            if not previous or w > size or not 1.05*h < y-previous[1] < .85*w:
                continue
            first, top, thickness = previous
            if abs(thickness-h) > 1:
                continue
            ids = (first, label)
            h, y = y+h-top, top
            del bars[key]
        else:
            if h < .24*size or w < 3:
                continue
            ids = (label,)
        # Keep the original layout box. Map each mark within it in one pass.
        region = np.s_[y:y+h, x:x+w]
        local = labels[region]
        if np.any((local != 0) & ~np.isin(local, ids)):
            continue
        tile = alpha[region]
        yy, xx = np.indices(tile.shape, dtype=np.float32)
        cx, cy = (w-1)/2, (h-1)/2
        u, v = (xx-cx)/max(cx,1), (yy-cy)/max(cy,1)
        lean, bow, tilt, pressure, stretch = generator.uniform(-1, 1, 5)
        amount = min(1.4, strength) * min(1., size/30)
        if len(ids) == 2:
            # Both lines share the same slope, length and curvature.
            dy = (tilt*.025*w*u + bow*.015*w*(1-u*u))*amount
            dx = u*(.018+.018*stretch)*w*amount
        elif h > 1.6*w:
            dx = (lean*.047*h*v + bow*.105*w*(1-v*v))*amount
            dy = v*(.016+.016*stretch)*h*amount
        else:
            dx = (lean*.067*w*v + bow*.055*w*(1-v*v))*amount
            dy = (tilt*.052*h*u + stretch*.047*h*(1-u*u))*amount
        # Keep the endpoints inside tight glyph bounds, including superscripts.
        if len(ids) != 2:
            dx *= np.clip((1-np.abs(u))*3.5,0,1)
        dy *= np.clip((1-np.abs(v))*3.5,0,1)
        warped = cv2.remap(tile, (xx+dx).astype('f'), (yy+dy).astype('f'),
                           cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
        result[region] = np.clip(warped * (1 + .09*pressure*amount), 0, 1)
    return result


def _pen_math(a, rng, strength, size):
    """Vary ink width and local slant while keeping the typeset anchors."""
    import cv2
    import numpy as np
    if strength <= 0:
        return a
    g = np.random.default_rng(int(rng.random()*2**32))
    a = _vary_math_marks(a, g, strength, size)
    h,w = a.shape
    yy,xx = np.indices((h,w), dtype=np.float32)
    def field(step):
        return cv2.resize(g.uniform(-1,1,(max(2,h//step+1),max(2,w//step+1))).astype('f'),(w,h),interpolation=cv2.INTER_CUBIC)
    scale = min(1.5, size/42)*strength
    # Protect thin radical roofs and fraction bars from disappearing.
    ink = cv2.dilate(a,cv2.getStructuringElement(cv2.MORPH_CROSS,(3,3)))
    pressure = np.clip((.045+.04*field(13))*scale,0,.74)
    a = a+(ink-a)*pressure
    dx = (.82*field(23)+.18*field(7))*scale
    dy = (.68*field(32)+.17*field(9))*scale
    # Carry the pen gently along a continuous baseline across longer expressions.
    if w > 3*size:
        dy += field(max(2, round(size*3))) * scale * 1.1
    taper = np.clip(np.minimum.reduce([xx,yy,w-1-xx,h-1-yy])/4,0,1)
    return np.clip(cv2.remap(a,xx+dx*taper,yy+dy*taper,cv2.INTER_CUBIC),0,1)


def formula_alpha(tex, size, rng, warp=0.55):
    """LaTeX -> alpha。

    统一用 matplotlib mathtext 官方排版：括号/分式/上下标的位置由 TeX 引擎算，
    不会出现"分数线压在括号上、A/2 的分母掉到底下"这类自绘结构的错位。
    笔画模式下再压细、略缩，让公式的线宽和手写正文一致。
    """
    import numpy as np
    tex = normalize_overline(tex)
    tex = _normalize_frac_args(tex)
    if FRAC_STYLE == "横式":
        try:
            tex = _frac_to_inline(tex)
        except Exception:
            pass
    _is_matrix = "matrix" in tex
    if _is_matrix or (STROKE_MODE and not any(c in tex for c in "\\^_")):
        try:
            import numpy as _np
            _g = _np.random.default_rng(int(rng.random() * 2_000_000_000))
            _sz = size * 0.94
            if _is_matrix:
                import hw_stroke as strokes
                tex = _re_mod.sub(r"\\begin\{([bp]?matrix)\}(.*?)\\end\{\1\}",
                                  lambda m: chr(92)+m[1]+"{"+m[2]+"}", tex, flags=_re_mod.S)
                hand = STROKE_HAND if STROKE_MODE else strokes.Hand()
                pen = STROKE_PEN if STROKE_MODE else strokes.Pen()
            else:
                hand, pen = STROKE_HAND, STROKE_PEN
            a_stroke = stroke_tex_alpha(tex, _sz, _g, hand, pen)
            if a_stroke is not None:
                return _np.clip(a_stroke, 0.0, 1.0)
        except Exception:
            pass
    # 整行公式（含分式/求和）要按显示字号放大，行内才用 1.06
    boost = 1.02 if ("\\frac" in tex or "\\sum" in tex or "\\sqrt" in tex or "\\int" in tex) else (1.06 if STROKE_MODE else 1.05)
    size = _match_math_size(size * boost)
    a = _mathtext_alpha(tex, size)
    if a is None:
        # TeX 解析失败（命令不支持等）：退回逐字符渲染，保证有输出
        import hw_formula
        return hw_formula.render_formula(tex, size, rng, warp=warp)
    # 竖式分式层数一多，整块会撑得比正文大很多 —— 按高度封顶
    import cv2
    cap = size * 3.8
    if a.shape[0] > cap:
        scale = cap / float(a.shape[0])
        a = cv2.resize(a, (max(2, int(a.shape[1] * scale)), max(2, int(cap))),
                       interpolation=cv2.INTER_AREA)
    # MathText produces tight glyph bounds, so accents are not frame edges.
    if r"\bar{" in tex or r"\overline" in tex:
        a = np.pad(a,((2,2),(1,1)))
    if warp and (r"\Phi" in tex or "Φ" in tex):
        # Replace only matching full-size glyphs. Leave scripts and adjacent ink intact.
        ref = _mathtext_alpha(r"$\Phi$",size)
        if ref is not None and all(x>=y for x,y in zip(a.shape,ref.shape)):
            h,w = ref.shape
            score = 1-cv2.matchTemplate(a,ref,cv2.TM_SQDIFF_NORMED)
            for _ in range(tex.count(r"\Phi")+tex.count("Φ")):
                if score.max() < .91:
                    break
                y,x = np.unravel_index(score.argmax(),score.shape)
                score[max(0,y-h):y+h,max(0,x-w):x+w] = -1
                tile = a[y:y+h,x:x+w]
                tile[ref>.01] = 0
                layer = np.zeros((h*3,w*3),np.uint8)
                pen = max(3,round(h*.26))
                cv2.ellipse(layer,(int(w*1.48),int(h*1.5)),(int(w*1.22),int(h*.84)),
                            rng.uniform(-14,-7),0,365,255,pen,cv2.LINE_AA)
                cv2.line(layer,(int(w*1.8),pen//2),(int(w*1.18),3*h-1-pen//2),255,pen,cv2.LINE_AA)
                np.maximum(tile,cv2.resize(layer,(w,h),interpolation=cv2.INTER_AREA)/255.,out=tile)
    if warp and tex.strip("$ ").startswith(r"\sqrt"):
        # Bridge small vertical gaps where the radical meets its roof.
        mask = cv2.morphologyEx(a,cv2.MORPH_OPEN,np.ones((1,max(9,int(size*.42))),np.uint8))
        mask[4:,:] = 0
        closed = cv2.morphologyEx(a,cv2.MORPH_CLOSE,np.ones((5,1),np.uint8),borderType=cv2.BORDER_REPLICATE)
        a = np.where(cv2.dilate(mask,np.ones((9,3),np.uint8))>.4,closed,a)
    if warp:
        # Reduce the heavy stems in the math font without thinning short accents.
        core = cv2.erode(a,cv2.getStructuringElement(cv2.MORPH_CROSS,(3,3)))
        thick = cv2.dilate(core,np.ones((3,3),np.uint8))
        a = a-(a-core)*thick*.69
    return _pen_math(a, rng, warp/0.55, size)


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


def draw_line(page, x, y, text, size, rng, color=INK, font_path=FONT_CJK, char_gap=1.0, weight=0, jitter=True, place=paste):
    """逐字符渲染一行文字，返回结束 x。y 为基线。"""
    cx = float(x)
    x0 = float(x)
    slope = rng.uniform(-0.0012, 0.0012)      # 整行极轻微倾斜

    for ch in text:
        if ch == ' ':
            cx += size * 0.17
            continue
        if ch == '\t':
            cx += size * 0.68
            continue
        if ch == '　':
            cx += size * 1.0
            continue
        ch = CHAR_MAP.get(ch, ch)
        if _is_garbage(ch):
            cx += size * 0.30            # 占位留白，但不画方框
            continue
        use_font = _pick_font(ch, font_path)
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
            place(page, a, int(cx + rng.uniform(-0.3, 0.3)), py, color, weight)
            cx += a.shape[1] + size * 0.02
            continue

        is_dms = ch in DMS
        # ASCII 在汉字字体里偏小：放大到和汉字视觉等高
        _sz = size * 1.05 if ch.isascii() else size
        a = char_alpha(ch, _sz, rng, mild=(is_dms or ch.isascii()), path=use_font, jitter=jitter)
        if a.max() <= 0.02:
            cx += size * 0.5
            continue
        if ch in BRACKET:
            # 新叶念体的括号字形是极小的短撇（半角也一样），单独看像逗号
            # -> 括号改用手写英文字体的字形；该字形原本比汉字高一头，
            # 收到 0.86 倍视觉高度才和汉字齐平，笔触也不会显得过粗。
            a = char_alpha(ch, size * 0.86, rng, mild=True, path=FONT_MATH, jitter=jitter)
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
        yoff = (cx - x0) * slope + math.sin((cx - x0) / 300.0) * 0.35
        place(page, a, int(cx + rng.uniform(-0.35, 0.35)),
              py + int(yoff) + round(rng.uniform(-.95, .95)) if jitter else py, color, weight)

        if len(cz):
            ink = (cz.max() - cz.min() + 1) * char_gap
            if is_dms:
                cx += ink + size * 0.03          # 0.008 太紧会糊
            elif ch.isascii() or ch in CENTER or ch in LOW:
                cx += ink + size * 0.025
            else:
                cx += ink + size * 0.145 + rng.uniform(-0.55, 0.7)
        else:
            cx += size * 0.6 * char_gap
    return cx


def draw_mixed(page, x, y, text, rng, size, color=INK, math_scale=1.18, font_path=FONT_CJK, char_gap=1.0, weight=0, jitter=True, math_strength=1.0, place=paste):
    """行内混排：$...$ 走公式排版，其余逐字符手写。"""
    parts = text.split('$')
    cx = float(x)
    for i, part in enumerate(parts):
        if not part:
            continue
        if i % 2 == 1:
            # 行内公式：笔画模式先用笔画排版（和正文同一支笔），失败再用同族字体
            a = formula_alpha("$"+part+"$", round(size*.94), rng, warp=.55*math_strength)
            # Anchor the body of accented letters at the same baseline as X.
            shift = 0
            if r'\bar{' in part and not any(k in part for k in (r'\frac',r'\sqrt','_','^')):
                plain = _mathtext_alpha('$'+part.replace(r'\bar','')+'$',_match_math_size(round(size*.94)*1.05))
                if plain is not None:
                    shift = max(0,a.shape[0]-plain.shape[0])*.48
            place(page, a, int(cx), int(y+size*.415-a.shape[0]*.50-shift), color, weight)
            cx += a.shape[1] + size * 0.14
        else:
            cx = draw_line(page, int(cx), y, part, size, rng, color, font_path=font_path, char_gap=char_gap,
                           weight=weight, jitter=jitter, place=place)
    return cx


def _split_tex(tex: str, max_chars: int):
    """把过长的整行公式按顶层关系符折行（在 = + - 之前断开）。"""
    body = tex.strip()
    if body.startswith('$') and body.endswith('$'):
        body = body[1:-1]
    # 切点：顶层（不在花括号里）的 = + - 
    cuts = []
    depth = 0
    for i, ch in enumerate(body):
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
        elif depth == 0 and ch in '=' and i > 0:
            cuts.append(i)
    pieces = []
    last = 0
    for c in cuts:
        pieces.append(body[last:c].strip())
        last = c
    pieces.append(body[last:].strip())
    pieces = [p for p in pieces if p]

    # 贪心合并，每段不超过 max_chars
    lines, cur = [], ''
    for p in pieces:
        cand = (cur + p) if cur else p
        if cur and len(cand) > max_chars:
            lines.append(cur)
            cur = p
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return ['$' + x + '$' for x in lines]


GREEK_TO_UNI = {
    'alpha': 'α', 'beta': 'β', 'gamma': 'γ', 'delta': 'δ', 'epsilon': 'ε', 'eta': 'η',
    'theta': 'θ', 'lambda': 'λ', 'mu': 'μ', 'pi': 'π', 'rho': 'ρ', 'sigma': 'σ',
    'tau': 'τ', 'phi': 'φ', 'omega': 'ω', 'Delta': 'Δ', 'Sigma': 'Σ', 'Omega': 'Ω',
}
COMPLEX_CMDS = ('\\frac', '\\sqrt', '\\iint', '\\iiint', '\\int', '\\sum',
                '\\prod', '\\lim', '\\begin', '\\left', '\\right', '\\matrix')


def _parse_math_units(body: str):
    """把简单 LaTeX 拆成 (字符, 升降级别)。复杂结构返回 None。"""
    for cmd in COMPLEX_CMDS:
        if cmd in body:
            return None
    units = []
    i, n = 0, len(body)
    while i < n:
        c = body[i]
        if c == '\\':
            j = i + 1
            while j < n and body[j].isalpha():
                j += 1
            name = body[i + 1:j]
            if name in GREEK_TO_UNI:
                units.append((GREEK_TO_UNI[name], 0))
            elif name in ('sin', 'cos', 'tan', 'log', 'ln', 'exp', 'max', 'min', 'cov', 'var'):
                for chx in name:
                    units.append((chx, 0))
            elif name in ('left', 'right', 'mathrm', 'text'):
                pass
            elif name == 'cdot':
                units.append(('·', 0))
            elif name == 'times':
                units.append(('×', 0))
            i = j
            continue
        if c in '^_':
            i += 1
            if i < n and body[i] == '{':
                depth, start = 0, i
                while i < n:
                    if body[i] == '{':
                        depth += 1
                    elif body[i] == '}':
                        depth -= 1
                        if depth == 0:
                            i += 1
                            break
                    i += 1
                grp = body[start + 1:i - 1]
            else:
                grp = body[i]
                i += 1
            for chx in grp:
                units.append((chx, 1 if c == '^' else -1))
            continue
        if c in '{} ':
            i += 1
            continue
        units.append((c, 0))
        i += 1
    return units


def font_math_alpha(tex: str, size: float, rng, font_path: str = None, jitter: bool = True):
    """行内公式：和正文同一套字体逐字排，步进按"墨宽+小间距"（字体是全角的）。"""
    import numpy as np
    body = tex.strip()
    if body.startswith('$') and body.endswith('$'):
        body = body[1:-1]
    units = _parse_math_units(body)
    if not units:
        return None

    small = size * 0.62
    glyphs = []
    for ch, lv in units:
        sz = small if lv else size
        try:
            a = char_alpha(ch, sz, rng, path=font_path or FONT_CJK, jitter=jitter)
        except Exception:
            return None
        if a is None or getattr(a, 'size', 0) == 0:
            return None
        glyphs.append((a, sz, lv))

    # 步进按墨宽（全角字体的 getlength 会把字母排得极宽）
    widths = [g[0].shape[1] + size * 0.05 for g in glyphs]

    try:
        _f = ImageFont.truetype(font_path or FONT_CJK, max(8, int(round(size))))
        asc, desc = _f.getmetrics()
    except Exception:
        asc, desc = int(size), int(size * 0.3)
    pad = max(3, int(size * 0.10))
    top = pad + int(size * 0.34)
    bottom = pad + int(size * 0.24)
    H = int(asc + desc + top + bottom)
    W = int(sum(widths)) + 8
    canvas = np.zeros((H, W), np.float32)
    baseline = asc + top

    import hw_stroke as _S2
    x = 0.0
    for (a, sz, lv), w in zip(glyphs, widths):
        dy = -size * 0.30 if lv > 0 else (size * 0.18 if lv < 0 else 0.0)
        _S2.blit(canvas, np.asarray(a, dtype=np.float32), int(x),
                 int(baseline + dy - a.shape[0]))
        x += w

    m = canvas > 0.04
    if not m.any():
        return None
    ys, xs = np.nonzero(m)
    return np.clip(canvas[ys.min():ys.max() + 1, xs.min():xs.max() + 1], 0, 1)


BIGOPS = {"sum": "∑", "prod": "∏", "int": "∫", "iint": "∬", "iiint": "∭", "oint": "∮"}
ACCENTS = ("hat", "bar", "tilde", "vec")


def _read_group(tex, i):
    """读 {..} 分组或单字符，返回 (内容, 新位置)。"""
    n = len(tex)
    while i < n and tex[i] == " ":
        i += 1
    if i < n and tex[i] == "{":
        depth, start = 0, i
        while i < n:
            if tex[i] == "{":
                depth += 1
            elif tex[i] == "}":
                depth -= 1
                if depth == 0:
                    i += 1
                    break
            i += 1
        return tex[start + 1:i - 1], i
    # 参数是命令（如 \hat\mu 里的 \mu）时，整条命令当一个参数
    if i < n and tex[i] == "\\":
        j = i + 1
        while j < n and tex[j].isalpha():
            j += 1
        return tex[i:j], j
    if i < n:
        return tex[i], i + 1
    return "", i


def _tex_tokens2(tex):
    """LaTeX -> token 列表：ch / frac / sqrt / accent / bigop。"""
    toks = []
    i, n = 0, len(tex)
    while i < n:
        c = tex[i]
        if c == "\\":
            j = i + 1
            while j < n and tex[j].isalpha():
                j += 1
            name = tex[i + 1:j]
            i = j
            if name == "frac":
                a, i = _read_group(tex, i)
                b, i = _read_group(tex, i)
                toks.append(("frac", a, b))
            elif name == "sqrt":
                a, i = _read_group(tex, i)
                toks.append(("sqrt", a))
            elif name in ("pmatrix", "bmatrix", "vmatrix", "Bmatrix", "Vmatrix", "matrix"):
                body, i = _read_group(tex, i)
                rows = [[c.strip() for c in r.split("&")] for r in body.split("\\\\")]
                rows = [r for r in rows if any(c for c in r)]
                if not rows:
                    return None
                toks.append(("matrix", rows, name))
            elif name in ACCENTS:
                a, i = _read_group(tex, i)
                toks.append(("accent", name, a))
            elif name in BIGOPS:
                sub = sup = ""
                while i < n and tex[i] in "_^ ":
                    if tex[i] == " ":
                        i += 1
                        continue
                    kind = tex[i]
                    i += 1
                    grp, i = _read_group(tex, i)
                    if kind == "_":
                        sub = grp
                    else:
                        sup = grp
                toks.append(("bigop", BIGOPS[name], sub, sup))
            elif name in ("mathrm", "text", "mathbf"):
                grp, i = _read_group(tex, i)
                inner = _tex_tokens2(grp)
                if inner is None:
                    return None
                toks.extend(inner)
            elif name in ("left", "right", "displaystyle", "limits", "nolimits"):
                pass
            elif name in ("quad", "qquad", ",", ";", ":", "!", " ", ""):
                toks.append(("ch", " ", 0))
            elif name in GREEK_TO_UNI:
                toks.append(("ch", GREEK_TO_UNI[name], 0))
            elif name in ("sin", "cos", "tan", "cot", "log", "ln", "exp", "max", "min", "cov", "var", "arcsin"):
                for chx in name:
                    toks.append(("ch", chx, 0))
            elif name == "cdot":
                toks.append(("ch", "·", 0))
            elif name in ("dots", "ldots", "cdots"):
                toks.append(("ch", "…", 0))
            elif name == "times":
                toks.append(("ch", "×", 0))
            else:
                return None
            continue
        if c in "^_":
            i += 1
            grp, i = _read_group(tex, i)
            for chx in grp:
                toks.append(("ch", chx, 1 if c == "^" else -1))
            continue
        if c in "{} ":
            i += 1
            continue
        toks.append(("ch", c, 0))
        i += 1
    return toks


def _accent_image(kind, body, size, rng):
    """给字加帽子/横线/波浪/箭头（手画）。"""
    import numpy as np
    import hw_stroke as S
    h, w = body.shape
    pad = int(size * 0.34)
    img = np.zeros((h + pad, w), np.float32)
    S.blit(img, body, 0, pad)
    top = pad - int(size * 0.06)
    lw = max(2.0, size * 0.05)
    # 按墨迹居中（不然帽子会画到字旁边）
    cols = np.nonzero((body > 0.3).any(axis=0))[0]
    if len(cols):
        x0, x1 = int(cols[0]), int(cols[-1]) + 1
    else:
        x0, x1 = 0, w
    cw = max(8.0, float(x1 - x0))
    if kind == "hat":
        pts = [[x0 + cw * 0.18, top], [x0 + cw * 0.5, top - size * 0.13], [x0 + cw * 0.82, top]]
        S.stroke_line(img, pts, lw, rng)
    elif kind == "bar":
        S.stroke_line(img, [[x0 + cw * 0.10, top - size * 0.06], [x0 + cw * 0.90, top - size * 0.06]], lw, rng)
    elif kind == "tilde":
        pts = [[x0 + cw * 0.10, top - size * 0.02], [x0 + cw * 0.35, top - size * 0.10],
               [x0 + cw * 0.65, top - size * 0.02], [x0 + cw * 0.90, top - size * 0.08]]
        S.stroke_line(img, pts, lw, rng)
    else:  # vec
        S.stroke_line(img, [[w * 0.25, top - size * 0.04], [w * 0.75, top - size * 0.04]], lw, rng)
        S.stroke_line(img, [[w * 0.66, top - size * 0.12], [w * 0.78, top - size * 0.05],
                            [w * 0.66, top + size * 0.02]], lw, rng)
    return img


def stroke_tex_alpha(tex: str, size: float, rng, hand, pen, level=0):
    """用笔画引擎排一个式子（分式/根号/重音/求和积分）。排不了返回 None。"""
    import numpy as np
    import hw_stroke as S

    body = tex.strip()
    if body.startswith('$') and body.endswith('$'):
        body = body[1:-1]
    toks = _tex_tokens2(body)
    if not toks:
        return None

    small = size * (0.66 if level else 1.0)
    items = []      # (贴图, 宽, 相对基线的顶边 y)

    for t in toks:
        kind = t[0]

        if kind == 'frac':
            num = stroke_tex_alpha(t[1], size * 0.78, rng, hand, pen, level + 1)
            den = stroke_tex_alpha(t[2], size * 0.78, rng, hand, pen, level + 1)
            if num is None or den is None:
                return None
            import cv2
            bar = max(2, int(round(size * 0.055)))
            gap = int(size * 0.09)
            w = max(num.shape[1], den.shape[1]) + int(size * 0.30)
            h = num.shape[0] + den.shape[0] + bar + gap * 2
            img = np.zeros((h, w), np.float32)
            S.blit(img, num, (w - num.shape[1]) // 2, 0)
            bar_y = num.shape[0] + gap
            cv2.line(img, (int(size * 0.06), bar_y), (w - int(size * 0.06), bar_y), 1.0, bar)
            S.blit(img, den, (w - den.shape[1]) // 2, bar_y + bar + gap)
            axis = size * 0.26
            items.append((img, w + size * 0.10, -(num.shape[0] + gap + bar // 2) + axis))
            continue

        if kind == 'sqrt':
            inner = stroke_tex_alpha(t[1], size * 0.92, rng, hand, pen, level)
            if inner is None:
                return None
            h, w = inner.shape
            pad_l = int(size * 0.42)
            img = np.zeros((h + int(size * 0.16), w + pad_l + 4), np.float32)
            S.blit(img, inner, pad_l, int(size * 0.12))
            top = int(size * 0.14)
            lw = max(2.0, size * 0.05)
            S.stroke_line(img, [[size * 0.04, h * 0.72], [size * 0.16, h * 0.80],
                                [size * 0.30, h * 0.30], [size * 0.40, top]], lw, rng)
            S.stroke_line(img, [[size * 0.40, top], [pad_l + w, top + 1]], lw, rng)
            items.append((img, img.shape[1] + size * 0.10, 0.0))
            continue

        if kind == 'accent':
            base = stroke_tex_alpha(t[2], small, rng, hand, pen, level)
            if base is None:
                return None
            img = _accent_image(t[1], base, small, rng)
            items.append((img, img.shape[1], -img.shape[0]))
            continue

        if kind == 'matrix':
            rows, env = t[1], t[2]
            cell_sz = size * 0.80
            grid = []
            for r in rows:
                row_imgs = []
                for c in r:
                    img = stroke_tex_alpha(c, cell_sz, rng, hand, pen, level + 1) if c else None
                    row_imgs.append(img)
                grid.append(row_imgs)
            ncol = max(len(r) for r in grid)
            col_w = [0] * ncol
            row_h = []
            for r in grid:
                hmax = 0
                for j, img in enumerate(r):
                    if img is None:
                        continue
                    col_w[j] = max(col_w[j], img.shape[1])
                    hmax = max(hmax, img.shape[0])
                row_h.append(hmax or int(cell_sz * 0.6))
            gap_x, gap_y = int(size * 0.42), int(size * 0.30)
            W = sum(col_w) + gap_x * (ncol - 1)
            H = sum(row_h) + gap_y * (len(grid) - 1)
            pad_b = int(size * 0.50) if env in ("pmatrix", "bmatrix", "vmatrix", "Bmatrix", "Vmatrix") else 0
            img = np.zeros((H + 2, W + pad_b * 2 + 4), np.float32)
            y = 0
            for r, hh in zip(grid, row_h):
                x = pad_b
                for j, im2 in enumerate(r):
                    if im2 is not None:
                        yy = y + (hh - im2.shape[0]) // 2
                        S.blit(img, im2, x + (col_w[j] - im2.shape[1]) // 2, yy)
                    x += col_w[j] + gap_x
                y += hh + gap_y
            # 左右括号/竖线
            lx, rx = 2, img.shape[1] - 3
            if env in ("bmatrix", "vmatrix"):
                S.stroke_line(img, [[lx + size * 0.16, 0], [lx, 0], [lx, H], [lx + size * 0.16, H]],
                              max(2.0, size * 0.05), rng)
                S.stroke_line(img, [[rx - size * 0.16, 0], [rx, 0], [rx, H], [rx - size * 0.16, H]],
                              max(2.0, size * 0.05), rng)
            elif env == "pmatrix":
                S.stroke_line(img, [[lx + size * 0.30, 0], [lx + size * 0.10, H * 0.25], [lx + size * 0.05, H * 0.5],
                                    [lx + size * 0.10, H * 0.75], [lx + size * 0.30, H]],
                              max(2.0, size * 0.05), rng)
                S.stroke_line(img, [[rx - size * 0.30, 0], [rx - size * 0.10, H * 0.25], [rx - size * 0.05, H * 0.5],
                                    [rx - size * 0.10, H * 0.75], [rx - size * 0.30, H]],
                              max(2.0, size * 0.05), rng)
            items.append((img, img.shape[1], -(img.shape[0])))
            continue

        if kind == 'bigop':
            glyph, sub, sup = t[1], t[2], t[3]
            res = S.render_char(glyph, size * 1.30, (0, 0), rng, hand, pen)
            if res is None:
                return None
            gimg, _ = res
            parts = [gimg]
            lim_sz = size * 0.52
            if sub:
                s1 = stroke_tex_alpha(sub, lim_sz, rng, hand, pen, level + 1)
                if s1 is None:
                    return None
            else:
                s1 = None
            if sup:
                s2 = stroke_tex_alpha(sup, lim_sz, rng, hand, pen, level + 1)
                if s2 is None:
                    return None
            else:
                s2 = None
            w = max([gimg.shape[1]] + [x.shape[1] for x in (s1, s2) if x is not None])
            hh = gimg.shape[0] + (s2.shape[0] if s2 is not None else 0) + (s1.shape[0] if s1 is not None else 0)
            img = np.zeros((hh, w), np.float32)
            y = 0
            if s2 is not None:
                S.blit(img, s2, (w - s2.shape[1]) // 2, y)
                y += s2.shape[0]
            S.blit(img, gimg, (w - gimg.shape[1]) // 2, y)
            y += gimg.shape[0]
            if s1 is not None:
                S.blit(img, s1, (w - s1.shape[1]) // 2, y)
            items.append((img, w + size * 0.12, -(img.shape[0])))
            continue

        # 普通字符
        ch, lv = t[1], t[2]
        if ch.strip() == "":
            items.append((np.zeros((1, max(2, int(size * 0.30))), np.float32), size * 0.30, 0.0))
            continue
        sz = small * (0.60 if lv else 1.0)
        res = S.render_char(ch, sz, (0, 0), rng, hand, pen)
        if res is None:
            return None
        alpha, adv = res
        dy = -size * 0.30 if lv > 0 else (size * 0.18 if lv < 0 else 0.0)
        items.append((alpha, adv, dy - alpha.shape[0]))

    if not items:
        return None

    asc = max(max(0.0, -it[2]) for it in items) + size * 0.08
    desc = max(max(0.0, it[2] + it[0].shape[0]) for it in items) + size * 0.14
    W = int(sum(it[1] for it in items)) + 8
    H = int(asc + desc)
    canvas = np.zeros((H, W), np.float32)
    baseline = asc

    x = 0.0
    for img, w, y_top in items:
        S.blit(canvas, img, int(x), int(baseline + y_top))
        x += w

    m = canvas > 0.04
    if not m.any():
        return None
    ys, xs = np.nonzero(m)
    return np.clip(canvas[ys.min():ys.max() + 1, xs.min():xs.max() + 1], 0, 1)


def stroke_math_alpha(tex: str, size: float, rng, hand, pen):
    """把简单 LaTeX 式子用笔画引擎画出来。复杂结构返回 None 交给 mathtext。"""
    import numpy as np
    import hw_stroke as S

    body = tex.strip()
    if body.startswith('$') and body.endswith('$'):
        body = body[1:-1]
    for cmd in COMPLEX_CMDS:
        if cmd in body:
            return None

    # 拆成 (字符, 升降) —— 上下标记 -1/+1
    units = []
    i, n = 0, len(body)
    level = 0
    while i < n:
        c = body[i]
        if c == '\\':
            j = i + 1
            while j < n and body[j].isalpha():
                j += 1
            name = body[i + 1:j]
            if name in GREEK_TO_UNI:
                units.append((GREEK_TO_UNI[name], level))
            elif name in ('sin', 'cos', 'tan', 'log', 'ln', 'exp', 'max', 'min', 'cov'):
                for chx in name:
                    units.append((chx, level))
            elif name in ('left', 'right', 'mathrm', 'text', 'cdot', 'times'):
                if name == 'cdot':
                    units.append(('·', level))
                elif name == 'times':
                    units.append(('×', level))
            i = j
            continue
        if c in '^_':
            i += 1
            if i < n and body[i] == '{':
                depth, start = 0, i
                while i < n:
                    if body[i] == '{':
                        depth += 1
                    elif body[i] == '}':
                        depth -= 1
                        if depth == 0:
                            i += 1
                            break
                    i += 1
                grp = body[start + 1:i - 1]
            else:
                grp = body[i]
                i += 1
            for chx in grp:
                units.append((chx, 1 if c == '^' else -1))
            continue
        if c in '{}':
            i += 1
            continue
        if c == ' ':
            i += 1
            continue
        units.append((c, level))
        i += 1

    if not units:
        return None

    small = size * 0.62
    # 先量尺寸
    widths, heights = [], []
    for ch, lv in units:
        sz = small if lv else size
        adv = S.glyph_advance(ch, sz)
        if adv is None:
            return None
        widths.append(adv)
        heights.append(sz)
    total_w = int(sum(widths)) + 4
    asc = max(heights) * 0.86 + size * 0.34
    desc = max(heights) * 0.24 + size * 0.20
    H = int(asc + desc)
    canvas = np.zeros((H, total_w), np.float32)
    baseline = asc

    x = 0.0
    for (ch, lv), w in zip(units, widths):
        sz = small if lv else size
        dy = 0.0
        if lv > 0:
            dy = -size * 0.36
        elif lv < 0:
            dy = size * 0.20
        res = S.render_char(ch, sz, (x, baseline + dy), rng, hand, pen)
        if res is None:
            return None
        alpha, adv = res
        S.blit(canvas, alpha, int(x), int(baseline + dy - alpha.shape[0]))
        x += adv

    m = canvas > 0.04
    if not m.any():
        return None
    ys, xs = np.nonzero(m)
    return np.clip(canvas[ys.min():ys.max() + 1, xs.min():xs.max() + 1], 0, 1)


def _wrap_mixed(text: str, limit: int):
    """混排行折行：文字可以逐字断，公式整体不拆。"""
    parts = text.split('$')
    import re
    units = []          # (宽度, 片段)
    for i, part in enumerate(parts):
        if not part:
            continue
        if i % 2 == 1:
            # 公式：整体一个单位，宽度按字符数估（mathtext 约 0.45 个汉字宽）
            units.append((max(1.0, len(re.sub(r"\\[a-zA-Z]+|[{}]", "", part)) * 0.60 + part.count("\\")*.6), '$' + part + '$'))
        else:
            for ch in part:
                units.append((1.0, ch))

    lines, cur, cur_w = [], '', 0.0
    for w, seg in units:
        if cur.strip() and cur_w + w > limit:
            lines.append(cur)
            cur, cur_w = '', 0.0
            if seg.isspace():
                continue
        cur += seg
        cur_w += w
    if cur.strip():
        lines.append(cur)
    # 行首不能是标点：并回上一行
    fixed = []
    for ln in lines:
        if fixed and ln[:1] in '。，、！？：；）】》”':
            fixed[-1] += ln[0]
            ln = ln[1:]
        if ln.strip():
            fixed.append(ln)
    return fixed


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
        if len(cur) + len(unit) > n and cur.strip():
            carry = ''
            while cur and cur[-1] in '=+−-/,;：、':
                carry = cur[-1] + carry; cur = cur[:-1]
            if cur.strip():
                out.append(cur.rstrip())
            cur = carry + unit.lstrip()
        else:
            cur += unit
    if cur:
        out.append(cur)
    return out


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

    FS = {'h': 56, 't': 54, 'm': 54, 'f': 50}   # 笔画公式里大写字母约占 1.05em，50 时视觉和 54 的汉字相当   # f 也是 54，真实字号由 _match_math_size 按实测比例换
    LH = {'h': 76, 't': 88, 'm': 88, 'f': 70, 'gap': 40}

    def __init__(self, page_w=1650, margin_l=120, margin_r=100, seed=21,
                 wrap_chars=26, cjk_font=None, ink=None, paper=None,
                 font_scale=1.0, line_gap=1.0, char_gap=1.0, paper_pattern="空白纸", weight=0, jitter=True,
                 stroke=False, stroke_hand=None, paper_image=None, frac_style="竖式",
                 stroke_variant=1.0, math_strength=1.0):
        self.page_w = page_w
        self.ml, self.mr = margin_l, margin_r
        self.maxw = page_w - margin_l - margin_r
        self.seed = seed
        self.wrap_chars = wrap_chars
        self.cjk_font = cjk_font or FONT_CJK
        self.ink = ink or INK
        self.paper = paper or PAPER
        self.paper_pattern = paper_pattern
        self.paper_image = paper_image or None
        global FRAC_STYLE
        FRAC_STYLE = frac_style or "竖式"
        self.paper_rules = None      # (首线 y, 线距)，导入纸张时自动检测
        self.math_strength = math_strength
        self.weight = weight
        self.jitter = jitter
        global STROKE_MODE, STROKE_HAND, STROKE_PEN
        STROKE_MODE = bool(stroke)
        if stroke:
            import hw_stroke as _hs
            STROKE_HAND, _pen_w = _hs.hand_preset(stroke_hand or "标准")
            # 「粗细」直接调笔宽：细 0.85 / 适中 1.0 / 粗 1.25
            _w = {1: 1.28, 0: 1.0}.get(int(weight or 0), 0.86)
            STROKE_PEN = _hs.Pen(width=_pen_w * _w)
            _hs.VARIANT = float(stroke_variant)
        self.fs = {k: max(8, int(round(v * font_scale))) for k, v in self.FS.items()}
        self.fixed_height = None
        self.max_rows = None
        self.line_gap = line_gap
        self.char_gap = char_gap
        self.lines = []
        self.source_spans = []

    def add(self, kind, text='', *, source_span=None):
        self.lines.append((kind, text))
        self.source_spans.append(source_span)
        return self

    # ---- 排版规划 ----
    def _plan(self):
        plan = []
        for (kind, text), span in zip(self.lines, self.source_spans):
            if kind == 'f':
                # 太长就折行，别整行缩小
                max_chars = max(40, int(self.wrap_chars * 3.4))   # 公式字符窄，别过早折行
                for chunk in _split_tex(text, max_chars):
                    plan.append(('f', chunk, span, False))
            elif kind in ('gap', 'h'):
                plan.append((kind, text, span, False))
            elif kind in ('t', 'm'):
                wrap_line = wrap if kind == 't' else _wrap_mixed
                segments = wrap_line(text, self.wrap_chars)
                for index, segment in enumerate(segments):
                    plan.append((kind, segment, span, index < len(segments) - 1))
            else:
                plan.append((kind, text, span, False))
        return plan

    def _table_row_height(self):
        return math.ceil(self.fs['t'] * 1.8)

    def _draw_table_row(self, page, top, cells, rng):
        bottom = top + self._table_row_height()
        bounds = [self.ml + round(i * self.maxw / len(cells)) for i in range(len(cells) + 1)]
        grid = ImageDraw.Draw(page)
        for x in bounds:
            grid.line((x, top, x, bottom), fill=self.ink, width=2)
        for y in (top, bottom):
            grid.line((bounds[0], y, bounds[-1], y), fill=self.ink, width=2)

        size = self.fs['t'] * 0.84
        for left, right, cell in zip(bounds, bounds[1:], cells):
            glyphs = []

            def collect(_page, alpha, x, y, _color, _weight):
                glyphs.append((alpha, x, y))

            draw_mixed(page, 0, 0, cell, rng, size, font_path=self.cjk_font,
                       char_gap=self.char_gap, jitter=self.jitter,
                       math_strength=self.math_strength, place=collect)
            if not glyphs:
                continue
            x0 = min(x for _, x, _ in glyphs)
            y0 = min(y for _, _, y in glyphs)
            width = max(x + alpha.shape[1] for alpha, x, _ in glyphs) - x0
            height = max(y + alpha.shape[0] for alpha, _, y in glyphs) - y0
            scale = min(1.0, max(1, right - left - 16) / width, (bottom - top - 8) / height)
            for alpha, x, y in glyphs:
                if scale < 1:
                    h, w = alpha.shape
                    alpha = cv2.resize(alpha, (max(1, round(w * scale)), max(1, round(h * scale))),
                                       interpolation=cv2.INTER_AREA)
                px = (left + right - width * scale) / 2 + (x - x0) * scale
                py = (top + bottom - height * scale) / 2 + (y - y0) * scale
                paste(page, alpha, px, py, self.ink, self.weight)
        return bottom

    def _row_heights(self, plan):
        """Bounds include the actual baseline advance and spacing in render()."""
        g = self.line_gap
        for kind, text, span, _ in plan:
            if kind == 'f':
                a = _at_source(span, formula_alpha, text, self.fs['f'], random.Random(1), warp=0)
                height = a.shape[0]
                if a.shape[1] > self.maxw:
                    height = max(2, int(height * self.maxw / a.shape[1]))
                yield height + math.ceil(28 * g) + 3
            elif kind == 'table':
                yield self._table_row_height() + math.ceil(28 * g)
            elif kind == 'h':
                yield math.ceil(self.fs[kind] + 54 * g + 6)
            elif kind == 'gap':
                yield math.ceil((self.LH['gap'] + 28) * g)
            else:
                yield math.ceil(1.06 * self.fs[kind] + 50 * g + 2)

    def page_plans(self, page_height):
        """Keep an entire paragraph line or display formula on the same page."""
        groups = []
        page = []
        used = 220
        plan = self._plan()
        for index, (row, height) in enumerate(zip(plan, self._row_heights(plan))):
            if self.fixed_height and height + 220 > page_height:
                raise ValueError('纸张高度不足，请增大纸张高度或减小字号。')
            needed_height, needed_rows = height, 1
            if page and row[0] == 'table' and (index == 0 or plan[index - 1][0] != 'table'):
                end = index + 1
                while end < len(plan) and plan[end][0] == 'table':
                    end += 1
                table_rows = end - index
                if 220 + table_rows * height <= page_height and (
                        not self.max_rows or table_rows <= self.max_rows):
                    needed_height, needed_rows = table_rows * height, table_rows
            if page and (used + needed_height > page_height or
                         (self.max_rows and len(page) + needed_rows > self.max_rows)):
                groups.append(page)
                page, used = [], 220
            if page or row[0] != 'gap':
                page.append(row)
                used += height
        if page:
            groups.append(page)
        return groups or [plan]

    def render(self, out_path, *, plan=None):
        rng = random.Random(self.seed)
        if plan is None:
            plan = self._plan()
        g = self.line_gap
        height = self.fixed_height or 220 + sum(self._row_heights(plan))
        if os.path.splitext(out_path)[1].lower() in {'.jpg', '.jpeg'} and height > 65000:
            raise ValueError('长图超过 JPG 的高度限制。请开启长文分页或选择 PNG。')
        if self.page_w * height > 80_000_000:
            raise ValueError('单张图片过大。请开启长文分页，或将特长公式拆成多个公式块。')
        if self.paper_image and os.path.isfile(self.paper_image):
            from PIL import Image as _Im
            with _Im.open(self.paper_image) as _src:
                img_h = int(round(_src.height * self.page_w / float(_src.width)))
            height = self.fixed_height or max(height, img_h)
            page = load_paper_image(self.paper_image, self.page_w, height)
            rules = detect_rules(page)
            if rules and not self.fixed_height:
                self.paper_rules = rules
                # 线距换算成行距倍数，并让第一行压在首线上
                want = rules[1]
                per = self.fs['t'] * 1.06
                if want > per:
                    g = max(0.25, min(3.0, (want - per) / 50.0))
                else:
                    g = 0.25
                y = max(0, rules[0] - self.fs['t'] * 0.86)
        else:
            page = make_paper(self.page_w, height, seed=self.seed, paper=self.paper)
            if self.paper_pattern != '空白纸':
                draw_paper_pattern(page, self.paper_pattern, self.paper)
        y = 70
        last_bottom = 0
        table_bottom = None
        for kind, text, span, justify in plan:
            if kind == 'table':
                top = table_bottom if table_bottom is not None else round(max(y, last_bottom + 28 * g))
                table_bottom = _at_source(span, self._draw_table_row, page, top, text, rng)
                last_bottom = table_bottom
                y = table_bottom + int(28 * g)
                continue
            table_bottom = None
            if kind == 'gap':
                y += self.LH['gap'] * g
                last_bottom = y
                continue
            # 行与行之间至少留出间隙（公式紧贴上一行会糊成一片）
            y = max(y, last_bottom + int((16 if kind in ('t', 'm', 'h') else 28) * g))
            if kind == 'h':
                y += int(26 * g)
                draw_line(page, self.ml + rng.uniform(-2, 2), y + self.fs['h'] * 0.8,
                          text, self.fs['h'], rng, color=self.ink,
                          font_path=self.cjk_font, char_gap=self.char_gap,
                          weight=self.weight, jitter=self.jitter)
                last_bottom = y + self.fs['h'] + 4
                y = last_bottom + int(26 * g)
                continue
            if kind in ('t', 'm'):
                base = y + self.fs[kind] * 0.86 + rng.uniform(-0.6, 0.6)
                x = self.ml + rng.uniform(-1.5, 1.5)
                glyphs = []

                def collect(_page, alpha, px, py, color, weight):
                    glyphs.append((alpha, px, py, color, weight))

                place = collect if justify else paste
                if kind == 't':
                    draw_line(page, x, base, text, self.fs['t'], rng, color=self.ink,
                              font_path=self.cjk_font, char_gap=self.char_gap,
                              weight=self.weight, jitter=self.jitter, place=place)
                else:
                    _at_source(span, draw_mixed, page, x, base, text, rng, self.fs['m'], color=self.ink,
                               font_path=self.cjk_font, char_gap=self.char_gap,
                          weight=self.weight, jitter=self.jitter, math_strength=self.math_strength, place=place)
                if glyphs:
                    right = max(px + alpha.shape[1] for alpha, px, *_ in glyphs)
                    gaps = max(1, len(glyphs) - 1)
                    # 限制对齐带来的字距变化，避免同一段里松紧相差太大。
                    extra = min(max(0, self.page_w - self.mr - right) / gaps, self.fs[kind] * 0.10)
                    for index, (alpha, px, py, color, weight) in enumerate(glyphs):
                        paste(page, alpha, px + round(index * extra), py, color, weight)
                last_bottom = base + self.fs[kind] * 0.20
                y = last_bottom + int(50 * g) + rng.uniform(-0.8, 0.8)
                continue
            # 整行公式
            a = _at_source(span, formula_alpha, text, self.fs['f'], rng, warp=0.55*self.math_strength)
            if a.shape[1] > self.maxw:
                s = max(0.72, self.maxw / a.shape[1])
                a = cv2.resize(a, (self.maxw, max(2, int(a.shape[0] * s))),
                               interpolation=cv2.INTER_AREA)
            paste(page, a, self.ml + 6 + int(rng.uniform(-2, 2)),
                  y + int(rng.uniform(-2, 2)), color=self.ink, weight=self.weight)
            last_bottom = y + a.shape[0]
            y = last_bottom + int(26 * g) + rng.uniform(-0.8, 0.8)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        options = {'dpi': (self.dpi,self.dpi)} if self.fixed_height else {}
        if os.path.splitext(out_path)[1].lower() == '.png':
            page.save(out_path, 'PNG', **options)
        else:
            page.save(out_path, 'JPEG', quality=95, subsampling=0, **options)
        return page.size
