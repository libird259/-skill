"""Unit tests for fast Cycles --preview mode and render cache separation."""
import json
from pathlib import Path
import subprocess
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

    def test_cli_render_invalid_samples_preserves_existing_cache(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj_dir = root / "proj"
            out_dir = root / "out"
            proj_dir.mkdir()
            out_dir.mkdir()
            (proj_dir / "demo.glb").write_bytes(b"glTFdemo")
            (proj_dir / "product_demo.json").write_text(
                json.dumps({"schema_version": "3.1", "model_path": "demo.glb"}),
                encoding="utf-8",
            )
            (proj_dir / "specs.json").write_text(json.dumps({"specs": {}}), encoding="utf-8")
            film_path = proj_dir / "film.json"
            film_path.write_text(
                json.dumps(
                    {
                        "schema_version": "3.1",
                        "project_id": "samples_guard_test",
                        "fps": 60,
                        "audio_sample_rate": 48000,
                        "resolution": [1920, 1080],
                        "products": {"demo_obj": "product_demo.json"},
                        "product_specs_path": "specs.json",
                        "shots": [
                            {
                                "id": "s01_hero",
                                "kind": "cycles_scene",
                                "duration_frames": 4,
                                "samples": 40,
                                "instances": [{"instance_id": "i1", "product_id": "demo_obj"}],
                                "camera": {
                                    "trajectory": "linear_dolly",
                                    "start_location": [0, -0.5, 0.2],
                                    "end_location": [0, -0.4, 0.2],
                                    "target": [0, 0, 0.1],
                                },
                                "studio": {},
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            for preview in (False, True):
                shot_dir = film_mod.shot_variant_dir(out_dir, "s01_hero", "default", preview=preview)
                seeded = {
                    shot_dir / "cache_key.txt": b"existing_cache_key_v354",
                    shot_dir / "display" / "display_0001.png": b"PNG_SENTINEL_DISPLAY",
                    shot_dir / "beauty" / "beauty_0001.exr": b"EXR_SENTINEL_BEAUTY",
                    shot_dir / "crypto" / "crypto_0001.exr": b"EXR_SENTINEL_CRYPTO",
                    shot_dir / "frames" / "frame_0001.meta.json": b'{"ok":true}',
                }
                for path, payload in seeded.items():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(payload)

                cmd = [
                    sys.executable,
                    str(SCRIPTS / "film.py"),
                    "render",
                    "--project",
                    str(film_path),
                    "--out",
                    str(out_dir),
                    "--shot",
                    "s01_hero",
                    "--samples",
                    "0",
                ]
                if preview:
                    cmd.append("--preview")
                res = subprocess.run(cmd, capture_output=True, text=True)
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("samples must be an integer >= 1", res.stdout + res.stderr)
                for path, payload in seeded.items():
                    self.assertTrue(path.exists(), f"missing cached artifact after failed CLI call: {path}")
                    self.assertEqual(path.read_bytes(), payload)


if __name__ == "__main__":
    unittest.main()
