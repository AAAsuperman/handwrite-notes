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

# ---- 视觉主题（ui-ux-pro-max · Minimalism & Swiss Style）----
C_BG = '#dfe4eb'          # 窗口底色  (--color-background)
C_CARD = '#ffffff'        # 卡片白    (--color-card)
C_PRIMARY = '#315ecb'     # 主色      (--color-primary)
C_PRIMARY_D = '#244ba9'
C_ACCENT = '#ea580c'      # 强调      (--color-accent)
C_TEXT = '#1e293b'        # 正文      (--color-foreground)
C_SUB = '#627083'         # 次要文字  (--color-muted-foreground)
C_LINE = '#e2e8f0'        # 分隔线    (--color-border)
C_OK = '#16a34a'
C_MUTED = '#edf0f4'       # 浅底      (--color-muted)
C_SOFT = '#f1f5f9'        # 次级填充
FONT = 'Microsoft YaHei UI'


def panel_widths(width, scale=1.0):
    """三栏宽度：按比例分配，两侧栏封顶，富余宽度让给预览。

    尺寸均按界面缩放系数 scale（系统 DPI）放大：96dpi 下 460/380 的封顶值
    正好是默认窗口（约 1460px）下两侧栏的实际宽度，因此高 DPI 屏上最大化
    时版面与默认窗口保持同一比例，不会出现左栏被拉宽、右侧字体卡片稀疏。
    """
    left = round(min(460 * scale, max(282 * scale, width * .31)))
    right = round(min(380 * scale, max(282 * scale, width * .25)))
    return left, right


def _icon_path():
    base = Path(getattr(sys, '_MEIPASS', Path(HERE).parent))
    return base / 'assets' / 'feather-hidpi.ico'


def _popup(parent):
    owner=parent.winfo_toplevel()
    win=tk.Toplevel(owner)
    win.withdraw()
    win.transient(owner)
    if sys.platform=='win32':
        win.iconbitmap(str(_icon_path()))
    def center():
        if not win.winfo_exists() or win.state()=='zoomed':
            return
        win.update_idletasks()
        w,h=getattr(win,'popup_size',(win.winfo_reqwidth(),win.winfo_reqheight()))
        if w<=1 or h<=1:
            w,h=win.winfo_reqwidth(),win.winfo_reqheight()
        w=min(w,win.winfo_screenwidth()-28)
        h=min(h,win.winfo_screenheight()-90)
        x=owner.winfo_rootx()+(owner.winfo_width()-w)//2
        y=owner.winfo_rooty()+(owner.winfo_height()-h)//2
        win.geometry(f'{w}x{h}+{x}+{y}')
        win.deiconify()
        win.lift()
        if hasattr(win._root(),'sync_icon'):
            win._root().sync_icon(win)
            def resync(event):
                if event.widget is win:
                    win._root().sync_icon(win)
            win.bind('<Configure>',resync,add='+')
    win.after(0,center)
    return win

def _install_native_dialogs():
    """把 messagebox 换成自绘对话框，避免 Tk 默认那个羽毛图标。"""
    from tkinter import messagebox as _mb

    def build(kind):
        def show(title=None, message=None, **kw):
            root = tk._default_root
            if root is None:
                return 'ok'
            win = _popup(kw.get('parent') or root)
            win.title(title or '手迹工坊')
            win.configure(bg=C_CARD)
            win.resizable(False, False)
            win.transient(win.master.winfo_toplevel())
            mark = {'error': '✕', 'warning': '!', 'info': 'i'}.get(kind, 'i')
            row = tk.Frame(win, bg=C_CARD)
            row.pack(padx=20, pady=(18, 10))
            tk.Label(row, text=mark, bd=0, font=(FONT, 15), fg='#ffffff', bg=('#dc2626' if kind == 'error' else C_PRIMARY),
                     width=2, height=1).pack(side='left', padx=(0, 12))
            ui_scale = max(1.0, float(root.tk.call('tk', 'scaling')) / (4 / 3))
            tk.Label(row, text=message or '', bg=C_CARD, fg=C_TEXT, font=(FONT, 10), justify='left',
                     wraplength=round(520 * ui_scale)).pack(side='left')
            ttk.Button(win, text='确定', command=win.destroy).pack(pady=(0, 14))
            win.bind('<Return>',lambda e:win.destroy())
            win.bind('<Escape>',lambda e:win.destroy())
            win.grab_set()
            win.wait_window()
            return 'ok'
        return show

    _mb.showinfo = build('info')
    _mb.showwarning = build('warning')
    _mb.showerror = build('error')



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
    ('藏蓝', (30, 60, 140)),
    ('宝蓝', (37, 99, 235)),
    ('酒红', (112, 26, 60)),
    ('墨绿', (22, 101, 52)),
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


def _table_cells(line):
    line = line.strip()
    if line.startswith("|") and line.endswith("|") and line.count("|") >= 3:
        return tuple(cell.strip().replace(r"\|", "|") for cell in _re.split(r"(?<!\\)\|", line[1:-1]))
    return ()


_CJK_MATH_PUNCT = '。；：！？，、…'


def _peel_math_punctuation(text: str) -> str:
    """把紧贴在 $...$ 末尾的中文标点移到公式外。

    mathtext 的数学字体没有中文句号/分号等字形，会画成缺字方框；
    这些标点本来属于正文，移到 $ 外面由中文字体书写即可。
    """
    out_lines = []
    for line in text.split('\n'):
        if '$' not in line:
            body = line.rstrip()
            moved = ''
            while body and body[-1] in _CJK_MATH_PUNCT:
                moved = body[-1] + moved
                body = body[:-1].rstrip()
            if (moved and not _HAN_RE.search(body)
                    and (_LATEX_CMD.search(body)
                         or _re.search(r'[=~≈×÷±√∑∫^_<>]', body))):
                # 整行会被当成公式：把中文句号等留在 $ 外面，按正文书写。
                out_lines.append('$' + body + '$' + moved)
            else:
                out_lines.append(line)
            continue
        out, math, in_math = [], '', False
        for ch in line:
            if ch == '$':
                if not in_math:
                    in_math = True
                    out.append('$')
                else:
                    body = math.rstrip()
                    moved = ''
                    while body and body[-1] in _CJK_MATH_PUNCT:
                        moved = body[-1] + moved
                        body = body[:-1].rstrip()
                    out.append(body)
                    out.append('$')
                    if moved:
                        out.append(moved)
                    math = ''
                    in_math = False
            elif in_math:
                math += ch
            else:
                out.append(ch)
        if in_math:
            out.append(math)
        out_lines.append(''.join(out))
    return '\n'.join(out_lines)


def _normalize_tex_blocks(text: str) -> str:
    """把 \[ \] / \( \) 统一成 $...$，并把 aligned 拆成多行公式。"""
    def repl_display(match):
        return "\n".join(_clean_display_tex(match.group(1)))

    def literal_braces(body):
        return body.replace(r"\\{", r"\{").replace(r"\\}", r"\}")

    # 兼容从编辑器贴入的双反斜杠公式定界符。
    text = _re.sub(r"\\\\\[(.*?)\\\\\]",
                   lambda m: "\n".join(_clean_display_tex(literal_braces(m.group(1)))), text, flags=_re.S)
    text = _re.sub(r"\\\\\((.*?)\\\\\)",
                   lambda m: "$" + literal_braces(m.group(1)).strip() + "$", text, flags=_re.S)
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
        if _table_cells(line) or r"\text" in line or r"\mathrm" in line:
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
    text = _paste_math(_normalize_tex_blocks(he.normalize_overline(text)))
    text = _peel_math_punctuation(text)
    raw_lines = text.split("\n")
    lines = []
    i = 0
    while i < len(raw_lines):
        header = _table_cells(raw_lines[i])
        separator = _table_cells(raw_lines[i + 1]) if header and i + 1 < len(raw_lines) else ()
        if len(header) == len(separator) and separator and all(
                _re.fullmatch(r":?-+:?", cell) for cell in separator):
            rows = [(i, header)]
            i += 2
            while i < len(raw_lines) and (cells := _table_cells(raw_lines[i])):
                rows.append((i, cells))
                i += 1
            columns = max(len(cells) for _, cells in rows)
            for row_index, cells in rows:
                lines.append(('table', cells + ('',) * (columns - len(cells))))
                if source_spans is not None:
                    source_spans.append((row_index + 1, row_index + 1))
            continue
        raw = raw_lines[i]
        indent = _re.match(r"[ \t\u3000]*", raw)[0]
        s = raw.strip()
        if source_spans is not None:
            source_spans.append((i + 1, i + 1))
        if not s:
            lines.append(('gap', ''))
            i += 1
            continue
        s = _re.sub(r"^#+\s*", "", s)      # Markdown 标题符号去掉
        s = _re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
        s = _re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", s)   # *斜体*
        s = _re.sub(r"^\s*[-*+]\s+", "• ", s)                      # - 列表项
        s = _re.sub(r"^\s*(\d+)[.)]\s+", r"\1. ", s)           # 1. 编号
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
            lines.append(('m', indent + s))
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
                lines.append(('m', indent + _wrap_latex_in_mixed(s)))
            else:
                lines.append(('f', '$' + _normalize_latex(s) + '$'))
            i += 1
            continue

        lines.append(('t', indent + s))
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
    if st.get('sheet'):
        mm_w,mm_h,limit = map(int,st['sheet'])
        if not (50 <= mm_w <= 600 and 50 <= mm_h <= 600 and 1 <= limit <= 100):
            raise ValueError('纸张宽高范围 50–600 mm，每页 1–100 行。')
        writer.fixed_height = round(width * mm_h / mm_w)
        writer.max_rows = limit
        writer.dpi = width * 25.4 / mm_w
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
    plans = writer.page_plans(writer.fixed_height or round(writer.page_w * 297 / 210)) if paginate or writer.fixed_height else [None]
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
        dpi_scale = float(root.tk.call('tk', 'scaling'))
        # 设计基准是 96dpi（1.333 像素/点）。旧版把缩放硬压在 1.52，高 DPI 屏上
        # 界面只有系统的一半大，最大化后更显得又空又小。这里跟随系统 DPI，窗口、
        # 侧栏、字号、图片按同一比例放大，保证任何窗口大小下比例一致。
        self.ui_scale = max(1.0, dpi_scale / (4 / 3))
        root.tk.call('tk', 'scaling', dpi_scale)
        self.render_events = queue.SimpleQueue()
        self.last_output = None
        self.batch_paths = ()
        data_dir = Path(os.environ.get('LOCALAPPDATA') or Path.home())
        self.history_file = data_dir / 'HandwriteNotes' / 'history.json'
        self.preview_count = 0
        self.preview_timer = None
        self.live = tk.BooleanVar(value=True)
        self.active_preview=False
        self.preview_key = None
        self.request_key = None
        try:
            records = json.loads(self.history_file.read_text(encoding='utf-8'))
            self.history = [Path(item) for item in records if isinstance(item, str)] if isinstance(records, list) else []
        except (ValueError, OSError):
            self.history = []
        self.issues = []
        self.editor_update = None
        self.preview_folder = tempfile.TemporaryDirectory(prefix='handwrite-preview-')
        self.font_paths = {}
        external = Path(sys.executable).parent / 'fonts'
        for label, filename in FONTS:
            path = Path(_font_dir(), filename)
            if not path.is_file():
                path = external / filename
            if path.is_file():
                self.font_paths[label.split('（')[0]] = path
        self.theme_path = self.history_file.with_name('theme.txt')
        self.dark = C_CARD=='#1b2432'
        self.page_width = tk.StringVar(root, '210')
        self.page_height = tk.StringVar(root, '297')
        self.page_rows = tk.StringVar(root, '22')
        self.fixed_page = tk.BooleanVar(root, True)


        root.title('手迹工坊  2.9.17')
        s = self.ui_scale
        sw,sh=root.winfo_screenwidth(),root.winfo_screenheight()
        w,h=min(round(1460*s),sw-round(48*s)),min(round(940*s),sh-round(105*s))
        w=max(w,min(round(990*s),sw-16)); h=max(h,min(round(620*s),sh-60))
        root.geometry(f'{w}x{h}+{max(0,(sw-w)//2)}+{max(0,(sh-h)//2-22)}')
        root.minsize(min(round(990*s),sw-16), min(round(620*s),sh-60))
        root.configure(bg=C_BG)
        self._init_style()
        assets = Path(getattr(sys, '_MEIPASS', Path(HERE).parent), 'assets')
        icon_path = assets / 'feather-hidpi.ico'
        if sys.platform == 'win32':
            self._install_windows_icons(icon_path)
        else:
            self.brand_image = tk.PhotoImage(file=str(assets / 'feather-modern.png'))
            root.iconphoto(True, self.brand_image)

        top = tk.Frame(root, bg=C_CARD, padx=20, pady=11)
        top.pack(fill='x')
        self.logo_label=tk.Label(top,bg=C_CARD,bd=0,highlightthickness=0)
        self.logo_label.pack(side='left')
        self.logo_size=None
        def update_logo(dpi):
            n=min((36,40,44,48,56,60,64,72,80,96),key=lambda k:abs(k-max(36,min(80,dpi*0.42))))
            if self.logo_size!=n:
                self.mark=tk.PhotoImage(file=str(assets/f'icon-{n}.png'))
                self.logo_label.configure(image=self.mark)
                self.logo_size=n
        self.update_logo=update_logo
        update_logo(96)
        tk.Label(top, text='手迹工坊', font=(FONT, 15, 'bold'), fg=C_TEXT, bg=C_CARD).pack(side='left', padx=9)
        workspace = tk.Frame(root, bg=C_BG, padx=0, pady=0)
        workspace.pack(fill='both', expand=True)
        output = tk.Frame(workspace,bg=C_CARD,padx=16,pady=10)
        output.pack(side='bottom', fill='x', pady=(1,0))
        panel = tk.Frame(workspace,bg=C_BG,width=458)
        self.panel = panel
        panel.pack(side='right', fill='y', padx=(1,0))
        panel.pack_propagate(False)
        self.preview_zoom = tk.StringVar(root, value='适应宽度')
        left=tk.Frame(workspace,bg=C_CARD,width=340)
        self.left_panel = left
        left.pack(side='left',fill='y')
        left.pack_propagate(False)
        center=tk.Frame(workspace,bg=C_MUTED,padx=10,pady=8)
        center.pack(fill='both',expand=True)
        preview_head=tk.Frame(center,bg=C_MUTED)
        preview_head.pack(fill='x',padx=14,pady=(2,4))
        tk.Label(preview_head,text='纸面预览',bg=C_MUTED,fg=C_SUB,font=(FONT,10,'bold')).pack(side='left')
        def fit_panel(event):
            left_width, panel_width = panel_widths(event.width, self.ui_scale)
            panel.configure(width=panel_width)
            left.configure(width=left_width)
        workspace.bind('<Configure>', fit_panel)

        ttk.Style().layout('Studio.TNotebook.Tab', [])
        settings = ttk.Notebook(panel)
        head = tk.Frame(panel, bg=C_CARD)
        head.pack(fill='x')
        self._tpl_open = False
        self._his_open = False
        self.his_head = ttk.Button(top, text='生成记录', command=self.show_history_window)
        self.tpl_box = tk.Frame(panel, bg=C_CARD, padx=8, pady=6)
        self.his_box = tk.Frame(panel, bg=C_CARD, padx=8, pady=6)
        settings.pack(fill='both',expand=True)
        self.settings = settings
        self.preview_page = tk.Frame(center, bg=C_MUTED)
        self.preview_page.pack(fill='both',expand=True)
        self.empty_preview()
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
        self.nb = ttk.Notebook(left,style='Studio.TNotebook')
        mode_buttons = []
        def change_mode(i, label=None):
            self.nb.select(i)
            for idx, b in enumerate(mode_buttons):
                b.configure(style='On.TButton' if idx == i else 'TButton')
        mode_bar = tk.Frame(top, bg=C_CARD)
        mode_bar.pack(side='left', padx=(14, 0))
        for i, label in enumerate(('正文编辑', '导入模板', '批量生成')):
            b = ttk.Button(mode_bar, text=label, style=('On.TButton' if i == 0 else 'TButton'),
                           command=lambda i=i, label=label: change_mode(i, label))
            b.pack(side='left', padx=(0, 4))
            mode_buttons.append(b)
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

        bar = tk.Frame(direct, bg=C_CARD)
        bar.pack(fill='x', pady=(0,8))
        tk.Frame(direct,height=1,bg=C_LINE).pack(fill='x')
        def insert_markup(prefix, suffix=''):
            box=self.textbox
            selected=box.tag_ranges('sel')
            start=box.index('sel.first' if selected else 'insert')
            body=box.get(*selected) if selected else ''
            if selected: box.delete(*selected)
            box.insert(start,prefix+body+suffix)
            box.mark_set('insert',f'{start}+{len(prefix+body)}c')
            box.focus_set()
        for label,prefix,suffix in [('H','# ',''),('B','**','**'),('I','*','*'),('≡','• ',''),('ƒₓ','$','$')]:
            ttk.Button(bar,style="Edit.TButton",text=label,width=2,command=lambda a=prefix,b=suffix:insert_markup(a,b)).pack(side='left',padx=1)
        def fraction():
            box=self.textbox
            selected=box.tag_ranges('sel')
            numerator=box.get(*selected) if selected else 'a'
            if '$' in numerator or '\n' in numerator:
                self.status.set('请选择公式内的单行内容，不包含 $ 符号')
                return
            start=box.index('sel.first' if selected else 'insert')
            inline=box.get(start+' linestart',start).count('$')%2
            sep='' if inline else '$'
            prefix=sep+r'\frac{'
            insert_markup(prefix,'}{b}'+sep) if selected else insert_markup(prefix+'a','}{b}'+sep)
            offset=len(prefix)+(len(numerator)+2 if selected else 0)
            box.tag_remove('sel','1.0','end')
            box.tag_add('sel',start+'+%dc'%offset,start+'+%dc'%(offset+1))
            box.mark_set('insert','sel.last')
        ttk.Button(bar,text='分式',style='Link.TButton',width=4,command=fraction).pack(side='left')
        def history_step(undo):
            try:
                (self.textbox.edit_undo if undo else self.textbox.edit_redo)()
            except tk.TclError:
                return
        for icon, undo in [('↶',True),('↷',False)]:
            ttk.Button(bar,style="Edit.TButton",text=icon,width=2,command=lambda flag=undo:history_step(flag)).pack(side='left')
        self.issue_btn = ttk.Button(bar,style='Link.TButton', text='校对',width=5, command=self.show_issues)
        self.issue_btn.pack(side='right')
        editor = tk.Frame(direct, bg=C_CARD, padx=12, pady=12)
        editor.pack(fill='both', expand=True)
        self.gutter = tk.Canvas(editor, width=43, bg=C_SOFT, highlightthickness=0)
        self.textbox = tk.Text(editor, font=(FONT, 12), wrap='word', undo=True,
                               bd=0, highlightthickness=0, bg=C_CARD, fg=C_TEXT,
                               insertbackground=C_PRIMARY, padx=10, pady=9, width=32, height=8,
                               spacing1=3, spacing3=3)
        scrollbar = ttk.Scrollbar(editor, command=self.textbox.yview)
        scrollbar.pack(side='right', fill='y')
        self.textbox.pack(side='left', fill='both', expand=True)
        self.textbox.configure(yscrollcommand=lambda a, b: (scrollbar.set(a, b), self._schedule_editor()))
        self.textbox.tag_configure('bad_character', background='#ffe0e7', foreground='#981a3d')
        self.textbox.tag_configure('current_issue', background='#f6a5b8', foreground='#641027')
        self._setup_md_tags()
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

        writing = self._card(section('笔迹'), '手写字体')
        writing.pack(fill='x', pady=(0, 7))
        self.font_var = tk.StringVar(value=next(iter(self.font_paths)))
        font_row = writing.winfo_children()[0]

        self.font_combo = ttk.Combobox(font_row, values=tuple(self.font_paths), textvariable=self.font_var,
                                      state='readonly', width=11)


        tiles = tk.Frame(writing, bg=C_CARD)
        tiles.pack(fill='x', pady=(7, 0))
        self.font_samples = []
        for i, (name, path) in enumerate(self.font_paths.items()):
            sample = self._font_sample(path)
            photo = ImageTk.PhotoImage(sample, master=root)
            self.font_samples.append(photo)
            tile = ttk.Radiobutton(tiles, text=name, image=photo, compound='top',
                                   variable=self.font_var, value=name, style='Tile.TRadiobutton')
            tile.grid(row=i//2, column=i%2, sticky='ew', padx=2, pady=3)
            tiles.columnconfigure((0,1), weight=1,uniform='fonts')

        count=len(self.font_paths)
        ttk.Button(tiles,text='＋ 导入字体',style='Import.TButton',command=self.choose_font).grid(
            row=count//2,column=count%2,sticky='nsew',padx=2,pady=3)
        self.font_combo.bind('<<ComboboxSelected>>',lambda e:self.schedule_preview())
        def group(parent,title):
            tk.Frame(parent,height=1,bg=C_LINE).pack(fill='x',pady=(16,12))
            tk.Label(parent,text=title,bg=C_CARD,fg=C_TEXT,font=(FONT,10,'bold')).pack(anchor='w',pady=(0,8))

        def options(parent,title,items,value):
            row=tk.Frame(parent,bg=C_CARD)
            row.pack(fill='x',pady=7)
            tk.Label(row,text=title,width=6,anchor='w',font=(FONT,10),bg=C_CARD,fg=C_SUB).pack(side='left')
            var=tk.StringVar(value=value)
            for label,key in items:
                ttk.Radiobutton(row,text=label,value=key,variable=var,style='Segment.TRadiobutton').pack(side='left',expand=True,fill='x',padx=1)
            return var

        effect=self._card(section('排版'),'排版预设')
        effect.pack(fill='x')
        presets=tk.Frame(effect,bg=C_CARD)
        presets.pack(fill='x',pady=(4,0))
        def apply_layout(size,line,space,frac,math):
            self.size_var.set(SIZES[size][0])
            self.line_var.set(SPACING[line][0])
            self.space_var.set(SPACING[space][0])
            self.frac_var.set(frac)
            self.math_var.set(math)
        for title,values in [('日常笔记',(1,1,1,'竖式','自然')),('公式推导',(1,2,1,'竖式','工整')),('紧凑复习',(0,0,0,'横式','自然'))]:
            ttk.Button(presets,text=title,width=7,style='Import.TButton',command=lambda v=values:apply_layout(*v)).pack(side='left',expand=True,fill='x',padx=2)
        group(effect,'正文排版')
        self.size_var=options(effect,'字号',[(x[0].split('（')[0],x[0]) for x in SIZES],'标准')
        spacing=[(x[0],x[0]) for x in SPACING]
        self.line_var=options(effect,'行距',spacing,'标准')
        self.space_var=options(effect,'字距',spacing,'标准')
        wrap_row = tk.Frame(effect, bg=C_CARD)
        wrap_row.pack(fill='x', pady=5)
        self._label(wrap_row, '每行字数').pack(side='left', padx=(0, 8))
        self.wrap_var = tk.StringVar(value='26')
        ttk.Combobox(wrap_row, textvariable=self.wrap_var, state='readonly', width=6,
                     values=tuple(range(12, 31))).pack(side='left')
        group(effect,'数学公式')
        self.frac_var=options(effect,'分式',[('竖式','竖式'),('横式','横式')],'竖式')
        self.math_var=options(effect,'笔迹',[(v,v) for v in ('工整','自然','明显')],'自然')
        group(effect,'书写效果')

        ttk.Checkbutton(effect,text='正文轻微抖动',variable=self.jitter).pack(anchor='w',pady=7)
        ttk.Checkbutton(effect,text='启用逐笔书写',variable=self.stroke).pack(anchor='w',pady=7)
        extra=tk.Frame(effect,bg=C_CARD)
        self.hand_var,self.hand_combo=self._choice(extra,'笔型',[h[0] for h in HANDS],'标准',0,0)
        self.variant_var,self.variant_combo=self._choice(extra,'同字变化',('关闭','标准','明显','很强'),'明显',1,0)
        def sync_modes(*_):
            if self.stroke.get():
                extra.pack(fill='x',pady=6)
            else:
                extra.pack_forget()
        self.stroke.trace_add('write',sync_modes)
        sync_modes()

        paper=self._card(section('纸张'),'纸张纹理')
        paper.pack(fill='x')
        self.pattern=tk.StringVar(value='横线纸')
        samples=tk.Frame(paper,bg=C_CARD)
        samples.pack(fill='x')
        self.swatch_images=[]
        s = self.ui_scale
        sw_w, sw_h, sw_step = round(72*s), round(84*s), max(1, round(10*s))
        for index,name in enumerate(('横线纸','方格纸','空白纸','点阵纸')):
            preview=Image.new('RGB',(sw_w,sw_h),'#fffefa')
            draw=ImageDraw.Draw(preview)
            for offset in range(round(7*s),sw_h,sw_step):
                if index<2: draw.line((0,offset,sw_w,offset),fill='#b9cee1')
                if index==1: draw.line((offset,0,offset,sw_h),fill='#b9cee1')
                if index==3:
                    for x in range(round(6*s),sw_w,sw_step):
                        draw.ellipse((x,offset,x+round(s),offset+round(s)),fill='#8799ad')
            draw.rectangle((0,0,sw_w-1,sw_h-1),outline='#d1d7df')
            photo=ImageTk.PhotoImage(preview)
            self.swatch_images.append(photo)
            ttk.Radiobutton(samples,text=name,image=photo,compound='top',variable=self.pattern,value=name,
                            style='Segment.TRadiobutton').pack(side='left',fill='x',expand=True,padx=2)
        self.paper_var=options(paper,'纸色',list(zip(('暖白','纯白','米黄','淡蓝'),[x[0] for x in PAPERS])),PAPERS[0][0])
        group(paper,'页面尺寸')
        presets={'A4':('210','297'),'A5':('148','210'),'B5':('176','250')}
        preset=options(paper,'纸型',[(v,v) for v in (*presets,'自定')],'A4')
        def use_preset(*args):
            if preset.get() in presets:
                w,h=presets[preset.get()]
                self.page_width.set(w)
                self.page_height.set(h)
                self.fixed_page.set(True)
        preset.trace_add('write',use_preset)
        dimensions=tk.Frame(paper,bg=C_CARD)
        dimensions.pack(fill='x',pady=8)
        for col,(caption,var) in enumerate([('宽 mm',self.page_width),('高 mm',self.page_height),('行数上限',self.page_rows)]):
            self._label(dimensions,caption).grid(row=0,column=col,sticky='w',pady=4)
            field=ttk.Entry(dimensions,textvariable=var,width=6)
            field.grid(row=1,column=col,sticky='ew',padx=(0,6))
            dimensions.columnconfigure(col,weight=1)
            if col<2: field.bind('<KeyRelease>',lambda e:preset.set('自定'))
        ttk.Checkbutton(paper,text='按纸张尺寸分页',variable=self.fixed_page).pack(anchor='w',pady=5)
        group(paper,'自定义背景')
        custom = tk.Frame(paper, bg=C_CARD)
        custom.pack(fill='x', pady=(4, 0))
        self.paper_image_label = tk.StringVar(value='未导入（用上面的纸色）')
        ttk.Button(custom, text='导入纸张照片', command=self._pick_paper_image).pack(side='left')
        ttk.Button(custom, text='清除', command=self._clear_paper_image).pack(side='left', padx=(6, 0))
        note = tk.Frame(paper, bg=C_CARD)
        note.pack(fill='x', pady=(3, 0))
        ttk.Label(note, textvariable=self.paper_image_label, style='Hint.TLabel',
                  wraplength=320, justify='left').pack(side='left')
        self.ink_var = tk.StringVar(value=INKS[0][0])
        settings.insert(1,settings.tabs()[2])
        group(writing,'墨水颜色')
        swatches=tk.Frame(writing,bg=C_CARD)
        swatches.pack(fill='x')
        dots={}
        for name,rgb in INKS:
            dot=tk.Canvas(swatches,width=30,height=30,bg=C_CARD,cursor='hand2',highlightthickness=0)
            dot.create_oval(6,6,24,24,fill='#%02x%02x%02x'%rgb,outline='')
            dot.create_oval(2,2,28,28,tags='ring',width=2,outline='')
            dot.pack(side='left',expand=True)
            dots[name]=dot
            dot.bind('<Button-1>',lambda e,n=name:self.ink_var.set(n))
        def mark_ink(*args):
            for name,dot in dots.items():
                dot.itemconfigure('ring',outline=C_PRIMARY if name==self.ink_var.get() else '')
        self.mark_ink=mark_ink
        self.ink_var.trace_add('write',mark_ink)
        mark_ink()
        self.weight_var=options(writing,'粗细',[(v,v) for v in ('细','适中','粗')],'适中')
        ttk.Button(writing,text='换一组笔迹',command=self.new_seed).pack(fill='x',pady=10)
        self.rendered=[]
        self.export_pending=False
        self.export_key=None
        actions = tk.Frame(output, bg=C_CARD)
        actions.pack(fill='x', pady=0)
        ttk.Combobox(actions, width=6, state='readonly', values=('PNG', 'JPG'),
                     textvariable=self.kind).pack(side='left', padx=(0, 6))
        ttk.Combobox(actions, width=15, state='readonly', values=('高 · 1650 px', '中 · 1350 px', '超高 · 2000 px'),
                     textvariable=self.resolution).pack(side='left')
        ttk.Checkbutton(actions, text='长文自动分页', variable=self.paginate).pack(side='left', padx=7)
        tk.Label(actions,textvariable=self.status,fg=C_SUB,bg=C_CARD,font=(FONT,9),anchor='e').pack(side='right',fill='x',expand=True)
        self.go_btn = ttk.Button(preview_head,style='Preview.TButton', text='刷新预览', command=lambda: self.go(preview=True),width=8)
        self.export_button=ttk.Button(top,text='导出图片',style='Primary.TButton',command=self.export_current)
        self.export_button.pack(side='right')
        self.his_head.pack(side='right', padx=(4, 10))
        self.go_btn.pack(side='right')
        ttk.Checkbutton(preview_head, style='Preview.TCheckbutton', text='自动预览', variable=self.live,
                        command=self.schedule_preview).pack(side='right',padx=8)
        self.preview_btn = ttk.Button(top, text='导出全部', command=self.export_batch)
        self.nb.bind('<<NotebookTabChanged>>', self._tab_changed)
        self.kind.trace_add('write', self._sync_extension)
        self.theme_path=self.theme_path.with_name('appearance.txt')
        self.theme_mode=tk.StringVar(root,value='跟随系统')
        try:
            mode=self.theme_path.read_text(encoding='utf8').strip()
            if mode in ('跟随系统','浅色','深色'):
                self.theme_mode.set(mode)
        except (OSError,UnicodeError):
            pass
        self.theme_button=ttk.Combobox(top,textvariable=self.theme_mode,values=('跟随系统','浅色','深色'),state='readonly',width=9)
        self.theme_button.pack(side='right',padx=6)
        self.theme_button.bind('<<ComboboxSelected>>',lambda e:self.apply_theme(True))
        self.apply_theme()
        self.theme_timer=self.root.after(1200,self.watch_theme)
        self.root.bind('<Destroy>',self.dispose_timers,add='+')
        for setting in (self.fixed_page,self.page_width,self.page_height,self.page_rows,self.font_var, self.size_var, self.line_var, self.space_var, self.wrap_var,
                        self.weight_var, self.frac_var, self.math_var, self.pattern,
                        self.paper_var, self.ink_var, self.resolution, self.paginate,
                        self.seed, self.kind, self.jitter, self.stroke, self.hand_var, self.variant_var):
            setting.trace_add('write', self.schedule_preview)
        self.root.bind('<Control-s>',lambda e:self.export_current())
        self.root.bind('<Control-Return>', lambda _e: self.go(preview=True))
        self._schedule_editor()

    def _install_windows_icons(self, path):
        import ctypes as ct
        from ctypes import wintypes as wt
        user = ct.WinDLL('user32', use_last_error=True)
        user.GetAncestor.argtypes = [wt.HWND, wt.UINT]
        user.GetAncestor.restype = wt.HWND
        user.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ct.c_int, ct.c_int, wt.UINT]
        user.LoadImageW.restype = wt.HANDLE
        user.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        user.SendMessageW.restype = ct.c_ssize_t
        user.GetDpiForWindow.argtypes = [wt.HWND]
        user.GetSystemMetricsForDpi.argtypes=[ct.c_int,wt.UINT]
        user.GetSystemMetricsForDpi.restype=ct.c_int
        self._win_icons = {}
        self._icon_target = None
        def sync(event=None, target=None):
            target=target or self.root
            if event is not None and event.widget is not self.root:
                return
            hwnd = user.GetAncestor(target.winfo_id(), 2)
            dpi = user.GetDpiForWindow(hwnd) or 96
            if target is self.root and hasattr(self,'update_logo'):
                self.update_logo(dpi)
            if not hwnd or (hwnd,dpi) == getattr(target,'_icon_target',None):
                return
            for slot, metric in enumerate((49, 11)):  # SM_CXSMICON, SM_CXICON
                size = user.GetSystemMetricsForDpi(metric, dpi)
                if size not in self._win_icons:
                    handle = user.LoadImageW(None,str(path),1,size,size,0x10)
                    if not handle:
                        self.root.iconbitmap(str(path))
                        return
                    self._win_icons[size] = handle
                user.SendMessageW(hwnd,0x80,slot,self._win_icons[size])
            target._icon_target = (hwnd,dpi)
        self.root.sync_icon=lambda win:sync(target=win)
        self.root.iconbitmap(default=str(path))
        self.root.bind('<Configure>',sync,add='+')
        self.root.after_idle(sync)

    def system_dark(self):
        if sys.platform!='win32':
            return False
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
                return winreg.QueryValueEx(key,'AppsUseLightTheme')[0]==0
        except OSError:
            return self.dark

    def dispose_timers(self,event):
        if event.widget is not self.root:
            return
        for name in ('theme_timer','preview_timer','editor_update','render_timer'):
            timer=getattr(self,name,None)
            if timer is not None:
                self.root.after_cancel(timer)
                setattr(self,name,None)

    def watch_theme(self):
        self.theme_timer=None
        try:
            if self.theme_mode.get()=='跟随系统':
                self.apply_theme()
        finally:
            self.theme_timer=self.root.after(1200,self.watch_theme)

    def apply_theme(self,save=False):
        mode=self.theme_mode.get()
        dark=self.system_dark() if mode=='跟随系统' else mode=='深色'
        if dark!=self.dark:
            self.toggle_theme(False)
        if save:
            try:
                self.theme_path.parent.mkdir(exist_ok=True,parents=True)
                self.theme_path.write_text(mode,encoding='utf8')
            except OSError:
                self.status.set('主题已切换，偏好保存失败')

    def toggle_theme(self, save=True):
        global C_BG, C_CARD, C_TEXT, C_SUB, C_LINE, C_PRIMARY, C_PRIMARY_D, C_MUTED, C_SOFT
        light = ('#dfe4eb','#ffffff','#1e293b','#627083','#e2e8f0','#315ecb','#244ba9','#edf0f4','#f1f5f9')
        dark = ('#101828','#1b2432','#e8eef7','#94a3b8','#2c3b52','#3b82f6','#60a5fa','#1c3556','#263244')
        self.dark = not self.dark
        colors = dark if self.dark else light
        mapping = dict(zip(light if self.dark else dark, colors))
        (C_BG,C_CARD,C_TEXT,C_SUB,C_LINE,C_PRIMARY,C_PRIMARY_D,C_MUTED,C_SOFT) = colors
        def paint(widget):
            if isinstance(widget, (tk.Frame,tk.Label,tk.Canvas,tk.Text,tk.Tk,tk.Menu,tk.Menubutton,tk.Button,tk.Listbox)):
                for key in ('background','foreground','highlightbackground','insertbackground','activebackground','activeforeground'):
                    if key in widget.keys() and str(widget[key]) in mapping:
                        widget.configure(**{key:mapping[str(widget[key])]})
            if isinstance(widget, tk.Canvas):
                widget.itemconfigure('shadow',fill=C_LINE)
            for child in widget.winfo_children():
                paint(child)
        paint(self.root)
        self.mark_ink()
        self._init_style()
        ttk.Style().layout('Studio.TNotebook.Tab', [])
        self.textbox.configure(insertbackground=C_TEXT,selectforeground='white',selectbackground='#315ecb')
        for photo,path in zip(self.font_samples,self.font_paths.values()):
            photo.paste(self._font_sample(path))
        self._setup_md_tags()
        self._apply_md_tags()
        self._schedule_editor()
        if save:
            self.theme_mode.set('深色' if self.dark else '浅色')
            self.apply_theme(True)

    def _init_style(self):
        """ttk 样式：Swiss minimalism —— 平面、无边框、蓝主色、弱分隔。"""
        style = ttk.Style(self.root)
        style.theme_use('clam')
        soft = '#263244' if self.dark else '#f1f5f9'
        hover = '#33425c' if self.dark else '#e6eefb'
        sel = '#1c3556' if self.dark else '#e7efff'
        s = self.ui_scale
        def px(x, y):
            return (round(x * s), round(y * s))
        style.configure('.', font=(FONT, 10), foreground=C_TEXT, background=C_CARD, fieldbackground=soft)
        for option, value in [('background', C_CARD), ('foreground', C_TEXT),
                              ('selectBackground', C_PRIMARY), ('selectForeground', 'white')]:
            self.root.option_add('*TCombobox*Listbox.' + option, value)
        for kind in ('TCheckbutton', 'TRadiobutton'):
            style.map(kind, background=[('active', hover)], foreground=[('active', C_TEXT)])
        style.configure('TNotebook', background=C_CARD, borderwidth=0, lightcolor=C_CARD, darkcolor=C_CARD, bordercolor=C_CARD)
        style.configure('TNotebook.Tab', background=C_CARD, padding=px(18, 10), borderwidth=0, foreground=C_SUB, font=(FONT, 10))
        style.layout('TNotebook.Tab', [('Notebook.padding', {'sticky': 'nswe', 'children': [('Notebook.label', {'sticky': ''})]})])
        style.configure('TNotebook.Tab', expand=(0, 0, 0, 0))
        style.map('TNotebook.Tab', padding=[('selected', px(18, 10))], expand=[('selected', (0, 0, 0, 0))])
        style.map('TNotebook.Tab', background=[('selected', C_CARD)], foreground=[('selected', C_PRIMARY)])
        style.configure('TButton', padding=px(10, 7), background=C_CARD, relief='flat', borderwidth=0,
                        foreground=C_TEXT, font=(FONT, 10))
        style.map('TButton', background=[('active', hover)])
        style.configure('Import.TButton',background=soft,foreground=C_PRIMARY,padding=px(2,4),font=(FONT,9))
        style.configure('Edit.TButton',padding=px(3,4),font=('Segoe UI Symbol',10))
        style.configure('On.TButton',background=sel,foreground=C_PRIMARY,font=(FONT,10,'bold'))
        style.configure('Preview.TButton',background=C_MUTED,foreground=C_PRIMARY,padding=px(3,5))
        style.configure('Preview.TCheckbutton',background=C_MUTED,foreground=C_SUB)
        style.configure('Primary.TButton', background=C_PRIMARY, foreground='white',
                        padding=px(20, 8), font=(FONT, 10, 'bold'), borderwidth=0)
        style.map('Primary.TButton', background=[('disabled', '#9db8dd'), ('active', C_PRIMARY_D)])
        style.configure('TCheckbutton', background=C_CARD)
        if 'StudioSwitch' not in style.element_names():
            self.switch_images=[]
            for color in ('#97a4b6','#315ecb'):
                im=Image.new('RGBA',(152,80))
                draw=ImageDraw.Draw(im)
                draw.rounded_rectangle((0,4,127,75),36,fill=color)
                x=10 if not self.switch_images else 66
                draw.ellipse((x,14,x+51,65),fill='white')
                self.switch_images.append(ImageTk.PhotoImage(im.resize((round(38*s),round(20*s)),Image.Resampling.LANCZOS)))
            style.element_create('StudioSwitch','image',self.switch_images[0],('selected',self.switch_images[1]))
        style.layout('TCheckbutton',[('StudioSwitch',{'side':'left'}),('Checkbutton.label',{'side':'left'})])
        style.configure('Tile.TRadiobutton', background=soft, padding=px(2, 4),font=(FONT,9),foreground=C_SUB,anchor='center')
        style.layout('Tile.TRadiobutton', [('Radiobutton.padding', {'sticky': 'nswe', 'children': [('Radiobutton.label', {'sticky': ''})]})])
        style.map('Tile.TRadiobutton', background=[('selected', sel), ('active', hover)],
                  foreground=[('selected', C_PRIMARY_D)])
        for kind in ('TEntry', 'TCombobox'):
            style.configure(kind, padding=round(5*s), bordercolor=C_LINE, lightcolor=C_CARD, darkcolor=C_CARD, arrowcolor=C_SUB)
        style.map('TCombobox', fieldbackground=[('readonly', soft), ('disabled', C_BG)],
                  foreground=[('disabled', C_SUB), ('readonly', C_TEXT)],
                  selectbackground=[('readonly', soft)], selectforeground=[('readonly', C_TEXT)],
                  arrowcolor=[('readonly', C_TEXT)], background=[('active', hover), ('readonly', soft)])
        style.configure('TEntry', insertcolor=C_TEXT, fieldbackground=soft, foreground=C_TEXT)
        style.layout('Vertical.TScrollbar',[('Vertical.Scrollbar.trough',{'sticky':'ns','children':[('Vertical.Scrollbar.thumb',{'sticky':'nswe'})]})])
        style.configure('Vertical.TScrollbar', background=C_LINE, troughcolor=C_CARD, borderwidth=0, arrowsize=round(7*s),gripcount=0)
        style.layout('Segment.TRadiobutton',style.layout('Tile.TRadiobutton'))
        style.configure('Segment.TRadiobutton',padding=px(2,7),anchor='center',background=soft,foreground=C_SUB,font=(FONT,9))
        style.map('Segment.TRadiobutton',background=[('selected',sel),('active',hover)],foreground=[('selected',C_PRIMARY)])
        style.configure('Hint.TLabel', background=C_CARD, foreground=C_SUB, font=(FONT, 9))
        style.configure('Link.TButton', background=C_CARD, foreground=C_SUB, font=(FONT, 9),
                        borderwidth=0, relief='flat', padding=px(2, 1))
        style.map('Link.TButton', background=[('active', C_MUTED)], foreground=[('active', C_PRIMARY)])

    def _label(self, parent, text='', variable=None):
        return tk.Label(parent, text=text, textvariable=variable, font=(FONT, 9), fg=C_SUB, bg=C_CARD)

    def _font_sample(self, path):
        """字体卡片里的手写样张，按界面缩放系数生成，避免高 DPI 下缩成一小块。"""
        s = self.ui_scale
        sample = Image.new('RGBA', (round(108 * s), round(35 * s)))
        ImageDraw.Draw(sample).text((round(8 * s), round(2 * s)), '春风有信',
                                    font=ImageFont.truetype(str(path), round(23 * s)), fill=C_TEXT)
        return sample

    def _card(self, parent, title):
        card = tk.Frame(parent, bg=C_CARD, padx=12, pady=8, highlightthickness=0,
                        highlightbackground=C_LINE)
        head = tk.Frame(card, bg=C_CARD)
        head.pack(fill='x', pady=(0, 7))

        tk.Label(head, text=title, bg=C_CARD, fg=C_TEXT,
                 font=(FONT, 11, 'bold')).pack(side='left', padx=(6, 0))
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

    def current_key(self):
        mode = self.nb.index('current')
        source = (self.textbox.get('1.0','end-1c') if mode == 0 else
                  self.spec.get() if mode == 1 else tuple(self.batch_paths))
        return (mode, source, self.seed.get(), self.kind.get(), self.resolution.get(), self.wrap_var.get(),
                self.paginate.get(), repr(self._style()))

    def empty_preview(self):
        for child in self.preview_page.winfo_children():
            child.destroy()
        self.rendered=[]
        self.preview_key=None
        empty=tk.Frame(self.preview_page,bg=C_MUTED)
        empty.place(relx=.5,rely=.47,anchor='center')
        tk.Label(empty,text='从第一行开始',bg=C_MUTED,fg=C_TEXT,font=(FONT,14,'bold')).pack()
        tk.Label(empty,text='在左侧输入文字，或试试下方示例',bg=C_MUTED,fg=C_SUB,font=(FONT,10)).pack(pady=(6,18))
        ttk.Button(empty,style='On.TButton',text='载入示例',command=self.fill_demo).pack()

    def schedule_preview(self, *_):
        if self.preview_timer is not None:
            self.root.after_cancel(self.preview_timer)
            self.preview_timer = None
        if self.live.get() and self.nb.index('current') == 0:
            self.preview_timer = self.root.after(460, self.auto_preview)

    def auto_preview(self):
        self.preview_timer = None
        raw = self.textbox.get('1.0','end-1c')
        if not self.live.get() or self.nb.index('current') != 0 or not raw.strip():
            return
        if self.go_btn.instate(['disabled']):
            self.schedule_preview()
            return
        if scan_garbage(raw) or raw.count('$') % 2 or not self.seed.get().isdigit():
            self.status.set('内容待检查，可手动更新查看详情')
            return
        if self.current_key() != self.preview_key:
            self.go(preview=True, automatic=True)

    def _setup_md_tags(self):
        box = self.textbox
        box.tag_configure('md_h1', font=(FONT, 17, 'bold'), spacing1=8, spacing3=2)
        box.tag_configure('md_h2', font=(FONT, 14, 'bold'), spacing1=5, spacing3=1)
        box.tag_configure('md_bold', font=(FONT, 12, 'bold'))
        box.tag_configure('md_italic', font=(FONT, 12, 'italic'))
        box.tag_configure('md_math', foreground=C_PRIMARY)
        box.tag_configure('md_list', lmargin1=18, lmargin2=26)

    def _apply_md_tags(self):
        box = self.textbox
        for name in ('md_h1', 'md_h2', 'md_bold', 'md_italic', 'md_math', 'md_list'):
            box.tag_remove(name, '1.0', 'end')
        try:
            content = box.get('1.0', 'end-1c')
        except tk.TclError:
            return
        for i, line in enumerate(content.split('\n'), start=1):
            if line.startswith('# '):
                box.tag_add('md_h1', f'{i}.0', f'{i}.end')
            elif line.startswith('## '):
                box.tag_add('md_h2', f'{i}.0', f'{i}.end')
            elif line.lstrip().startswith(('- ', '* ', '+ ')):
                box.tag_add('md_list', f'{i}.0', f'{i}.end')
        for m in _re.finditer(r'\*\*[^*\n]+\*\*', content):
            box.tag_add('md_bold', box.index('1.0+%dc' % m.start()), box.index('1.0+%dc' % m.end()))
        for m in _re.finditer(r'(?<!\*)\*[^*\n]+\*(?!\*)', content):
            box.tag_add('md_italic', box.index('1.0+%dc' % m.start()), box.index('1.0+%dc' % m.end()))
        for m in _re.finditer(r'\$[^$\n]+\$', content):
            box.tag_add('md_math', box.index('1.0+%dc' % m.start()), box.index('1.0+%dc' % m.end()))

    def _editor_modified(self, _event):
        if self.textbox.edit_modified():
            self.textbox.edit_modified(False)
            if self.rendered and self.nb.index('current')==0 and not self.textbox.get('1.0','end-1c').strip():
                self.empty_preview()
                self.status.set('正文已清空')
            if not self.go_btn.instate(['disabled']) or self.request_key!=self.current_key():
                self.schedule_preview()
            self.textbox.tag_remove('current_issue', '1.0', 'end')
            self._schedule_editor()
            self._apply_md_tags()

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
        dialog = _popup(self.root)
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
        self.export_button.configure(text='导出全部' if batch else '导出图片')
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
        base=name
        n=2
        while name in self.font_paths and self.font_paths[name]!=Path(path):
            name=f'{base} ({n})'
            n+=1
        self.font_paths[name] = Path(path)
        self.font_combo.configure(values=tuple(self.font_paths))
        self.font_combo.pack(side='right',fill='x',expand=True)
        self.font_var.set(name)

    def toggle_templates(self):
        self._tpl_open = not self._tpl_open
        if self._tpl_open:
            self._his_open = False
            self.his_box.pack_forget()
            self.his_head.configure(text='▸ 生成记录')
            for w in self.tpl_box.winfo_children():
                w.destroy()
            self._fill_templates()
            self.tpl_box.pack(fill='x', before=self.settings)
        else:
            self.tpl_box.pack_forget()

    def toggle_history(self):
        self._his_open = not self._his_open
        if self._his_open:
            self._tpl_open = False
            self.tpl_box.pack_forget()
            for w in self.his_box.winfo_children():
                w.destroy()
            self._fill_history()
            self.his_box.pack(fill='x', before=self.settings)
            self.his_head.configure(text='▾ 生成记录')
        else:
            self.his_box.pack_forget()
            self.his_head.configure(text='▸ 生成记录')

    def _fill_templates(self):
        presets = [
            ('课堂横线', '横线纸', PAPERS[0], INKS[0], '标准'),
            ('理科方格', '方格纸', PAPERS[1], INKS[1], '标准'),
            ('暖纸速记', '空白纸', PAPERS[2], INKS[0], '紧凑'),
        ]
        row = tk.Frame(self.tpl_box, bg=C_CARD)
        row.pack(fill='x')
        for name, pattern, paper, ink, spacing in presets:
            def use(n=name, p=pattern, pa=paper, i=ink, sp=spacing):
                self._clear_paper_image()
                self.pattern.set(p)
                self.paper_var.set(pa[0])
                self.ink_var.set(i[0])
                self.line_var.set(sp if sp in [item[0] for item in SPACING] else '标准')
                self.status.set('已应用「%s」' % n)
            ttk.Button(row, text=name, command=use).pack(side='left', expand=True, fill='x', padx=2)

    def _fill_history(self):
        import os
        self._history_paths = [p for p in self.history if p.exists()][:6]
        if not self._history_paths:
            tk.Label(self.his_box, text='还没有生成记录', bg=C_CARD, fg=C_SUB,
                     font=(FONT, 9)).pack(anchor='w')
            return
        for path in self._history_paths:
            label = path.name + '   ·   ' + path.parent.name if path.parent.name else path.name
            tk.Button(self.his_box, text=label, bg=C_CARD, fg=C_TEXT, bd=0,
                      relief='flat', anchor='w', cursor='hand2',
                      font=(FONT, 9), command=lambda p=path: os.startfile(str(p))).pack(fill='x')

    def choose_style(self):
        dialog = _popup(self.root)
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

    def show_history_window(self):
        import os, time
        Path = __import__('pathlib').Path
        win = _popup(self.root)
        win.title('生成记录')
        win.configure(bg=C_CARD)
        _sc = max(1.0, self.root.winfo_fpixels('1i') / 96.0)
        win.popup_size=(int(760 * _sc), int(440 * _sc))
        win.geometry('%dx%d' % win.popup_size)
        win.transient(self.root)
        head = tk.Frame(win, bg=C_CARD)
        head.pack(fill='x', padx=12, pady=(10, 0))
        cols = ('name', 'time', 'size')
        scale = max(1.0, self.root.winfo_fpixels('1i') / 96.0)
        st = ttk.Style(win)
        st.configure('Hist.Treeview.Heading',background=C_SOFT,foreground=C_SUB,relief='flat',borderwidth=0,padding=(4,9))
        st.configure('Hist.Treeview',background=C_CARD,fieldbackground=C_CARD,borderwidth=0, font=(FONT, 10), rowheight=int(28 * scale))
        tree = ttk.Treeview(win, columns=cols, show='headings', selectmode='browse', style='Hist.Treeview')
        for col, text, width, anchor in (('name', '名称', 320, 'w'), ('time', '修改日期', 180, 'w'), ('size', '大小', 80, 'e')):
            tree.heading(col, text=text)
            tree.column(col, width=int(width * scale), anchor=anchor, stretch=(col == 'name'))
        rows = []
        for p in self.history:
            try:
                if not p.exists():
                    continue
                st = p.stat()
                rows.append((p, time.strftime('%Y/%m/%d %H:%M', time.localtime(st.st_mtime)), '%d KB' % max(1, st.st_size // 1024)))
            except OSError:
                continue
        tk.Label(head,text='生成记录',font=(FONT,14,'bold'),fg=C_TEXT,bg=C_CARD).pack(side='left')
        tk.Label(head,text=f'{len(rows)} 张图片',font=(FONT,9),fg=C_SUB,bg=C_CARD).pack(side='right')
        for p, t, sz in rows:
            tree.insert('', 'end', values=(p.name, t, sz))
        tree.pack(fill='both', expand=True, padx=12, pady=8)
        if not rows:
            tree.pack_forget()
            win.popup_size=(int(480*_sc),int(210*_sc))
            win.geometry('%dx%d' % win.popup_size)
            tk.Label(win,text='导出第一张图片后，就能在这里查看和打开它。',bg=C_CARD,fg=C_SUB,font=(FONT,10)).pack(expand=True)
            ttk.Button(win,text='返回编辑',style='Primary.TButton',command=win.destroy).pack(pady=(0,24))
            return
        tree.selection_set(tree.get_children()[0])
        def open_item(_e=None):
            sel = tree.selection()
            if not sel:
                return
            idx = tree.index(sel[0])
            p = rows[idx][0]
            if p.exists():
                os.startfile(str(p))
        def open_folder():
            sel = tree.selection()
            if not sel:
                if not rows:
                    return
                p = rows[0][0]
            else:
                p = rows[tree.index(sel[0])][0]
            try:
                os.startfile(str(p.parent))
            except OSError as e:
                messagebox.showinfo('生成记录', '打不开文件夹：%s' % e)
        tree.bind('<Double-Button-1>', open_item)
        bar = tk.Frame(win, bg=C_CARD)
        bar.pack(fill='x', padx=12, pady=(0, 10))
        ttk.Button(bar, text='打开', command=open_item).pack(side='left')
        ttk.Button(bar, text='打开所在文件夹', command=open_folder).pack(side='left', padx=6)

    def show_history(self):
        dialog = _popup(self.root)
        dialog.title('生成记录')
        dialog.transient(self.root)
        paths = list(reversed(self.history))
        if not paths:
            ttk.Label(dialog, text='暂无生成记录。导出图片后会自动记录保存位置。', padding=20).pack()
            return
        _sc = max(1.0, self.root.winfo_fpixels('1i') / 96.0)
        dialog.popup_size=(int(760*_sc),int(340*_sc))
        dialog.geometry('%dx%d' % dialog.popup_size)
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
        self.status.set('已载入示例，可编辑后导出图片')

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

    def show_preview(self, path=None, *, allow_save=False, start_page=0):
        path = path or self.last_output
        if path is None:
            return
        paths = list(path) if isinstance(path, (list, tuple)) else [path]
        dialog=self.preview_page
        for widget in dialog.winfo_children():
            widget.destroy()
        self.rendered=paths if allow_save else []
        if not allow_save:
            self.preview_key=None
        toolbar = ttk.Frame(dialog, padding=7)
        toolbar.pack(side='bottom',fill='x')
        tools = ttk.Frame(toolbar)
        tools.pack(side='right')
        page_label = ttk.Label(toolbar)
        page_label.pack(side='left', padx=(0, 8))
        frame = ttk.Frame(dialog)
        frame.pack(fill='both', expand=True)
        canvas = tk.Canvas(frame, highlightthickness=0, bg=C_MUTED)
        yscroll = ttk.Scrollbar(frame, orient='vertical', command=canvas.yview)
        xscroll = ttk.Scrollbar(frame, orient='horizontal', command=canvas.xview)
        canvas.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        yscroll.pack(side='right', fill='y')

        canvas.pack(side='left', fill='both', expand=True)
        zoom = self.preview_zoom
        page = start_page
        pending = None

        def redraw(reset=False):
            nonlocal pending
            if pending is not None:
                canvas.after_cancel(pending)
            pending = None
            try:
                with Image.open(paths[page]) as source:
                    if zoom.get() == '整页':
                        width=max(1,min(canvas.winfo_width()-32,int((canvas.winfo_height()-32)*source.width/source.height)))
                    elif zoom.get() == '适应宽度':
                        width = max(1, canvas.winfo_width() - 32)
                    else:
                        width = round(source.width * int(zoom.get()[:-1]) / 100)
                    if zoom.get().endswith('%'):
                        width=min(width,max(source.width,int((22000000*source.width/source.height)**.5)))
                        actual=round(width*100/source.width)
                        if actual!=int(zoom.get()[:-1]):
                            zoom.set(f'{actual}%')
                    height = max(1, round(source.height * width / source.width))
                    image = source.resize((width, height), Image.Resampling.LANCZOS)
                if width>canvas.winfo_width():
                    xscroll.pack(side='bottom',fill='x',before=canvas)
                else:
                    xscroll.pack_forget()
                canvas.photo = ImageTk.PhotoImage(image, master=dialog)
                canvas.delete('page')
                left = max(0, (canvas.winfo_width()-width)//2)
                top=max(16,(canvas.winfo_height()-height)//2) if zoom.get()=='整页' else 16
                canvas.create_rectangle(left+3,top+3,left+width+3,height+top+4,fill=C_LINE,outline='',tags=('page','shadow'))
                canvas.page_item=canvas.create_image(left, top, image=canvas.photo, anchor='nw', tags='page')
                canvas.configure(scrollregion=(0, 0, max(canvas.winfo_width(),width), max(canvas.winfo_height(),height+32)))
                page_label.configure(text=f'{page + 1} / {len(paths)} 页')
                previous.configure(state='normal' if page else 'disabled')
                following.configure(state='normal' if page + 1 < len(paths) else 'disabled')
                if reset:
                    canvas.xview_moveto(0)
                    canvas.yview_moveto(0)
            except (OSError, Image.DecompressionBombError) as exc:
                canvas.delete('page')
                if hasattr(canvas,'photo'):
                    del canvas.photo
                canvas.configure(scrollregion=(0,0,canvas.winfo_width(),canvas.winfo_height()))
                canvas.create_text(canvas.winfo_width()/2,canvas.winfo_height()/2,
                    text='图片已移动或删除，请重新生成' if isinstance(exc,FileNotFoundError) else '无法读取图片，请检查文件',
                    fill=C_SUB,font=(FONT,10),tags='page')
                page_label.configure(text=f'{page+1} / {len(paths)} 页')
                previous.configure(state='normal' if page else 'disabled')
                following.configure(state='normal' if page+1<len(paths) else 'disabled')

        def move(delta):
            nonlocal page
            page = max(0, min(page + delta, len(paths) - 1))
            redraw(True)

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

        previous = ttk.Button(toolbar, text='‹', width=3, command=lambda: move(-1))
        if len(paths)>1: previous.pack(side='left')
        following = ttk.Button(toolbar, text='›', width=3, command=lambda: move(1))
        if len(paths)>1: following.pack(side='left', padx=5)
        canvas.configure(cursor='fleur')
        levels = ('适应宽度', '整页', '50%', '75%', '100%', '125%', '150%')
        selector = ttk.Combobox(tools, values=levels, state='readonly', width=10, textvariable=zoom)
        selector.pack(side='left', padx=4)
        selector.bind('<<ComboboxSelected>>', lambda _event: redraw(True))
        def wheel_zoom(event):
            if not hasattr(canvas,'photo') or not event.delta:
                return 'break'
            left,top=canvas.coords(canvas.page_item)
            x=min(1,max(0,(canvas.canvasx(event.x)-left)/canvas.photo.width()))
            y=min(1,max(0,(canvas.canvasy(event.y)-top)/canvas.photo.height()))
            with Image.open(paths[page]) as source:
                current=canvas.photo.width()*100/source.width
                limit=max(100,min(300,int(100*(22000000/(source.width*source.height))**.5)))
            factor=1.15**((1 if event.delta>0 else -1)*max(1,min(3,abs(event.delta)/120)))
            target=max(5,min(limit,round(current*factor)))
            if (target-current)*event.delta<=0:
                return 'break'
            zoom.set(f'{target}%')
            redraw()
            left,top=canvas.coords(canvas.page_item)
            _,_,w,h=map(float,canvas.cget('scrollregion').split())
            canvas.xview_moveto((left+x*canvas.photo.width()-event.x)/w)
            canvas.yview_moveto((top+y*canvas.photo.height()-event.y)/h)
            return 'break'
        canvas.bind('<MouseWheel>',wheel_zoom)
        canvas.bind('<Control-MouseWheel>',wheel_zoom)
        canvas.bind('<ButtonPress-1>',lambda e:canvas.scan_mark(e.x,e.y))
        canvas.bind('<B1-Motion>',lambda e:canvas.scan_dragto(e.x,e.y,gain=1))
        canvas.bind('<Configure>', resize)


    def export_current(self):
        if self.nb.index('current')==2:
            return self.export_batch()
        self.export_key=self.current_key()
        if self.go_btn.instate(['disabled']) and not self.active_preview:
            self.status.set('正在生成图片，请稍后再导出')
            return
        if self.go_btn.instate(['disabled']):
            self.export_pending=True
        elif self.rendered and self.preview_key==self.current_key():
            self.save_preview(self.rendered,self.root)
        else:
            self.go(preview=True)
            self.export_pending=self.go_btn.instate(['disabled'])

    def save_preview(self, paths, dialog):
        if Path(paths[0]).parent != self.latest_preview or self.current_key() != self.preview_key:
            messagebox.showinfo('预览已过期', '请先刷新预览，再保存最新预览。', parent=dialog)
            return
        if len(paths) == 1:
            suffix = paths[0].suffix
            name = filedialog.asksaveasfilename(parent=dialog, title='保存图片',
                    initialfile='手写笔记' + suffix, defaultextension=suffix,
                    filetypes=[(suffix[1:].upper(), '*' + suffix)])
            if not name:
                return
            if Path(name).suffix.lower() != suffix:
                messagebox.showerror('格式不符', f'文件名请使用 {suffix} 后缀。', parent=dialog)
                return
            targets = [Path(name)]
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
        except OSError as exc:
            messagebox.showerror('保存未完成', str(exc), parent=dialog)
            return
        try:
            self.save_history([(target, None) for target in targets])
        except OSError:
            self.status.set('图片已保存，生成记录写入失败')
            messagebox.showwarning('图片已保存',f'生成记录未能更新。图片位置：{targets[0]}',parent=dialog)
            return
        self.status.set(f'已保存 {len(targets)} 张图片')
        messagebox.showinfo('已保存', str(targets[0] if len(targets) == 1 else targets[0].parent), parent=dialog)

    def export_batch(self):
        if self.go_btn.instate(['disabled']):
            self.status.set('当前任务完成后可批量导出')
            return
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
        self.schedule_preview()

    def _clear_paper_image(self):
        self.paper_image_path = None
        self.paper_image_label.set('未导入（用上面的纸色）')
        self.schedule_preview()

    def _style(self):
        def find(options, name):
            return next(option for option in options if option[0] == name)
        size = find(SIZES, self.size_var.get())
        return {
            'sheet': (self.page_width.get(), self.page_height.get(), self.page_rows.get()) if self.fixed_page.get() else None,
            'font': str(self.font_paths[self.font_var.get()]),
            'ink': find(INKS, self.ink_var.get())[1],
            'paper': find(PAPERS, self.paper_var.get())[1],
            'pattern': self.pattern.get(),
            'weight': {'细':-1,'适中':0,'粗':1}[self.weight_var.get()],   # 滑杆 0..100 → -1..1
            'jitter': self.jitter.get(),
            'stroke': self.stroke.get(),
            'stroke_hand': self.hand_var.get(),
            'math_strength': {'工整':0.,'自然':1.,'明显':1.55}[self.math_var.get()],
            'frac_style': self.frac_var.get(),
            'stroke_variant': {'关闭':0.,'标准':1.,'明显':1.6,'很强':2.2}[self.variant_var.get()],   # 自然度 0..100%
            'paper_image': self.paper_image_path,
            'font_scale': size[1],
            'line_gap': size[2] * find(SPACING, self.line_var.get())[1],
            'char_gap': size[3] * find(SPACING, self.space_var.get())[2],
        }

    def new_seed(self):
        import secrets
        self.seed.set(str(secrets.randbelow(999999)+1))
        self.status.set('已更换笔迹。预览和导出将使用同一个种子。')

    def go(self, preview=False, automatic=False):
        if self.go_btn.instate(['disabled']):
            return
        if self.preview_timer is not None:
            self.root.after_cancel(self.preview_timer)
            self.preview_timer = None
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
                    raise ValueError('请先输入文字，或点击「载入示例」。')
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
            wrap = int(self.wrap_var.get())
            style = self._style()
            paginate = self.paginate.get()
        except (ValueError, OSError) as exc:
            if automatic:
                self.status.set(str(exc))
            else:
                messagebox.showerror('检查输入', str(exc))
            return

        self.active_preview=preview
        self.request_key = self.current_key()
        self.automatic = automatic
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
                        raw = source.read_text(encoding='utf-8-sig')
                        lines = parse_text(raw)
                        if not lines:
                            raise ValueError('文本为空。')
                    if lines is None:
                        lines = read_spec(source)
                    writer = make_writer(lines, seed=seed, width=width, wrap=wrap, style=style, source_spans=spans)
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
        self.render_timer=self.root.after(60, self.poll_render)

    def poll_render(self):
        self.render_timer=None
        while True:
            try:
                event, data = self.render_events.get_nowait()
            except queue.Empty:
                self.render_timer=self.root.after(60, self.poll_render)
                return
            if event == 'progress':
                self.status.set(data)
                continue
            self.go_btn.configure(state='normal', text='刷新预览')
            self.preview_btn.configure(state='normal')
            pending,self.export_pending=self.export_pending,False
            outputs, errors, preview, failed_span, snapshot = data
            if preview and self.request_key != self.current_key():
                if pending and self.export_key==self.current_key():
                    return self.export_current()
                self.status.set('内容已变化，请重新导出' if pending else '内容已变化，请更新预览')
                self.schedule_preview()
                return
            if outputs:
                path, (width, height) = outputs[-1]
                if preview:
                    self.latest_preview = Path(outputs[0][0]).parent
                    self.preview_key = self.request_key
                    self.show_preview([item[0] for item in outputs], allow_save=True)
                    if pending and not errors and self.export_key==self.current_key():
                        return self.save_preview(self.rendered,self.root)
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
            if errors and self.automatic:
                self.status.set('公式待检查，点击刷新预览查看详情')
                return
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
        try:
            if not windll.user32.SetProcessDpiAwarenessContext(-4):
                windll.user32.SetThreadDpiAwarenessContext(-4)
        except AttributeError:
            windll.user32.SetProcessDPIAware()
        windll.shell32.SetCurrentProcessExplicitAppUserModelID('HandwriteNotes.BlueQuill.2914')
    _install_native_dialogs()
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()


