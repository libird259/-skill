"""Regression tests for soft transition compilation, filtergraph wiring, and public CLI assembly."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import assemble_edit  # noqa: E402
import plan as plan_mod  # noqa: E402


def _make_rgb_shot_dir(root: Path, name: str, color: tuple[int, int, int], count: int = 12) -> Path:
    shot_dir = root / name
    shot_dir.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (160, 90), color)
    for i in range(1, count + 1):
        img.save(shot_dir / f"frame_{i:04d}.png")
    return shot_dir


def _write_silent_wav(path: Path, dur_sec: float = 1.0, sr: int = 48000) -> None:
    n_samples = int(round(dur_sec * sr))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"\x00\x00\x00\x00" * n_samples)


def _write_rgb_test_project(proj_dir: Path, *, clips: list[dict], tail_hold_frames: int | None = None) -> Path:
    _make_rgb_shot_dir(proj_dir / "src", "red", (255, 0, 0), count=12)
    _make_rgb_shot_dir(proj_dir / "src", "green", (0, 255, 0), count=12)
    _make_rgb_shot_dir(proj_dir / "src", "blue", (0, 0, 255), count=12)
    _write_silent_wav(proj_dir / "silent.wav", dur_sec=1.0, sr=48000)

    edit_block: dict = {
        "master_id": "rgb_transition_test",
        "clips": clips,
        "audio": {
            "mode": "passthrough",
            "source_path": "silent.wav",
        },
    }
    if tail_hold_frames is not None:
        edit_block["tail_hold_frames"] = tail_hold_frames

    film_doc = {
        "schema_version": "3.1",
        "project_id": "rgb_transition_test",
        "track": "software",
        "fps": 60,
        "audio_sample_rate": 48000,
        "resolution": [160, 90],
        "shots": [
            {"id": "s_red", "kind": "native_capture", "duration_frames": 12, "source_sequence_dir": "src/red"},
            {"id": "s_green", "kind": "native_capture", "duration_frames": 12, "source_sequence_dir": "src/green"},
            {"id": "s_blue", "kind": "native_capture", "duration_frames": 12, "source_sequence_dir": "src/blue"},
        ],
        "edit": edit_block,
    }
    film_path = proj_dir / "film.json"
    film_path.write_text(json.dumps(film_doc, indent=2), encoding="utf-8")
    return film_path


def _default_rgb_clips() -> list[dict]:
    return [
        {"clip_id": "c_red", "source_kind": "shot", "source_id": "s_red", "src_start_frame": 0, "src_end_frame": 12},
        {
            "clip_id": "c_green",
            "source_kind": "shot",
            "source_id": "s_green",
            "src_start_frame": 0,
            "src_end_frame": 12,
            "transition_in": {"kind": "dissolve", "frames": 6},
        },
        {"clip_id": "c_blue", "source_kind": "shot", "source_id": "s_blue", "src_start_frame": 0, "src_end_frame": 12},
    ]


class TransitionTests(unittest.TestCase):
    def test_public_cli_red_green_dissolve_green_blue_hard_cut_36f(self):
        ffmpeg = shutil.which("ffmpeg")
        self.assertIsNotNone(ffmpeg, "ffmpeg must be available on PATH for CLI assembly test")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj_dir = root / "proj"
            out_dir = root / "out"
            proj_dir.mkdir()
            out_dir.mkdir()
            film_path = _write_rgb_test_project(proj_dir, clips=_default_rgb_clips(), tail_hold_frames=6)

            for subcmd in ("plan", "capture", "mix", "assemble"):
                cmd = [
                    sys.executable,
                    str(SCRIPTS / "film.py"),
                    subcmd,
                    "--project",
                    str(film_path),
                    "--out",
                    str(out_dir),
                ]
                res = subprocess.run(cmd, capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, f"{subcmd} failed:\n{res.stdout}\n{res.stderr}")

            compiled = json.loads((out_dir / "edit-plan.json").read_text(encoding="utf-8"))
            ed = compiled["edit"]
            self.assertEqual(ed["tail_hold_frames"], 6)
            self.assertEqual(ed["total_frames"], 36)
            self.assertEqual(ed["clips"][0]["edit_range"], [0, 12])
            self.assertNotIn("transition_in", ed["clips"][0])
            self.assertEqual(ed["clips"][1]["edit_range"], [6, 18])
            self.assertEqual(ed["clips"][1]["transition_in"], {"kind": "dissolve", "frames": 6})
            self.assertEqual(ed["clips"][2]["edit_range"], [18, 30])
            self.assertNotIn("transition_in", ed["clips"][2])

            frame_map = json.loads((out_dir / "edit" / "edit_frame_map.json").read_text(encoding="utf-8"))
            self.assertEqual(frame_map["total_frames"], 36)
            self.assertEqual(len(frame_map["frames"]), 36)
            self.assertEqual([f["edit_frame"] for f in frame_map["frames"]], list(range(36)))
            for ef in range(6, 12):
                row = frame_map["frames"][ef]
                self.assertEqual(row["transition_in"], {"kind": "dissolve", "frames": 6})
                self.assertEqual(row["outgoing_clip_id"], "c_red")
            for ef in range(30, 36):
                self.assertTrue(frame_map["frames"][ef].get("tail_hold"))

            ver = json.loads((out_dir / "edit" / "edit_verification.json").read_text(encoding="utf-8"))
            self.assertEqual(ver["expected_frames"], 36)
            self.assertTrue(ver["checks"]["master_video_exact_cfr_bt709"])
            self.assertTrue(ver["checks"]["foley_video_exact_cfr_bt709"])
            self.assertTrue(ver["checks"]["all_wav_stems_exact_zero_aligned_length"])

            master_mp4 = out_dir / "mp4" / "rgb_transition_test_master.mp4"
            raw = subprocess.check_output(
                [ffmpeg, "-v", "error", "-i", str(master_mp4), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
            )
            frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 90, 160, 3)
            self.assertEqual(len(frames), 36)

            means = frames.mean(axis=(1, 2))
            for f in range(0, 6):
                r, g, b = means[f]
                self.assertGreater(r, 220, f"frame {f} expected pure red, got {means[f]}")
                self.assertLess(g, 25, f"frame {f} expected pure red, got {means[f]}")
                self.assertLess(b, 25, f"frame {f} expected pure red, got {means[f]}")

            # Red -> Green dissolve across frames 6..11 (offset 6 = frame 6 starts dissolve; 7..11 blend strongly)
            for f in range(7, 11):
                self.assertGreater(means[f][0], means[f + 1][0], f"R should decrease across dissolve at f{f}")
                self.assertLess(means[f][1], means[f + 1][1], f"G should increase across dissolve at f{f}")
            mid_r, mid_g, mid_b = means[9]
            self.assertGreater(mid_r, 40)
            self.assertGreater(mid_g, 40)
            # BT.709 YUV420p 2x2 chroma subsampling over dithered red/green pixels produces mild B chroma bleed (~26), well below blue (>220)
            self.assertLess(mid_b, 60)

            for f in range(12, 18):
                r, g, b = means[f]
                self.assertLess(r, 25, f"frame {f} expected pure green, got {means[f]}")
                self.assertGreater(g, 220, f"frame {f} expected pure green, got {means[f]}")
                self.assertLess(b, 25, f"frame {f} expected pure green, got {means[f]}")

            # Green -> Blue hard cut strictly between frame 17 and frame 18
            self.assertGreater(means[17][1], 220)
            self.assertLess(means[17][2], 25)
            self.assertLess(means[18][1], 25)
            self.assertGreater(means[18][2], 220)

            for f in range(18, 36):
                r, g, b = means[f]
                self.assertLess(r, 25, f"frame {f} expected pure blue, got {means[f]}")
                self.assertLess(g, 25, f"frame {f} expected pure blue, got {means[f]}")
                self.assertGreater(b, 220, f"frame {f} expected pure blue, got {means[f]}")

    def test_build_transition_chain_does_not_leak_to_hard_cuts(self):
        # 3 clips: A -> dissolve(6) -> B -> hard cut -> C
        clips_3 = [
            {"clip_id": "a"},
            {"clip_id": "b", "transition_in": {"kind": "dissolve", "frames": 6}},
            {"clip_id": "c"},
        ]
        xf3, labels3, durs3 = assemble_edit.build_transition_chain(
            clips_3, ["[vclip0]", "[vclip1]", "[vclip2]"], [12, 12, 12], 60
        )
        self.assertEqual(len(xf3), 1)
        self.assertIn("[vclip0][vclip1]xfade=transition=dissolve", xf3[0])
        self.assertEqual(labels3, ["[xf1]", "[vclip2]"])
        self.assertEqual(durs3, [18, 12])

        # 4 clips: A -> hard cut -> B -> dissolve(4) -> C -> hard cut -> D
        clips_4 = [
            {"clip_id": "a"},
            {"clip_id": "b"},
            {"clip_id": "c", "transition_in": {"kind": "dissolve", "frames": 4}},
            {"clip_id": "d"},
        ]
        xf4, labels4, durs4 = assemble_edit.build_transition_chain(
            clips_4, ["[vclip0]", "[vclip1]", "[vclip2]", "[vclip3]"], [10, 10, 10, 10], 60
        )
        self.assertEqual(len(xf4), 1)
        self.assertIn("[vclip1][vclip2]xfade=transition=dissolve", xf4[0])
        self.assertEqual(labels4, ["[vclip0]", "[xf2]", "[vclip3]"])
        self.assertEqual(durs4, [10, 16, 10])

        # 3 clips chained: A -> dissolve(6) -> B -> fade_black(4) -> C
        clips_chained = [
            {"clip_id": "a"},
            {"clip_id": "b", "transition_in": {"kind": "dissolve", "frames": 6}},
            {"clip_id": "c", "transition_in": {"kind": "fade_black", "frames": 4}},
        ]
        xf_c, labels_c, durs_c = assemble_edit.build_transition_chain(
            clips_chained, ["[vclip0]", "[vclip1]", "[vclip2]"], [12, 12, 12], 60
        )
        self.assertEqual(len(xf_c), 2)
        self.assertIn("[vclip0][vclip1]xfade=transition=dissolve", xf_c[0])
        self.assertIn("[xf1][vclip2]xfade=transition=fadeblack", xf_c[1])
        self.assertIn(f":offset={(18 - 4) / 60:.6f}", xf_c[1])
        self.assertEqual(labels_c, ["[xf2]"])
        self.assertEqual(durs_c, [26])

    def test_zero_tail_hold_and_video_cache_key_invalidation(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p0 = root / "p0"
            p6 = root / "p6"
            o0 = root / "o0"
            o6 = root / "o6"
            for d in (p0, p6, o0, o6):
                d.mkdir()
            fp0 = _write_rgb_test_project(p0, clips=_default_rgb_clips(), tail_hold_frames=0)
            fp6 = _write_rgb_test_project(p6, clips=_default_rgb_clips(), tail_hold_frames=6)

            plan0 = plan_mod.compile_plan(fp0, o0)
            plan6 = plan_mod.compile_plan(fp6, o6)
            self.assertEqual(plan0["edit"]["total_frames"], 30)
            self.assertEqual(plan0["edit"]["tail_hold_frames"], 0)
            assemble_edit.write_frame_map(plan0, o0)
            fm0 = json.loads((o0 / "edit" / "edit_frame_map.json").read_text(encoding="utf-8"))
            self.assertEqual(fm0["total_frames"], 30)
            self.assertEqual(len(fm0["frames"]), 30)

            k0 = assemble_edit.video_clips_cache_key(plan0, clean_plate=False, out_dir=o0)
            k6 = assemble_edit.video_clips_cache_key(plan6, clean_plate=False, out_dir=o6)
            self.assertNotEqual(k0, k6)

    def test_transition_validation_rejects_invalid_inputs(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            # 1. transition_in on clip 0
            p1 = root / "p1"
            p1.mkdir()
            bad_c0 = _default_rgb_clips()
            bad_c0[0]["transition_in"] = {"kind": "dissolve", "frames": 4}
            fp1 = _write_rgb_test_project(p1, clips=bad_c0)
            with self.assertRaises(ValueError):
                plan_mod.compile_plan(fp1, root / "o1")

            # 2. unsupported transition kind
            p2 = root / "p2"
            p2.mkdir()
            bad_kind = _default_rgb_clips()
            bad_kind[1]["transition_in"] = {"kind": "starwipe", "frames": 4}
            fp2 = _write_rgb_test_project(p2, clips=bad_kind)
            with self.assertRaises(ValueError):
                plan_mod.compile_plan(fp2, root / "o2")

            # 3. invalid transition frames (0, -1, True)
            for idx, bad_val in enumerate((0, -1, True), start=3):
                px = root / f"p{idx}"
                px.mkdir()
                bad_fr = _default_rgb_clips()
                bad_fr[1]["transition_in"] = {"kind": "dissolve", "frames": bad_val}
                fpx = _write_rgb_test_project(px, clips=bad_fr)
                with self.assertRaises(ValueError):
                    plan_mod.compile_plan(fpx, root / f"o{idx}")

            # 4. transition frames exceeding clip duration
            p6 = root / "p6"
            p6.mkdir()
            bad_len = _default_rgb_clips()
            bad_len[1]["transition_in"] = {"kind": "dissolve", "frames": 13}
            fp6 = _write_rgb_test_project(p6, clips=bad_len)
            with self.assertRaises(ValueError):
                plan_mod.compile_plan(fp6, root / "o6")

            # 5. negative tail_hold_frames
            p7 = root / "p7"
            p7.mkdir()
            fp7 = _write_rgb_test_project(p7, clips=_default_rgb_clips(), tail_hold_frames=-2)
            with self.assertRaises(ValueError):
                plan_mod.compile_plan(fp7, root / "o7")

    def test_fan_example_compiles_with_transition_and_tail_hold_480f(self):
        fan_film = REPO_ROOT / "examples" / "fan" / "film.json"
        with tempfile.TemporaryDirectory() as td:
            compiled = plan_mod.compile_plan(fan_film, Path(td))
            ed = compiled["edit"]
            self.assertEqual(ed["tail_hold_frames"], 6)
            self.assertEqual(ed["total_frames"], 480)
            self.assertEqual(ed["clips"][1]["transition_in"], {"kind": "dissolve", "frames": 6})
            self.assertNotIn("transition_in", ed["clips"][2])

    def test_overlapping_transitions_rejected_in_plan_and_assembler(self):
        overlapping_clips = [
            {"clip_id": "c_red", "source_kind": "shot", "source_id": "s_red", "src_start_frame": 0, "src_end_frame": 12},
            {
                "clip_id": "c_green",
                "source_kind": "shot",
                "source_id": "s_green",
                "src_start_frame": 0,
                "src_end_frame": 12,
                "transition_in": {"kind": "dissolve", "frames": 8},
            },
            {
                "clip_id": "c_blue",
                "source_kind": "shot",
                "source_id": "s_blue",
                "src_start_frame": 0,
                "src_end_frame": 12,
                "transition_in": {"kind": "dissolve", "frames": 8},
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj_dir = root / "proj"
            out_dir = root / "out"
            proj_dir.mkdir()
            out_dir.mkdir()
            fp = _write_rgb_test_project(proj_dir, clips=overlapping_clips, tail_hold_frames=0)

            with self.assertRaises(ValueError) as ctx_plan:
                plan_mod.compile_plan(fp, out_dir)
            self.assertIn("overlapping transitions", str(ctx_plan.exception))
            self.assertIn("c_green", str(ctx_plan.exception))

            with self.assertRaises(ValueError) as ctx_chain:
                assemble_edit.build_transition_chain(
                    overlapping_clips, ["[vclip0]", "[vclip1]", "[vclip2]"], [12, 12, 12], 60
                )
            self.assertIn("overlapping transitions", str(ctx_chain.exception))
            self.assertIn("c_green", str(ctx_chain.exception))

            bypass_plan = {
                "schema_version": "3.1",
                "fps": 60,
                "audio_sample_rate": 48000,
                "audio_samples_per_frame": 800,
                "overlays": [],
                "edit": {
                    "master_id": "bypass_overlap",
                    "clips": [
                        {
                            "clip_id": cl["clip_id"],
                            "source_kind": cl["source_kind"],
                            "source_id": cl["source_id"],
                            "src_range": [cl["src_start_frame"], cl["src_end_frame"]],
                            **({"transition_in": cl["transition_in"]} if "transition_in" in cl else {}),
                        }
                        for cl in overlapping_clips
                    ],
                    "audio": {"foley_cues": [], "bgm": {"duck_windows": []}},
                },
            }
            with self.assertRaises(ValueError) as ctx_map:
                assemble_edit.write_frame_map(bypass_plan, out_dir)
            self.assertIn("overlapping transitions", str(ctx_map.exception))
            self.assertIn("c_green", str(ctx_map.exception))

    def test_back_to_back_pairwise_transitions_exact_boundary(self):
        boundary_clips = [
            {"clip_id": "c_red", "source_kind": "shot", "source_id": "s_red", "src_start_frame": 0, "src_end_frame": 12},
            {
                "clip_id": "c_green",
                "source_kind": "shot",
                "source_id": "s_green",
                "src_start_frame": 0,
                "src_end_frame": 12,
                "transition_in": {"kind": "dissolve", "frames": 6},
            },
            {
                "clip_id": "c_blue",
                "source_kind": "shot",
                "source_id": "s_blue",
                "src_start_frame": 0,
                "src_end_frame": 12,
                "transition_in": {"kind": "fade_black", "frames": 6},
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj_dir = root / "proj"
            out_dir = root / "out"
            proj_dir.mkdir()
            out_dir.mkdir()
            fp = _write_rgb_test_project(proj_dir, clips=boundary_clips, tail_hold_frames=0)

            compiled = plan_mod.compile_plan(fp, out_dir)
            ed = compiled["edit"]
            self.assertEqual(ed["total_frames"], 24)
            self.assertEqual([c["edit_range"] for c in ed["clips"]], [[0, 12], [6, 18], [12, 24]])

            xf_parts, working_labels, working_durs = assemble_edit.build_transition_chain(
                ed["clips"], ["[vclip0]", "[vclip1]", "[vclip2]"], [12, 12, 12], 60
            )
            self.assertEqual(len(xf_parts), 2)
            self.assertIn("xfade=transition=dissolve", xf_parts[0])
            self.assertIn("xfade=transition=fadeblack", xf_parts[1])
            self.assertEqual(working_labels, ["[xf2]"])
            self.assertEqual(working_durs, [24])

            assemble_edit.write_frame_map(compiled, out_dir)
            fm = json.loads((out_dir / "edit" / "edit_frame_map.json").read_text(encoding="utf-8"))
            self.assertEqual(fm["total_frames"], 24)
            self.assertEqual(len(fm["frames"]), 24)
            self.assertEqual([row["edit_frame"] for row in fm["frames"]], list(range(24)))

            for ef in range(0, 6):
                self.assertEqual(fm["frames"][ef]["clip_id"], "c_red")
                self.assertNotIn("transition_in", fm["frames"][ef])
            for ef in range(6, 12):
                self.assertEqual(fm["frames"][ef]["clip_id"], "c_green")
                self.assertEqual(fm["frames"][ef]["outgoing_clip_id"], "c_red")
            for ef in range(12, 18):
                self.assertEqual(fm["frames"][ef]["clip_id"], "c_blue")
                self.assertEqual(fm["frames"][ef]["outgoing_clip_id"], "c_green")
            for ef in range(18, 24):
                self.assertEqual(fm["frames"][ef]["clip_id"], "c_blue")
                self.assertNotIn("transition_in", fm["frames"][ef])


if __name__ == "__main__":
    unittest.main()
