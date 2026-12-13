# -*- coding: utf-8 -*-
"""GUI 入口：双击 exe 弹窗。支持「直接写字」「spec 文件」两种模式。"""
import os, sys, threading, re
import queue
import tempfile
from pathlib import Path

from PIL import Image, ImageTk
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import hw_engine as he
from hw_engine import Handwriter
from render_notes import load_spec

# ---- 视觉主题 ----
C_BG = '#eef2f8'          # 窗口底色
C_CARD = '#ffffff'        # 卡片白
C_PRIMARY = '#2d7ff9'     # 主色（蓝）
C_PRIMARY_D = '#1f63d6'
C_ACCENT = '#7a4fd6'      # 强调（紫）
C_TEXT = '#22303f'        # 正文
C_SUB = '#6b7a8d'         # 次要文字
C_LINE = '#dce4ef'        # 分隔线
C_OK = '#1aa06d'
FONT = 'Microsoft YaHei'


def _font_dir():
    """字体目录：打包后在 _MEIPASS/fonts，源码模式在 ../fonts。"""
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        return os.path.join(sys._MEIPASS, 'fonts')
    return os.path.join(HERE, '..', 'fonts')


# (显示名, 字体文件名)
FONTS = [
    ('新叶念体（默认·行书）', 'XinYeNianTi.ttf'),
    ('青叶手写体（清秀）', 'QingYeHand.ttf'),
    ('华阳手写体（圆润）', 'HuaYangHand.ttf'),
    ('神韵英子楷书（端正）', 'ShenYunKai.ttf'),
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
    ('淡蓝格子底', (238, 244, 250)),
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


def _normalize_latex(s):
    """把常见 LaTeX 写法转成引擎能认的形式（含逆推修复）。"""
    s = _repair_latex(s)
    s = s.replace('\\dfrac', '\\frac').replace('\\tfrac', '\\frac').replace('\\text', '\\mathrm')
    for cmd in ('big', 'Big', 'bigg', 'Bigg', 'bigl', 'bigr', 'Bigl', 'Bigr', 'biggl', 'biggr'):
        s = s.replace('\\' + cmd, '')
    s = s.replace('\\\\', ' ').replace('&', ' ')
    s = re.sub(r'\\(begin|end)\{[^}]*\}', '', s)
    s = s.replace('\\ ', ' ')
    return s.strip()


def _is_pure_formula(s):
    """整行是公式（含 LaTeX 命令且无中文）——用于合并连续公式行。"""
    return bool(_LATEX_CMD.search(s)) and not re.search(r'[\u4e00-\u9fff]', s)


# 中文（含常用全角标点）作为分隔符，把一行切成「中文段 / 非中文段」
_MIX_SPLIT = re.compile(r'([\u4e00-\u9fff【】「」『』｜，。：；、（）！？～《》\s]+)')


def _wrap_latex_in_mixed(s):
    """把「中文 + 裸 LaTeX 命令」的行转成混排行 m。

    例如 ⑤【高数｜麦克劳林 \\ln(1+x)】 -> ⑤【高数｜麦克劳林 $\\ln(1+x)$】
    中文走手写中文字体，公式段走公式排版器，两边都不会变成缺字方框。
    """
    out = []
    for part in _MIX_SPLIT.split(s):
        if not part:
            continue
        if _LATEX_CMD.search(part):
            out.append('$' + _normalize_latex(part) + '$')
        else:
            out.append(part)
    return ''.join(out)


def parse_text(text):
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
    raw_lines = text.splitlines()
    lines = []
    i = 0
    while i < len(raw_lines):
        s = raw_lines[i].strip()
        if not s:
            lines.append(('gap', ''))
            i += 1
            continue
        if s.startswith('#'):
            lines.append(('h', s[1:].strip()))
            i += 1
            continue
        if s.startswith('$') and s.endswith('$') and len(s) > 2:
            lines.append(('f', s))
            i += 1
            continue
        if '$' in s:
            lines.append(('m', s))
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


def do_render(lines, out_path, seed=21, width=1650, wrap=26, progress=None, style=None):
    def say(msg):
        if progress:
            progress(msg)
    say('初始化引擎...')
    st = style or {}
    hw = Handwriter(page_w=width, margin_l=120, margin_r=100, seed=seed, wrap_chars=wrap,
                    cjk_font=st.get('font'), ink=st.get('ink'), paper=st.get('paper'),
                    font_scale=st.get('font_scale', 1.0), line_gap=st.get('line_gap', 1.0),
                    char_gap=st.get('char_gap', 1.0))
    for kind, text in lines:
        hw.add(kind, text)
    say('渲染中（复杂公式可能要几秒）...')
    return hw.render(out_path)


def render(spec_path, out_path, seed=21, width=1650, wrap=26, progress=None, style=None):
    if progress:
        progress('读取 spec...')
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
    return do_render(lines, out_path, seed=seed, width=width, wrap=wrap, progress=progress, style=style)


def scan_garbage(text):
    """统计粘贴内容里"写不出来"的字符（与渲染层共用同一判定，保证一致）。

    两类：复制图片/PDF 文字时汉字被替换成的乱码占位符；以及字体里没有字形、
    mathtext 会画成带斜线方框的兼容区/部首区字符。这两类都会被自动跳过。
    """
    bad = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for ch in line:
            if he.is_bad_char(ch):
                bad.append((lineno, ch))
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
        root.title('手写笔记生成器')
        root.geometry('880x900')
        root.minsize(760, 720)
        root.configure(bg=C_BG)
        self._init_style()

        # ===== 顶部标题栏 =====
        head = tk.Frame(root, bg=C_PRIMARY, height=76)
        head.pack(side='top', fill='x')
        head.pack_propagate(False)
        tk.Label(head, text='✍  手写笔记生成器', font=(FONT, 18, 'bold'),
                 bg=C_PRIMARY, fg='white').pack(side='left', padx=24)
        tk.Label(head, text='把文字和公式，写成一张手写风格的图片',
                 font=(FONT, 10), bg=C_PRIMARY, fg='#dbe9ff').pack(side='left', padx=4)

        # ===== 底部：操作按钮 + 状态栏（先 pack 保证永远可见）=====
        bottom = tk.Frame(root, bg=C_BG)
        bottom.pack(side='bottom', fill='x', padx=22, pady=(2, 14))
        self.go_btn = tk.Button(bottom, text='生成图片', command=self.go,
                                bg=C_PRIMARY, fg='white', activebackground=C_PRIMARY_D,
                                activeforeground='white', font=(FONT, 13, 'bold'),
                                relief='flat', height=2, cursor='hand2')
        self.go_btn.pack(fill='x')
        self.preview_btn = ttk.Button(bottom, text='预览最近生成的图片',
                                      command=self.show_preview, state='disabled')
        self.preview_btn.pack(anchor='e', pady=(6, 0))
        self.status = tk.StringVar(value='就绪 · 在上面写点内容，点「生成图片」即可')
        tk.Label(bottom, textvariable=self.status, font=(FONT, 9), fg=C_SUB,
                 bg=C_BG, anchor='w').pack(fill='x', pady=(6, 0))

        # ===== 公共设置区 =====
        common = tk.Frame(root, bg=C_BG)
        common.pack(side='bottom', fill='x', padx=22, pady=(2, 6))

        # 输出设置
        out_box = ttk.LabelFrame(common, text=' 输出设置 ', padding=(10, 6))
        out_box.pack(fill='x')
        f2 = tk.Frame(out_box, bg=C_CARD); f2.pack(fill='x')
        tk.Label(f2, text='图片保存为', font=(FONT, 10), bg=C_CARD, fg=C_TEXT,
                 width=10, anchor='w').pack(side='left')
        self.out = tk.StringVar()
        tk.Entry(f2, textvariable=self.out, font=(FONT, 10), relief='solid',
                 bd=1, highlightthickness=0).pack(side='left', fill='x', expand=True, ipady=3)
        tk.Button(f2, text='浏览…', command=self.pick_out, font=(FONT, 9),
                  relief='flat', bg='#eaf1fc', fg=C_PRIMARY_D,
                  activebackground='#dbe8fb', cursor='hand2').pack(side='left', padx=6)
        f3 = tk.Frame(out_box, bg=C_CARD); f3.pack(fill='x', pady=(6, 0))
        tk.Label(f3, text='seed', font=(FONT, 10), bg=C_CARD, fg=C_TEXT,
                 width=10, anchor='w').pack(side='left')
        self.seed = tk.StringVar(value='21')
        tk.Entry(f3, textvariable=self.seed, font=(FONT, 10), width=8, relief='solid',
                 bd=1, highlightthickness=0).pack(side='left', ipady=3)
        tk.Label(f3, text='同一个数字两次生成完全一样；换数字就是「再写一遍」',
                 font=(FONT, 9), bg=C_CARD, fg=C_SUB).pack(side='left', padx=10)
        tk.Label(out_box, text='不填文件名时，默认存到 exe 同目录的「手写笔记.jpg」',
                 font=(FONT, 9), bg=C_CARD, fg=C_SUB).pack(anchor='w', pady=(6, 0))

        # 样式选项
        box = ttk.LabelFrame(common, text=' 样式选项 ', padding=(10, 6))
        box.pack(fill='x', pady=(8, 0))
        r1 = tk.Frame(box, bg=C_CARD); r1.pack(fill='x', pady=(2, 4))
        self.font_var = self._combo(r1, '字体', [f[0] for f in FONTS], 0, 26, 6)
        self.size_var = self._combo(r1, '字号', [s[0] for s in SIZES], 1, 15, 8)
        r2 = tk.Frame(box, bg=C_CARD); r2.pack(fill='x')
        self.space_var = self._combo(r2, '间距', [s[0] for s in SPACING], 1, 10, 6)
        self.paper_var = self._combo(r2, '纸张', [p[0] for p in PAPERS], 0, 14, 8)
        self.ink_var = self._combo(r2, '墨色', [i[0] for i in INKS], 0, 12, 8)

        # ===== 中间：两个标签页 =====
        nb = ttk.Notebook(root)
        nb.pack(side='top', fill='both', expand=True, padx=22, pady=(12, 6))
        tab_text = tk.Frame(nb, bg=C_CARD)
        tab_spec = tk.Frame(nb, bg=C_CARD)
        nb.add(tab_text, text='  直接写字（推荐）  ')
        nb.add(tab_spec, text='  spec 文件（高级）  ')
        self.nb = nb

        # ---- 页1：直接写字 ----
        tip = tk.Frame(tab_text, bg='#f0f6ff')
        tip.pack(fill='x', padx=12, pady=(12, 6))
        tk.Label(tip, text='每行写一句  ·  # 开头 = 标题  ·  公式用 $…$ 包住或直接粘 LaTeX  ·  空行 = 空一行',
                 font=(FONT, 10), bg='#f0f6ff', fg=C_PRIMARY_D,
                 justify='left', anchor='w', wraplength=780).pack(fill='x', padx=12, pady=8)

        bar = tk.Frame(tab_text, bg=C_CARD); bar.pack(fill='x', padx=12, pady=(0, 4))
        tk.Button(bar, text='填入示例', command=self.fill_demo, font=(FONT, 9),
                  relief='flat', bg='#eaf1fc', fg=C_PRIMARY_D, cursor='hand2').pack(side='left')
        tk.Button(bar, text='清空', command=self.clear_text, font=(FONT, 9),
                  relief='flat', bg='#f2f4f8', fg=C_SUB, cursor='hand2').pack(side='left', padx=6)
        tk.Label(bar, text='复制粘贴内容若出现 □ 方框会被自动跳过（乱码已丢失，无法还原）',
                 font=(FONT, 9), bg=C_CARD, fg=C_SUB).pack(side='left', padx=8)

        tf = tk.Frame(tab_text, bg=C_LINE, relief='solid', bd=1)
        tf.pack(fill='both', expand=True, padx=12, pady=(2, 12))
        self.textbox = tk.Text(tf, font=(FONT, 12), wrap='word', undo=True,
                               relief='flat', bd=0, padx=12, pady=10,
                               bg='#fffefb', fg=C_TEXT, insertbackground=C_PRIMARY,
                               spacing1=3, spacing3=3)
        sb = ttk.Scrollbar(tf, command=self.textbox.yview)
        self.textbox.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.textbox.pack(side='left', fill='both', expand=True)
        self.textbox.insert('1.0', '# 我的手写笔记\n今天天气很好，来写几行字试试。\n公式：$E=mc^2$\n')

        # ---- 页2：spec 文件 ----
        spec_intro = tk.Frame(tab_spec, bg='#f0f6ff')
        spec_intro.pack(fill='x', padx=12, pady=(12, 6))
        tk.Label(spec_intro,
                 text=('spec 文件 = 用记事本写的一个「内容清单」，每行是 (类型, 内容)：\n'
                       '    h 标题   t 正文   m 文字+公式混排   f 整行公式   gap 空一行\n'
                       '它适合精确控制每一行；平时用「直接写字」页就够了。'),
                 font=(FONT, 10), bg='#f0f6ff', fg=C_PRIMARY_D,
                 justify='left', anchor='w').pack(fill='x', padx=12, pady=8)

        gen = tk.Frame(tab_spec, bg=C_CARD); gen.pack(fill='x', padx=12, pady=(2, 4))
        tk.Button(gen, text='① 一键生成 spec 模板文件', command=self.make_template,
                  font=(FONT, 10, 'bold'), relief='flat', bg=C_ACCENT, fg='white',
                  activebackground='#6640bd', cursor='hand2', padx=10).pack(side='left', ipady=4)
        tk.Label(gen, text='在 exe 同目录生成「我的模板.py」，用记事本打开改内容即可',
                 font=(FONT, 9), bg=C_CARD, fg=C_SUB).pack(side='left', padx=10)

        f1 = tk.Frame(tab_spec, bg=C_CARD); f1.pack(fill='x', padx=12, pady=8)
        tk.Label(f1, text='spec 文件', font=(FONT, 10), bg=C_CARD, fg=C_TEXT,
                 width=10, anchor='w').pack(side='left')
        self.spec = tk.StringVar()
        tk.Entry(f1, textvariable=self.spec, font=(FONT, 10), relief='solid',
                 bd=1, highlightthickness=0).pack(side='left', fill='x', expand=True, ipady=3)
        tk.Button(f1, text='浏览…', command=self.pick_spec, font=(FONT, 9),
                  relief='flat', bg='#eaf1fc', fg=C_PRIMARY_D, cursor='hand2').pack(side='left', padx=6)

        tk.Button(tab_spec, text='② 或者直接「用附带的示例试一下」', command=self.use_example,
                  font=(FONT, 10), relief='flat', bg='#f2f4f8', fg=C_TEXT,
                  cursor='hand2', padx=10).pack(anchor='w', padx=12, pady=(2, 4), ipady=4)

        code = tk.Frame(tab_spec, bg='#f7f9fc', relief='solid', bd=1)
        code.pack(fill='both', expand=True, padx=12, pady=(10, 12))
        tk.Label(code, text='spec 模板长这样（.py）：', font=(FONT, 9, 'bold'),
                 bg='#f7f9fc', fg=C_SUB, anchor='w').pack(fill='x', padx=10, pady=(8, 2))
        demo = ("LINES = [\n"
                "    ('h', '我的手写笔记'),           # 标题\n"
                "    ('t', '今天来写几行字试试。'),    # 正文\n"
                "    ('m', '质能方程 $E=mc^2$。'),    # 文字+公式\n"
                "    ('f', r'$\\\\frac{a}{b}$'),        # 整行公式\n"
                "    ('gap', ''),                     # 空一行\n"
                "]\n\n"
                "★ 也支持 .json：[['h','标题'],['t','正文'],['f','$E=mc^2$']]")
        tk.Label(code, text=demo, font=('Consolas', 10), bg='#f7f9fc', fg=C_TEXT,
                 justify='left', anchor='nw').pack(fill='both', expand=True, padx=10, pady=(0, 8))

    # ---------- 界面辅助 ----------
    def _init_style(self):
        st = ttk.Style()
        try:
            st.theme_use('clam')
        except Exception:
            pass
        st.configure('TNotebook', background=C_BG, borderwidth=0)
        st.configure('TNotebook.Tab', background='#dfe7f2', foreground=C_SUB,
                     font=(FONT, 10, 'bold'), padding=(16, 8))
        st.map('TNotebook.Tab', background=[('selected', C_CARD)],
               foreground=[('selected', C_PRIMARY)])
        st.configure('TLabelframe', background=C_CARD, bordercolor=C_LINE,
                     relief='solid', borderwidth=1)
        st.configure('TLabelframe.Label', background=C_CARD, foreground=C_PRIMARY_D,
                     font=(FONT, 10, 'bold'))
        st.configure('TCombobox', fieldbackground='white', background='#eaf1fc',
                     foreground=C_TEXT, arrowcolor=C_PRIMARY)
        st.configure('TScrollbar', background='#dbe4f0', troughcolor=C_CARD,
                     bordercolor=C_CARD, arrowcolor=C_SUB)

    def _combo(self, parent, label, values, default, width, labw):
        tk.Label(parent, text=label, font=(FONT, 10), bg=C_CARD, fg=C_TEXT,
                 width=labw, anchor='w').pack(side='left', padx=(6, 2))
        var = tk.StringVar(value=values[default])
        cb = ttk.Combobox(parent, textvariable=var, values=values,
                          state='readonly', width=width, font=(FONT, 9))
        cb.current(default)
        cb.pack(side='left', padx=(2, 10))
        return var

    # ---------- 页1 动作 ----------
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
            self.out.set(os.path.splitext(p)[0] + '.jpg')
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
                self.out.set(os.path.splitext(p)[0] + '.jpg')

    def use_example(self):
        resources = Path(getattr(sys, '_MEIPASS', Path(HERE).parent))
        source = resources / 'examples' / 'prob_4_4.py'
        if not source.is_file():
            messagebox.showwarning('找不到示例', '程序缺少 examples/prob_4_4.py。')
            return
        self.spec.set(str(source))
        self.out.set(str(Path.home() / '示例输出.jpg'))
        self.status.set('已填入示例，点「生成图片」试试')

    def show_preview(self):
        if self.last_output is None:
            return
        try:
            with Image.open(self.last_output) as source:
                width = min(source.width, 800)
                height = max(1, round(source.height * width / source.width))
                page = source.resize((width, height), Image.Resampling.LANCZOS)
        except OSError as exc:
            messagebox.showerror('无法打开预览', str(exc))
            return
        dialog = tk.Toplevel(self.root)
        dialog.title(self.last_output.name)
        dialog.geometry(f'{width + 22}x{min(height, 760)}')
        canvas = tk.Canvas(dialog, highlightthickness=0)
        scrollbar = ttk.Scrollbar(dialog, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set, scrollregion=(0, 0, width, height))
        scrollbar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        canvas.photo = ImageTk.PhotoImage(page, master=dialog)
        canvas.create_image(0, 0, image=canvas.photo, anchor='nw')
        dialog.bind('<MouseWheel>', lambda event: canvas.yview_scroll(
            -int(event.delta / 120), 'units'))

    def pick_out(self):
        p = filedialog.asksaveasfilename(title='保存图片', defaultextension='.jpg',
                                         filetypes=[('JPG 图片', '*.jpg')])
        if p:
            self.out.set(p)

    # ---------- 生成 ----------
    def _style(self):
        def find(options, name):
            for opt in options:
                if opt[0] == name:
                    return opt
            return options[0]
        font_opt = find(FONTS, self.font_var.get())
        size_opt = find(SIZES, self.size_var.get())
        space_opt = find(SPACING, self.space_var.get())
        paper_opt = find(PAPERS, self.paper_var.get())
        ink_opt = find(INKS, self.ink_var.get())
        font_file = os.path.join(_font_dir(), font_opt[1])
        if not os.path.exists(font_file):
            font_file = None
        return {'font': font_file, 'ink': ink_opt[1], 'paper': paper_opt[1],
                'font_scale': size_opt[1], 'line_gap': size_opt[2] * space_opt[1],
                'char_gap': size_opt[3] * space_opt[2]}

    def go(self):
        out = self.out.get().strip()
        if not out:
            out = str(Path.home() / '手写笔记.jpg')
        elif not os.path.splitext(out)[1]:
            out += '.jpg'
        destination = Path(out).expanduser().resolve()
        if destination.suffix.lower() not in {'.jpg', '.jpeg'}:
            messagebox.showerror('格式错误', '请选择 .jpg 或 .jpeg 文件。')
            return
        self.out.set(str(destination))
        style = self._style()

        mode = self.nb.tab(self.nb.select(), 'text')
        if '直接写字' in mode:
            raw = self.textbox.get('1.0', 'end-1c')
            if not raw.strip():
                messagebox.showerror('没内容', '请先在上面的文本框里写点东西。')
                return
            bad = scan_garbage(raw)
            if bad:
                rows = sorted(set(n for n, _ in bad))
                shown = ', '.join(str(n) for n in rows[:8]) + ('…' if len(rows) > 8 else '')
                ok = messagebox.askokcancel(
                    '检测到无法写出的字符',
                    '你粘贴的内容里有 %d 个字符写不出来（第 %s 行）。\n\n'
                    '最常见的原因是从图片 / 网页 / PDF 复制文字：\n'
                    '汉字在复制时被替换成了乱码编码或字体缺字的怪符号，\n'
                    '信息已经损坏，程序无法还原，也不会再画成奇怪的方框。\n\n'
                    '这些位置会自动跳过（留一点空白），公式和其他汉字不受影响。\n'
                    '建议：用键盘直接补打这些汉字，或粘贴来源可靠的纯文本。\n\n'
                    '点「确定」继续生成，点「取消」返回修改。' % (len(bad), shown))
                if not ok:
                    return
            lines = parse_text(raw.strip())
        else:
            spec = self.spec.get().strip()
            if not spec or not os.path.exists(spec):
                messagebox.showerror('请先选文件',
                    '请先选择 spec 文件，或点「一键生成 spec 模板文件」/「用附带的示例试一下」。')
                return
            ext = os.path.splitext(spec)[1].lower()
            if ext not in ('.py', '.json'):
                messagebox.showerror('选错文件了',
                    '你选的是 ' + (ext or '无扩展名') + ' 文件。\n\n'
                    '这里要选 .py / .json 的 spec 文件，不要把图片选进来。\n'
                    '想直接写字请切到第一个标签页「直接写字」。')
                return
            if ext == '.py' and Path(spec).resolve() != Path(getattr(sys, '_MEIPASS', Path(HERE).parent), 'examples', 'prob_4_4.py').resolve():
                if not messagebox.askyesno('确认运行 Python spec', '该文件会执行 Python 代码。仅在信任文件来源时继续。', default='no'):
                    return
            lines = None

        try:
            seed = int(self.seed.get())
        except ValueError:
            messagebox.showerror('seed 错误', 'seed 必须是数字。')
            return

        if not 0 <= seed < 2**32:
            messagebox.showerror('seed 错误', 'seed 必须在 0 至 4294967295 之间。')
            return
        if destination.exists() and not messagebox.askyesno(
                '覆盖图片', f'文件已经存在，是否覆盖？\n{destination}', default='no'):
            return

        self.go_btn.configure(state='disabled', text='正在生成…')
        self.status.set('正在准备渲染…')

        def progress(message):
            self.render_events.put(('progress', message))

        def work():
            temporary = None
            try:
                destination.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=destination.parent, suffix='.jpg',
                                                 delete=False) as handle:
                    temporary = Path(handle.name)
                if lines is not None:
                    size = do_render(lines, str(temporary), seed=seed,
                                     progress=progress, style=style)
                else:
                    size = render(spec, str(temporary), seed=seed,
                                  progress=progress, style=style)
                temporary.replace(destination)
                self.render_events.put(('done', (destination, size)))
            except Exception as exc:
                self.render_events.put(('error', str(exc)))
            finally:
                if temporary is not None:
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError:
                        pass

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
            self.go_btn.configure(state='normal', text='生成图片')
            if event == 'error':
                self.status.set('生成失败')
                messagebox.showerror('渲染失败', data)
            else:
                self.last_output, (width, height) = data
                self.preview_btn.configure(state='normal')
                self.status.set(f'已保存 · {width} × {height} · {self.last_output}')
            return


if __name__ == '__main__':
    root = tk.Tk()
    App(root)
    root.mainloop()
