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
        np.testing.assert_array_equal(a, _vary_atom_mask(a, random.Random(1)))
        b = np.ones((30, 30), dtype=np.float32)
        np.testing.assert_array_equal(b, _vary_atom_mask(b, None))

    def test_formula_reproducible_with_warm_cache(self):
        tex = r"$E(X)=E(X)+\frac{X^2}{\sqrt{1+\rho^2}}$"
        _ATOM_CACHE.clear()
        first = render_formula(tex, 21, random.Random(21))
        second = render_formula(tex, 21, random.Random(21))
        np.testing.assert_array_equal(first, second)
        self.assertGreater(float(first.sum()), 0)


if __name__ == "__main__":
    unittest.main()
