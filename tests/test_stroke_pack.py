import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from stroke_pack import StrokePack, render_strokes
from hw_engine import Handwriter, _InkRow, draw_line, FONT_CJK
from unittest.mock import patch


def sample():
    return {'version': 1, 'name': 'Synthetic test shapes', 'glyphs': {
        '一': [[{'width': 0.04, 'points': [[0.1, 0.5], [0.9, 0.5]]}],
              [{'width': 0.05, 'points': [[0.2, 0.58], [0.8, 0.42]]}]]
    }}


class StrokePackTests(unittest.TestCase):
    def load(self, data):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'test.json'
            path.write_text(json.dumps(data), encoding='utf-8')
            return StrokePack.load(path)

    def test_independent_variants_and_no_immediate_repeat(self):
        pack = self.load(sample())
        history = {}
        rng = random.Random(42)
        a = pack.choose('一', rng, history)
        b = pack.choose('一', rng, history)
        self.assertNotEqual(a, b)
        self.assertEqual(a, pack.choose('一', rng, history))
        self.assertIsNone(pack.choose('二', rng, history))
        self.assertGreater(render_strokes(a, 54).sum(), 0)
        self.assertFalse(np.array_equal(render_strokes(a, 54), render_strokes(b, 54)))

    def test_duplicates_not_counted(self):
        data = sample()
        data['glyphs']['一'].append(data['glyphs']['一'][0])
        self.assertEqual(self.load(data).variant_count, 2)

    def test_bad_coordinate_rejected(self):
        data = sample()
        data['glyphs']['一'][0][0]['points'][0][0] = 1.5
        with self.assertRaises(ValueError):
            self.load(data)

    def test_pack_uses_paths_for_covered_glyph_and_font_for_other(self):
        pack = self.load(sample())
        row = _InkRow()
        import hw_engine as hw
        with patch.object(hw, 'render_strokes', wraps=render_strokes) as stroke, \
             patch.object(hw, 'char_alpha', wraps=hw.char_alpha) as font:
            draw_line(row, 0, 0, '一一二', 54, random.Random(42),
                      font_path=FONT_CJK, jitter=False, stroke_pack=pack)
            self.assertEqual(stroke.call_count, 2)
            self.assertNotEqual(stroke.call_args_list[0].args[0], stroke.call_args_list[1].args[0])
            self.assertEqual(font.call_count, 1)
            self.assertEqual(font.call_args.args[0], '二')

    def test_plan_and_export_reproducible(self):
        pack = self.load(sample())
        writer = Handwriter(page_w=700, margin_l=40, margin_r=40,
                            jitter=False, stroke_pack=pack)
        writer.add('m', r'一一 $\frac{1}{2}$ 二')
        plan = writer._plan()
        with tempfile.TemporaryDirectory() as directory:
            a, b = [Path(directory) / f'{c}.png' for c in 'ab']
            writer.render(str(a), plan=plan)
            writer.render(str(b), plan=plan)
            self.assertEqual(a.read_bytes(), b.read_bytes())


if __name__ == '__main__':
    unittest.main()
