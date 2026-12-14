import random
import sys
import unittest
import tempfile
from unittest.mock import patch
from PIL import Image
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import hw_engine as he
import hw_formula as hf


class FormulaFontTests(unittest.TestCase):
    def test_greek_uses_writer_ink_and_original_formula_variation(self):
        with patch.object(hf, '_font_atom', side_effect=AssertionError('printed Greek')):
            box = hf._cjk_atom(r'\theta', 21)
        self.assertGreater(box.w, 0)
        with patch.object(he, 'warp_alpha', wraps=he.warp_alpha) as warp:
            hf.render_formula(r'$\theta_1+\theta_2$', 21, random.Random(7),
                              font_path=he.FONT_CJK)
            self.assertAlmostEqual(warp.call_args.args[2], 0.55)

    def test_prose_tail_balanced_without_losing_content(self):
        text='测量前应先调节仪器使光路清晰。'
        lines=he.wrap(text,13)
        self.assertEqual(''.join(lines),text)
        self.assertGreater(len(lines[-1]),2)
        self.assertTrue(all(len(line)<=13 for line in lines))

    def test_page_rows_reserve_actual_text_ink_height(self):
        for kind in ('h','t'):
            with tempfile.TemporaryDirectory() as temp, patch.object(
                    he,'make_paper',side_effect=lambda w,h,**kw: Image.new('RGB',(w,h),'white')):
                writer=he.Handwriter(seed=7)
                writer.add(kind,'标题与正文')
                first=Path(temp)/'first.png'
                full=Path(temp)/'full.png'
                writer.render(str(first))
                writer.add('f',r'$\sqrt{\frac{x+1}{x-1}}$')
                writer.render(str(full))
                with Image.open(first) as image:
                    header=np.asarray(image).copy()
                with Image.open(full) as image:
                    whole=np.asarray(image).copy()
                last_ink=np.flatnonzero(np.any(header.min(2)<100,axis=1))[-1]
                # The following formula must not draw in the header or its gap.
                np.testing.assert_array_equal(header[:last_ink+17],whole[:last_ink+17])

    def test_font_switch_does_not_reuse_previous_writer_cache(self):
        tex = r'$x_1+12=\frac{x+1}{2}$'
        first = hf.render_formula(tex, 21, random.Random(7), font_path=he.FONT_CJK)
        other = str(Path(he.FONT_CJK).parent/'HuaYangHand.ttf')
        second = hf.render_formula(tex, 21, random.Random(7), font_path=other)
        again = hf.render_formula(tex, 21, random.Random(7), font_path=he.FONT_CJK)
        np.testing.assert_array_equal(first, again)
        self.assertFalse(first.shape == second.shape and np.array_equal(first, second))
        self.assertIsNone(hf._FORMULA_FONT.get())

    def test_font_context_resets_on_error(self):
        with self.assertRaises(hf.FormulaSyntaxError):
            hf.render_formula(r'$\mathrm$', 21, random.Random(1), font_path=he.FONT_CJK)
        self.assertIsNone(hf._FORMULA_FONT.get())

    def test_missing_selected_font_math_glyph_uses_handwriting_fallback(self):
        path = str(Path(he.FONT_CJK).parent/'QingYeHand.ttf')
        a = hf.render_formula(r'$\theta+\sum_{i=1}^{n}x_i$',21,random.Random(1),font_path=path)
        self.assertTrue(np.isfinite(a).all())
        self.assertGreater((a>0.4).sum(),100)

    def test_small_digit_ink_height_is_not_lost_to_font_em_margins(self):
        token=hf._FORMULA_FONT.set(he.FONT_CJK)
        try:
            box=hf._font_atom('0',10)
        finally:
            hf._FORMULA_FONT.reset(token)
        self.assertGreater(box.asc+box.desc, 10*hf.DPI/72*0.60)
