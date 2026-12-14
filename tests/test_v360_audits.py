"""Positive and negative regression tests for apple-product-film v3.6.0 QA gates and engine helpers."""
from __future__ import annotations

from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave

import numpy as np
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import assemble_edit  # noqa: E402
import detect_toolchain  # noqa: E402
import mix_audio  # noqa: E402
import plan as plan_mod  # noqa: E402
import verify_master_mp4 as qa  # noqa: E402


def _ffmpeg_bin() -> str:
    tc = detect_toolchain.collect_report(include_blender=False, track="software")
    ff = tc.get("ffmpeg", {}).get("executable") or shutil.which("ffmpeg")
    if not ff:
        raise unittest.SkipTest("ffmpeg unavailable")
    return ff


def _encode_test_mp4(ffmpeg: str, frames_rgb: np.ndarray, mono_audio: np.ndarray, out_mp4: Path, fps: int = 60, sr: int = 48000) -> None:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    h, w = int(frames_rgb.shape[1]), int(frames_rgb.shape[2])
    wav_tmp = out_mp4.with_suffix(".tmp.wav")
    stereo = np.stack([mono_audio, mono_audio], axis=1)
    pcm = np.round(np.clip(stereo, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(wav_tmp), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
        "-i", str(wav_tmp),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast", "-crf", "12",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
        "-c:a", "aac", "-b:a", "256k", "-ar", str(sr),
        "-movflags", "+faststart", "-shortest",
        str(out_mp4),
    ]
    subprocess.run(cmd, input=np.ascontiguousarray(frames_rgb, dtype=np.uint8).tobytes(), check=True)
    wav_tmp.unlink(missing_ok=True)


def _draw_digit_patch(text: str, *, glare: bool = False, invert: bool = False, size: tuple[int, int] = (160, 96)) -> np.ndarray:
    bg = (252, 252, 252) if glare else ((228, 232, 240) if invert else (16, 18, 22))
    fg = (255, 255, 255) if glare else ((24, 28, 36) if invert else (245, 248, 255))
    im = Image.new("RGB", size, bg)
    drw = ImageDraw.Draw(im)
    if not glare:
        # Crisp geometric glyph strokes so NCC works independent of system fonts
        if "4" in text:
            drw.rectangle([28, 20, 38, 56], fill=fg)
            drw.rectangle([28, 48, 72, 58], fill=fg)
            drw.rectangle([60, 18, 70, 78], fill=fg)
        if "8" in text:
            drw.rectangle([28, 18, 70, 78], outline=fg, width=10)
            drw.rectangle([28, 44, 70, 52], fill=fg)
        # Shared right-hand badge block ("0%")
        drw.rectangle([86, 20, 134, 76], outline=fg, width=9)
    return np.asarray(im, dtype=np.uint8)


class StateContinuityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="apf_v360_state_"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.ffmpeg = _ffmpeg_bin()
        self.loc_dir = self.tmp / "loc"

        # 6-frame 320x180 test MP4:
        # f0: dark screen + "40" glyph
        # f1: light UI + "40" glyph (high pixel MAD vs f0, same semantic state!)
        # f2: dark screen + "80" wrong glyph
        # f3: dark screen + washed-out white glare over ROI
        frames = np.zeros((6, 180, 320, 3), dtype=np.uint8)
        frames[0, 42:138, 80:240] = _draw_digit_patch("40", invert=False)
        frames[1] = 220  # Bright UI background -> massive pixel MAD vs f0!
        frames[1, 42:138, 80:240] = _draw_digit_patch("40", invert=True)
        frames[2, 42:138, 80:240] = _draw_digit_patch("80", invert=False)
        frames[3, 42:138, 80:240] = _draw_digit_patch("40", glare=True)
        self.mp4 = self.tmp / "state_test.mp4"
        _encode_test_mp4(self.ffmpeg, frames, np.zeros(4800, dtype=np.float64), self.mp4)

        Image.fromarray(_draw_digit_patch("40", invert=False)).save(self.tmp / "tmpl_40.png")
        Image.fromarray(_draw_digit_patch("40", invert=True)).save(self.tmp / "tmpl_40_ui.png")
        Image.fromarray(_draw_digit_patch("80", invert=False)).save(self.tmp / "tmpl_80.png")
        Image.fromarray(_draw_digit_patch("40", glare=True)).save(self.tmp / "tmpl_glare.png")

    def _write_ev(self, name: str, data: dict) -> str:
        p = self.tmp / name
        p.write_text(json.dumps(data), encoding="utf-8")
        return str(p)

    def test_state_continuity_positive_and_negative_matrix(self) -> None:
        ev_g2_a = self._write_ev("a_g2.json", {"observed_state": {"gear": 2}, "event_sec": 1.0})
        ev_g2_b = self._write_ev("b_g2.json", {"observed_state": {"gear": 2}, "event_sec": 1.5})
        ev_g1 = self._write_ev("g1.json", {"observed_state": {"gear": 1}, "event_sec": 0.9})
        ev_g3 = self._write_ev("g3.json", {"observed_state": {"gear": 3}, "event_sec": 1.4})

        # 1. Normal continuous state + Reset + Semantic Match Cut with high pixel MAD -> PASS
        st, summary, ev, _, _ = qa._audit_state_continuity(
            [
                {
                    "label": "normal_continuous",
                    "transition_type": "continuous",
                    "state_key": "gear",
                    "from_evidence_path": ev_g2_a,
                    "to_evidence_path": ev_g2_b,
                    "expected_from_value": 2,
                    "expected_to_value": 2,
                },
                {
                    "label": "explicit_reset",
                    "transition_type": "reset",
                    "state_key": "gear",
                    "from_evidence_path": ev_g2_a,
                    "to_evidence_path": ev_g1,
                    "expected_to_value": 1,
                },
                {
                    "label": "causal_ok",
                    "transition_type": "causal_response",
                    "state_key": "gear",
                    "from_evidence_path": ev_g2_a,
                    "to_evidence_path": ev_g3,
                    "expected_to_value": 3,
                    "min_latency_sec": 0.05,
                },
                {
                    "label": "cross_surface_match_high_mad",
                    "transition_type": "match",
                    "state_key": "gear",
                    "from_evidence_path": ev_g2_a,
                    "to_evidence_path": ev_g2_b,
                    "from_frame": 0,
                    "to_frame": 1,
                    "visual_content_check": {
                        "frame": 1,
                        "roi": [80, 42, 160, 96],
                        "expected_template_path": str(self.tmp / "tmpl_40_ui.png"),
                        "wrong_template_paths": [str(self.tmp / "tmpl_80.png"), str(self.tmp / "tmpl_glare.png")],
                    },
                },
            ],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st, "PASS", summary)
        self.assertGreater(ev["checks"][3]["pixel_mad"], 100.0)

        # 2. Unexplained gear jump (2 -> 1 under continuous) -> FAIL
        st_jump, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "unexplained_jump", "transition_type": "continuous", "state_key": "gear", "from_evidence_path": ev_g2_a, "to_evidence_path": ev_g1}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_jump, "FAIL")

        # 3. Causal response before input (event_sec 0.9 < 1.0) -> FAIL
        st_early, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "early_resp", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": ev_g2_a, "to_evidence_path": ev_g1}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_early, "FAIL")

        # 4. Missing side evidence MUST NOT self-certify from expected_to_value -> MISSING_EVIDENCE
        st_miss, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "missing_to", "transition_type": "continuous", "state_key": "gear", "from_evidence_path": ev_g2_a, "to_evidence_path": str(self.tmp / "absent.json"), "expected_from_value": 2, "expected_to_value": 2}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_miss, "MISSING_EVIDENCE")

        # 5. Wrong digit frame ("80" when expecting "40") -> FAIL
        st_wrong_vis, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "wrong_digit", "transition_type": "continuous", "state_key": "gear", "from_evidence_path": ev_g2_a, "to_evidence_path": ev_g2_b, "visual_content_check": {"frame": 2, "roi": [80, 42, 160, 96], "expected_template_path": str(self.tmp / "tmpl_40.png"), "wrong_template_paths": [str(self.tmp / "tmpl_80.png")]}}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_wrong_vis, "FAIL")

        # 6. Bright white glare reflection over ROI -> FAIL (never tricked by bright pixels!)
        st_glare, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "glare_decoy", "transition_type": "continuous", "state_key": "gear", "from_evidence_path": ev_g2_a, "to_evidence_path": ev_g2_b, "visual_content_check": {"frame": 3, "roi": [80, 42, 160, 96], "expected_template_path": str(self.tmp / "tmpl_40.png"), "wrong_template_paths": [str(self.tmp / "tmpl_glare.png")]}}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_glare, "FAIL")


class AudioCueMatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sr = 48000
        self.rng = np.random.default_rng(2026)

    def test_clean_match_silence_wind_ambiguous_and_independent_ab(self) -> None:
        click = mix_audio.synth_mechanical_switch_click(self.sr, np.random.default_rng(2026))
        dur_samples = int(3.0 * self.sr)

        # Clean signal: mild bed + single mechanical click at 1.200s
        clean = mix_audio.fft_bandpass(self.rng.standard_normal(dur_samples), self.sr, 90.0, 520.0) * 0.012
        i_clean = int(round(1.200 * self.sr))
        clean[i_clean : i_clean + len(click)] += 0.45 * click
        chk = [{"label": "press", "cue_kind": "mechanical_switch_click", "seed": 2026, "search_start_sec": 0.8, "search_end_sec": 1.8, "expected_sec": 1.200, "tol_sec": 0.035}]

        st_ok, summary_ok, _, _ = qa._audit_audio_cue_match(chk, clean, self.sr)
        self.assertEqual(st_ok, "PASS", summary_ok)

        # Silence trap -> FAIL
        st_sil, _, _, _ = qa._audit_audio_cue_match(chk, np.zeros(dur_samples), self.sr)
        self.assertEqual(st_sil, "FAIL")

        # Continuous steady wind trap -> FAIL
        wind = mix_audio.synth_rotor_airflow(self.sr, 3.0, np.random.default_rng(99), high_gear=True) * 0.35
        st_wind, _, _, _ = qa._audit_audio_cue_match(chk, wind, self.sr)
        self.assertEqual(st_wind, "FAIL")

        # Ambiguous two identical peaks in search window -> REVIEW
        dbl = clean.copy()
        i_second = int(round(1.550 * self.sr))
        dbl[i_second : i_second + len(click)] += 0.44 * click
        st_amb, _, _, _ = qa._audit_audio_cue_match(chk, dbl, self.sr)
        self.assertEqual(st_amb, "REVIEW")

        # Independent Variant B with shifted click (1.45s instead of 1.20s) -> FAIL
        shifted = mix_audio.fft_bandpass(self.rng.standard_normal(dur_samples), self.sr, 90.0, 520.0) * 0.012
        i_shift = int(round(1.450 * self.sr))
        shifted[i_shift : i_shift + len(click)] += 0.45 * click
        st_shift, _, _, _ = qa._audit_audio_cue_match(chk, shifted, self.sr)
        self.assertEqual(st_shift, "FAIL")


class FrameEdgeClearanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="apf_v360_edge_"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.ffmpeg = _ffmpeg_bin()
        self.loc_dir = self.tmp / "loc"

    def test_single_frame_clip_missing_target_and_undeclared_macro(self) -> None:
        # 20 frames @ 320x180:
        # f0..f4 (macro window): subject touches top y=0 (intentionally outside declared range [5, 20))
        # f5..f19: subject safely centered y=[30..149], x=[40..279] (>=30px margins)
        base = np.zeros((20, 180, 320, 3), dtype=np.uint8)
        base[:, :, :] = (12, 14, 18)
        for fi in range(5):
            base[fi, 0:150, 40:280] = (230, 232, 238)
        for fi in range(5, 20):
            base[fi, 30:150, 40:280] = (230, 232, 238)

        # Variant 1: clean [5, 20) clearance while macro [0, 5) overflows edge -> PASS
        mp4_clean = self.tmp / "clean.mp4"
        _encode_test_mp4(self.ffmpeg, base, np.zeros(16000), mp4_clean)
        decl = [{
            "label": "full_reveal",
            "start_frame": 5,
            "end_frame": 20,
            "mode": "luma_above",
            "threshold": 120.0,
            "min_top_px": 24,
            "min_bottom_px": 24,
            "min_left_px": 30,
            "min_right_px": 30,
        }]
        st_clean, msg_clean, ev_clean, _, _ = qa._audit_frame_edge_clearance(decl, self.ffmpeg, mp4_clean, 320, 180, 60, self.loc_dir, True)
        self.assertEqual(st_clean, "PASS", msg_clean)
        self.assertEqual(ev_clean["windows"][0]["frames_scanned"], 15)

        # Variant 2: ONLY single intermediate frame f11 clips top border (f0, f5, f10, f15, f19 are clean!) -> FAIL on f11
        clipped = base.copy()
        clipped[11, 0:150, 40:280] = (230, 232, 238)
        mp4_clip = self.tmp / "clip11.mp4"
        _encode_test_mp4(self.ffmpeg, clipped, np.zeros(16000), mp4_clip)
        st_clip, msg_clip, ev_clip, f_clip, _ = qa._audit_frame_edge_clearance(decl, self.ffmpeg, mp4_clip, 320, 180, 60, self.loc_dir, False)
        self.assertEqual(st_clip, "FAIL", msg_clip)
        self.assertEqual(f_clip, [11])

        # Variant 3: target vanishes on f8 -> FAIL on f8
        missing = base.copy()
        missing[8, :, :] = (12, 14, 18)
        mp4_miss = self.tmp / "miss8.mp4"
        _encode_test_mp4(self.ffmpeg, missing, np.zeros(16000), mp4_miss)
        st_miss, msg_miss, _, f_miss, _ = qa._audit_frame_edge_clearance(decl, self.ffmpeg, mp4_miss, 320, 180, 60, self.loc_dir, False)
        self.assertEqual(st_miss, "FAIL", msg_miss)
        self.assertEqual(f_miss, [8])


class EngineHelpersAndPlanValidationTests(unittest.TestCase):
    def test_airflow_no_pure_sine_and_fade_in(self) -> None:
        sr = 48000
        sig = mix_audio.synth_rotor_airflow(sr, 1.0, np.random.default_rng(7), high_gear=True, initial_level=0.35, fade_in_sec=0.06)
        self.assertLess(abs(float(sig[0])), 1e-6)
        spec = np.abs(np.fft.rfft(sig * np.hanning(len(sig))))
        # Pure single-bin sine dominates >25% of total spectral energy; natural turbulence stays distributed
        max_bin_ratio = float(np.max(spec ** 2) / max(float(np.sum(spec ** 2)), 1e-12))
        self.assertLess(max_bin_ratio, 0.08)

    def test_plan_rejects_invalid_v360_declarations(self) -> None:
        with tempfile.TemporaryDirectory(prefix="apf_v360_plan_") as td:
            p = Path(td)
            src_dir = p / "frames"
            src_dir.mkdir()
            for i in range(1, 7):
                Image.new("RGB", (1920, 1080), (20, 20, 20)).save(src_dir / f"frame_{i:04d}.png")
            base_film = {
                "schema_version": "3.1",
                "project_id": "v360_decl_test",
                "fps": 60,
                "resolution": [1920, 1080],
                "audio_sample_rate": 48000,
                "shots": [{
                    "id": "s1",
                    "kind": "native_capture",
                    "duration_frames": 6,
                    "source_sequence_dir": "frames",
                    "source_pattern": "frame_%04d.png",
                }],
                "qa_declarations": {
                    "frame_edge_clearance_checks": [{
                        "label": "bad_range",
                        "start_frame": 4,
                        "end_frame": 2,
                    }]
                },
            }
            film_p = p / "film.json"
            film_p.write_text(json.dumps(base_film), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "frame_edge_clearance_checks"):
                plan_mod.compile_plan(film_p, p / "out")

            base_film["qa_declarations"] = {
                "state_continuity_checks": [{"label": "bad_type", "transition_type": "magic"}]
            }
            film_p.write_text(json.dumps(base_film), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "transition_type"):
                plan_mod.compile_plan(film_p, p / "out2")

            base_film["qa_declarations"] = {
                "audio_cue_match_checks": [{"label": "bad_win", "search_start_sec": 2.0, "search_end_sec": 1.0}]
            }
            film_p.write_text(json.dumps(base_film), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "search_end_sec"):
                plan_mod.compile_plan(film_p, p / "out3")

            base_film["qa_declarations"] = {
                "frame_edge_clearance_checks": [{"label": "ok_range", "start_frame": 0, "end_frame": 6}],
                "audio_cue_match_checks": [{"label": "ok_cue", "cue_kind": "mechanical_switch_click", "search_start_sec": 0.0, "search_end_sec": 0.1}],
            }
            film_p.write_text(json.dumps(base_film), encoding="utf-8")
            compiled = plan_mod.compile_plan(film_p, p / "out_ok")
            self.assertEqual(len(compiled["qa_declarations"]["frame_edge_clearance_checks"]), 1)


if __name__ == "__main__":
    unittest.main()
