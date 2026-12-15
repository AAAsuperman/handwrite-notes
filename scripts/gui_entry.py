# -*- coding: utf-8 -*-
"""GUI 入口：双击 exe 弹窗。支持「正文编辑」「spec 文件」两种模式。"""
import os, sys, threading, re
import json
import queue
import shutil
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageTk
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import hw_engine as he
from hw_engine import Handwriter
from render_notes import load_spec

# ---- 视觉主题 ----
C_BG = '#eff1f0'          # 窗口底色
C_CARD = '#ffffff'        # 卡片白
C_PRIMARY = '#176758'     # 主色（蓝）
C_PRIMARY_D = '#104b41'
C_ACCENT = '#7a4fd6'      # 强调（紫）
C_TEXT = '#202e2c'        # 正文
C_SUB = '#60716e'         # 次要文字
C_LINE = '#e1e7e5'        # 分隔线
C_OK = '#1aa06d'
FONT = 'Microsoft YaHei'


def _font_dir():
    """字体目录：打包后在 _MEIPASS/fonts，源码模式在 ../fonts。"""
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        return os.path.join(sys._MEIPASS, 'fonts')
    return os.path.join(HERE, '..', 'fonts')


# (显示名, 字体文件名)
try:
    from hw_stroke import HANDS
except Exception:  # 没装笔画引擎时退化为只有标准
    HANDS = [('标准',)]

FONTS = [
    ('新叶念体（默认·行书）', 'XinYeNianTi.ttf'),
    ('青叶手写体（清秀）', 'QingYeHand.ttf'),
    ('华阳手写体（圆润）', 'HuaYangHand.ttf'),
    ('神韵楷（端正）', 'ShenYunKai.ttf'),
    ('悠哉手写（随性）', 'YouZaiHand.ttf'),
    ('云烟手写（细瘦）', 'YunYan.ttf'),
    ('纸茫行（连笔快写）', 'ZhiMangXing.ttf'),
    ('霞鹜文楷（工整）', 'LXGWWenKai.ttf'),
    ('霞鹜漫黑（清爽黑体）', 'LXGWManHei.ttf'),
]
# (显示名, 字号倍数, 行距倍数, 字距倍数)
SIZES = [
    ('小（一行更多字）', 0.82, 0.85, 0.92),
    ('标准', 1.0, 1.0, 1.0),
    ('大（更清楚）', 1.2, 1.15, 1.06),
    ('特大', 1.4, 1.3, 1.12),
]
SPACING = [
    ('紧凑', 0.85, 0.78),   # (行距, 字距)
    ('标准', 1.0, 1.0),
    ('宽松', 1.25, 1.18),
]
# (显示名, 纸张 RGB)
PAPERS = [
    ('暖白（默认）', (253, 252, 248)),
    ('纯白', (255, 255, 255)),
    ('米黄护眼', (246, 241, 222)),
    ('淡蓝', (238, 244, 250)),
]
# (显示名, 墨色 RGB)
INKS = [
    ('深黑（默认）', (22, 22, 25)),
    ('墨蓝', (30, 60, 140)),
    ('深棕', (90, 60, 40)),
    ('浅灰', (110, 110, 115)),
]

_LATEX_CMD = re.compile(r'\\[a-zA-Z]+')

# Unicode 上标/下标 -> LaTeX（复制网页/PDF 时上下标常被拆成这种单个 Unicode 字符）
_UNI_SUP = str.maketrans({
    '⁰': '^{0}', '¹': '^{1}', '²': '^{2}', '³': '^{3}', '⁴': '^{4}',
    '⁵': '^{5}', '⁶': '^{6}', '⁷': '^{7}', '⁸': '^{8}', '⁹': '^{9}',
    '⁺': '^{+}', '⁻': '^{-}', 'ⁿ': '^{n}', 'ⁱ': '^{i}',
})
_UNI_SUB = str.maketrans({
    '₀': '_{0}', '₁': '_{1}', '₂': '_{2}', '₃': '_{3}', '₄': '_{4}',
    '₅': '_{5}', '₆': '_{6}', '₇': '_{7}', '₈': '_{8}', '₉': '_{9}',
    '₊': '_{i}', '₋': '_{-}', 'ₙ': '_{n}', 'ᵢ': '_{i}',
})


def _repair_latex(s):
    """逆推修复复制粘贴带进来的断裂/乱码 LaTeX。"""
    s = s.translate(_UNI_SUP).translate(_UNI_SUB)
    for a, b in (('（', '('), ('）', ')'), ('＝', '='), ('＋', '+'),
                 ('－', '-'), ('∑', r'\sum '), ('∫', r'\int '),
                 ('∞', r'\infty '), ('√', r'\sqrt{}')):
        s = s.replace(a, b)
    s = re.sub(r'[\^_](?=\s*(?:$|[\s=+\-*/)\]]))', '', s)
    return s


_MATRIX_RE = re.compile(r"\\begin\{((?:p|b|v|B|V)?matrix)\}(.*?)\\end\{\1\}", re.S)


def _protect_matrices(s):
    """把 matrix 环境换成占位符，避免后面的 \\ 与 & 被全局清洗掉。"""
    store = []

    def repl(m):
        kind, body = m.group(1), m.group(2)
        store.append((kind, body))
        return "@@MATRIX%d@@" % (len(store) - 1)

    s = _MATRIX_RE.sub(repl, s)
    return s, store


def _restore_matrices(s, store):
    for i, (kind, body) in enumerate(store):
        body = _re.sub(r"\s*\n\s*", " ", body)     # 压成单行，否则会被按行拆散
        body = _re.sub(r"[ \t]+", " ", body).strip()
        s = s.replace("@@MATRIX%d@@" % i, "\\" + kind + "{" + body + "}")
    return s


def _normalize_latex(s):
    """把常见 LaTeX 写法转成引擎能认的形式（含逆推修复）。"""
    s = _repair_latex(s)
    s, _matrix_store = _protect_matrices(s)
    s = s.replace('\\dfrac', '\\frac').replace('\\tfrac', '\\frac').replace('\\text', '\\mathrm')
    for cmd in ('big', 'Big', 'bigg', 'Bigg', 'bigl', 'bigr', 'Bigl', 'Bigr', 'biggl', 'biggr'):
        s = s.replace('\\' + cmd, '')
    s = s.replace('\\\\', ' ').replace('&', ' ')
    s = re.sub(r'\\(begin|end)\{[^}]*\}', '', s)
    s = s.replace('\\ ', ' ')
    s = _restore_matrices(s, _matrix_store)
    return s.strip()


def _is_pure_formula(s):
    """整行是公式（含 LaTeX 命令且无中文）——用于合并连续公式行。"""
    return bool(_LATEX_CMD.search(s)) and not re.search(r'[\u4e00-\u9fff]', s)


# 中文或全角标点可以分隔文字和裸公式。花括号里的内容属于公式参数。
_TEXT_BOUNDARY = re.compile(r'[一-鿿【】「」『』｜，。：；、（）！？～《》]')


def _wrap_latex_in_mixed(source):
    parts = []
    depth = start = index = 0

    def append(fragment):
        if _LATEX_CMD.search(fragment):
            parts.append('$' + _normalize_latex(fragment) + '$')
        else:
            parts.append(fragment)

    while index < len(source):
        ch = source[index]
        if ch == '\\' and index + 1 < len(source):
            index += 2
            continue
        if ch == '{':
            depth += 1
        elif ch == '}' and depth:
            depth -= 1
        elif not depth and _TEXT_BOUNDARY.fullmatch(ch):
            append(source[start:index])
            parts.append(ch)
            start = index + 1
        index += 1
    append(source[start:])
    return ''.join(parts)


import re as _re

_HAN_RE = _re.compile(r"[\u3400-\u9fff]")


def _unwrap_cmd(s: str, cmd: str) -> str:
    """把 \cmd{...} 的壳去掉，保留花括号内容（按括号配对，不误伤嵌套）。"""
    key = "\\" + cmd + "{"
    out = []
    i = 0
    while i < len(s):
        if s.startswith(key, i):
            j = i + len(key)
            depth = 1
            start_content = j
            while j < len(s) and depth > 0:
                if s[j] == "{":
                    depth += 1
                elif s[j] == "}":
                    depth -= 1
                j += 1
            out.append(s[start_content:j - 1])
            i = j
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def _clean_display_tex(s: str) -> list:
    """整理显示公式：去掉 boxed/aligned 外壳、拆成多行 TeX。"""
    s = s.strip()
    s, _mtx_store = _protect_matrices(s)      # matrix 里也有 \\ 和 &，先保护起来
    s = _unwrap_cmd(s, "boxed")
    s = _re.sub(r"\\begin\{(aligned|aligned\*|gathered|split|array)\}(\{[^}]*\})?", "", s)
    s = _re.sub(r"\\end\{(aligned|aligned\*|gathered|split|array)\}", "", s)
    had_alignment = "&" in s
    s = s.replace("&", "")
    s = _re.sub(r"\\operatorname\{([\w\u4e00-\u9fff]+)\}", r"\\mathrm{\1}", s)
    s = _re.sub(r"\\qquad|\\quad", r"\\;", s)
    if r"\\" in s or had_alignment:
        rows = s.replace("\n", " ").split(r"\\")
    else:
        rows = s.splitlines()
    out = []
    for r in rows:
        r = r.strip()
        if r:
            out.extend(_row_to_lines(r))
    if not out:
        out = ["$" + s.strip() + "$"]
    return [_restore_matrices(x, _mtx_store) for x in out]


def _row_to_lines(row: str) -> list:
    """一行 TeX -> 若干行：\text{中文} 拆成混排（$公式$ 中文 $公式$）。"""
    parts = _re.split(r"(\\text\{[^}]*[\u4e00-\u9fff][^}]*\})", row)
    if len(parts) == 1:
        return ["$" + row + "$"]
    segs = []
    for p in parts:
        m = _re.match(r"\\text\{([^}]*)\}", p)
        if m:
            segs.append(m.group(1))
        else:
            p = p.strip()
            if p:
                segs.append("$" + p + "$")
    return ["".join(segs)] if segs else []


def _format_markdown_tables(text: str) -> str:
    """把 Markdown 表格转成按列对齐的纯文本行；分隔行（|---|）丢弃。"""
    lines = text.split("\n")
    out = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("|") and s.count("|") >= 2 and s.endswith("|"):
            block = []
            while i < len(lines) and lines[i].strip().startswith("|") and lines[i].strip().count("|") >= 2:
                block.append(lines[i].strip())
                i += 1
            rows = []
            for b in block:
                cells = [c.strip() for c in b.strip("|").split("|")]
                if cells and all(_re.fullmatch(r":?-{2,}:?", c) for c in cells if c.strip()) and any(c.strip() for c in cells):
                    continue            # |---| 分隔行
                rows.append(cells)
            if not rows:
                continue

            def _dw(t):
                return sum(2 if ord(ch) > 0x2E7F else 1 for ch in t)

            ncol = max(len(r) for r in rows)
            widths = [0] * ncol
            for r in rows:
                for j, c in enumerate(r):
                    widths[j] = max(widths[j], _dw(c))
            for r in rows:
                r = r + [""] * (ncol - len(r))
                out.append("  |  ".join(c for c in r).rstrip())
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def _normalize_tex_blocks(text: str) -> str:
    """把 \[ \] / \( \) 统一成 $...$，并把 aligned 拆成多行公式。"""
    def repl_display(m):
        rows = _clean_display_tex(m.group(1))
        return "\n".join(rows)

    text = _re.sub(r"\\\[(.*?)\\\]", repl_display, text, flags=_re.S)
    text = _re.sub(r"\\\((.*?)\\\)", lambda m: "$" + m.group(1).strip() + "$", text, flags=_re.S)
    return _re.sub(r"(\\begin\{aligned\*?\}.*?\\end\{aligned\*?\})", repl_display, text, flags=_re.S)


def _paste_math(text):
    text = _re.sub(r"\\[dt]frac\b|\\[dt]frac(?=\d)", lambda _: r"\frac", text)
    text = _re.sub(r"\\frac\s*(\d)\s*(\d)", r"\\frac{\1}{\2}", text)
    text = text.replace(r"\boldsymbol", "")
    text = _re.sub(r"\\bar\s*([A-Za-z])", r"\\bar{\1}", text)
    text = _re.sub(r"\\(le|ge)\b", r"\\\1q", text)
    text = _re.sub(r"(?m)(\\qquad|\\quad)[ \t]*\n[ \t]*(?=[A-Za-z\\=])", r"\1 ", text)
    text = _re.sub(r"(?m)([^\n$])\n[ \t]*(?==)", r"\1 ", text)
    lines = []
    for line in text.split("\n"):
        if r"\text" in line or r"\mathrm" in line:
            lines.append(line)
            continue
        if "$" not in line and _re.search(r"[\u4e00-\u9fff（）]",line) and "\\" in line:
            parts = _re.split(r"([\u4e00-\u9fff，。：；（）]+)", line)
            for k in range(0,len(parts),2):
                part = parts[k].strip()
                if "\\" in part or "=" in part or part.isascii() and part.isalpha():
                    parts[k] = "$" + part + "$"
            line = "".join(parts)
            line = _re.sub(r"^（\$([0-9]+)\$）\$",r"$(\1)\\; ",line)
        elif "$" not in line and "\\" in line and not _HAN_RE.search(line) and not line.rstrip().endswith((",",r"\quad")):
            line = "$" + line.strip() + "$"
        if "$" in line and r"\bar{" in line:
            pieces = line.split("$")
            for k in range(0,len(pieces),2):
                pieces[k] = _re.sub(r"\\bar\{[A-Za-z]\}",lambda m: "$"+m[0]+"$",pieces[k])
            line = "$".join(pieces)
        lines.append(line)
    return "\n".join(lines)


def parse_text(text, *, source_spans=None):
    """把用户直接输入的文字解析成 (kind, text) 列表。

    规则（每行一条）：
      # 开头           -> 标题 h
      $...$ 整行       -> 整行公式 f
      含 $...$         -> 文字+公式混排 m
      裸 LaTeX（含 \\命令）-> 自动补 $ 当作整行公式 f
      空行             -> 间隔 gap
      其余             -> 正文 t

    连续的多行公式环境（\\begin...\\end 或含 & \\ 的行）会合并成一个公式块。
    """
    text = _format_markdown_tables(text)
    text = _paste_math(_normalize_tex_blocks(he.normalize_overline(text)))
    raw_lines = text.split("\n")
    lines = []
    i = 0
    while i < len(raw_lines):
        s = raw_lines[i].strip()
        if source_spans is not None:
            source_spans.append((i + 1, i + 1))
        if not s:
            lines.append(('gap', ''))
            i += 1
            continue
        s = _re.sub(r"^#+\s*", "", s)      # Markdown 标题符号去掉
        s = _re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
        if s.startswith('#'):
            lines.append(('h', s[1:].strip()))
            i += 1
            continue
        # 整行公式：必须正好一对 $，且不含汉字（含汉字说明是混排）
        if (s.startswith('$') and s.endswith('$') and len(s) > 2
                and s.count('$') == 2 and not _HAN_RE.search(s)):
            lines.append(('f', s))
            i += 1
            continue
        if '$' in s:
            lines.append(('m', s))
            i += 1
            continue
        # 纯 ASCII 且带数学符号的行（如 2.X~P(2),y=3X-2）也按公式排，
        # 否则同一页里它会走手写字体、和公式行风格不一致
        if (not _HAN_RE.search(s) and len(s) > 2
                and _re.search(r'[=~≈×÷±√∑∫^_<>]', s)):
            lines.append(('f', '$' + s + '$'))
            i += 1
            continue

        is_latex = bool(_LATEX_CMD.search(s))
        in_env = '\\begin' in s or '\\end' in s
        row_sep = '&' in s or s.endswith('\\\\')

        if in_env or (is_latex and row_sep) or _is_pure_formula(s):
            block = [s]
            j = i + 1
            while j < len(raw_lines):
                nxt = raw_lines[j].strip()
                if not nxt:
                    break
                if _is_pure_formula(nxt) or '\\end' in nxt or '&' in nxt or nxt.endswith('\\\\'):
                    block.append(nxt)
                    if '\\end' in nxt:
                        j += 1
                        break
                    j += 1
                else:
                    break
            joined = ' '.join(block)
            lines.append(('f', '$' + _normalize_latex(joined) + '$'))
            if source_spans is not None:
                source_spans[-1] = (i + 1, j)
            i = j
            continue

        if is_latex:
            if re.search(r'[\u4e00-\u9fff]', s):
                # 中文里夹了 LaTeX 命令：按混排处理，不能整行塞进 mathtext
                lines.append(('m', _wrap_latex_in_mixed(s)))
            else:
                lines.append(('f', '$' + _normalize_latex(s) + '$'))
            i += 1
            continue

        lines.append(('t', s))
        i += 1
    return lines


def make_writer(lines, seed=21, width=1650, wrap=26, style=None, *, source_spans=None):
    st = style or {}
    writer = Handwriter(page_w=width, margin_l=120, margin_r=100, seed=seed, wrap_chars=wrap,
                        cjk_font=st.get('font'), ink=st.get('ink'), paper=st.get('paper'),
                        font_scale=st.get('font_scale', 1.0), line_gap=st.get('line_gap', 1.0),
                        char_gap=st.get('char_gap', 1.0), paper_pattern=st.get('pattern', '空白纸'),
                        weight=st.get('weight', 0), jitter=st.get('jitter', True),
                        stroke=st.get('stroke', False), stroke_hand=st.get('stroke_hand', '标准'),
                        paper_image=st.get('paper_image'), frac_style=st.get('frac_style', '竖式'),
                        stroke_variant=st.get('stroke_variant', 1.0), math_strength=st.get('math_strength', 1.0))
    for index, (kind, text) in enumerate(lines):
        writer.add(kind, text, source_span=source_spans[index] if source_spans is not None else None)
    return writer


def do_render(lines, out_path, seed=21, width=1650, wrap=26, progress=None, style=None):
    if progress:
        progress('渲染中（复杂公式可能要几秒）...')
    return make_writer(lines, seed, width, wrap, style).render(out_path)


def read_spec(spec_path):
    if Path(spec_path).suffix.lower() == '.json':
        import json
        with open(spec_path, encoding='utf-8-sig') as stream:
            lines = json.load(stream)
    else:
        lines = load_spec(spec_path)
    if not isinstance(lines, list) or not lines or any(
            not isinstance(row, (list, tuple)) or len(row) != 2
            or row[0] not in ('h', 't', 'm', 'f', 'gap') or not isinstance(row[1], str)
            for row in lines):
        raise ValueError('spec 应包含至少一行 [类型, 文本]。类型支持 h、t、m、f、gap。')
    return lines


def render(spec_path, out_path, seed=21, width=1650, wrap=26, progress=None, style=None):
    if progress:
        progress('读取 spec...')
    return do_render(read_spec(spec_path), out_path, seed, width, wrap, progress, style)


def export_images(writer, target, paginate, replace):
    """Stage every page before making any exported path visible."""
    target.parent.mkdir(parents=True, exist_ok=True)
    plans = writer.page_plans(round(writer.page_w * 297 / 210)) if paginate else [None]
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='.hn-export-') as temp:
        stage = Path(temp)
        if len(plans) == 1:
            image = stage / target.name
            size = writer.render(str(image), plan=plans[0])
            if replace:
                image.replace(target)
            else:
                image.rename(target)
            return [(target, size)]

        pages = stage / 'pages'
        pages.mkdir()
        entries = []
        for index, plan in enumerate(plans, 1):
            name = f'{target.stem}-{index:03d}{target.suffix}'
            size = writer.render(str(pages / name), plan=plan)
            entries.append((name, size))
        folder = target.parent / f'{target.stem}（分页）'
        index = 2
        while folder.exists():
            folder = target.parent / f'{target.stem}（分页 {index}）'
            index += 1
        pages.rename(folder)
        return [(folder / name, size) for name, size in entries]


def scan_garbage(text):
    """统计粘贴内容里"写不出来"的字符（与渲染层共用同一判定，保证一致）。

    两类：复制图片/PDF 文字时汉字被替换成的乱码占位符；以及字体里没有字形、
    mathtext 会画成带斜线方框的兼容区/部首区字符。这两类都会被自动跳过。
    """
    bad = []
    for lineno, line in enumerate(text.split('\n'), 1):
        for column, ch in enumerate(line, 1):
            if he.is_bad_char(ch):
                bad.append((lineno, column, ch))
    return bad


# spec 模板：让用户一键生成，回答"怎么生成 spec 文件"
SPEC_TEMPLATE = '''# -*- coding: utf-8 -*-
"""手写笔记 spec 文件 —— 用记事本打开就能改。

每一行是一个 (类型, 内容)：
  h   标题（大字）        t   正文（普通字）
  m   文字与公式混排      f   整行公式（LaTeX）
  gap 空一行

公式用 $ 包起来，或直接写 LaTeX；支持 \\frac{}{} \\sqrt{} 上下标 \\sum \\int 等。
改完保存，回到程序选这个文件，点「生成图片」即可。
"""

LINES = [
    ('h', '我的手写笔记'),
    ('t', '今天来写几行字试试。'),
    ('m', '质能方程 $E=mc^2$，还有 $a^2+b^2=c^2$。'),
    ('f', r'$\\frac{-b\\pm\\sqrt{b^2-4ac}}{2a}$'),
    ('gap', ''),
    ('t', '公式之间留个空行，写出来的图就不会挤在一起。'),
]
'''


class App:
    def __init__(self, root):
        self.root = root
        self.render_events = queue.SimpleQueue()
        self.last_output = None
        self.batch_paths = ()
        data_dir = Path(os.environ.get('LOCALAPPDATA') or Path.home())
        self.history_file = data_dir / 'HandwriteNotes' / 'history.json'
        self.preview_count = 0
        try:
            records = json.loads(self.history_file.read_text(encoding='utf-8'))
            self.history = [Path(item) for item in records if isinstance(item, str)] if isinstance(records, list) else []
        except (ValueError, OSError):
            self.history = []
        self.issues = []
        self.editor_update = None
        self.preview_folder = tempfile.TemporaryDirectory(prefix='handwrite-preview-')
        self.font_paths = {label.split('（')[0]: Path(_font_dir(), file) for label, file in FONTS}

        root.title('手迹工坊  2.4.5')
        root.geometry(f'{min(1320, root.winfo_screenwidth() - 48)}x{min(830, root.winfo_screenheight() - 105)}')
        root.minsize(990, 620)
        root.configure(bg=C_BG)
        self._init_style()
        assets = Path(getattr(sys, '_MEIPASS', Path(HERE).parent), 'assets')
        self.brand_image = tk.PhotoImage(file=str(assets / 'feather.png'))
        root.iconphoto(True, self.brand_image)
        if sys.platform == 'win32':
            icon = str(assets / 'feather.ico')
            root.iconbitmap(default=icon)
            root.iconbitmap(icon)

        top = tk.Frame(root, bg=C_CARD, padx=20, pady=11)
        top.pack(fill='x')
        self.mark = self.brand_image.subsample(max(1, round(self.brand_image.width()/32)))
        tk.Label(top, image=self.mark, bg=C_CARD).pack(side='left')
        tk.Label(top, text='手迹工坊', font=(FONT, 15, 'bold'), fg=C_TEXT, bg=C_CARD).pack(side='left', padx=9)
        tk.Label(top, text='HANDWRITE NOTES', font=('Segoe UI', 9), fg=C_SUB, bg=C_CARD).pack(side='left')
        workspace = tk.Frame(root, bg=C_BG, padx=18, pady=15)
        workspace.pack(fill='both', expand=True)
        output = tk.Frame(workspace,bg=C_CARD,padx=16,pady=10)
        output.pack(side='bottom', fill='x', pady=(13,0))
        panel = tk.Frame(workspace,bg=C_BG,width=458)
        panel.pack(side='right', fill='y', padx=(15,0))
        panel.pack_propagate(False)
        self.preview_zoom = tk.StringVar(root, value='适应宽度')
        def fit_panel(event):
            panel.configure(width=max(440, min(event.width - 475, round(event.width * .56))))
        workspace.bind('<Configure>', fit_panel)
        if sys.platform == 'win32':
            root.state('zoomed')
        settings = ttk.Notebook(panel)
        settings.pack(fill='both',expand=True)
        self.settings = settings
        self.preview_page = tk.Frame(settings, bg=C_CARD)
        settings.add(self.preview_page, text='出图')
        tk.Label(self.preview_page, text='输入正文后点击「更新出图」',
                 bg=C_CARD, fg=C_SUB, font=(FONT, 10)).place(relx=.5, rely=.45, anchor='center')
        def section(title):
            page=tk.Frame(settings,bg=C_CARD)
            settings.add(page,text=title)
            canvas=tk.Canvas(page,bg=C_CARD,highlightthickness=0)
            scroll=ttk.Scrollbar(page,command=canvas.yview)
            canvas.pack(side='left',fill='both',expand=True)
            body=tk.Frame(canvas,bg=C_CARD,padx=6,pady=6)
            item=canvas.create_window(0,0,window=body,anchor='nw')
            def resize(event):
                canvas.itemconfigure(item,width=canvas.winfo_width())
                canvas.configure(scrollregion=canvas.bbox('all'))
                if body.winfo_reqheight()>canvas.winfo_height():
                    scroll.pack(side='right',fill='y')
                else:
                    scroll.pack_forget()
                    canvas.yview_moveto(0)
            canvas.configure(yscrollcommand=scroll.set)
            canvas.bind('<Configure>',resize)
            body.bind('<Configure>',resize)
            def wheel(event):
                if str(event.widget).startswith(str(page)) and scroll.winfo_ismapped() and not isinstance(event.widget,ttk.Combobox):
                    canvas.yview_scroll(-int(event.delta/120),'units')
            root.bind('<MouseWheel>',wheel,add='+')
            return body
        self.nb = ttk.Notebook(workspace)
        self.nb.pack(side='left', fill='both', expand=True)
        direct, spec, batch = (tk.Frame(self.nb, bg=C_CARD, padx=12, pady=9) for _ in range(3))
        for tab, title in ((direct, '正文编辑'), (spec, '导入 spec'), (batch, '批量生成')):
            self.nb.add(tab, text=title)

        self.status = tk.StringVar(value='输入正文或填入示例，即可预览。')
        self.out = tk.StringVar(value=str(Path.home() / '手写笔记.png'))
        self.spec = tk.StringVar()
        self.seed = tk.StringVar(value='21')
        self.jitter = tk.BooleanVar(value=True)
        self.vary = tk.BooleanVar(value=False)
        self.stroke = tk.BooleanVar(value=False)   # 汉字走笔画引擎（每个字一笔一笔写）
        self.paper_image_path = None                # 导入的纸张照片
        self.in_batch = False
        self.single_output = self.out.get()
        self.batch_output = str(Path.home())
        self.counts = tk.StringVar()
        self.issue_text = tk.StringVar()
        self.batch_status = tk.StringVar(value='尚未选择文本文件')
        self.kind = tk.StringVar(value='PNG')
        self.paginate = tk.BooleanVar(value=True)
        self.resolution = tk.StringVar(value='高 · 1650 px')

        self._label(direct, '每行一段。# 开头是标题，空行分段，$…$ 插入公式。').pack(anchor='w')
        bar = tk.Frame(direct, bg=C_CARD)
        bar.pack(fill='x', pady=7)
        ttk.Button(bar, text='填入示例', command=self.fill_demo).pack(side='left')
        ttk.Button(bar, text='清空', command=self.clear_text).pack(side='left', padx=6)
        self.issue_btn = ttk.Button(bar, text='检查异常字符', command=self.show_issues)
        self.issue_btn.pack(side='right')
        editor = tk.Frame(direct, bg=C_LINE, padx=1, pady=1)
        editor.pack(fill='both', expand=True)
        self.gutter = tk.Canvas(editor, width=43, bg='#f7f9f8', highlightthickness=0)
        self.gutter.pack(side='left', fill='y')
        self.textbox = tk.Text(editor, font=(FONT, 12), wrap='word', undo=True,
                               bd=0, highlightthickness=0, bg='#ffffff', fg=C_TEXT,
                               insertbackground=C_PRIMARY, padx=10, pady=9, width=32, height=8,
                               spacing1=3, spacing3=3)
        scrollbar = ttk.Scrollbar(editor, command=self.textbox.yview)
        scrollbar.pack(side='right', fill='y')
        self.textbox.pack(side='left', fill='both', expand=True)
        self.textbox.configure(yscrollcommand=lambda a, b: (scrollbar.set(a, b), self._schedule_editor()))
        self.textbox.tag_configure('bad_character', background='#ffe0e7', foreground='#981a3d')
        self.textbox.tag_configure('current_issue', background='#f6a5b8', foreground='#641027')
        self.textbox.bind('<<Modified>>', self._editor_modified)
        self.textbox.bind('<Configure>', lambda _e: self._schedule_editor())
        self.textbox.bind('<KeyRelease>', lambda _e: self._schedule_editor())
        footer = tk.Frame(direct, bg=C_CARD)
        footer.pack(fill='x', pady=(5, 0))
        self._label(footer, variable=self.issue_text).pack(side='left')
        self._label(footer, variable=self.counts).pack(side='right')

        self._label(spec, '导入 JSON spec，或选择可信的 Python spec。').pack(anchor='w', pady=6)
        self._path_row(spec, self.spec, self.pick_spec).pack(fill='x', pady=5)
        ttk.Button(spec, text='生成 spec 模板', command=self.make_template).pack(anchor='w', pady=5)
        ttk.Button(spec, text='使用概率论示例', command=self.use_example).pack(anchor='w')
        self._label(batch, '选择多个 UTF-8 文本。每个文件生成一张笔记。').pack(anchor='w', pady=6)
        ttk.Button(batch, text='选择多个 TXT…', command=self.pick_batch).pack(anchor='w', pady=5)
        self._label(batch, variable=self.batch_status).pack(anchor='w')

        writing = self._card(section('字体'), '手写样式')
        writing.pack(fill='x', pady=(0, 7))
        self.font_var = tk.StringVar(value=next(iter(self.font_paths)))
        font_row = tk.Frame(writing, bg=C_CARD)
        font_row.pack(fill='x')
        self.font_combo = ttk.Combobox(font_row, values=tuple(self.font_paths), textvariable=self.font_var,
                                      state='readonly', width=11)
        self.font_combo.pack(side='left', fill='x', expand=True)
        ttk.Button(font_row, text='导入字体', command=self.choose_font).pack(side='right', padx=(6, 0))
        tiles = tk.Frame(writing, bg=C_CARD)
        tiles.pack(fill='x', pady=(7, 0))
        self.font_samples = []
        for i, (name, path) in enumerate(self.font_paths.items()):
            sample = Image.new('RGBA', (76, 49))
            ImageDraw.Draw(sample).text((4, 5), '笔记', font=ImageFont.truetype(str(path), 33), fill=C_TEXT)
            photo = ImageTk.PhotoImage(sample, master=root)
            self.font_samples.append(photo)
            tile = ttk.Radiobutton(tiles, text=name, image=photo, compound='top',
                                   variable=self.font_var, value=name, style='Tile.TRadiobutton')
            tile.grid(row=i//3, column=i%3, sticky='ew', padx=2, pady=2)
            tiles.columnconfigure(i%3, weight=1)

        effect = self._card(section('笔迹'), '书写效果')
        effect.pack(fill='x', pady=(0, 7))
        effect_fields = tk.Frame(effect, bg=C_CARD)
        effect_fields.pack(fill='x')
        self.size_var, _ = self._choice(effect_fields, '字号', [x[0] for x in SIZES], '标准', 0, 0)
        self.line_var, _ = self._choice(effect_fields, '行距', [x[0] for x in SPACING], '标准', 1, 0)
        self.space_var, _ = self._choice(effect_fields, '字距', [x[0] for x in SPACING], '标准', 2, 0)
        self._label(effect_fields, '种子').grid(row=2, column=2, padx=(8, 3))
        ttk.Button(effect_fields, text='更换笔迹种子', command=self.new_seed).grid(
            row=4, column=0, columnspan=2, sticky='ew')
        self.seed_entry = ttk.Entry(effect_fields, textvariable=self.seed, width=8)
        self.seed_entry.grid(row=2, column=3, sticky='ew')
        self.weight_var, _ = self._choice(effect_fields, '粗细', ('细', '适中', '粗'), '适中', 3, 0)
        self.frac_var, _ = self._choice(effect_fields, '分式', ('竖式', '横式'), '竖式', 6, 0)
        self.variant_var, self.variant_combo = self._choice(effect_fields, '同字变化', ('关闭', '标准', '明显', '很强'), '明显', 7, 0)
        ttk.Checkbutton(effect_fields, text='正文微抖', variable=self.jitter).grid(
            row=3, column=2, columnspan=2, sticky='w', padx=(5, 0))
        ttk.Checkbutton(effect_fields, text='笔画模式', variable=self.stroke).grid(
            row=4, column=2, columnspan=2, sticky='w', padx=(5, 0))
        self.hand_var = tk.StringVar(value='标准')
        self.hand_combo = ttk.Combobox(effect_fields, textvariable=self.hand_var, width=6, state='readonly',
                                       values=[h[0] for h in HANDS])
        self._label(effect_fields, '笔型').grid(row=5,column=0,sticky='w')
        self.hand_combo.grid(row=5, column=1, sticky='ew')
        self.math_var, self.math_combo = self._choice(effect_fields,'公式笔迹',('工整','自然','明显'),'自然',8,0)
        def sync_modes(*_):
            for combo in (self.hand_combo, self.variant_combo):
                combo.configure(state='readonly' if self.stroke.get() else 'disabled')
        self.stroke.trace_add('write', sync_modes)
        sync_modes()

        paper = self._card(section('纸张'), '纸张与背景')
        paper.pack(fill='x')
        self.pattern = tk.StringVar(value='横线纸')
        patterns = tk.Frame(paper, bg=C_CARD)
        patterns.pack(fill='x', pady=(0, 5))
        for index, name in enumerate(('横线纸', '方格纸', '空白纸', '点阵纸')):
            ttk.Radiobutton(patterns, text=name, variable=self.pattern, value=name,
                            style='Tile.TRadiobutton').grid(row=0, column=index, padx=2, sticky='ew')
            patterns.columnconfigure(index, weight=1)
        colors = tk.Frame(paper, bg=C_CARD)
        colors.pack(fill='x')
        self.paper_var, self.paper_combo = self._choice(colors, '纸色', [x[0] for x in PAPERS], PAPERS[0][0], 0, 0)
        custom = tk.Frame(paper, bg=C_CARD)
        custom.pack(fill='x', pady=(4, 0))
        self.paper_image_label = tk.StringVar(value='未导入（用上面的纸色）')
        ttk.Button(custom, text='导入纸张照片', command=self._pick_paper_image).pack(side='left')
        ttk.Button(custom, text='清除', command=self._clear_paper_image).pack(side='left', padx=(6, 0))
        note = tk.Frame(paper, bg=C_CARD)
        note.pack(fill='x', pady=(3, 0))
        ttk.Label(note, textvariable=self.paper_image_label, style='Hint.TLabel',
                  wraplength=320, justify='left').pack(side='left')
        self.ink_var, _ = self._choice(colors, '墨色', [x[0] for x in INKS], INKS[0][0], 1, 0)

        actions = tk.Frame(output, bg=C_CARD)
        actions.pack(fill='x', pady=(6, 0))
        ttk.Combobox(actions, width=6, state='readonly', values=('PNG', 'JPG'),
                     textvariable=self.kind).pack(side='left', padx=(0, 6))
        ttk.Combobox(actions, width=15, state='readonly', values=('高 · 1650 px', '中 · 1350 px', '超高 · 2000 px'),
                     textvariable=self.resolution).pack(side='left')
        ttk.Checkbutton(actions, text='长文自动分页', variable=self.paginate).pack(side='left', padx=7)
        tk.Label(actions,textvariable=self.status,fg=C_SUB,bg=C_CARD,font=(FONT,9),anchor='e').pack(side='right',fill='x',expand=True)
        self.go_btn = ttk.Button(top, text='更新出图', command=lambda: self.go(preview=True), style='Primary.TButton')
        self.go_btn.pack(side='right')
        self.preview_btn = ttk.Button(top, text='导出全部', command=self.export_batch)
        ttk.Button(top,text='生成记录',command=self.show_history).pack(side='right')
        ttk.Button(top,text='样式模板',command=self.choose_style).pack(side='right',padx=10)
        self.nb.bind('<<NotebookTabChanged>>', self._tab_changed)
        self.kind.trace_add('write', self._sync_extension)
        self.root.bind('<Control-Return>', lambda _e: self.go(preview=True))
        self._schedule_editor()

    def _init_style(self):
        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure('.', font=(FONT, 10), foreground=C_TEXT)
        soft='#eef2f1'
        style.configure('TNotebook', background=C_BG, borderwidth=0,lightcolor=C_CARD,darkcolor=C_CARD,bordercolor=C_CARD)
        style.configure('TNotebook.Tab',background=C_BG,padding=(18,10),borderwidth=0,foreground=C_SUB)
        style.layout('TNotebook.Tab',[('Notebook.padding',{'sticky':'nswe','children':[('Notebook.label',{'sticky':''})]})])
        style.configure('TNotebook.Tab',expand=(0,0,0,0))
        style.map('TNotebook.Tab',padding=[('selected',(18,10))],expand=[('selected',(0,0,0,0))])
        style.map('TNotebook.Tab',background=[('selected',C_CARD)],foreground=[('selected',C_PRIMARY_D)])
        style.configure('TButton',padding=(12,7),background=soft,relief='flat',borderwidth=0)
        style.map('TButton',background=[('active','#dce9e6')])
        style.configure('Primary.TButton',background=C_PRIMARY,foreground='white',padding=(20,8))
        style.map('Primary.TButton',background=[('disabled','#91ada8'),('active',C_PRIMARY_D)])
        style.configure('TCheckbutton',background=C_CARD)
        style.configure('Tile.TRadiobutton',background=soft,padding=(5,8))
        style.layout('Tile.TRadiobutton',[('Radiobutton.padding',{'sticky':'nswe','children':[('Radiobutton.label',{'sticky':''})]})])
        style.map('Tile.TRadiobutton',background=[('selected','#cee6df'),('active','#e0ece8')],foreground=[('selected',C_PRIMARY_D)])
        for kind in ('TEntry','TCombobox'):
            style.configure(kind,padding=5,bordercolor=C_LINE,lightcolor=C_CARD,darkcolor=C_CARD,arrowcolor=C_SUB)
        style.map('TCombobox',fieldbackground=[('readonly',soft)])
        style.configure('Vertical.TScrollbar',background=C_LINE,troughcolor=C_CARD,borderwidth=0,arrowsize=10)

    def _label(self, parent, text='', variable=None):
        return tk.Label(parent, text=text, textvariable=variable, font=(FONT, 9), fg=C_SUB, bg=C_CARD)

    def _card(self, parent, title):
        card = tk.Frame(parent, bg=C_CARD, padx=12, pady=8, highlightthickness=0,
                        highlightbackground=C_LINE)
        tk.Label(card, text=title, bg=C_CARD, fg=C_TEXT,
                 font=(FONT, 11, 'bold')).pack(anchor='w', pady=(0, 5))
        return card

    def _path_row(self, parent, value, action):
        row = tk.Frame(parent, bg=C_CARD)
        ttk.Entry(row, textvariable=value).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='浏览…', command=action).pack(side='right', padx=(6, 0))
        return row

    def _choice(self, parent, caption, values, default, row, col):
        var = tk.StringVar(value=default)
        self._label(parent, caption).grid(row=row, column=col, sticky='w', padx=(0, 5), pady=2)
        combo = ttk.Combobox(parent, textvariable=var, state='readonly', values=values, width=11)
        combo.grid(row=row, column=col+1, sticky='ew', pady=2)
        parent.columnconfigure(col+1, weight=1)
        return var, combo

    def _editor_modified(self, _event):
        if self.textbox.edit_modified():
            self.textbox.edit_modified(False)
            self.textbox.tag_remove('current_issue', '1.0', 'end')
            self._schedule_editor()

    def _schedule_editor(self):
        if self.editor_update is None:
            self.editor_update = self.root.after_idle(self._refresh_editor)

    def _refresh_editor(self):
        self.editor_update = None
        raw = self.textbox.get('1.0', 'end-1c')
        self.issues = scan_garbage(raw)
        self.textbox.tag_remove('bad_character', '1.0', 'end')
        lines = raw.split('\n')
        for line, col, ch in self.issues:
            start = self._text_index(lines, line, col)
            end = self._text_index(lines, line, col + 1)
            self.textbox.tag_add('bad_character', start, end)
        bad_lines = {line for line, _, _ in self.issues}
        self.issue_text.set(f'{len(self.issues)} 处异常，点击上方按钮定位' if self.issues else '')
        caret = self.textbox.index('insert').split('.')[0]
        self.counts.set(f'第 {caret} 行  /  共 {len(lines)} 行 · {len(raw.replace(chr(10), ""))} 字')
        self.gutter.delete('all')
        index = self.textbox.index('@0,0')
        while metrics := self.textbox.dlineinfo(index):
            line = int(index.split('.')[0])
            if index == f'{line}.0' or index == self.textbox.index('@0,0'):
                self.gutter.create_text(43, metrics[1] + metrics[3] / 2, text=str(line), anchor='e',
                                        fill='#ad2148' if line in bad_lines else C_SUB,
                                        font=('Consolas', 10))
            next_index = self.textbox.index(f'{line+1}.0')
            if next_index == index or self.textbox.compare(next_index, '>=', 'end'):
                break
            index = next_index

    def _text_index(self, lines, line, col):
        units = self.root.tk.call('string', 'length', lines[line - 1][:col - 1])
        return f'{line}.{units}'

    def _jump_issue(self, line, col, _ch):
        lines = self.textbox.get('1.0', 'end-1c').split('\n')
        index = self._text_index(lines, line, col)
        end = self._text_index(lines, line, col + 1)
        self.textbox.tag_remove('current_issue', '1.0', 'end')
        self.textbox.tag_add('current_issue', index, end)
        self.textbox.mark_set('insert', index)
        self.textbox.see(index)
        self.textbox.focus_set()
        self._schedule_editor()

    def show_issues(self):
        issues = scan_garbage(self.textbox.get('1.0', 'end-1c'))
        if not issues:
            self.status.set('正文没有检测到异常字符。')
            return
        self._jump_issue(*issues[0])
        dialog = tk.Toplevel(self.root)
        dialog.title('异常字符定位')
        dialog.transient(self.root)
        ttk.Label(dialog, text='选择一项，正文会跳到对应位置。').pack(padx=12, pady=8)
        box = tk.Listbox(dialog, width=44, height=min(10, len(issues)), exportselection=False)
        box.pack(fill='both', expand=True, padx=12, pady=(0, 10))
        for line, col, ch in issues:
            box.insert('end', f'第 {line} 行，第 {col} 列    {ch!r}  (U+{ord(ch):04X})')
        box.selection_set(0)
        def jump(_event):
            selected = box.curselection()
            if selected:
                self._jump_issue(*issues[selected[0]])
                box.focus_set()
        box.bind('<<ListboxSelect>>', jump)
        box.bind('<Double-1>', lambda _e: dialog.destroy())

    def _sync_extension(self, *_):
        if self.nb.index('current') == 2:
            return
        path = self.out.get().strip()
        if path:
            self.out.set(str(Path(path).with_suffix('.' + self.kind.get().lower())))

    def _tab_changed(self, _event):
        batch = self.nb.index('current') == 2
        self.preview_btn.configure(state='disabled' if self.go_btn.instate(['disabled']) else 'normal')
        if batch:
            self.preview_btn.pack(side='right', padx=10, before=self.go_btn)
        else:
            self.preview_btn.pack_forget()
        if batch != self.in_batch:
            if batch:
                self.single_output = self.out.get()
                self.out.set(self.batch_output)
            else:
                self.batch_output = self.out.get()
                self.out.set(self.single_output)
                self._sync_extension()
            self.in_batch = batch

    def pick_batch(self):
        paths = filedialog.askopenfilenames(title='选择文本文件', filetypes=[('UTF-8 文本', '*.txt')])
        if paths:
            self.batch_paths = paths
            self.batch_status.set(f'已选择 {len(paths)} 个文本文件。')

    def choose_font(self):
        _lib = r'E:\字体库-可导入'
        path = filedialog.askopenfilename(
            initialdir=_lib if os.path.isdir(_lib) else None,
            title='导入正文字体', filetypes=[('字体文件', '*.ttf *.otf *.ttc')])
        if not path:
            return
        try:
            ImageFont.truetype(path, 20)
        except OSError as exc:
            messagebox.showerror('无法读取字体', str(exc))
            return
        name = '自定义 · ' + Path(path).stem
        self.font_paths[name] = Path(path)
        self.font_combo.configure(values=tuple(self.font_paths))
        self.font_var.set(name)

    def choose_style(self):
        dialog = tk.Toplevel(self.root)
        dialog.title('样式模板')
        dialog.transient(self.root)
        dialog.configure(bg=C_CARD)
        dialog.grab_set()
        tiles = tk.Frame(dialog, bg=C_CARD, padx=14, pady=14)
        tiles.pack(fill='both', expand=True)
        presets = [
            ('课堂横线', '横线纸', PAPERS[0], INKS[0], '标准'),
            ('理科方格', '方格纸', PAPERS[1], INKS[1], '标准'),
            ('暖纸速记', '空白纸', PAPERS[2], INKS[0], '紧凑'),
        ]

        def use(name, pattern, paper, ink, spacing):
            self._clear_paper_image()
            self.pattern.set(pattern)
            self.paper_var.set(paper[0])
            self.ink_var.set(ink[0])
            self.line_var.set(spacing if spacing in [item[0] for item in SPACING] else '标准')
            dialog.destroy()
            self.status.set(f'已应用「{name}」')
            if self.nb.index('current') == 0 and self.textbox.get('1.0', 'end-1c').strip():
                self.go(preview=True)

        for index, (name, pattern, paper, ink, spacing) in enumerate(presets):
            tile = tk.Frame(tiles, bg=C_CARD)
            tile.grid(row=0, column=index, padx=5)
            canvas = tk.Canvas(tile, width=146, height=94, bg='#%02x%02x%02x' % paper[1],
                               highlightthickness=1, highlightbackground=C_LINE)
            canvas.pack()
            if pattern != '空白纸':
                for y in range(14, 95, 14):
                    canvas.create_line(0, y, 146, y, fill='#cdd4d1')
            if pattern == '方格纸':
                for x in range(14, 147, 14):
                    canvas.create_line(x, 0, x, 94, fill='#cdd4d1')
            canvas.create_text(73, 43, text='手写笔记', font=(FONT, 15, 'italic'), fill='#%02x%02x%02x' % ink[1])
            ttk.Button(tile, text=name, command=lambda preset=presets[index]: use(*preset)).pack(
                fill='x', pady=(6, 0))
            canvas.bind('<Button-1>', lambda _event, preset=presets[index]: use(*preset))

    def save_history(self, outputs):
        recent = [path.resolve() for path, _ in outputs]
        self.history = list(dict.fromkeys(self.history + recent))
        self.history = [path for path in self.history if path not in recent] + list(dict.fromkeys(recent))
        self.history = self.history[-200:]
        self.history_file.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.history_file.parent) as stage:
            pending = Path(stage, 'history.json')
            pending.write_text(json.dumps(list(map(str, self.history)), ensure_ascii=False), encoding='utf-8')
            pending.replace(self.history_file)

    def show_history(self):
        dialog = tk.Toplevel(self.root)
        dialog.title('生成记录')
        dialog.transient(self.root)
        paths = list(reversed(self.history))
        if not paths:
            ttk.Label(dialog, text='暂无生成记录。导出图片后会自动记录保存位置。', padding=20).pack()
            return
        dialog.geometry('760x340')
        box = tk.Listbox(dialog, width=64, height=min(12, len(paths)))
        box.pack(fill='both', expand=True, padx=10, pady=10)
        for path in paths:
            box.insert('end', str(path))

        def open_item(_event=None):
            selected = box.curselection()
            if selected:
                path = paths[selected[0]]
                if path.is_file():
                    self.show_preview(path)
                else:
                    messagebox.showinfo('文件已移动或删除', str(path), parent=dialog)

        ttk.Button(dialog, text='打开所选图片', command=open_item).pack(pady=(0,10))
        box.selection_set(0)
        box.bind('<Double-1>', open_item)
        box.bind('<Return>', open_item)

    def fill_demo(self):
        self.textbox.delete('1.0', 'end')
        self.textbox.insert('1.0',
            '# 我的手写笔记\n'
            '今天天气很好，来写几行字试试。\n'
            '公式：$E=mc^2$\n\n'
            'a^2+b^2=c^2\n\n'
            '圆面积 $S=\\pi r^2$，周长 $C=2\\pi r$。\n')
        self.status.set('已填入示例，可直接点「生成图片」')

    def clear_text(self):
        self.textbox.delete('1.0', 'end')
        self.status.set('已清空，写点内容吧')

    # ---------- 页2 动作 ----------
    def make_template(self):
        p = filedialog.asksaveasfilename(title='保存 spec 模板', initialfile='我的模板.py',
                                         defaultextension='.py', filetypes=[('Python spec', '*.py')])
        if not p:
            return
        try:
            with open(p, 'w', encoding='utf-8') as f:
                f.write(SPEC_TEMPLATE)
            self.spec.set(p)
            self.out.set(os.path.splitext(p)[0] + '.' + self.kind.get().lower())
            messagebox.showinfo('已生成',
                'spec 模板已生成：\n' + p + '\n\n'
                '用记事本打开它，改 LINES 里的内容保存，\n'
                '再回到程序点「生成图片」即可。')
            self.status.set('已生成模板并填好路径')
        except Exception as e:
            messagebox.showerror('生成失败', str(e))

    def pick_spec(self):
        p = filedialog.askopenfilename(title='选择 spec 文件',
                                       filetypes=[('spec 文件 (*.py *.json)', '*.py *.json'),
                                                  ('所有文件', '*.*')])
        if p:
            self.spec.set(p)
            if not self.out.get():
                self.out.set(os.path.splitext(p)[0] + '.' + self.kind.get().lower())

    def use_example(self):
        resources = Path(getattr(sys, '_MEIPASS', Path(HERE).parent))
        source = resources / 'examples' / 'prob_4_4.py'
        if not source.is_file():
            messagebox.showwarning('找不到示例', '程序缺少 examples/prob_4_4.py。')
            return
        self.spec.set(str(source))
        self.out.set(str(Path.home() / ('示例输出.' + self.kind.get().lower())))
        self.status.set('已填入示例，点「预览效果」试试')

    def show_preview(self, path=None, *, allow_save=False, enlarged=False, start_page=0):
        path = path or self.last_output
        if path is None:
            return
        paths = list(path) if isinstance(path, (list, tuple)) else [path]
        embedded = allow_save and not enlarged
        if embedded:
            dialog = self.preview_page
            for widget in dialog.winfo_children():
                widget.destroy()
            self.settings.select(dialog)
        else:
            dialog = tk.Toplevel(self.root)
            dialog.title('笔记预览')
            dialog.geometry(f'{min(1120, self.root.winfo_screenwidth() - 68)}x'
                            f'{min(820, self.root.winfo_screenheight() - 140)}')
            dialog.transient(self.root)
            dialog.lift()
        if enlarged:
            dialog.state('zoomed')
        toolbar = ttk.Frame(dialog, padding=7)
        toolbar.pack(fill='x')
        tools = ttk.Frame(dialog, padding=(7, 0, 7, 7))
        tools.pack(side='bottom', fill='x')
        page_label = ttk.Label(toolbar)
        page_label.pack(side='left', padx=(0, 8))
        frame = ttk.Frame(dialog)
        frame.pack(fill='both', expand=True)
        canvas = tk.Canvas(frame, highlightthickness=0, bg=C_BG)
        yscroll = ttk.Scrollbar(frame, orient='vertical', command=canvas.yview)
        xscroll = ttk.Scrollbar(frame, orient='horizontal', command=canvas.xview)
        canvas.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        yscroll.pack(side='right', fill='y')
        xscroll.pack(side='bottom', fill='x')
        canvas.pack(side='left', fill='both', expand=True)
        zoom = self.preview_zoom if embedded else tk.StringVar(dialog, value='适应宽度')
        page = start_page
        pending = None

        def redraw(reset=False):
            nonlocal pending
            pending = None
            try:
                with Image.open(paths[page]) as source:
                    if zoom.get() == '适应宽度':
                        width = max(1, canvas.winfo_width())
                    else:
                        width = round(source.width * int(zoom.get()[:-1]) / 100)
                    height = max(1, round(source.height * width / source.width))
                    image = source.resize((width, height), Image.Resampling.LANCZOS)
                canvas.photo = ImageTk.PhotoImage(image, master=dialog)
                canvas.delete('page')
                canvas.create_image(0, 0, image=canvas.photo, anchor='nw', tags='page')
                canvas.configure(scrollregion=(0, 0, width, height))
                page_label.configure(text=f'{page + 1} / {len(paths)} 页')
                previous.configure(state='normal' if page else 'disabled')
                following.configure(state='normal' if page + 1 < len(paths) else 'disabled')
                if reset:
                    canvas.xview_moveto(0)
                    canvas.yview_moveto(0)
            except (OSError, Image.DecompressionBombError) as exc:
                messagebox.showerror('无法打开预览', str(exc), parent=dialog)

        def move(delta):
            nonlocal page
            page = max(0, min(page + delta, len(paths) - 1))
            redraw(True)

        def close():
            if pending is not None:
                canvas.after_cancel(pending)
            dialog.destroy()

        if not embedded:
            dialog.protocol('WM_DELETE_WINDOW', close)
            dialog.bind('<Escape>', lambda _event: close())

        def cancel_resize(_event):
            nonlocal pending
            if pending is not None:
                canvas.after_cancel(pending)
                pending = None

        canvas.bind('<Destroy>', cancel_resize)

        def resize(_event):
            nonlocal pending
            if pending is not None:
                canvas.after_cancel(pending)
            pending = canvas.after(120, redraw)

        previous = ttk.Button(toolbar, text='上一页', command=lambda: move(-1))
        previous.pack(side='left')
        following = ttk.Button(toolbar, text='下一页', command=lambda: move(1))
        following.pack(side='left', padx=5)
        if embedded:
            def expand(_event=None):
                self.show_preview(paths, allow_save=True, enlarged=True, start_page=page)
            ttk.Button(toolbar, text='看大图', command=expand).pack(side='right')
            canvas.configure(cursor='hand2')
            canvas.bind('<Double-Button-1>', expand)
        levels = ('适应宽度', '50%', '75%', '100%', '125%', '150%')
        selector = ttk.Combobox(tools, values=levels, state='readonly', width=10, textvariable=zoom)
        selector.pack(side='left', padx=4)
        selector.bind('<<ComboboxSelected>>', lambda _event: redraw(True))
        def wheel_zoom(event):
            if not hasattr(canvas, 'photo'):
                return 'break'
            with Image.open(paths[page]) as source:
                current = canvas.photo.width() * 100 / source.width
            steps = [int(level[:-1]) for level in levels[1:]]
            if event.delta > 0:
                scale = next((step for step in steps if step > current + .1), None)
            else:
                scale = next((step for step in reversed(steps) if step < current - .1), None)
            if scale:
                zoom.set(f'{scale}%')
            elif event.delta < 0:
                zoom.set('适应宽度')
            redraw()
            return 'break'
        canvas.bind('<Control-MouseWheel>', wheel_zoom)
        if allow_save:
            ttk.Button(tools, text='保存图片' if len(paths) == 1 else '保存全部页面',
                       style='Primary.TButton', command=lambda: self.save_preview(paths, dialog)).pack(side='right', padx=8)
        canvas.bind('<Configure>', resize)
        canvas.bind('<MouseWheel>', lambda event: canvas.yview_scroll(-int(event.delta / 120), 'units'))

    def save_preview(self, paths, dialog):
        if len(paths) == 1:
            suffix = paths[0].suffix
            name = filedialog.asksaveasfilename(parent=dialog, title='保存图片',
                    initialfile='手写笔记' + suffix, defaultextension=suffix,
                    filetypes=[(suffix[1:].upper(), '*' + suffix)])
            if not name:
                return
            targets = [Path(name).with_suffix(suffix)]
        else:
            name = filedialog.askdirectory(parent=dialog, title='选择分页图片保存位置')
            if not name:
                return
            folder = Path(name, '手写笔记')
            number = 2
            while folder.exists():
                folder = Path(name, f'手写笔记 {number}')
                number += 1
            targets = [folder / f'第 {i} 页{path.suffix}' for i, path in enumerate(paths, 1)]
        try:
            targets[0].parent.mkdir(parents=True, exist_ok=True)
            for source, target in zip(paths, targets):
                with tempfile.TemporaryDirectory(dir=target.parent) as stage:
                    pending = Path(stage, target.name)
                    shutil.copyfile(source, pending)
                    pending.replace(target)
            self.save_history([(target, None) for target in targets])
        except OSError as exc:
            messagebox.showerror('保存未完成', str(exc), parent=dialog)
            return
        self.status.set(f'已保存 {len(targets)} 张图片')
        messagebox.showinfo('已保存', str(targets[0] if len(targets) == 1 else targets[0].parent), parent=dialog)

    def export_batch(self):
        if self.batch_paths and self.pick_out():
            self.go()
        elif not self.batch_paths:
            messagebox.showinfo('批量导出', '请先选择 TXT 文件。', parent=self.root)

    def pick_out(self):
        current = Path(self.out.get().strip() or Path.home()).expanduser()
        if self.nb.index('current') == 2:
            initial = current if current.is_dir() else current.parent
            path = filedialog.askdirectory(title='选择批量输出目录', parent=self.root,
                                           initialdir=str(initial if initial.is_dir() else Path.home()))
        else:
            ext = '.' + self.kind.get().lower()
            directory = current if current.is_dir() else current.parent
            filename = '手写笔记' + ext if current.is_dir() else current.with_suffix(ext).name
            path = filedialog.asksaveasfilename(title='保存图片', parent=self.root,
                                                initialdir=str(directory if directory.is_dir() else Path.home()),
                                                initialfile=filename, defaultextension=ext,
                                                filetypes=[(self.kind.get() + ' 图片', '*' + ext)])
        if path:
            self.out.set(path)
        return bool(path)

    def _pick_paper_image(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(
            title='选择纸张照片',
            filetypes=[('图片', '*.jpg *.jpeg *.png *.webp *.bmp'), ('所有文件', '*.*')])
        if not path:
            return
        self.paper_image_path = path
        self.paper_image_label.set(Path(path).name)

    def _clear_paper_image(self):
        self.paper_image_path = None
        self.paper_image_label.set('未导入（用上面的纸色）')

    def _style(self):
        def find(options, name):
            return next(option for option in options if option[0] == name)
        size = find(SIZES, self.size_var.get())
        return {
            'font': str(self.font_paths[self.font_var.get()]),
            'ink': find(INKS, self.ink_var.get())[1],
            'paper': find(PAPERS, self.paper_var.get())[1],
            'pattern': self.pattern.get(),
            'weight': {'细': -1, '适中': 0, '粗': 1}[self.weight_var.get()],
            'jitter': self.jitter.get(),
            'stroke': self.stroke.get(),
            'stroke_hand': self.hand_var.get(),
            'math_strength': {'工整':0.,'自然':1.,'明显':1.55}[self.math_var.get()],
            'frac_style': self.frac_var.get(),
            'stroke_variant': {'关闭': 0.0, '标准': 1.0, '明显': 1.6, '很强': 2.2}[self.variant_var.get()],
            'paper_image': self.paper_image_path,
            'font_scale': size[1],
            'line_gap': size[2] * find(SPACING, self.line_var.get())[1],
            'char_gap': size[3] * find(SPACING, self.space_var.get())[2],
        }

    def new_seed(self):
        import secrets
        self.seed.set(str(secrets.randbelow(999999)+1))
        self.status.set('已更换笔迹。预览和导出将使用同一个种子。')

    def go(self, preview=False):
        if self.go_btn.instate(['disabled']):
            return
        mode = self.nb.index('current')
        source_snapshot = None
        spans = None
        ext = '.' + self.kind.get().lower()
        try:
            seed = int(self.seed.get())
            if not 0 <= seed < 2**32:
                raise ValueError('种子必须在 0 至 4294967295 之间。')
            if preview:
                self.preview_count += 1
                destination = Path(self.preview_folder.name, str(self.preview_count), '预览' + ext)
            else:
                output = self.out.get().strip()
                destination = Path(output or (Path.home() if mode == 2 else Path.home() / ('手写笔记' + ext))).expanduser()
                if mode != 2 and not destination.suffix:
                    destination = destination.with_suffix(ext)
                allowed = {'.jpg', '.jpeg'} if ext == '.jpg' else {'.png'}
                if mode != 2 and destination.suffix.lower() not in allowed:
                    raise ValueError(f'保存路径和输出格式不一致，请使用 {ext} 扩展名。')
            if mode == 0:
                raw = self.textbox.get('1.0', 'end-1c')
                if not raw.strip():
                    raise ValueError('请先输入文字，或点击「填入示例」。')
                issues = scan_garbage(raw)
                if issues:
                    self._jump_issue(*issues[0])
                    line, col, _ = issues[0]
                    if not messagebox.askyesno('检测到异常字符',
                            f'共 {len(issues)} 处，首处位于第 {line} 行、第 {col} 列。\n'
                            '已在正文标红。是否跳过异常字符继续？', default='no'):
                        self.show_issues()
                        return
                source_snapshot = raw
                spans = []
                lines = parse_text(raw, source_spans=spans)
                if not lines:
                    raise ValueError('没有可生成的内容。')
                jobs = [(destination, lines, None)]
            elif mode == 1:
                spec = Path(self.spec.get().strip()).expanduser()
                if not spec.is_file() or spec.suffix.lower() not in {'.py', '.json'}:
                    raise ValueError('请选择 .py 或 .json spec 文件。')
                example = Path(getattr(sys, '_MEIPASS', Path(HERE).parent), 'examples', 'prob_4_4.py')
                if spec.suffix.lower() == '.py' and spec.resolve() != example.resolve():
                    if not messagebox.askyesno('确认运行 Python spec',
                            '仅在信任文件来源时继续运行 Python spec。', default='no'):
                        return
                jobs = [(destination, None, str(spec))]
            else:
                if not self.batch_paths:
                    raise ValueError('请先选择 TXT 文件。')
                if preview:
                    jobs = [(destination, None, Path(self.batch_paths[0]))]
                else:
                    jobs = [(destination / (Path(p).stem + ext), None, Path(p)) for p in self.batch_paths]
                names = [str(path.resolve()).casefold() for path, _, _ in jobs]
                if len(names) != len(set(names)) or any(path.exists() for path, _, _ in jobs):
                    raise ValueError('批量输出有同名或已有文件，请改用空目录，并确认输入文件名不重复。')
            if not preview and mode != 2 and destination.exists():
                if not messagebox.askyesno('覆盖图片', f'是否覆盖已有图片？\n{destination}', default='no'):
                    return
            width = int(self.resolution.get().split('·')[1].split()[0])
            style = self._style()
            paginate = self.paginate.get()
        except (ValueError, OSError) as exc:
            messagebox.showerror('检查输入', str(exc))
            return

        self.go_btn.configure(state='disabled', text='正在预览…' if preview else '正在生成…')
        self.preview_btn.configure(state='disabled')
        self.status.set('正在准备预览…' if preview else '正在准备渲染…')

        def work():
            outputs = []
            errors = []
            failed_span = None
            for index, (target, lines, source) in enumerate(jobs, 1):
                try:
                    self.render_events.put(('progress', f'正在渲染{"预览" if preview else "图片"} {index}/{len(jobs)}'))
                    if isinstance(source, Path):
                        raw = source.read_text(encoding='utf-8-sig').strip()
                        lines = parse_text(raw)
                        if not lines:
                            raise ValueError('文本为空。')
                    if lines is None:
                        lines = read_spec(source)
                    writer = make_writer(lines, seed=seed, width=width, style=style, source_spans=spans)
                    outputs.extend(export_images(writer, target, paginate, replace=(mode != 2)))
                except Exception as exc:
                    span = getattr(exc, 'source_span', None)
                    location = ''
                    if span:
                        first, last = span
                        location = f'第 {first} 行：' if first == last else f'第 {first} 至 {last} 行的公式块：'
                        failed_span = failed_span or span
                    errors.append(f'{target.name}：{location}{exc}')
            self.render_events.put(('done', (outputs, errors, preview, failed_span, source_snapshot)))

        threading.Thread(target=work, daemon=True).start()
        self.root.after(60, self.poll_render)

    def poll_render(self):
        while True:
            try:
                event, data = self.render_events.get_nowait()
            except queue.Empty:
                self.root.after(60, self.poll_render)
                return
            if event == 'progress':
                self.status.set(data)
                continue
            self.go_btn.configure(state='normal', text='更新出图')
            self.preview_btn.configure(state='normal')
            outputs, errors, preview, failed_span, snapshot = data
            if outputs:
                path, (width, height) = outputs[-1]
                if preview:
                    self.show_preview([item[0] for item in outputs], allow_save=True)
                    self.status.set(f'{"批量首个文件" if self.nb.index("current") == 2 else "预览"} · 共 {len(outputs)} 页')
                else:
                    self.last_output = path
                    try:
                        self.save_history(outputs)
                        history_note = ''
                    except OSError:
                        history_note = ' · 记录写入失败'
                    location = path.parent if len(outputs) > 1 else path
                    self.status.set(f'已保存 {len(outputs)} 张 · {location}{history_note}')
                    self.show_preview([item[0] for item in outputs])
            if errors:
                self.status.set(f'已保存 {len(outputs)} 张，{len(errors)} 项失败。')
                if failed_span and self.textbox.get('1.0', 'end-1c') == snapshot:
                    first, last = failed_span
                    self.nb.select(0)
                    self.textbox.tag_remove('current_issue', '1.0', 'end')
                    self.textbox.tag_add('current_issue', f'{first}.0', f'{last}.end')
                    self.textbox.mark_set('insert', f'{first}.0')
                    self.textbox.see(f'{first}.0')
                    self.textbox.focus_set()
                    self._schedule_editor()
                messagebox.showerror('渲染失败', '\n'.join(errors[:8]), parent=self.root)
            return


def main():
    if len(sys.argv) == 3 and sys.argv[1] in {'--render-demo', '--render-demo-pages'}:
        output = Path(sys.argv[2])
        if output.suffix.lower() not in {'.png', '.jpg', '.jpeg'}:
            raise ValueError('示例输出路径需要使用 .png 或 .jpg 扩展名。')
        example = Path(getattr(sys, '_MEIPASS', Path(HERE).parent), 'examples', 'prob_4_4.py')
        writer = make_writer(read_spec(str(example)), style={'pattern': '方格纸'})
        export_images(writer, output, paginate=(sys.argv[1] == '--render-demo-pages'), replace=True)
        return
    if sys.platform == 'win32':
        from ctypes import windll
        windll.shell32.SetCurrentProcessExplicitAppUserModelID('HandwriteNotes.Feather')
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()


