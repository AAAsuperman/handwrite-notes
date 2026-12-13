import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from writer_profile import (  # noqa: E402
    WriterProfile,
    get_profile,
    list_profiles,
    load_profile,
    make_rng,
    stable_seed,
)


class WriterProfileTests(unittest.TestCase):
    def test_hn01_is_registered(self):
        self.assertIn("HN01", list_profiles())
        profile = load_profile("HN01")
        self.assertEqual(profile.id, "HN01")
        self.assertEqual(profile.name, "自然学生手写")

    def test_hn01_keeps_existing_renderer_defaults(self):
        variation = load_profile("HN01").variation
        self.assertEqual(variation.cjk_warp_px, 0.42)
        self.assertEqual(variation.latin_warp_px, 0.18)
        self.assertEqual(variation.scale_x, (0.975, 1.025))
        self.assertEqual(variation.scale_y, (0.985, 1.015))
        self.assertEqual(variation.ink_alpha, (0.96, 1.0))
        self.assertEqual(variation.line_slope, (-0.0012, 0.0012))
        self.assertEqual(variation.formula_warp_px, 0.55)

    def test_profile_instance_is_passed_through(self):
        profile = load_profile("HN01")
        self.assertIs(get_profile(profile), profile)

    def test_invalid_profile_id_is_rejected(self):
        with self.assertRaises(ValueError):
            load_profile("../master")

    def test_invalid_scale_range_is_rejected(self):
        raw = {
            "schema_version": 1,
            "id": "TEST",
            "name": "Test",
            "variation": {"scale_x": [1.1, 0.9]},
        }
        with self.assertRaises(ValueError):
            WriterProfile.from_mapping(raw)

    def test_invalid_alpha_range_is_rejected(self):
        raw = {
            "schema_version": 1,
            "id": "TEST",
            "name": "Test",
            "variation": {"ink_alpha": [0.8, 1.1]},
        }
        with self.assertRaises(ValueError):
            WriterProfile.from_mapping(raw)

    def test_stable_seed_is_repeatable_and_namespaced(self):
        first = stable_seed(21, "line", 3)
        self.assertEqual(first, stable_seed(21, "line", 3))
        self.assertNotEqual(first, stable_seed(21, "glyph", 3))

    def test_rng_stream_is_repeatable(self):
        a = [make_rng(21, "glyph", 1).random() for _ in range(3)]
        b = [make_rng(21, "glyph", 1).random() for _ in range(3)]
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
