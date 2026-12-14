import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from hw_engine import Handwriter, make_image_paper


class PaperImageTests(unittest.TestCase):
    def test_cover_and_contain_use_same_page_size(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'paper.png'
            image = Image.new('RGB', (80, 40), 'red')
            image.save(path)
            cover = make_image_paper(100, 100, path, '铺满')
            contain = make_image_paper(100, 100, path, '完整显示')
            self.assertEqual(cover.size, (100, 100))
            self.assertEqual(contain.size, (100, 100))
            self.assertEqual(cover.getpixel((50, 0)), (255, 0, 0))
            self.assertEqual(contain.getpixel((50, 0)), (255, 255, 255))
            self.assertEqual(contain.getpixel((50, 50)), (255, 0, 0))

    def test_render_uses_imported_background(self):
        with tempfile.TemporaryDirectory() as directory:
            paper = Path(directory) / 'paper.png'
            output = Path(directory) / 'note.png'
            Image.new('RGB', (40, 40), (215, 235, 245)).save(paper)
            Handwriter(page_w=600, background_image=str(paper)).add('t', '背景测试').render(str(output))
            with Image.open(output) as rendered:
                self.assertEqual(rendered.getpixel((0, 0)), (215, 235, 245))


if __name__ == '__main__':
    unittest.main()
