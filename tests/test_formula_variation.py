import random
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from hw_formula import _vary_atom_mask, render_formula, _ATOM_CACHE


class FormulaVariationTests(unittest.TestCase):
    def test_separated_spans_vary_without_mutating_cache(self):
        a = np.zeros((48, 70), dtype=np.float32)
        for x in (4, 39):
            a[4:44, x:x+5] = 1
            a[4:9, x:x+24] = 1
            a[21:26, x:x+20] = 1
            a[39:44, x:x+24] = 1
        original = a.copy()
        out = _vary_atom_mask(a, random.Random(21))
        np.testing.assert_array_equal(a, original)
        self.assertEqual(out.shape, a.shape)
        self.assertTrue(np.isfinite(out).all())
        self.assertGreater(float(out.sum()), float(a.sum()) * 0.80)
        self.assertFalse(np.array_equal(out, a))
        self.assertFalse(np.array_equal(out[:, 4:28], out[:, 39:63]))
        np.testing.assert_array_equal(
            out, _vary_atom_mask(a, random.Random(21)))

    def test_disabled_and_tiny_marks(self):
        a = np.ones((5, 5), dtype=np.float32)
        out = _vary_atom_mask(a, random.Random(1))
        self.assertEqual(out.shape, a.shape)
        self.assertGreater(out.sum(), a.sum() * 0.90)
        self.assertFalse(np.array_equal(a, out))
        b = np.ones((30, 30), dtype=np.float32)
        np.testing.assert_array_equal(b, _vary_atom_mask(b, None))

    def test_formula_reproducible_with_warm_cache(self):
        tex = r"$E(X)=E(X)+\frac{X^2}{\sqrt{1+\rho^2}}$"
        _ATOM_CACHE.clear()
        first = render_formula(tex, 21, random.Random(21))
        second = render_formula(tex, 21, random.Random(21))
        np.testing.assert_array_equal(first, second)
        self.assertGreater(float(first.sum()), 0)

    def test_narrow_symbols_keep_support_and_vary_per_occurrence(self):
        a = np.zeros((30, 36), dtype=np.float32)
        a[3:26, 3:6] = 1
        a[3:26, 22:25] = 1
        out = _vary_atom_mask(a, random.Random(42))
        np.testing.assert_array_equal(out > 0.03, a > 0.03)
        self.assertFalse(np.array_equal(out[:, 3:6], out[:, 22:25]))
        self.assertGreater(out.sum(), a.sum() * 0.90)

    def test_nested_formula_changes_with_seed_without_layout_change(self):
        tex = r"$\sum_{i=1}^{n}\frac{x_i^2+\alpha}{\sqrt{1+\rho^2}}\leq\int_0^1 x^2 dx$"
        a = render_formula(tex, 21, random.Random(1), warp=0)
        b = render_formula(tex, 21, random.Random(1), warp=0)
        np.testing.assert_array_equal(a, b)
        c = render_formula(tex, 21, random.Random(1))
        d = render_formula(tex, 21, random.Random(2))
        # Hand-drawn structural strokes already have seed-dependent bounds.
        for first, second in zip(c.shape, d.shape):
            self.assertLessEqual(abs(first - second), max(2, first * 0.02))
        self.assertFalse(np.array_equal(c, d))


if __name__ == "__main__":
    unittest.main()
