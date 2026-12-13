import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    from app.render_service import render_lines
except ImportError as exc:
    render_lines = None
    IMPORT_ERROR = exc
else:
    IMPORT_ERROR = None


@unittest.skipIf(render_lines is None, f"render dependencies unavailable: {IMPORT_ERROR}")
class RenderServiceTests(unittest.TestCase):
    def test_png_export_is_real_png(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "preview.png"
            size = render_lines(
                [("h", "测试"), ("t", "公式 E(X)=14")],
                output,
                profile_id="HN01",
                seed=21,
                page_width=900,
                wrap_chars=26,
            )
            self.assertTrue(output.is_file())
            self.assertGreater(size[0], 0)
            with Image.open(output) as image:
                self.assertEqual(image.format, "PNG")
                self.assertEqual(image.size, size)

    def test_pdf_export_is_real_pdf(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "notes.pdf"
            render_lines(
                [("t", "PDF 导出测试")],
                output,
                profile_id="HN01",
                seed=21,
                page_width=900,
                wrap_chars=26,
            )
            self.assertTrue(output.is_file())
            self.assertTrue(output.read_bytes().startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
