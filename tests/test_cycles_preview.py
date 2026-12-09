"""Unit tests for fast Cycles --preview mode and render cache separation."""
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from blender.studio import resolve_cycles_render_settings  # noqa: E402
import film as film_mod  # noqa: E402


class CyclesPreviewTests(unittest.TestCase):
    def test_production_defaults_preserved(self):
        cfg = resolve_cycles_render_settings(40, preview=False)
        self.assertFalse(cfg["preview"])
        self.assertEqual(cfg["samples"], 40)
        self.assertEqual(cfg["adaptive_threshold"], 0.015)
        self.assertEqual(cfg["max_bounces"], 8)
        self.assertEqual(cfg["diffuse_bounces"], 4)
        self.assertEqual(cfg["glossy_bounces"], 4)
        self.assertEqual(cfg["transmission_bounces"], 8)
        self.assertEqual(cfg["transparent_max_bounces"], 8)

    def test_preview_scales_samples_with_floor_and_caps_bounces(self):
        self.assertEqual(resolve_cycles_render_settings(40, preview=True)["samples"], 10)
        self.assertEqual(resolve_cycles_render_settings(24, preview=True)["samples"], 8)
        self.assertEqual(resolve_cycles_render_settings(48, preview=True)["samples"], 12)
        self.assertEqual(resolve_cycles_render_settings(60, preview=True)["samples"], 15)

        cfg = resolve_cycles_render_settings(40, preview=True)
        self.assertTrue(cfg["preview"])
        self.assertEqual(cfg["max_bounces"], 3)
        self.assertEqual(cfg["diffuse_bounces"], 1)
        self.assertEqual(cfg["glossy_bounces"], 2)
        self.assertEqual(cfg["transmission_bounces"], 3)
        self.assertEqual(cfg["transparent_max_bounces"], 3)
        self.assertEqual(cfg["adaptive_threshold"], 0.05)

    def test_preview_preserve_samples_avoids_double_division(self):
        cfg = resolve_cycles_render_settings(16, preview=True, preserve_samples=True)
        self.assertEqual(cfg["samples"], 16)
        self.assertEqual(cfg["max_bounces"], 3)
        self.assertEqual(cfg["adaptive_threshold"], 0.05)

    def test_invalid_samples_rejected(self):
        for bad in (0, -4, True):
            with self.assertRaises(ValueError):
                resolve_cycles_render_settings(bad, preview=True)

    def test_cache_key_separates_preview_and_final_bounces(self):
        shot = {"cache_key": "abc123", "ui_bindings": []}
        with tempfile.TemporaryDirectory() as td:
            k_final = film_mod.effective_render_cache_key({}, Path(td), shot, "default", 10, 0.5, preview=False)
            k_prev = film_mod.effective_render_cache_key({}, Path(td), shot, "default", 10, 0.5, preview=True)
            self.assertNotEqual(k_final, k_prev)


if __name__ == "__main__":
    unittest.main()
