import random
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from hw_engine import char_alpha, _natural_han_alpha, FONT_CJK


class NaturalGlyphTests(unittest.TestCase):
    def test_same_seed_reproducible(self):
        for ch in "解概率函数一二三":
            a = char_alpha(ch, 54, random.Random(21))
            b = char_alpha(ch, 54, random.Random(21))
            np.testing.assert_array_equal(a, b)

    def test_repeated_glyphs_vary_without_canvas_growth(self):
        for ch in "解概率函数二三":
            with self.subTest(ch=ch):
                base = char_alpha(ch, 54, random.Random(21), jitter=False)
                rng = random.Random(21)
                samples = [char_alpha(ch, 54, rng) for _ in range(8)]
                self.assertTrue(all(a.shape == base.shape for a in samples))
                self.assertGreater(len({a.tobytes() for a in samples}), 1)
                self.assertGreater(len({(a > 0.4).tobytes() for a in samples}), 1)
                for a in samples:
                    self.assertTrue(np.isfinite(a).all())
                    self.assertGreaterEqual(float(a.min()), 0)
                    self.assertLessEqual(float(a.max()), 1)
                    self.assertGreater(a.sum(), base.sum() * 0.80)
                    self.assertLess(a.sum(), base.sum() * 1.20)

    def test_disable_jitter(self):
        a = char_alpha("解", 54, random.Random(1), jitter=False)
        b = char_alpha("解", 54, random.Random(2), jitter=False)
        np.testing.assert_array_equal(a, b)

    def test_variation_changes_shape_after_opacity_is_removed(self):
        # Threshold masks: an opacity-only change cannot satisfy this check.
        rng = random.Random(42)
        masks = [char_alpha('概', 84, rng) > 0.4 for _ in range(10)]
        differences = [np.logical_xor(masks[0], m).sum() /
                       np.logical_or(masks[0], m).sum() for m in masks[1:]]
        self.assertGreater(float(np.median(differences)), 0.12)

    def test_small_blank_mask(self):
        a = np.zeros((5, 5), dtype=np.float32)
        np.testing.assert_array_equal(a, _natural_han_alpha(a, random.Random(21)))


if __name__ == "__main__":
    unittest.main()
