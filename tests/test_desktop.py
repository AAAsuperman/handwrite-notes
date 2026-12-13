import sys, tempfile, time, unittest
from pathlib import Path
import tkinter as tk
from unittest.mock import patch
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from gui_entry import App, scan_garbage


class DesktopWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tk.Tk()
        cls.root.withdraw()
        cls.app = App(cls.root)
        cls.root.update()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()
        cls.app.preview_folder.cleanup()

    def wait_render(self):
        deadline = time.monotonic() + 20
        while self.app.go_btn.instate(['disabled']) and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.02)
        self.assertFalse(self.app.go_btn.instate(['disabled']))

    def test_exact_issue_location_and_editor_gutter(self):
        editor = self.app.textbox
        raw = '\n标题\n前缀 \ufffd\n结束'
        self.assertEqual(scan_garbage(raw), [(3, 4, '\ufffd')])
        editor.delete('1.0', 'end')
        editor.insert('1.0', raw)
        self.app._refresh_editor()
        self.app._jump_issue(*self.app.issues[0])
        self.assertEqual(editor.index('insert'), '3.3')
        self.assertEqual(str(editor.tag_ranges('bad_character')[0]), '3.3')
        self.app._refresh_editor()
        self.assertIn('第 3 行', self.app.counts.get())

    def test_png_preview_and_jpg_output(self):
        app = self.app
        app.nb.select(0)
        self.root.update()
        app.fill_demo()
        app.pattern.set('方格纸')
        app.weight_var.set('粗')
        app.jitter.set(False)
        with tempfile.TemporaryDirectory() as temp, patch('gui_entry.messagebox.showerror') as error:
            for fmt, signature in [('PNG','PNG'), ('JPG','JPEG')]:
                app.kind.set(fmt)
                target = Path(temp, '笔记.' + fmt.lower())
                app.out.set(str(target))
                app.go()
                self.wait_render()
                error.assert_not_called()
                with Image.open(target) as image:
                    self.assertEqual(image.format, signature)
                    self.assertEqual(image.width, 1650)
            with patch.object(app,'show_preview') as preview:
                old = app.last_output
                app.go(preview=True)
                self.wait_render()
                error.assert_not_called()
                preview.assert_called_once()
                self.assertEqual(app.last_output, old)

    def test_batch_keeps_inputs_and_generates_two_pngs(self):
        with tempfile.TemporaryDirectory() as temp, patch('gui_entry.messagebox.showerror') as error:
            app = self.app
            base = Path(temp)
            files = [base / f'第{i}份.txt' for i in (1, 2)]
            for f in files:
                f.write_text('# 标题\n笔记正文', encoding='utf8')
            app.nb.select(2)
            self.root.update()
            app.kind.set('PNG')
            app.batch_paths = files
            app.out.set(str(base / '导出'))
            app.go()
            self.wait_render()
            error.assert_not_called()
            for f in files:
                self.assertTrue(f.is_file())
                with Image.open(base / '导出' / (f.stem + '.png')) as image:
                    self.assertEqual(image.format, 'PNG')
            app.nb.select(0)
            self.root.update()


if __name__ == '__main__':
    unittest.main()
