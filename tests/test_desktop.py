import sys, tempfile, time, unittest
from pathlib import Path
import tkinter as tk
from unittest.mock import patch
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from gui_entry import App, export_images, make_writer, parse_text, scan_garbage


class ParagraphLayout(unittest.TestCase):
    def test_markdown_table_draws_grid_and_preserves_formula_cells(self):
        note = (
            '根据正弦函数的周期性，依次代入：\n'
            r'| \\(X=k\\) | 1 | 2 | 3 | 4 | 5 | 6 | ... |' '\n'
            '| --------- | - | - | -- | - | - | - | --- |\n'
            r'| \\(Y\\) | 1 | 0 | -1 | 0 | 1 | 0 | ... |'
        )
        spans = []
        lines = parse_text(note, source_spans=spans)
        self.assertEqual(lines[1], ('table', ('$X=k$', '1', '2', '3', '4', '5', '6', '...')))
        self.assertEqual(lines[2], ('table', ('$Y$', '1', '0', '-1', '0', '1', '0', '...')))
        self.assertEqual(spans, [(1, 1), (2, 2), (4, 4)])
        writer = make_writer(lines, width=900, wrap=12, source_spans=spans)
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp, '数据表.png')
            export_images(writer, target, paginate=True, replace=True)
            with Image.open(target) as image:
                grid_rows = [
                    y for y in range(image.height)
                    if all(image.getpixel((x, y)) == writer.ink for x in range(120, 801, 20))
                ]
                self.assertIn(writer._table_row_height(), {
                    b - a for a, b in zip(grid_rows, grid_rows[1:])
                } | {
                    b - a for a, b in zip(grid_rows, grid_rows[2:])
                })

    def test_template_keeps_indentation_and_aligns_only_wrapped_rows(self):
        content = '牛顿环实验测量球面的曲率半径'
        lines = parse_text(' 　\t' + content + '\n　正文 $x=1$，继续书写实验报告。')
        self.assertEqual(lines[0], ('t', ' 　\t' + content))
        self.assertEqual(lines[1][0], 'm')
        self.assertTrue(lines[1][1].startswith('　正文'))
        with tempfile.TemporaryDirectory() as temp:
            background = Path(temp, 'template.png')
            Image.new('RGB', (900, 600), 'white').save(background)
            style = {'paper_image': str(background), 'jitter': False}
            writer = make_writer(lines[:1], width=900, wrap=10, style=style)
            plan = writer._plan()
            self.assertEqual([row[3] for row in plan], [True, False])
            self.assertEqual(''.join(row[1] for row in plan), lines[0][1])

            def ink_bounds(name, rows):
                output = Path(temp, name)
                writer.render(str(output), plan=rows)
                with Image.open(output) as image:
                    return image.convert('L').crop((0, 0, 900, 155)).point(
                        lambda value: 255 if value < 128 else 0
                    ).getbbox()

            kind, text, span, _ = plan[0]
            aligned = ink_bounds('aligned.png', plan)
            natural = ink_bounds('natural.png', [(kind, text, span, False), plan[1]])
            unindented = ink_bounds('unindented.png', [(kind, text.lstrip(), span, False), plan[1]])
            self.assertEqual(aligned[0], natural[0])
            self.assertGreater(aligned[2], natural[2])
            self.assertLessEqual(aligned[2] - natural[2],
                                 round((len(text.strip()) - 1) * writer.fs['t'] * 0.10))
            self.assertGreater(natural[0], unindented[0])


class DesktopWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app_data = tempfile.TemporaryDirectory()
        cls.addClassCleanup(app_data.cleanup)
        cls.root = tk.Tk()
        cls.root.withdraw()
        with patch.dict('os.environ', {'LOCALAPPDATA': app_data.name}):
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
        self.addCleanup(app.live.set, app.live.get())
        app.live.set(False)
        self.wait_render()
        app.nb.select(0)
        self.root.update()
        app.fill_demo()
        app.pattern.set('方格纸')
        app.weight_var.set('粗')
        app.jitter.set(False)
        self.addCleanup(app.wrap_var.set, app.wrap_var.get())
        old_key = app.current_key()
        app.wrap_var.set('20')
        self.assertNotEqual(app.current_key(), old_key)
        with tempfile.TemporaryDirectory() as temp, patch('gui_entry.messagebox.showerror') as error:
            for fmt, signature in [('PNG','PNG'), ('JPG','JPEG')]:
                app.kind.set(fmt)
                target = Path(temp, '笔记.' + fmt.lower())
                app.out.set(str(target))
                with patch('gui_entry.make_writer', wraps=make_writer) as writer:
                    app.go()
                    self.wait_render()
                    self.assertEqual(writer.call_args.kwargs['wrap'], 20)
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

    def test_long_note_paginates_and_keeps_all_206_rows(self):
        import numpy as np

        lines = [('t', '笔记') for _ in range(206)]
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp, '长笔记.png')
            writer = make_writer(lines, width=1350)
            pages = export_images(writer, target, paginate=True, replace=True)
            self.assertGreater(len(pages), 1)
            self.assertEqual(pages[0][0].parent.name, '长笔记（分页）')
            def rendered_lines(path):
                with Image.open(path) as image:
                    self.assertEqual(image.width, 1350)
                    sample = np.asarray(image.crop((105, 0, 300, image.height)))
                ink_rows = np.flatnonzero(np.any(sample[:, :, 0] < 120, axis=1))
                return int(bool(ink_rows.size)) + int(np.count_nonzero(np.diff(ink_rows) > 24))
            self.assertEqual(sum(rendered_lines(path) for path, _ in pages), 206)
            full_image, = export_images(writer, target, paginate=False, replace=True)
            self.assertEqual(full_image[0], target)
            self.assertEqual(rendered_lines(target), 206)

    def test_save_dialog_opens_with_path_and_filename(self):
        app = self.app
        app.nb.select(0)
        self.root.update()
        app.kind.set('PNG')
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp, '课程笔记.png')
            app.out.set(str(destination))
            with patch('gui_entry.filedialog.asksaveasfilename', return_value='') as picker:
                app.pick_out()
            self.assertEqual(picker.call_args.kwargs['initialfile'], '课程笔记.png')
            self.assertEqual(Path(picker.call_args.kwargs['initialdir']), destination.parent)
            self.assertEqual(app.out.get(), str(destination))

    def test_mixed_formulas_keep_command_arguments_together(self):
        text = r'结果：\Rightarrow \mathrm {cov}(X,Y)=0，不相关。' + '\n' + r'令 \text{原点}=\boldsymbol{0}。'
        lines = parse_text(text)
        self.assertIn(r'\mathrm {cov}', lines[0][1])
        self.assertIn(r'\mathrm{原点}', lines[1][1])
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp, '公式.png')
            export_images(make_writer(lines), target, paginate=True, replace=True)
            with Image.open(target) as image:
                image.verify()

    def test_unfinished_formula_explains_missing_argument(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp, '公式.png')
            with self.assertRaisesRegex(ValueError, r'命令 .* 缺少 \{内容\}'):
                export_images(make_writer(parse_text(r'$\mathrm$')), target,
                              paginate=True, replace=True)
            self.assertFalse(target.exists())

    def test_unbraced_differentials_export_without_user_edits(self):
        note = ('算出：\n'
                r'E(X)=\iint_G x\cdot\dfrac{1}{\pi}\mathrm dx\mathrm dy\to\mathrm{奇函数}=0' '\n'
                r'E(Y)=\iint_G y\cdot\dfrac{1}{\pi}\mathrm dx\mathrm dy=0' '\n'
                r'E(XY)=\iint_G xy\cdot\dfrac{1}{\pi}\mathrm dx\mathrm dy=0')
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp, '积分笔记.png')
            export_images(make_writer(parse_text(note)), target, paginate=True, replace=True)
            with Image.open(target) as image:
                image.verify()

    def test_formula_error_reports_and_highlights_editor_line(self):
        app = self.app
        app.nb.select(0)
        self.root.update()
        app.textbox.delete('1.0', 'end')
        app.textbox.insert('1.0', '\n  标题\n\n正文 $\\mathrm$\n下一行')
        app.kind.set('PNG')
        with tempfile.TemporaryDirectory() as temp, patch('gui_entry.messagebox.showerror') as error:
            app.out.set(str(Path(temp, '无效笔记.png')))
            app.go()
            self.wait_render()
            self.assertIn('第 4 行', error.call_args.args[1])
            self.assertEqual(app.textbox.index('insert'), '4.0')
            self.assertEqual(str(app.textbox.tag_ranges('current_issue')[0]), '4.0')
            self.assertFalse(Path(app.out.get()).exists())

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
