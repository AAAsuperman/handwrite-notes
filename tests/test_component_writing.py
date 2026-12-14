import random
import sys
import unittest
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from component_writing import vary_components
from hw_engine import char_alpha


class ComponentWritingTests(unittest.TestCase):
    def test_repeated_ink_components_move_independently(self):
        a = np.zeros((80, 80), np.float32)
        a[15:65, 12:20] = 1
        a[15:65, 50:58] = 1
        original = a.copy()
        b = vary_components(a, random.Random(42))
        np.testing.assert_array_equal(a, original)
        np.testing.assert_array_equal(b, vary_components(a, random.Random(42)))
        self.assertFalse(np.array_equal(a > 0.4, b > 0.4))
        self.assertEqual(a.shape, b.shape)

    def test_blank_is_safe(self):
        a = np.zeros((12, 12), np.float32)
        np.testing.assert_array_equal(a, vary_components(a, random.Random(1)))

    def test_real_glyphs_remain_bounded_and_vary(self):
        for ch in '概率函数二三':
            a = char_alpha(ch, 84, random.Random(1), jitter=False)
            rng = random.Random(42)
            samples = [vary_components(a, rng) for _ in range(8)]
            self.assertGreater(len({(b > 0.4).tobytes() for b in samples}), 1)
            for b in samples:
                self.assertEqual(a.shape, b.shape)
                self.assertTrue(np.isfinite(b).all())
                self.assertGreaterEqual(b.min(), 0)
                self.assertLessEqual(b.max(), 1)
                self.assertGreaterEqual(b.sum(), a.sum() * 0.80)
