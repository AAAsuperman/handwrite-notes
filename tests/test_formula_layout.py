import random
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import hw_formula as hf


class FormulaLayoutTests(unittest.TestCase):
    def test_common_operators_take_pen_path_without_changing_tokens(self):
        with patch.object(hf, '_pen_symbol', wraps=hf._pen_symbol) as symbol:
            hf._parse_seq(r'x+x-x=2\times x\approx y\leq z\geq t\to u',
                          0, 21, random.Random(1))
        self.assertEqual([call.args[0] for call in symbol.call_args_list],
                         ['+', '-', '=', r'\times', r'\approx', r'\leq', r'\geq', r'\to'])

    def test_operator_limits_fit_declared_box(self):
        for below in (True, False):
            positions = {}
            op = hf.Box(20, 25, 7, lambda x, y: positions.update(op=y))
            sub = hf.Box(28, 12, 6, lambda x, y: positions.update(sub=y))
            sup = hf.Box(40, 13, 4, lambda x, y: positions.update(sup=y))
            box = hf._bigop(op, sub, sup, 21, random.Random(1), limits_below=below)
            box.draw(0, 0)
            self.assertGreaterEqual(box.asc, sup.asc - positions['sup'])
            self.assertGreaterEqual(box.desc, positions['sub'] + sub.desc)
            self.assertGreaterEqual(box.w, max(op.w, sub.w, sup.w))

    def test_fraction_reserves_complete_child_heights(self):
        positions = {}
        numerator = hf.Box(50, 35, 18, lambda x, y: positions.update(num=y))
        denominator = hf.Box(45, 30, 11, lambda x, y: positions.update(den=y))
        box = hf._frac(numerator, denominator, 21, random.Random(1))
        with patch.object(hf, '_poly'):
            box.draw(0, 0)
        self.assertGreaterEqual(box.asc, numerator.asc - positions['num'])
        self.assertGreaterEqual(box.desc, positions['den'] + denominator.desc)
        line = -21 * 0.30
        self.assertLess(positions['num'] + numerator.desc, line)
        self.assertGreater(positions['den'] - denominator.asc, line)

    def test_accent_group_does_not_close_fraction_numerator(self):
        with patch.object(hf, '_atom', wraps=hf._atom) as atom:
            hf._parse_seq(r'\frac{\bar{x}}{n-1}+z', 0, 21, random.Random(1))
        fragments = [call.args[0] for call in atom.call_args_list]
        self.assertIn(r'\bar{x}', fragments)
        self.assertIn('n', fragments)
        self.assertIn('1', fragments)
        self.assertIn('z', fragments)
