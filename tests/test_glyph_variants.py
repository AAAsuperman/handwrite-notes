import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from glyph_variants import GlyphVariantSelector  # noqa: E402


class GlyphVariantSelectorTests(unittest.TestCase):
    def test_missing_glyph_falls_back_cleanly(self):
        selector = GlyphVariantSelector({"的": ["a", "b"]})
        self.assertIsNone(selector.choose("学", random.Random(1)))
        self.assertFalse(selector.has_variants("学"))

    def test_single_variant_is_stable(self):
        selector = GlyphVariantSelector({"的": ["only"]})
        rng = random.Random(7)
        self.assertEqual([selector.choose("的", rng) for _ in range(4)], ["only"] * 4)

    def test_adjacent_repeats_are_avoided(self):
        selector = GlyphVariantSelector({"的": ["v1", "v2", "v3"]})
        rng = random.Random(9)
        chosen = [selector.choose("的", rng) for _ in range(30)]
        self.assertTrue(all(left != right for left, right in zip(chosen, chosen[1:])))

    def test_same_seed_produces_same_sequence(self):
        def render_sequence():
            selector = GlyphVariantSelector({"的": ["v1", "v2", "v3"], "是": ["s1", "s2"]})
            rng = random.Random(123)
            return [selector.choose(ch, rng) for ch in "的是的是的"]
        self.assertEqual(render_sequence(), render_sequence())

    def test_reset_clears_repeat_history(self):
        selector = GlyphVariantSelector({"的": ["v1", "v2"]})
        selector.choose("的", random.Random(1))
        selector.reset()
        self.assertEqual(selector._last_index, {})


if __name__ == "__main__":
    unittest.main()
