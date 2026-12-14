"""Draw original glyphs with a mouse or stylus, then export a JSON stroke pack.

Run: python scripts/stroke_capture.py
Use only handwriting you own or have permission to use.
"""
import json
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path

from stroke_pack import StrokePack, _han

SIDE = 320


class Capture:
    def __init__(self, root):
        self.root = root
        root.title('手迹工坊 · 原创字形采集')
        root.resizable(False, False)
        self.glyphs = {}
        self.strokes = []
        self.active = None
        self.char = tk.StringVar(value='一')
        self.name = tk.StringVar(value='我的学习笔记字形')
        self.width = tk.DoubleVar(value=3.0)
        self.status = tk.StringVar(value='先填写汉字，再在方格内书写。')
        panel = ttk.Frame(root, padding=14)
        panel.pack()
        row = ttk.Frame(panel)
        row.pack(fill='x')
        ttk.Label(row, text='字库名称').pack(side='left')
        ttk.Entry(row, textvariable=self.name, width=25).pack(side='left', padx=5)
        row = ttk.Frame(panel)
        row.pack(fill='x', pady=6)
        ttk.Label(row, text='当前汉字').pack(side='left')
        ttk.Entry(row, textvariable=self.char, width=5).pack(side='left', padx=5)
        ttk.Label(row, text='笔宽').pack(side='left')
        ttk.Scale(row, from_=3, to=15, variable=self.width, length=110).pack(side='left')
        self.canvas = tk.Canvas(panel, width=SIDE, height=SIDE, bg='white',
                                highlightthickness=1, highlightbackground='#999')
        self.canvas.pack()
        self.canvas.create_line(SIDE/2, 0, SIDE/2, SIDE, fill='#ddd', dash=(4, 4))
        self.canvas.create_line(0, SIDE/2, SIDE, SIDE/2, fill='#ddd', dash=(4, 4))
        self.canvas.bind('<ButtonPress-1>', self.down)
        self.canvas.bind('<B1-Motion>', self.move)
        self.canvas.bind('<ButtonRelease-1>', self.up)
        row = ttk.Frame(panel)
        row.pack(fill='x', pady=7)
        for label, action in [('撤销一笔', self.undo), ('清空', self.clear),
                              ('保存这个写法', self.add)]:
            ttk.Button(row, text=label, command=action).pack(side='left', padx=2)
        ttk.Label(panel, textvariable=self.status, wraplength=SIDE).pack(fill='x')
        ttk.Label(panel, text='同一个字可以写多次，每次单独保存。').pack(anchor='w')
        ttk.Button(panel, text='导出字形库 JSON', command=self.export).pack(fill='x', pady=7)

    def point(self, event):
        return [round(max(0, min(1, event.x/SIDE)), 4),
                round(max(0, min(1, event.y/SIDE)), 4)]

    def down(self, event):
        self.active = {'width': round(self.width.get()/SIDE, 4),
                       'points': [self.point(event)]}
        self.strokes.append(self.active)
        self.redraw()

    def move(self, event):
        if self.active is None:
            return
        point = self.point(event)
        points = self.active['points']
        if point == points[-1] or len(points) >= 2048:
            return
        x, y = points[-1]
        self.canvas.create_line(x*SIDE, y*SIDE, point[0]*SIDE, point[1]*SIDE,
                                width=self.active['width']*SIDE, fill='#202025',
                                capstyle='round', tags='ink')
        points.append(point)

    def up(self, event):
        self.move(event)
        self.active = None

    def redraw(self):
        self.canvas.delete('ink')
        for stroke in self.strokes:
            coords = [v*SIDE for p in stroke['points'] for v in p]
            width = stroke['width']*SIDE
            if len(coords) == 2:
                x, y = coords
                self.canvas.create_oval(x-width/2, y-width/2, x+width/2, y+width/2,
                                        fill='#202025', outline='', tags='ink')
            else:
                self.canvas.create_line(*coords, fill='#202025', width=width,
                                        capstyle='round', joinstyle='round', tags='ink')

    def clear(self):
        self.strokes = []
        self.active = None
        self.redraw()

    def undo(self):
        self.active = None
        if self.strokes:
            self.strokes.pop()
        self.redraw()

    def add(self):
        ch = self.char.get().strip()
        if not _han(ch) or not 1 <= len(self.strokes) <= 64:
            messagebox.showerror('无法保存', '请输入一个汉字并绘制 1 至 64 笔。')
            return
        items = self.glyphs.setdefault(ch, [])
        if self.strokes in items or len(items) >= 32:
            messagebox.showerror('无法保存', '写法重复或已达到每字 32 个写法。')
            return
        items.append(self.strokes)
        self.clear()
        self.status.set(f'已保存「{ch}」第 {len(items)} 种写法，共 {len(self.glyphs)} 个字。')

    def export(self):
        if self.strokes and not messagebox.askyesno('还有未保存笔画', '忽略当前未保存写法并导出吗？'):
            return
        if not self.glyphs:
            messagebox.showerror('没有字形', '请先保存至少一种写法。')
            return
        path = filedialog.asksaveasfilename(defaultextension='.json',
                                           filetypes=[('字形库 JSON', '*.json')])
        if not path:
            return
        target = Path(path)
        import tempfile
        try:
            with tempfile.TemporaryDirectory(dir=target.parent) as folder:
                temp = Path(folder)/'pack.json'
                temp.write_text(json.dumps({'version': 1, 'name': self.name.get(),
                                             'glyphs': self.glyphs},
                                            ensure_ascii=False, indent=2), encoding='utf-8')
                StrokePack.load(temp)
                temp.replace(target)
        except (OSError, ValueError) as exc:
            messagebox.showerror('导出失败', str(exc))
            return
        self.status.set('已导出：' + target.name)


if __name__ == '__main__':
    root = tk.Tk()
    Capture(root)
    root.mainloop()
