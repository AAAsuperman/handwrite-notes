"""Regression tests for clipping and stable, readable text placement."""
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import hw_engine as hw


class LegibilityTests(unittest.TestCase):
    def test_partial_paste_preserves_visible_ink(self):
        page = Image.new("RGB", (10, 10), "white")
        mask = np.ones((5, 5), np.float32)
        hw.paste(page, mask, -2, 7, color=(0, 0, 0))
        arr = np.asarray(page)
        self.assertEqual(int((arr[:, :, 0] == 0).sum()), 9)
        self.assertTrue((arr[7:10, 0:3] == 0).all())

    def test_outside_paste_keeps_page(self):
        page = Image.new("RGB", (10, 10), "white")
        hw.paste(page, np.ones((5, 5), np.float32), 11, 2)
        self.assertTrue((np.asarray(page) == 255).all())

    def test_clean_text_does_not_depend_on_random_seed(self):
        text = "概率论：数学公式 X₁=2"
        pages = [Image.new("RGB", (1200, 140), "white") for _ in range(2)]
        ends = [hw.draw_line(page, 20, 10, text, 54,
                             random.Random(seed), jitter=False)
                for page, seed in zip(pages, (7, 42))]
        self.assertEqual(ends[0], ends[1])
        np.testing.assert_array_equal(np.asarray(pages[0]), np.asarray(pages[1]))

    def test_overflow_is_reported_without_exporting_partial_page(self):
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory) / "bad.png"
            writer = hw.Handwriter(page_w=400, margin_l=30, margin_r=30)
            writer.add("h", "标题")
            with patch.object(hw, "draw_line", return_value=450):
                with self.assertRaisesRegex(ValueError, "文字单元超出画布"):
                    writer.render(str(dest))
            self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
