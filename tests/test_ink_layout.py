"""Regression checks for exact ink geometry and automatic mixed-math wrapping."""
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


class InkLayoutTests(unittest.TestCase):
    def test_cached_original_is_not_mutated_by_callers(self):
        hw._cached_raster_glyph.cache_clear()
        a = hw.char_alpha("解", 54, random.Random(1), jitter=False)
        expected = a.copy()
        a[:] = 0
        b = hw.char_alpha("解", 54, random.Random(2), jitter=False)
        np.testing.assert_array_equal(b, expected)
        self.assertGreater(hw._cached_raster_glyph.cache_info().hits, 0)

    def test_negative_coordinates_are_not_clipped(self):
        row = hw._InkRow()
        hw.paste(row, np.ones((12, 5), np.float32), -3, -8)
        hw.paste(row, np.ones((6, 7), np.float32), 8, 4)
        self.assertEqual(row.bounds(), (-3, -8, 15, 10))
        self.assertEqual(row.alpha().shape, (18, 18))
        self.assertEqual(float(row.alpha().sum()), 102.0)

    def test_mixed_units_preserve_formula_and_angle(self):
        text = r"测量12°34′56″，$x=\frac{1}{2}$和STM32。"
        units = hw._layout_units(text, mixed=True)
        self.assertIn("12°34′56″", units)
        self.assertIn(r"$x=\frac{1}{2}$", units)
        self.assertIn("STM32", units)
        self.assertEqual("".join(units), text)

    def test_tall_inline_formula_reserves_top_and_bottom(self):
        writer = hw.Handwriter(page_w=650, margin_l=40, margin_r=40,
                               jitter=False)
        with patch.object(hw, "formula_alpha",
                          return_value=np.ones((220, 85), np.float32)):
            row, _ = writer._layout_row("m", "$x$", None)
            top, height, gap = writer._row_geometry("m", row)
            self.assertLess(top, 0)
            self.assertGreaterEqual(height, 220)
            self.assertGreater(gap, 20)
            plan = [("m", "$x$", None), ("m", "$x$", None)]
            with tempfile.TemporaryDirectory() as folder:
                dest = Path(folder) / "tall.png"
                writer.render(str(dest), plan=plan)
                with Image.open(dest) as image:
                    arr = np.asarray(image)
                    occupied = np.flatnonzero((arr[:, :, 0] < 120).any(axis=1))
                runs = np.split(occupied, np.flatnonzero(np.diff(occupied) > 1) + 1)
                self.assertEqual([len(r) for r in runs], [220, 220])
                self.assertGreater(runs[1][0]-runs[0][-1], 20)

    def test_long_mixed_line_wraps_without_splitting_formula(self):
        writer = hw.Handwriter(page_w=420, margin_l=35, margin_r=35,
                               jitter=False)
        formula = r"$\frac{1}{2}$"
        text = "概率论与数学期望" + formula + "电路分析与测量"
        writer.add("m", text, source_span=(7, 7))
        plan = writer._plan()
        self.assertGreater(len(plan), 1)
        self.assertEqual("".join(t for _, t, _ in plan), text)
        self.assertEqual(sum(formula in t for _, t, _ in plan), 1)
        self.assertTrue(all(span == (7, 7) for _, _, span in plan))
        self.assertTrue(all(writer._fits(k, t, span) for k, t, span in plan))

    def test_page_heights_match_render(self):
        writer = hw.Handwriter(page_w=600, margin_l=40, margin_r=40)
        for _ in range(8):
            writer.add("m", r"计算 $\frac{1}{1+x^2}$")
        plans = writer.page_plans(650)
        self.assertGreater(len(plans), 1)
        with tempfile.TemporaryDirectory() as folder:
            for i, plan in enumerate(plans):
                _, height = writer.render(str(Path(folder) / f"{i}.png"), plan=plan)
                self.assertEqual(height, 220 + sum(writer._row_heights(plan)))
                self.assertLessEqual(height, 650)


if __name__ == "__main__":
    unittest.main()
