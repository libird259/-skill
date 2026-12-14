"""Positive and negative regression tests for apple-product-film v3.6.0 QA gates, cache upgrade, and packaging guards."""
from __future__ import annotations

from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
import zipfile

import numpy as np
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import detect_toolchain  # noqa: E402
import film as film_mod  # noqa: E402
import mix_audio  # noqa: E402
import plan as plan_mod  # noqa: E402
import verify_master_mp4 as qa  # noqa: E402
import verify_release_assets as release_guard  # noqa: E402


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
        if "4" in text:
            drw.rectangle([28, 20, 38, 56], fill=fg)
            drw.rectangle([28, 48, 72, 58], fill=fg)
            drw.rectangle([60, 18, 70, 78], fill=fg)
        if "8" in text:
            drw.rectangle([28, 18, 70, 78], outline=fg, width=10)
            drw.rectangle([28, 44, 70, 52], fill=fg)
        drw.rectangle([86, 20, 134, 76], outline=fg, width=9)
    return np.asarray(im, dtype=np.uint8)


class StateContinuityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="apf_v360_state_"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.ffmpeg = _ffmpeg_bin()
        self.loc_dir = self.tmp / "loc"

        frames = np.zeros((6, 180, 320, 3), dtype=np.uint8)
        frames[0, 42:138, 80:240] = _draw_digit_patch("40", invert=False)
        frames[1] = 220
        frames[1, 42:138, 80:240] = _draw_digit_patch("40", invert=True)
        frames[2, 42:138, 80:240] = _draw_digit_patch("80", invert=False)
        frames[3, 42:138, 80:240] = _draw_digit_patch("40", glare=True)
        self.mp4 = self.tmp / "state_test.mp4"
        _encode_test_mp4(self.ffmpeg, frames, np.zeros(4800, dtype=np.float64), self.mp4)

        Image.fromarray(_draw_digit_patch("40", invert=False)).save(self.tmp / "tmpl_40.png")
        Image.fromarray(_draw_digit_patch("40", invert=True)).save(self.tmp / "tmpl_40_ui.png")
        Image.fromarray(_draw_digit_patch("80", invert=False)).save(self.tmp / "tmpl_80.png")
        Image.fromarray(_draw_digit_patch("40", glare=True)).save(self.tmp / "tmpl_glare.png")

    def _ev(self, name: str, data: dict) -> str:
        p = self.tmp / name
        p.write_text(json.dumps(data), encoding="utf-8")
        return str(p)

    def test_valid_continuous_reset_causal_and_cross_surface_match(self) -> None:
        ev_g2_a = self._ev("a_g2.json", {"observed_state": {"gear": 2}, "event_sec": 0.02})
        ev_g2_b = self._ev("b_g2.json", {"observed_state": {"gear": 2}, "event_sec": 0.05})
        ev_g1 = self._ev("g1.json", {"observed_state": {"gear": 1}, "event_sec": 0.01})
        ev_g3 = self._ev("g3.json", {"observed_state": {"gear": 3}, "event_sec": 0.08})

        st, summary, ev, _, _ = qa._audit_state_continuity(
            [
                {"label": "continuous_ok", "transition_type": "continuous", "state_key": "gear", "from_evidence_path": ev_g2_a, "to_evidence_path": ev_g2_b, "expected_from_value": 2, "expected_to_value": 2},
                {"label": "reset_ok", "transition_type": "reset", "state_key": "gear", "from_evidence_path": ev_g2_a, "to_evidence_path": ev_g1, "expected_to_value": 1},
                {"label": "causal_ok", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": ev_g2_a, "to_evidence_path": ev_g3, "expected_to_value": 3, "min_latency_sec": 0.05},
                {
                    "label": "match_high_mad", "transition_type": "match", "state_key": "gear",
                    "from_evidence_path": ev_g2_a, "to_evidence_path": ev_g2_b, "from_frame": 0, "to_frame": 1,
                    "visual_content_check": {
                        "frame": 1, "roi": [80, 42, 160, 96],
                        "expected_template_path": str(self.tmp / "tmpl_40_ui.png"),
                        "wrong_template_paths": [str(self.tmp / "tmpl_80.png"), str(self.tmp / "tmpl_glare.png")],
                    },
                },
            ],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st, "PASS", summary)
        self.assertGreater(ev["checks"][3]["pixel_mad"], 100.0)

    def test_unexplained_jump_fails(self) -> None:
        ev_a = self._ev("a.json", {"observed_state": {"gear": 2}, "event_sec": 1.0})
        ev_b = self._ev("b.json", {"observed_state": {"gear": 1}, "event_sec": 1.5})
        st, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "jump", "transition_type": "continuous", "state_key": "gear", "from_evidence_path": ev_a, "to_evidence_path": ev_b}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st, "FAIL")

    def test_multi_record_log_supports_two_distinct_records_and_rejects_same_record(self) -> None:
        log_p = self._ev("capture_log.json", {
            "records": [
                {"record_id": "t0", "observed_state": {"gear": 2}, "event_sec": 0.50},
                {"record_id": "t1", "observed_state": {"gear": 2}, "event_sec": 0.70},
            ]
        })
        st_ok, msg_ok, _, _, _ = qa._audit_state_continuity(
            [{"label": "two_records", "state_key": "gear", "from_evidence_path": log_p, "to_evidence_path": log_p, "from_record_index": 0, "to_record_index": 1}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_ok, "PASS", msg_ok)

        st_same, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "same_record", "state_key": "gear", "from_evidence_path": log_p, "to_evidence_path": log_p, "from_record_index": 0, "to_record_index": 0}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_same, "FAIL")

    def test_rejects_preset_config_and_same_file_self_comparison(self) -> None:
        cfg_p = self._ev("film.json", {"schema_version": "3.1", "qa_declarations": {"theme": "dark"}, "shots": []})
        obs_p = self._ev("obs_a.json", {"observed_state": {"gear": 2}, "event_sec": 0.1})

        st_preset, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "preset", "state_key": "theme", "from_evidence_path": cfg_p, "to_evidence_path": cfg_p, "from_evidence_field": "qa_declarations.theme", "to_evidence_field": "qa_declarations.theme"}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_preset, "FAIL")

        st_self, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "self_file", "state_key": "gear", "from_evidence_path": obs_p, "to_evidence_path": obs_p}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_self, "FAIL")

    def test_null_pair_and_missing_side_return_missing_evidence(self) -> None:
        ev_n1 = self._ev("n1.json", {"observed_state": {"gear": None}, "event_sec": 0.03})
        ev_n2 = self._ev("n2.json", {"observed_state": {"gear": None}, "event_sec": 0.04})
        st_null, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "null_pair", "state_key": "gear", "from_evidence_path": ev_n1, "to_evidence_path": ev_n2}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_null, "MISSING_EVIDENCE")

        ev_ok = self._ev("ok.json", {"observed_state": {"gear": 2}, "event_sec": 0.05})
        st_miss, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "missing_to", "state_key": "gear", "from_evidence_path": ev_ok, "to_evidence_path": str(self.tmp / "absent.json"), "expected_from_value": 2, "expected_to_value": 2}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_miss, "MISSING_EVIDENCE")

    def test_causal_response_ignores_plan_input_sec_override(self) -> None:
        ev_in = self._ev("in.json", {"observed_state": {"gear": 2}, "event_sec": 0.07})
        ev_early = self._ev("early.json", {"observed_state": {"gear": 3}, "event_sec": 0.04})
        st, _, ev, _, _ = qa._audit_state_continuity(
            [{"label": "override_blocked", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": ev_in, "to_evidence_path": ev_early, "input_sec": 0.01}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st, "FAIL")
        self.assertAlmostEqual(ev["checks"][0]["latency_sec"], -0.03, places=4)

    def test_missing_wrong_template_returns_missing_evidence_and_wrong_or_glare_fails(self) -> None:
        ev_a = self._ev("va.json", {"observed_state": {"gear": 2}, "event_sec": 0.1})
        ev_b = self._ev("vb.json", {"observed_state": {"gear": 2}, "event_sec": 0.2})

        st_miss, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "miss_wrong_tmpl", "state_key": "gear", "from_evidence_path": ev_a, "to_evidence_path": ev_b, "visual_content_check": {"frame": 0, "roi": [80, 42, 160, 96], "expected_template_path": str(self.tmp / "tmpl_40.png"), "wrong_template_paths": [str(self.tmp / "absent_wrong.png")]}}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_miss, "MISSING_EVIDENCE")

        st_wrong, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "wrong_digit", "state_key": "gear", "from_evidence_path": ev_a, "to_evidence_path": ev_b, "visual_content_check": {"frame": 2, "roi": [80, 42, 160, 96], "expected_template_path": str(self.tmp / "tmpl_40.png"), "wrong_template_paths": [str(self.tmp / "tmpl_80.png")]}}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_wrong, "FAIL")

        st_glare, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "glare_washout", "state_key": "gear", "from_evidence_path": ev_a, "to_evidence_path": ev_b, "visual_content_check": {"frame": 3, "roi": [80, 42, 160, 96], "expected_template_path": str(self.tmp / "tmpl_40.png"), "wrong_template_paths": [str(self.tmp / "tmpl_glare.png")]}}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_glare, "FAIL")

    def test_real_render_telemetry_via_public_cli_and_edit_frame_map(self) -> None:
        # Build a tiny real 8-frame native_capture project trimmed from 12 source frames [2, 10)
        # using cycles_studio_template-style .meta.json files (shot_id, blender_frame, local_frame, observed_state)
        proj = self.tmp / "proj_cli"
        out = self.tmp / "out_cli"
        frames_dir = proj / "frames"
        meta_dir = proj / "telemetry"
        frames_dir.mkdir(parents=True)
        meta_dir.mkdir(parents=True)

        # Create simple moving gradient frames + wav audio
        for i in range(1, 13):
            arr = np.full((180, 320, 3), min(240, 20 + i * 16), dtype=np.uint8)
            Image.fromarray(arr).save(frames_dir / f"frame_{i:04d}.png")
        sr = 48000
        dur_sec = 8 / 60.0
        n_aud = round(dur_sec * sr)
        t = np.arange(n_aud, dtype=np.float64) / sr
        wav_p = proj / "audio.wav"
        tone = np.sin(2.0 * np.pi * 220.0 * t) * np.sin(np.pi * np.clip(t / dur_sec, 0.0, 1.0)) * 0.25
        with wave.open(str(wav_p), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(np.round(np.column_stack([tone, tone]) * 32767.0).astype("<i2").tobytes())

        # Cycles meta JSON format (matches cycles_studio_template.py output schema)
        for bf in range(1, 13):
            (meta_dir / f"frame_{bf:04d}.meta.json").write_text(
                json.dumps({
                    "shot_id": "hero_shot",
                    "blender_frame": bf,
                    "local_frame": bf - 1,
                    "observed_state": {"dev": {"gear": 2 if bf <= 5 else 3}},
                }),
                encoding="utf-8",
            )

        film_doc = {
            "schema_version": "3.1",
            "project_id": "telemetry_cli_test",
            "track": "software",
            "fps": 60,
            "resolution": [320, 180],
            "audio_sample_rate": 48000,
            "shots": [{
                "id": "hero_shot",
                "kind": "native_capture",
                "duration_frames": 12,
                "source_sequence_dir": "frames",
                "source_pattern": "frame_%04d.png",
            }],
            "edit": {
                "master_id": "tel_master",
                "clips": [{
                    "clip_id": "main_clip",
                    "source_kind": "shot",
                    "source_id": "hero_shot",
                    "src_start_frame": 2,
                    "src_end_frame": 10,
                }],
                "audio": {"mode": "passthrough", "source_path": "audio.wav", "foley_cues": []},
            },
            "qa_declarations": {
                "state_continuity_checks": [{
                    "label": "render_telemetry_causal",
                    "transition_type": "causal_response",
                    "from_evidence_path": "telemetry/frame_0004.meta.json",
                    "to_evidence_path": "telemetry/frame_0008.meta.json",
                    "from_evidence_field": "observed_state.dev.gear",
                    "to_evidence_field": "observed_state.dev.gear",
                    "expected_from_value": 2,
                    "expected_to_value": 3,
                }]
            },
        }
        film_p = proj / "film.json"
        film_p.write_text(json.dumps(film_doc, indent=2), encoding="utf-8")

        env = {**os.environ, "APF_DISABLE_BLENDER": "1"}
        for sub in ("plan", "capture", "build-edit", "qa"):
            cmd = [sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "film.py"), sub, "--project", str(film_p), "--out", str(out)]
            if sub == "qa":
                cmd.extend(["--label", "pos_tel", "--no-fail-exit"] if False else ["--label", "pos_tel"])
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env)
            if sub != "qa":
                self.assertEqual(proc.returncode, 0, f"{sub} failed: {proc.stdout}\n{proc.stderr}")

        rep = json.loads((out / "qa" / "qa_report_pos_tel.json").read_text(encoding="utf-8"))
        sc_gate = next(g for g in rep["gates"] if g["gate_id"] == "state_continuity_audit")
        self.assertEqual(sc_gate["status"], "PASS", sc_gate)
        row0 = sc_gate["evidence"]["checks"][0]
        # local_frame 3 (bf=4) -> edit_frame 1; local_frame 7 (bf=8) -> edit_frame 5 (delta = 4f / 60fps = 0.06667s)
        self.assertEqual(row0["timeline_sources"]["from_edit_frame"], 1)
        self.assertEqual(row0["timeline_sources"]["to_edit_frame"], 5)
        self.assertAlmostEqual(row0["latency_sec"], round(4 / 60.0, 5), places=4)
        self.assertIn("provenance_note", row0)

        # Negative: local_frame=0 (bf=1) was trimmed out (src_start_frame=2) -> must report MISSING_EVIDENCE
        fm_doc = json.loads((out / "edit" / "edit_frame_map.json").read_text(encoding="utf-8"))
        st_trim, _, _, _, _ = qa._audit_state_continuity(
            [{
                "label": "trimmed_out",
                "transition_type": "causal_response",
                "from_evidence_path": str(meta_dir / "frame_0001.meta.json"),
                "to_evidence_path": str(meta_dir / "frame_0008.meta.json"),
                "from_evidence_field": "observed_state.dev.gear",
                "to_evidence_field": "observed_state.dev.gear",
            }],
            self.ffmpeg, out / "mp4" / "tel_master_master.mp4", 320, 180, 60, 8, self.loc_dir, False,
            frame_map_doc=fm_doc,
        )
        self.assertEqual(st_trim, "MISSING_EVIDENCE")

    def test_alias_selector_same_record_rejected_and_distinct_same_value_allowed(self) -> None:
        log_p = self._ev("events.json", {
            "records": [
                {"record_id": "first", "event_sec": 0.20, "observed_state": {"gear": 2}},
                {"record_id": "second", "event_sec": 0.40, "observed_state": {"gear": 2}},
                {"record_id": "third", "event_sec": 0.60, "observed_state": {"gear": 3}},
            ]
        })
        # Alias selector hitting exact same row 0 via index=0 and record_id='first' -> FAIL
        st_alias, _, ev_alias, _, _ = qa._audit_state_continuity(
            [{"label": "alias", "state_key": "gear", "from_evidence_path": log_p, "to_evidence_path": log_p, "from_record_index": 0, "to_record_id": "first"}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_alias, "FAIL")
        row_a = ev_alias["checks"][0]
        self.assertEqual(row_a["from_resolved_record"]["index"], 0)
        self.assertEqual(row_a["to_resolved_record"]["index"], 0)

        # Distinct records in same log with same semantic value (2 -> 2) via mixed selectors -> PASS
        st_log_pos, msg_log_pos, ev_log_pos, _, _ = qa._audit_state_continuity(
            [{"label": "distinct_log_same_val", "state_key": "gear", "from_evidence_path": log_p, "to_evidence_path": log_p, "from_record_index": 0, "to_record_id": "second"}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_log_pos, "PASS", msg_log_pos)
        self.assertEqual(ev_log_pos["checks"][0]["to_resolved_record"]["index"], 1)

        # Distinct single-record files with same semantic value (2 -> 2) -> PASS
        f_a = self._ev("f_a.json", {"record_id": "fa", "event_sec": 0.1, "observed_state": {"gear": 2}})
        f_b = self._ev("f_b.json", {"record_id": "fb", "event_sec": 0.2, "observed_state": {"gear": 2}})
        st_sep, msg_sep, _, _, _ = qa._audit_state_continuity(
            [{"label": "distinct_files_same_val", "state_key": "gear", "from_evidence_path": f_a, "to_evidence_path": f_b}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_sep, "PASS", msg_sep)

        # Distinct records with unexplained jump (2 -> 3) -> FAIL
        st_diff, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "jump", "state_key": "gear", "from_evidence_path": log_p, "to_evidence_path": log_p, "from_record_index": 0, "to_record_id": "third"}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_diff, "FAIL")

    def test_single_record_invalid_index_both_selectors_and_duplicate_id_rejected(self) -> None:
        single_p = self._ev("single.json", {"record_id": "only", "event_sec": 0.1, "observed_state": {"gear": 2}})
        st_idx, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "single_bad_idx", "state_key": "gear", "from_evidence_path": single_p, "to_evidence_path": single_p, "from_record_index": 0, "to_record_index": 1}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_idx, "FAIL")

        log_p = self._ev("cap.json", {"records": [{"record_id": "in", "observed_state": {"gear": 2}}, {"record_id": "out", "observed_state": {"gear": 2}}]})
        chk_both = {"label": "both_sel", "state_key": "gear", "from_evidence_path": log_p, "to_evidence_path": log_p, "from_record_index": 0, "to_record_index": 0, "from_record_id": "in", "to_record_id": "out"}
        self.assertTrue(plan_mod.validate_state_continuity_check(chk_both, 320, 180, 6))
        self.assertEqual(qa._audit_state_continuity([chk_both], self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False)[0], "FAIL")

        dup_p = self._ev("dup.json", {"records": [{"record_id": "A", "observed_state": {"gear": 2}}, {"record_id": "A", "observed_state": {"gear": 3}}]})
        ok_p = self._ev("other.json", {"record_id": "ok", "observed_state": {"gear": 2}})
        st_dup, _, _, _, _ = qa._audit_state_continuity(
            [{"label": "dup_id", "state_key": "gear", "from_evidence_path": ok_p, "to_evidence_path": dup_p, "to_record_id": "A"}],
            self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False,
        )
        self.assertEqual(st_dup, "FAIL")

    def test_negative_null_zero_latency_and_out_of_timeline(self) -> None:
        ev_in = self._ev("tin.json", {"observed_state": {"gear": 2}, "event_sec": 0.07})
        ev_early = self._ev("tearly.json", {"observed_state": {"gear": 3}, "event_sec": 0.04})
        ev_same = self._ev("tsame.json", {"observed_state": {"gear": 3}, "event_sec": 0.07})
        ev_micro = self._ev("tmicro.json", {"observed_state": {"gear": 3}, "event_sec": 0.07 - 1e-6})
        ev_far = self._ev("tfar.json", {"observed_state": {"gear": 3}, "event_sec": 20.0})

        # Negative min_latency_sec rejected in BOTH validation and QA
        bad_neg = {"label": "neg_lim", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": ev_in, "to_evidence_path": ev_early, "min_latency_sec": -0.05}
        self.assertTrue(plan_mod.validate_state_continuity_check(bad_neg, 320, 180, 6))
        self.assertEqual(qa._audit_state_continuity([bad_neg], self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False)[0], "FAIL")

        # Null min_latency_sec rejected cleanly without TypeError crash
        bad_null = {"label": "null_lim", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": ev_in, "to_evidence_path": ev_early, "min_latency_sec": None}
        self.assertTrue(plan_mod.validate_state_continuity_check(bad_null, 320, 180, 6))
        self.assertEqual(qa._audit_state_continuity([bad_null], self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False)[0], "FAIL")

        # Unrounded sub-microsecond negative delta still fails (never masked by display rounding)
        micro_chk = {"label": "micro_neg", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": ev_in, "to_evidence_path": ev_micro}
        self.assertEqual(qa._audit_state_continuity([micro_chk], self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False)[0], "FAIL")

        # Exact 0.0s latency passes under default min_latency_sec=0
        zero_chk = {"label": "zero_ok", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": ev_in, "to_evidence_path": ev_same}
        self.assertEqual(qa._audit_state_continuity([zero_chk], self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False)[0], "PASS")

        # Event outside 6-frame (0.10s) film timeline fails
        far_chk = {"label": "out_tl", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": ev_in, "to_evidence_path": ev_far}
        self.assertEqual(qa._audit_state_continuity([far_chk], self.ffmpeg, self.mp4, 320, 180, 60, 6, self.loc_dir, False)[0], "FAIL")

    def test_dissolve_outgoing_transition_mapping_and_occurrence_out_of_range(self) -> None:
        m174 = self._ev("m174.json", {"shot_id": "macro_press", "blender_frame": 174, "local_frame": 173, "observed_state": {"depth": 1.2}})
        m175 = self._ev("m175.json", {"shot_id": "macro_press", "blender_frame": 175, "local_frame": 174, "observed_state": {"depth": 1.2}})
        mb4 = self._ev("mb4.json", {"shot_id": "bento_gears", "blender_frame": 5, "local_frame": 4, "observed_state": {"gear": 2}})
        fm_doc = {
            "clips": [
                {"clip_id": "act1_macro_press", "source_id": "macro_press"},
                {"clip_id": "act2_bento_gears", "source_id": "bento_gears"},
            ],
            "frames": [
                {"edit_frame": 155, "clip_id": "act1_macro_press", "source_id": "macro_press", "source_local_frame": 173},
                {
                    "edit_frame": 156, "clip_id": "act2_bento_gears", "source_id": "bento_gears", "source_local_frame": 4,
                    "outgoing_clip_id": "act1_macro_press", "outgoing_source_local_frame": 174,
                },
            ],
        }
        chk_dissolve = {
            "label": "real_dissolve_outgoing",
            "transition_type": "causal_response",
            "state_key": "depth",
            "from_evidence_path": m174,
            "to_evidence_path": m175,
            "from_clip_id": "act1_macro_press",
            "to_clip_id": "act1_macro_press",
        }
        st_d, msg_d, ev_d, _, _ = qa._audit_state_continuity([chk_dissolve], self.ffmpeg, self.mp4, 320, 180, 60, 160, self.loc_dir, False, frame_map_doc=fm_doc)
        self.assertEqual(st_d, "PASS", msg_d)
        self.assertEqual(ev_d["checks"][0]["timeline_sources"]["from_edit_frame"], 155)
        self.assertEqual(ev_d["checks"][0]["timeline_sources"]["to_edit_frame"], 156)
        self.assertEqual(ev_d["checks"][0]["latency_frames"], 1)

        # Exact 1-frame dissolve latency (f155 -> f156) passes min_latency_sec=1/60 and fails 2/60
        st_d1, msg_d1, _, _, _ = qa._audit_state_continuity(
            [{**chk_dissolve, "min_latency_sec": 1 / 60}],
            self.ffmpeg, self.mp4, 320, 180, 60, 160, self.loc_dir, False, frame_map_doc=fm_doc,
        )
        self.assertEqual(st_d1, "PASS", msg_d1)
        st_d2, _, _, _, _ = qa._audit_state_continuity(
            [{**chk_dissolve, "min_latency_sec": 2 / 60}],
            self.ffmpeg, self.mp4, 320, 180, 60, 160, self.loc_dir, False, frame_map_doc=fm_doc,
        )
        self.assertEqual(st_d2, "FAIL")

        # Shared edit frame 156 also resolves incoming clip source cleanly
        st_in, msg_in, ev_in, _, _ = qa._audit_state_continuity(
            [{
                "label": "incoming_bento",
                "transition_type": "causal_response",
                "state_key": "depth",
                "from_evidence_path": m174,
                "to_evidence_path": mb4,
                "to_evidence_field": "gear",
                "expected_from_value": 1.2,
                "expected_to_value": 2,
                "from_clip_id": "act1_macro_press",
                "to_clip_id": "act2_bento_gears",
            }],
            self.ffmpeg, self.mp4, 320, 180, 60, 160, self.loc_dir, False, frame_map_doc=fm_doc,
        )
        self.assertEqual(st_in, "PASS", msg_in)
        self.assertEqual(ev_in["checks"][0]["timeline_sources"]["to_edit_frame"], 156)

        # Out-of-range occurrence index rejected even when 1 match exists
        chk_occ = {**chk_dissolve, "to_occurrence": 9}
        st_o, _, _, _, _ = qa._audit_state_continuity([chk_occ], self.ffmpeg, self.mp4, 320, 180, 60, 160, self.loc_dir, False, frame_map_doc=fm_doc)
        self.assertEqual(st_o, "FAIL")

    def test_frame_upper_bound_and_half_open_end_frame_preserved(self) -> None:
        total_f = 480
        fps = 60
        for fk in ("edit_frame", "frame"):
            rec_0 = self._ev(f"{fk}_0.json", {fk: 0, "observed_state": {"gear": 1}})
            rec_prev = self._ev(f"{fk}_prev.json", {fk: total_f - 2, "observed_state": {"gear": 2}})
            rec_last = self._ev(f"{fk}_last.json", {fk: total_f - 1, "observed_state": {"gear": 3}})
            rec_neg = self._ev(f"{fk}_neg.json", {fk: -1, "observed_state": {"gear": 1}})
            rec_n = self._ev(f"{fk}_n.json", {fk: total_f, "observed_state": {"gear": 3}})
            rec_np1 = self._ev(f"{fk}_np1.json", {fk: total_f + 1, "observed_state": {"gear": 3}})
            rec_float = self._ev(f"{fk}_flt.json", {fk: 12.5, "observed_state": {"gear": 2}})
            rec_bool = self._ev(f"{fk}_bool.json", {fk: True, "observed_state": {"gear": 2}})

            # Valid 0 -> 479 (0 <= fv < N)
            st_ok, msg_ok, ev_ok, _, _ = qa._audit_state_continuity(
                [{"label": f"{fk}_ok", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": rec_0, "to_evidence_path": rec_last}],
                self.ffmpeg, self.mp4, 320, 180, fps, total_f, self.loc_dir, False,
            )
            self.assertEqual(st_ok, "PASS", msg_ok)
            self.assertEqual(ev_ok["checks"][0]["latency_frames"], total_f - 1)

            # Invalid: -1, N, N+1, float, bool
            for bad_tag, bad_p, valid_other, is_from in (
                ("neg", rec_neg, rec_0, True),
                ("eq_n", rec_n, rec_prev, False),
                ("gt_n", rec_np1, rec_prev, False),
                ("flt", rec_float, rec_0, False),
                ("bool", rec_bool, rec_0, False),
            ):
                chk = {
                    "label": f"{fk}_{bad_tag}",
                    "transition_type": "causal_response",
                    "state_key": "gear",
                    "from_evidence_path": bad_p if is_from else valid_other,
                    "to_evidence_path": valid_other if is_from else bad_p,
                }
                st_b, _, _, _, _ = qa._audit_state_continuity([chk], self.ffmpeg, self.mp4, 320, 180, fps, total_f, self.loc_dir, False)
                self.assertEqual(st_b, "FAIL", f"{fk} {bad_tag} should FAIL")

        # Seconds endpoint N/fps allowed by seconds contract, N+1 rejected
        ev_s_start = self._ev("sec_prev.json", {"event_sec": (total_f - 1) / fps, "observed_state": {"gear": 2}})
        ev_s_end = self._ev("sec_end.json", {"event_sec": total_f / fps, "observed_state": {"gear": 3}})
        ev_s_past = self._ev("sec_past.json", {"event_sec": (total_f + 1) / fps, "observed_state": {"gear": 3}})
        self.assertEqual(
            qa._audit_state_continuity(
                [{"label": "sec_end_ok", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": ev_s_start, "to_evidence_path": ev_s_end}],
                self.ffmpeg, self.mp4, 320, 180, fps, total_f, self.loc_dir, False,
            )[0],
            "PASS",
        )
        self.assertEqual(
            qa._audit_state_continuity(
                [{"label": "sec_past_fail", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": ev_s_start, "to_evidence_path": ev_s_past}],
                self.ffmpeg, self.mp4, 320, 180, fps, total_f, self.loc_dir, False,
            )[0],
            "FAIL",
        )

        # Range declarations keep half-open end_frame=N valid
        edge_errs = plan_mod.validate_frame_edge_clearance_check(
            {"label": "half_open_end", "start_frame": 0, "end_frame": total_f, "mode": "luma_above"},
            1920, 1080, total_f,
        )
        self.assertEqual(edge_errs, [])

    def test_exact_positive_min_latency_precision_and_reversed_sub_microsecond(self) -> None:
        total_f = 480
        fps = 60
        for field in ("edit_frame", "frame", "event_sec"):
            log = self._ev(
                f"seq_{field}.json",
                {"records": [{field: (t if field != "event_sec" else t / fps), "observed_state": {"gear": 2 + (t % 2)}} for t in range(total_f)]},
            )
            for delta, min_lat in ((1, 1 / fps), (3, 0.05)):
                items = [
                    {
                        "label": f"{field}_d{delta}_{t}",
                        "transition_type": "causal_response",
                        "state_key": "gear",
                        "from_evidence_path": log,
                        "to_evidence_path": log,
                        "from_record_index": t,
                        "to_record_index": t + delta,
                        "min_latency_sec": min_lat,
                    }
                    for t in range(total_f - delta)
                ]
                st, msg, ev, _, _ = qa._audit_state_continuity(items, self.ffmpeg, self.mp4, 320, 180, fps, total_f, self.loc_dir, False)
                self.assertEqual(st, "PASS", f"{field} delta={delta}: {msg}")
                if field == "event_sec":
                    self.assertNotIn("latency_frames", ev["checks"][0])
                    self.assertIsNone(ev["checks"][0]["timeline_sources"]["delta_edit_frames"])
                else:
                    self.assertEqual(ev["checks"][0]["latency_frames"], delta)
                    self.assertEqual(ev["checks"][0]["timeline_sources"]["delta_edit_frames"], delta)

        # Precision edges on raw seconds: dt+1us fails, dt-1us passes, reversed by 1e-12s fails even under min=0, equal passes 0 and fails >0
        s_a = self._ev("s_a.json", {"event_sec": 0.07, "observed_state": {"gear": 1}})
        s_b = self._ev("s_b.json", {"event_sec": 0.07 + 1 / 60, "observed_state": {"gear": 2}})
        s_eq = self._ev("s_eq.json", {"event_sec": 0.07, "observed_state": {"gear": 2}})
        s_rev = self._ev("s_rev.json", {"event_sec": 0.07 - 1e-12, "observed_state": {"gear": 2}})

        dt = (0.07 + 1 / 60) - 0.07
        self.assertEqual(
            qa._audit_state_continuity(
                [{"label": "short_1us", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": s_a, "to_evidence_path": s_b, "min_latency_sec": dt + 1e-6}],
                self.ffmpeg, self.mp4, 320, 180, fps, total_f, self.loc_dir, False,
            )[0],
            "FAIL",
        )
        self.assertEqual(
            qa._audit_state_continuity(
                [{"label": "above_1us", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": s_a, "to_evidence_path": s_b, "min_latency_sec": dt - 1e-6}],
                self.ffmpeg, self.mp4, 320, 180, fps, total_f, self.loc_dir, False,
            )[0],
            "PASS",
        )
        self.assertEqual(
            qa._audit_state_continuity(
                [{"label": "rev_1ps", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": s_a, "to_evidence_path": s_rev, "min_latency_sec": 0}],
                self.ffmpeg, self.mp4, 320, 180, fps, total_f, self.loc_dir, False,
            )[0],
            "FAIL",
        )
        self.assertEqual(
            qa._audit_state_continuity(
                [{"label": "eq_zero", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": s_a, "to_evidence_path": s_eq, "min_latency_sec": 0}],
                self.ffmpeg, self.mp4, 320, 180, fps, total_f, self.loc_dir, False,
            )[0],
            "PASS",
        )
        self.assertEqual(
            qa._audit_state_continuity(
                [{"label": "eq_pos", "transition_type": "causal_response", "state_key": "gear", "from_evidence_path": s_a, "to_evidence_path": s_eq, "min_latency_sec": 1e-6}],
                self.ffmpeg, self.mp4, 320, 180, fps, total_f, self.loc_dir, False,
            )[0],
            "FAIL",
        )


class AudioCueMatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="apf_v360_aud_"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.ffmpeg = _ffmpeg_bin()
        self.sr = 48000

    def _encode_audio(self, mono: np.ndarray, name: str) -> np.ndarray:
        wav = self.tmp / f"{name}.wav"
        mp = self.tmp / f"{name}.mp4"
        with wave.open(str(wav), "wb") as wf:
            wf.setparams((1, 2, self.sr, 0, "NONE", "not compressed"))
            pk = max(float(np.max(np.abs(mono))), 1e-9)
            wf.writeframes((mono * (22000.0 / pk if pk > 0.01 else 22000.0)).astype("<i2").tobytes())
        subprocess.run([self.ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:s=160x90:r=60:d=1", "-i", str(wav), "-c:v", "libx264", "-c:a", "aac", "-b:a", "192k", str(mp)], check=True)
        return qa.decode_audio_stereo(self.ffmpeg, mp, sr=self.sr).mean(axis=1)

    def test_single_tap_vs_50ms_and_100ms_double_taps_decoded_aac(self) -> None:
        cfg = {"label": "glass_tap", "cue_kind": "capacitive_glass_tap", "seed": 2026, "search_start_sec": 0.1, "search_end_sec": 0.6, "expected_sec": 0.2, "tol_sec": 0.055, "min_peak_separation_sec": 0.035}
        tmpl, err = qa._load_audio_cue_template(cfg, self.sr)
        self.assertIsNone(err)
        assert tmpl is not None

        # Single tap -> PASS
        m1 = np.zeros(self.sr)
        m1[round(0.2 * self.sr) : round(0.2 * self.sr) + len(tmpl)] = tmpl
        st1, msg1, _, _ = qa._audit_audio_cue_match([cfg], self._encode_audio(m1, "one"), self.sr)
        self.assertEqual(st1, "PASS", msg1)

        # Two taps separated by 50 ms (< 60 ms template length!) -> REVIEW (never fooled by template length!)
        m50 = np.zeros(self.sr)
        for t0 in (0.20, 0.25):
            m50[round(t0 * self.sr) : round(t0 * self.sr) + len(tmpl)] += tmpl
        st50, msg50, ev50, _ = qa._audit_audio_cue_match([cfg], self._encode_audio(m50, "two_50ms"), self.sr)
        self.assertEqual(st50, "REVIEW", msg50)
        self.assertLess(ev50["cues"][0]["uniqueness_ratio"], 1.35)

        # Two taps separated by 100 ms -> REVIEW
        m100 = np.zeros(self.sr)
        for t0 in (0.20, 0.30):
            m100[round(t0 * self.sr) : round(t0 * self.sr) + len(tmpl)] += tmpl
        st100, msg100, _, _ = qa._audit_audio_cue_match([cfg], self._encode_audio(m100, "two_100ms"), self.sr)
        self.assertEqual(st100, "REVIEW", msg100)

    def test_silence_steady_wind_and_independent_shifted_ab(self) -> None:
        click = mix_audio.synth_mechanical_switch_click(self.sr, np.random.default_rng(2026))
        rng = np.random.default_rng(77)
        dur = 2 * self.sr
        chk = [{"label": "press", "cue_kind": "mechanical_switch_click", "seed": 2026, "search_start_sec": 0.4, "search_end_sec": 1.6, "expected_sec": 0.80, "tol_sec": 0.04}]

        # Silence -> FAIL
        st_sil, _, _, _ = qa._audit_audio_cue_match(chk, np.zeros(dur), self.sr)
        self.assertEqual(st_sil, "FAIL")

        # Continuous wind -> FAIL
        wind = mix_audio.synth_rotor_airflow(self.sr, 2.0, rng, high_gear=True) * 0.35
        st_wind, _, _, _ = qa._audit_audio_cue_match(chk, wind, self.sr)
        self.assertEqual(st_wind, "FAIL")

        # Variant A aligned -> PASS; Variant B shifted 250ms -> FAIL independently
        a_sig = np.zeros(dur)
        a_sig[int(round(0.80 * self.sr)) : int(round(0.80 * self.sr)) + len(click)] = 0.5 * click
        b_sig = np.zeros(dur)
        b_sig[int(round(1.05 * self.sr)) : int(round(1.05 * self.sr)) + len(click)] = 0.5 * click
        self.assertEqual(qa._audit_audio_cue_match(chk, a_sig, self.sr)[0], "PASS")
        self.assertEqual(qa._audit_audio_cue_match(chk, b_sig, self.sr)[0], "FAIL")

    def test_null_search_end_sec_rejected_and_qa_no_crash(self) -> None:
        for null_key in ("search_end_sec", "tol_sec", "min_ncc", "min_peak_separation_sec", "min_signal_rms", "min_uniqueness_ratio"):
            bad = {"label": f"null_{null_key}", "cue_kind": "capacitive_glass_tap", null_key: None}
            errs = plan_mod.validate_audio_cue_match_check(bad)
            self.assertTrue(errs, f"expected plan validation rejection for {null_key}=None")
            st, _, ev, _ = qa._audit_audio_cue_match([bad], np.zeros(self.sr), self.sr)
            self.assertEqual(st, "FAIL")
            self.assertEqual(ev["cues"][0]["status"], "FAIL")


class FrameEdgeClearanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="apf_v360_edge_"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.ffmpeg = _ffmpeg_bin()
        self.loc_dir = self.tmp / "loc"

    def test_single_frame_clip_missing_target_and_undeclared_macro(self) -> None:
        base = np.full((20, 180, 320, 3), (12, 14, 18), dtype=np.uint8)
        for fi in range(5):
            base[fi, 0:150, 40:280] = (230, 232, 238)
        for fi in range(5, 20):
            base[fi, 30:150, 40:280] = (230, 232, 238)

        mp4_clean = self.tmp / "clean.mp4"
        _encode_test_mp4(self.ffmpeg, base, np.zeros(16000), mp4_clean)
        decl = [{"label": "full_reveal", "start_frame": 5, "end_frame": 20, "mode": "luma_above", "threshold": 120.0, "min_top_px": 24, "min_bottom_px": 24, "min_left_px": 30, "min_right_px": 30}]
        st_clean, msg_clean, ev_clean, _, _ = qa._audit_frame_edge_clearance(decl, self.ffmpeg, mp4_clean, 320, 180, 60, self.loc_dir, True, total_frames=20)
        self.assertEqual(st_clean, "PASS", msg_clean)
        self.assertEqual(ev_clean["windows"][0]["frames_scanned"], 15)

        clipped = base.copy()
        clipped[11, 0:150, 40:280] = (230, 232, 238)
        mp4_clip = self.tmp / "clip11.mp4"
        _encode_test_mp4(self.ffmpeg, clipped, np.zeros(16000), mp4_clip)
        st_clip, msg_clip, _, f_clip, _ = qa._audit_frame_edge_clearance(decl, self.ffmpeg, mp4_clip, 320, 180, 60, self.loc_dir, False, total_frames=20)
        self.assertEqual(st_clip, "FAIL", msg_clip)
        self.assertEqual(f_clip, [11])

        missing = base.copy()
        missing[8, :, :] = (12, 14, 18)
        mp4_miss = self.tmp / "miss8.mp4"
        _encode_test_mp4(self.ffmpeg, missing, np.zeros(16000), mp4_miss)
        st_miss, msg_miss, _, f_miss, _ = qa._audit_frame_edge_clearance(decl, self.ffmpeg, mp4_miss, 320, 180, 60, self.loc_dir, False, total_frames=20)
        self.assertEqual(st_miss, "FAIL", msg_miss)
        self.assertEqual(f_miss, [8])

    def test_matte_dir_dimension_mismatch_rejected_by_default_and_stretch_opt_in(self) -> None:
        # 320x180 single-frame clip with white block touching exact right edge (right=0px)
        frame = np.zeros((1, 180, 320, 3), dtype=np.uint8)
        frame[0, 45:135, 240:320] = 255
        mp4 = self.tmp / "touch_right.mp4"
        _encode_test_mp4(self.ffmpeg, frame, np.zeros(800), mp4)

        def save_mask(w: int, h: int, name: str, cut: int = 0) -> None:
            a = np.zeros((h, w), dtype=np.uint8)
            a[h // 4 : 3 * h // 4, 3 * w // 4 : w - cut] = 255
            Image.fromarray(a).save(self.tmp / name)

        save_mask(320, 180, "full.png", 0)
        save_mask(160, 90, "half.png", 0)
        save_mask(320, 180, "safe.png", 32)

        # Full matching mask detects right=0px -> FAIL
        st_f, _, ev_f, _, _ = qa._audit_frame_edge_clearance(
            [{"label": "full", "start_frame": 0, "end_frame": 1, "mode": "matte_dir", "matte_dir": str(self.tmp), "matte_pattern": "full.png", "min_right_px": 20}],
            self.ffmpeg, mp4, 320, 180, 60, self.loc_dir, False, total_frames=1,
        )
        self.assertEqual(st_f, "FAIL")
        self.assertEqual(ev_f["windows"][0]["min_clearances_px"]["right"], 0)

        # Half-size mask under default 'exact' MUST FAIL with dimension mismatch (NEVER falsely report right=160 PASS!)
        st_h, msg_h, _, _, _ = qa._audit_frame_edge_clearance(
            [{"label": "half_exact", "start_frame": 0, "end_frame": 1, "mode": "matte_dir", "matte_dir": str(self.tmp), "matte_pattern": "half.png", "min_right_px": 20}],
            self.ffmpeg, mp4, 320, 180, 60, self.loc_dir, False, total_frames=1,
        )
        self.assertEqual(st_h, "FAIL")
        self.assertIn("dimensions", msg_h)

        # Explicit matte_scale_mode="stretch" scales to 320x180 and also detects right=0px FAIL
        st_hs, _, ev_hs, _, _ = qa._audit_frame_edge_clearance(
            [{"label": "half_stretch", "start_frame": 0, "end_frame": 1, "mode": "matte_dir", "matte_dir": str(self.tmp), "matte_pattern": "half.png", "matte_scale_mode": "stretch", "min_right_px": 20}],
            self.ffmpeg, mp4, 320, 180, 60, self.loc_dir, False, total_frames=1,
        )
        self.assertEqual(st_hs, "FAIL")
        self.assertEqual(ev_hs["windows"][0]["min_clearances_px"]["right"], 0)

        # Safe mask -> PASS
        st_s, _, ev_s, _, _ = qa._audit_frame_edge_clearance(
            [{"label": "safe", "start_frame": 0, "end_frame": 1, "mode": "matte_dir", "matte_dir": str(self.tmp), "matte_pattern": "safe.png", "min_right_px": 20}],
            self.ffmpeg, mp4, 320, 180, 60, self.loc_dir, False, total_frames=1,
        )
        self.assertEqual(st_s, "PASS")
        self.assertEqual(ev_s["windows"][0]["min_clearances_px"]["right"], 32)

    def test_shared_search_roi_and_exclude_boxes_with_missing_rgb_no_crash(self) -> None:
        # Frame has distraction border bar in top [0..20] inside exclude_boxes, main block safely [40..140, 50..270]
        frame = np.zeros((1, 180, 320, 3), dtype=np.uint8)
        frame[0, 0:15, 0:320] = 255
        frame[0, 40:140, 50:270] = 255
        mp4 = self.tmp / "excl.mp4"
        _encode_test_mp4(self.ffmpeg, frame, np.zeros(800), mp4)
        Image.fromarray(np.where(frame[0, :, :, 0] > 128, 255, 0).astype(np.uint8)).save(self.tmp / "excl.png")

        for mode_cfg in (
            {"mode": "luma_above", "threshold": 128},
            {"mode": "matte_dir", "matte_dir": str(self.tmp), "matte_pattern": "excl.png"},
        ):
            chk = {**mode_cfg, "label": "shared_excl", "start_frame": 0, "end_frame": 1, "min_top_px": 30, "exclude_boxes": [[0, 0, 320, 20]]}
            st, msg, _, _, _ = qa._audit_frame_edge_clearance([chk], self.ffmpeg, mp4, 320, 180, 60, self.loc_dir, False, total_frames=1)
            self.assertEqual(st, "PASS", msg)

        # Missing target_rgb must fail validation cleanly without unhandled KeyError crash
        bad = {"label": "no_rgb", "mode": "target_rgb", "start_frame": 0, "end_frame": 1, "min_left_px": 2}
        self.assertTrue(plan_mod.validate_frame_edge_clearance_check(bad, 320, 180, 1))
        st_b, _, ev_b, _, _ = qa._audit_frame_edge_clearance([bad], self.ffmpeg, mp4, 320, 180, 60, self.loc_dir, False, total_frames=1)
        self.assertEqual(st_b, "FAIL")
        self.assertFalse(ev_b["windows"][0]["passed"])


class EngineHelpersAndPackagingTests(unittest.TestCase):
    def test_airflow_no_pure_sine_and_fade_in(self) -> None:
        sr = 48000
        sig = mix_audio.synth_rotor_airflow(sr, 1.0, np.random.default_rng(7), high_gear=True, initial_level=0.35, fade_in_sec=0.06)
        self.assertLess(abs(float(sig[0])), 1e-6)
        spec = np.abs(np.fft.rfft(sig * np.hanning(len(sig))))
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
                "shots": [{"id": "s1", "kind": "native_capture", "duration_frames": 6, "source_sequence_dir": "frames", "source_pattern": "frame_%04d.png"}],
                "qa_declarations": {"frame_edge_clearance_checks": [{"label": "bad_range", "start_frame": 4, "end_frame": 2}]},
            }
            film_p = p / "film.json"
            for qa_decl, err_pat in (
                ({"frame_edge_clearance_checks": [{"label": "bad_range", "start_frame": 4, "end_frame": 2}]}, "frame_edge_clearance_checks"),
                ({"frame_edge_clearance_checks": [{"mode": "target_rgb", "start_frame": 0, "end_frame": 2}]}, "target_rgb"),
                ({"state_continuity_checks": [{"label": "bad_type", "transition_type": "magic", "from_evidence_path": "a.json", "to_evidence_path": "b.json"}]}, "transition_type"),
                ({"state_continuity_checks": [{"label": "preset", "from_evidence_path": "film.json", "to_evidence_path": "b.json"}]}, "film.json"),
                ({"audio_cue_match_checks": [{"label": "bad_win", "cue_kind": "mechanical_switch_click", "search_start_sec": 2.0, "search_end_sec": 1.0}]}, "search_end_sec"),
                ({"audio_cue_match_checks": [{"label": "null_end", "cue_kind": "mechanical_switch_click", "search_start_sec": 0.0, "search_end_sec": None}]}, "search_end_sec"),
            ):
                base_film["qa_declarations"] = qa_decl
                film_p.write_text(json.dumps(base_film), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, err_pat):
                    plan_mod.compile_plan(film_p, p / "out")

    def test_legacy_render_cache_missing_observed_state_invalidated(self) -> None:
        with tempfile.TemporaryDirectory(prefix="apf_v360_cache_") as td:
            shot_dir = Path(td) / "macro_press__default"
            for sub, name in (("beauty", "beauty_0001.exr"), ("crypto", "crypto_0001.exr"), ("display", "display_0001.png")):
                fp = shot_dir / sub / name
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_bytes(b"\x00" * 2048)
            meta_p = shot_dir / "frames" / "frame_0001.meta.json"
            meta_p.parent.mkdir(parents=True, exist_ok=True)

            # Pre-v3.6.0 metadata without observed_state -> rejected by upgrade check
            meta_p.write_text(json.dumps({"cache_key": "k1", "blender_frame": 1}), encoding="utf-8")
            self.assertFalse(film_mod.frame_is_complete(shot_dir, 1, "k1"))
            self.assertTrue(film_mod.frame_is_complete(shot_dir, 1, "k1", require_observed_state=False))

            # v3.6.0 metadata with observed_state -> valid cache hit
            meta_p.write_text(json.dumps({"cache_key": "k1", "blender_frame": 1, "observed_state": {"fan": {"button_depth_mm": 0.0}}}), encoding="utf-8")
            self.assertTrue(film_mod.frame_is_complete(shot_dir, 1, "k1"))

    def test_verify_release_assets_rejects_pyc_in_zip(self) -> None:
        with tempfile.TemporaryDirectory(prefix="apf_v360_zip_") as td:
            rel_dir = Path(td) / "rel"
            rel_dir.mkdir()
            zp = rel_dir / "apple-product-film-v3.6.0.zip"
            allow = Path(td) / "allowlist.json"
            allow.write_text(json.dumps({
                "forbidden_sha256s": {},
                "approved_public_samples": {},
                "approved_zip_media_sha256_prefixes": {},
            }), encoding="utf-8")

            def write_zip(include_pyc: bool) -> None:
                with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("apple-product-film/package.json", json.dumps({"version": "3.6.0"}))
                    for d in ("SKILL.md", "README.md", "README.en.md"):
                        zf.writestr(f"apple-product-film/{d}", "# apple-product-film v3.6.0\n")
                    if include_pyc:
                        zf.writestr("apple-product-film/scripts/__pycache__/plan.cpython-314.pyc", b"pyc")
                zsha = hashlib.sha256(zp.read_bytes()).hexdigest()
                (rel_dir / "SHA256SUMS.txt").write_text(f"{zsha}  {zp.name}\n", encoding="utf-8")

            write_zip(True)
            ok_bad, errs_bad = release_guard.verify_release_dir(rel_dir, allow)
            self.assertFalse(ok_bad)
            self.assertTrue(any("FORBIDDEN BYTECODE/CACHE IN ZIP" in e for e in errs_bad), errs_bad)

            write_zip(False)
            ok_good, errs_good = release_guard.verify_release_dir(rel_dir, allow)
            self.assertTrue(ok_good, errs_good)


if __name__ == "__main__":
    unittest.main()
