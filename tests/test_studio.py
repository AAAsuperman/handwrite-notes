from pathlib import Path
from unittest.mock import patch
import sys, tempfile, unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import gui_entry as g
from PIL import Image
def widgets(w):
    for c in w.winfo_children():
        yield c
        yield from widgets(c)
class Studio(unittest.TestCase):
    def setUp(self):
        self.r=g.tk.Tk()
        self.a=g.App(self.r)
        self.r.state('normal')
        self.r.geometry('1050x690+50+50')
        self.errors=[]
        self.r.report_callback_exception=lambda *a:self.errors.append(str(a[1]))
        self.a.live.set(False)
        self.r.update()
    def tearDown(self):
        self.r.update()
        self.r.destroy()
        self.a.preview_folder.cleanup()
        self.assertEqual(self.errors,[])
    def button(self,name):
        return next(w for w in widgets(self.r) if isinstance(w,g.ttk.Button) and w['text']==name)
    def test_maximized_layout_keeps_sidebars_compact(self):
        # small windows keep the proportional split
        self.assertEqual(g.panel_widths(990), (307, 282))
        # default window size is unchanged
        self.assertEqual(g.panel_widths(1460), (453, 365))
        # enlarged/maximized windows: sidebars stop growing, preview gets the rest
        self.assertEqual(g.panel_widths(1920), (460, 380))
        self.assertEqual(g.panel_widths(2880), (460, 380))
        # HiDPI (200%): the whole UI is scaled 2x, so sidebars scale with it
        self.assertEqual(g.panel_widths(2880, 2.0), (893, 720))
        self.assertEqual(g.panel_widths(5760, 2.0), (920, 760))
        self.r.geometry('1380x860+50+50')
        self.r.update()
        left, right = g.panel_widths(self.a.left_panel.master.winfo_width())
        self.assertLessEqual(self.a.left_panel.winfo_width(), left)
        self.assertLessEqual(self.a.panel.winfo_width(), right)
    def test_layout_modes(self):
        for n in [2,1,0]:
            self.a.nb.select(n)
            self.r.update()
            self.assertEqual(self.a.export_button['text'],'导出全部' if n==2 else '导出图片')
        for name in ['日常笔记','公式推导','紧凑复习']:
            self.button(name).invoke()
            self.a._style()
        self.a.toggle_theme(False)
        self.a.toggle_theme(False)
    def test_fraction(self):
        box=self.a.textbox
        box.insert('1.0','abc')
        box.tag_add('sel','1.0','1.3')
        self.button('分式').invoke()
        self.assertEqual(box.get('1.0','end-1c'),r'$\frac{abc}{b}$')
        self.assertEqual(box.get('sel.first','sel.last'),'b')
    def test_history_center(self):
        self.a.history=[]
        self.a.show_history_window()
        self.r.update()
        w=next(c for c in self.r.winfo_children() if isinstance(c,g.tk.Toplevel))
        for get,size in [('winfo_rootx','winfo_width'),('winfo_rooty','winfo_height')]:
            center=lambda obj:getattr(obj,get)()+getattr(obj,size)()/2
            self.assertLess(abs(center(w)-center(self.r)),85)
    def test_save_without_history(self):
        a=self.a
        with tempfile.TemporaryDirectory() as folder:
            a.latest_preview=Path(folder)
            src=Path(folder,'source.png')
            dest=Path(folder,'copy.png')
            Image.new('RGB',(128,128)).save(src)
            a.preview_key=a.current_key()
            with patch.object(a,'save_history',side_effect=OSError),patch.object(g.filedialog,'asksaveasfilename',return_value=str(dest)),patch.object(g.messagebox,'showwarning') as warn:
                a.save_preview([src],self.r)
                warn.assert_called_once()
                self.assertEqual(src.read_bytes(),dest.read_bytes())
    def test_clear_preview(self):
        a=self.a
        a.fill_demo()
        self.r.update()
        a.rendered=[Path('old.png')]
        a.clear_text()
        self.r.update()
        self.assertFalse(a.rendered)
        self.assertIsNone(a.preview_key)
    def test_busy_batch(self):
        self.a.go_btn.configure(state='disabled')
        with patch.object(self.a,'pick_out') as pick:
            self.a.batch_paths=['demo.txt']
            self.a.export_batch()
            pick.assert_not_called()
    def test_follow_windows(self):
        a=self.a
        old=a.dark
        a.theme_mode.set('跟随系统')
        with patch.object(a,'system_dark',return_value=True):
            a.apply_theme()
            self.assertTrue(a.dark)
        with patch.object(a,'system_dark',return_value=False):
            a.apply_theme()
            self.assertFalse(a.dark)
            a.theme_mode.set('深色')
            a.apply_theme()
            self.assertTrue(a.dark)
        if old!=a.dark:a.toggle_theme(False)
    def test_wheel(self):
        def wait():
            self.r.after(420,self.r.quit)
            self.r.mainloop()
        with tempfile.TemporaryDirectory() as d:
            src=Path(d,'sample.png')
            Image.new('RGB',(1200,1800),'white').save(src)
            for generated in [True,False]:
                self.a.preview_zoom.set('适应宽度')
                self.a.show_preview([src],allow_save=generated)
                wait()
                parent=self.a.preview_page
                self.assertFalse(any(isinstance(w,g.tk.Toplevel) for w in self.r.winfo_children()))
                self.assertFalse(any(isinstance(w,g.ttk.Button) and w['text']=='放大' for w in widgets(parent)))
                canvas=next(w for w in widgets(parent) if hasattr(w,'page_item'))
                original=canvas.photo.width()
                self.assertAlmostEqual(original,canvas.winfo_width()-32,delta=2)
                canvas.event_generate('<MouseWheel>',x=180,y=180,delta=120)
                wait()
                large=canvas.photo.width()
                self.assertGreater(large,original)
                canvas.event_generate('<MouseWheel>',x=180,y=180,delta=-120)
                wait()
                self.assertLess(canvas.photo.width(),large)
                with Image.open(src) as check:
                    self.assertEqual(check.size,(1200,1800))
    def test_missing_preview(self):
        with tempfile.TemporaryDirectory() as d, patch.object(g.messagebox,'showerror') as popup:
            src=Path(d,'moved.png')
            Image.new('RGB',(400,600)).save(src)
            self.a.show_preview([src],allow_save=True)
            src.unlink()
            self.r.after(450,self.r.quit)
            self.r.mainloop()
            popup.assert_not_called()
            texts=[w.itemcget(i,'text') for w in widgets(self.a.preview_page) if isinstance(w,g.tk.Canvas) for i in w.find_all() if w.type(i)=='text']
            self.assertTrue(any('移动或删除' in t for t in texts))
