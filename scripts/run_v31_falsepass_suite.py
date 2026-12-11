#!/usr/bin/env python3
"""v3.1 Extended Regression Suite (13 cases): False-Pass Traps, Intent-Aware Duration & Native Capture Smoke Test.

In full mode (default), ALL 13 `EXPECTED_CASE_IDS` must execute and match expected status; missing or skipped
cases exit non-zero so partial runs can never report false completeness. Pass `--allow-partial` only for
explicit smoke runs where Case 03 (`--wavetrim-build`) is intentionally omitted (explicitly logged as SKIPPED).
"""
from __future__ import annotations
from pathlib import Path
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import wave
import numpy as np
from PIL import Image, ImageDraw

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import detect_toolchain  # noqa: E402
import plan as plan_mod  # noqa: E402
import film as film_mod  # noqa: E402
import verify_master_mp4 as qa_mod  # noqa: E402


EXPECTED_CASE_IDS = (
    "01_bad_60fps_video_20hz_moving_phone",
    "02_good_60hz_playhead_plus_1hz_numeric",
    "03_bad_wavetrim_after_plus_3db",
    "04_good_c1_5_96s_continuous_reveal",
    "05_review_undeclared_long_shot",
    "06_good_native_capture_mp4_import",
    "07_bad_60fps_video_30hz_moving_phone",
    "08_bad_native_capture_fps_av_drift",
    "09_bad_4k_mislabeled_1080p_missing_bt709",
    "10_web_dependency_cache_invalidation",
    "11_curved_zoom_window_and_trajectory",
    "12_motion_contract_5_case_matrix",
    "13_creative_brief_4_approaches_and_stale_asset",
)


def _write_wav(path: Path, stereo: np.ndarray, sr: int = 48000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.round(np.clip(stereo, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def _synth_clean_bed_wav(path: Path, dur_sec: float, sr: int = 48000) -> None:
    n = int(round(dur_sec * sr))
    t = np.arange(n, dtype=np.float64) / sr
    # Gentle warm studio chord bed (-18 dBFS) with smooth 120ms cosine fade-in/out
    sig = (
        0.10 * np.sin(2 * math.pi * 261.63 * t)
        + 0.08 * np.sin(2 * math.pi * 329.63 * t)
        + 0.07 * np.sin(2 * math.pi * 392.00 * t)
    )
    fin = np.where(t < 0.12, 0.5 * (1 - np.cos(math.pi * np.clip(t / 0.12, 0, 1))), 1.0)
    fout = np.where(t >= dur_sec - 0.16, 0.5 * (1 + np.cos(math.pi * np.clip((t - (dur_sec - 0.16)) / 0.16, 0, 1))), 1.0)
    sig *= fin * fout
    _write_wav(path, np.column_stack([sig, sig]), sr)


def _build_minimal_project(proj_dir: Path, build_dir: Path, film_doc: dict, frames_fn, dur_frames: int) -> dict:
    proj_dir.mkdir(parents=True, exist_ok=True)
    seq_dir = proj_dir / "src_frames"
    if seq_dir.exists():
        shutil.rmtree(seq_dir)
    seq_dir.mkdir(parents=True, exist_ok=True)
    for f in range(dur_frames):
        im = frames_fn(f, dur_frames)
        im.save(seq_dir / f"frame_{f + 1:04d}.png")

    wav_p = proj_dir / "audio_bed.wav"
    _synth_clean_bed_wav(wav_p, dur_frames / 60.0)

    film_p = proj_dir / "film.json"
    film_p.write_text(json.dumps(film_doc, indent=2, ensure_ascii=False), encoding="utf-8")

    os.environ["APF_DISABLE_BLENDER"] = "1"
    p = plan_mod.compile_plan(film_p, build_dir)
    film_mod.run_capture(p, build_dir, None)
    film_mod.run_mix(p, build_dir, None)
    film_mod.run_assemble(p, build_dir)
    return p


def run_v31_suite(wavetrim_build: Path | None, out_root: Path, allow_partial: bool = False) -> dict:
    os.environ["APF_DISABLE_BLENDER"] = "1"
    tc = detect_toolchain.collect_report(include_blender=False, track="software")
    ffmpeg = tc["ffmpeg"]["executable"]
    if not ffmpeg:
        raise RuntimeError("FFmpeg required")

    out_root = out_root.resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    reports_dir = out_root / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    results = {}

    # ------------------------------------------------------------------
    # Case 1: 60fps moving phone with 3x-repeated 20Hz inner screen -> MUST FAIL
    # ------------------------------------------------------------------
    c1_proj = out_root / "case01_proj"
    c1_build = out_root / "case01_build"
    dur1 = 120  # 2.0s @ 60fps

    def make_moving_phone_20hz(f: int, _n: int) -> Image.Image:
        im = Image.new("RGB", (1920, 1080), (14, 17, 24))
        dr = ImageDraw.Draw(im)
        # Phone chassis moves smoothly EVERY single frame at 60fps (+2 px/frame horizontally!)
        px0 = 640 + f * 2
        py0 = 160
        pw, ph = 360, 760
        dr.rounded_rectangle((px0 - 14, py0 - 14, px0 + pw + 14, py0 + ph + 14), radius=38, fill=(38, 44, 58), outline=(180, 195, 220), width=4)
        dr.rounded_rectangle((px0, py0, px0 + pw, py0 + ph), radius=24, fill=(10, 14, 22))
        # Inner screen animation ONLY updates every 3rd frame (20Hz staircase!)
        ui_tick = (f // 3) * 3
        radius = 28 + int((ui_tick / 120.0) * 140)
        cx, cy = px0 + pw // 2, py0 + ph // 2
        dr.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=(94, 234, 212), outline=(255, 255, 255), width=4)
        bar_w = int((ui_tick / 120.0) * (pw - 60))
        dr.rectangle((px0 + 30, py0 + ph - 90, px0 + 30 + bar_w, py0 + ph - 60), fill=(245, 158, 11))
        return im

    # Also save 3x-repeated source UI crops so source-level audit is exercised too
    c1_film = {
        "schema_version": "3.1",
        "project_id": "case01_moving_phone_20hz",
        "track": "software",
        "fps": 60,
        "resolution": [1920, 1080],
        "audio_sample_rate": 48000,
        "shots": [{
            "id": "phone_20hz",
            "kind": "native_capture",
            "duration_frames": dur1,
            "source_sequence_dir": "src_frames",
            "source_pattern": "frame_%04d.png",
        }],
        "edit": {
            "master_id": "case01",
            "clips": [{"clip_id": "c1", "source_kind": "shot", "source_id": "phone_20hz", "src_start_frame": 0, "src_end_frame": dur1}],
            "audio": {"mode": "passthrough", "source_path": "audio_bed.wav"},
        },
        "qa_declarations": {
            "theme": "dark",
            "motion_windows": [{
                "label": "Moving phone inner screen (20Hz trap)",
                "start_sec": 0.30,
                "frames": 24,
                "roi": [680, 220, 320, 640],
                "align_roi": True,
                "cadence": "continuous_60hz",
                "min_diff": 0.40,
                "min_active_ratio": 0.65,
                "max_hold_run": 1,
            }],
            "legibility_checks": {"stamps_sec": [0.5, 1.5], "check_outer_bleed": False},
        },
    }
    _build_minimal_project(c1_proj, c1_build, c1_film, make_moving_phone_20hz, dur1)
    r1 = qa_mod.run_qa(out_dir=c1_build, project_path=c1_proj / "film.json", report_dir=reports_dir, case_label="v31_01_bad_20hz_moving_phone")
    g14 = next(g for g in r1["gates"] if g["gate_id"] == "screen_motion_cadence_audit")
    results["01_bad_60fps_video_20hz_moving_phone"] = {
        "expected": "FAIL",
        "actual": r1["overall_status"],
        "matched": (r1["overall_status"] == "FAIL" and g14["status"] == "FAIL"),
        "cadence_summary": g14["summary"],
        "cadence_window": g14["evidence"]["windows"][0],
    }

    # ------------------------------------------------------------------
    # Case 2: Smooth 60Hz playhead + 1Hz updating numeric readout -> MUST PASS
    # ------------------------------------------------------------------
    c2_proj = out_root / "case02_proj"
    c2_build = out_root / "case02_build"
    dur2 = 210  # 3.5s @ 60fps (allows 3.0s window crossing 1.0s, 2.0s, 3.0s = exact 1.0Hz!)

    def make_60hz_playhead_plus_1hz_num(f: int, _n: int) -> Image.Image:
        im = Image.new("RGB", (1920, 1080), (243, 245, 248))
        dr = ImageDraw.Draw(im)
        # Waveform lane (left/bottom)
        dr.rounded_rectangle((80, 220, 1840, 960), radius=18, fill=(18, 24, 34))
        # Static teal waveform bars
        for x in range(140, 1780, 16):
            amp = int(80 + 140 * abs(math.sin(x * 0.015)))
            dr.rectangle((x, 590 - amp, x + 8, 590 + amp), fill=(20, 184, 166))
        # Smooth 60Hz playhead moving +7px EVERY frame
        px = 140 + f * 7
        dr.rectangle((px - 3, 240, px + 3, 940), fill=(239, 68, 68))
        # 1Hz numeric readout box (top-right, updates ONLY at f=0, 60, 120, 180!)
        sec_val = f // 60
        dr.rounded_rectangle((1440, 50, 1840, 170), radius=14, fill=(255, 255, 255), outline=(203, 213, 225), width=2)
        for d in range(sec_val + 1):
            bx = 1470 + d * 82
            dr.rectangle((bx, 80, bx + 55, 140), fill=(15, 118, 110))
        return im

    c2_film = {
        "schema_version": "3.1",
        "project_id": "case02_60hz_playhead_1hz_num",
        "track": "software",
        "fps": 60,
        "resolution": [1920, 1080],
        "audio_sample_rate": 48000,
        "shots": [{
            "id": "canvas_60_1",
            "kind": "native_capture",
            "duration_frames": dur2,
            "source_sequence_dir": "src_frames",
            "source_pattern": "frame_%04d.png",
        }],
        "edit": {
            "master_id": "case02",
            "clips": [{"clip_id": "c2", "source_kind": "shot", "source_id": "canvas_60_1", "src_start_frame": 0, "src_end_frame": dur2}],
            "audio": {"mode": "passthrough", "source_path": "audio_bed.wav"},
        },
        "qa_declarations": {
            "theme": "light",
            "motion_windows": [
                {
                    "label": "Smooth 60Hz playhead",
                    "start_sec": 0.40,
                    "frames": 24,
                    "roi": [120, 240, 1680, 680],
                    "align_roi": False,
                    "cadence": "continuous_60hz",
                    "min_diff": 0.25,
                    "min_active_ratio": 0.85,
                },
                {
                    "label": "1Hz periodic numeric sensor readout",
                    "start_sec": 0.40,
                    "frames": 180,
                    "roi": [1440, 50, 400, 120],
                    "align_roi": False,
                    "cadence": "periodic_1hz",
                    "min_diff": 0.50,
                    "min_transitions": 2,
                    "max_transitions": 4,
                },
            ],
            "legibility_checks": {"stamps_sec": [0.5, 1.5, 2.2], "check_outer_bleed": False},
        },
    }
    _build_minimal_project(c2_proj, c2_build, c2_film, make_60hz_playhead_plus_1hz_num, dur2)
    r2 = qa_mod.run_qa(out_dir=c2_build, project_path=c2_proj / "film.json", report_dir=reports_dir, case_label="v31_02_good_60hz_plus_1hz")
    g14_2 = next(g for g in r2["gates"] if g["gate_id"] == "screen_motion_cadence_audit")
    results["02_good_60hz_playhead_plus_1hz_numeric"] = {
        "expected": "PASS",
        "actual": r2["overall_status"],
        "matched": (r2["overall_status"] == "PASS" and g14_2["status"] == "PASS"),
        "cadence_summary": g14_2["summary"],
        "non_pass_gates": [f"{g['gate_id']}:{g['status']}" for g in r2["gates"] if g["status"] != "PASS"],
    }

    # ------------------------------------------------------------------
    # Case 3: WaveTrim After-cut secretly boosted +3.0 dB -> MUST FAIL same_gain_before_after_audit
    # ------------------------------------------------------------------
    wt_plan_src = wavetrim_build / "edit-plan.json" if wavetrim_build else None
    if wt_plan_src and wt_plan_src.exists():
        wt_plan_raw = json.loads(wt_plan_src.read_text(encoding="utf-8"))
        wt_mid = wt_plan_raw["edit"]["master_id"]
        wt_dur_sec = float(wt_plan_raw["edit"]["total_duration_sec"])
        wt_master_mp4 = wavetrim_build / "mp4" / f"{wt_mid}_master.mp4"
    else:
        wt_mid, wt_dur_sec, wt_master_mp4 = "wavetrim_24s", 24.0, None

    if wt_master_mp4 and wt_master_mp4.exists():
        c3_dir = out_root / "case03_after_plus_3db"
        if c3_dir.exists():
            shutil.rmtree(c3_dir)
        c3_dir.mkdir(parents=True, exist_ok=True)
        rel_list = [
            "edit-plan.json",
            "edit/edit_frame_map.json",
            f"edit/{wt_mid}_video_only.cache_key",
            "audio/mix_manifest.json",
            "audio/stem_bgm.wav",
            "audio/stem_foley.wav",
            "audio/master_mix.wav",
            f"mp4/{wt_mid}_master.mp4",
            f"mp4/{wt_mid}_foley_only.mp4",
        ]
        for ov in wt_plan_raw.get("overlays") or []:
            # The video cache key includes rendered overlay pixels. Preserve that evidence
            # so an audio-only counterexample cannot fail due to missing video inputs.
            folder = ov.get("overlay_rel_dir") or f"overlays/{ov['id']}"
            rel_list.append(f"{folder}/overlay_manifest.json")
            rel_list.extend(p.relative_to(wavetrim_build) for p in (wavetrim_build / folder).glob("frame_*.png"))
        for rel in rel_list:
            sp = wavetrim_build / rel
            if sp.exists():
                dp = c3_dir / rel
                dp.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(sp, dp)

        # Boost ONLY the After-cut playback segment (read dynamically from edit-plan.json) by +3.0 dB!
        sr = 48000
        wt_plan = json.loads((c3_dir / "edit-plan.json").read_text(encoding="utf-8"))
        sga3 = (wt_plan.get("qa_declarations") or {}).get("same_gain_audit") or {}
        aft_t0 = float((sga3.get("after_voiced_sec") or [16.25])[0]) - 0.15
        aft_t1 = float((sga3.get("after_voiced_sec_2") or sga3.get("after_voiced_sec") or [19.30])[1]) + 0.25
        st = qa_mod.decode_audio_stereo(ffmpeg, c3_dir / "audio" / "master_mix.wav", sr=sr)
        boost = 10.0 ** (3.0 / 20.0)
        s0, s1 = max(0, int(aft_t0 * sr)), min(len(st), int(aft_t1 * sr))
        st_boosted = st.copy()
        st_boosted[s0:s1] = np.clip(st_boosted[s0:s1] * boost, -0.99, 0.99)
        bad_wav = c3_dir / "audio" / "master_mix.wav"
        _write_wav(bad_wav, st_boosted, sr)

        bad_mp4 = c3_dir / "mp4" / f"{wt_mid}_master.mp4"
        tmp_mp4 = c3_dir / "mp4" / ".tmp_boost.mp4"
        subprocess.run([
            ffmpeg, "-y", "-v", "error",
            "-i", str(bad_mp4), "-i", str(bad_wav),
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2", "-t", f"{wt_dur_sec:.6f}",
            "-movflags", "+faststart", str(tmp_mp4),
        ], check=True)
        tmp_mp4.replace(bad_mp4)

        r3 = qa_mod.run_qa(out_dir=c3_dir, report_dir=reports_dir, case_label="v31_03_bad_after_plus_3db", save_locating_frames=False)
        g15 = next(g for g in r3["gates"] if g["gate_id"] == "same_gain_before_after_audit")
        cache = next(g for g in r3["gates"] if g["gate_id"] == "cache_freshness_and_manifest_integrity")
        results["03_bad_wavetrim_after_plus_3db"] = {
            "status": "RAN",
            "expected": "FAIL",
            "actual": r3["overall_status"],
            "matched": (r3["overall_status"] == "FAIL" and g15["status"] == "FAIL" and cache["status"] == "PASS"),
            "video_cache_check": cache["status"],
            "same_gain_summary": g15["summary"],
            "pair_0": g15["evidence"]["pairs"][0],
        }
    else:
        results["03_bad_wavetrim_after_plus_3db"] = {
            "status": "SKIPPED",
            "expected": "FAIL",
            "actual": "SKIPPED",
            "matched": False,
            "reason": "WaveTrim build/master MP4 not provided via --wavetrim-build",
        }

    # ------------------------------------------------------------------
    # Case 4 & 5: 5.96s C1 continuous reveal (declared PASS vs undeclared REVIEW)
    # ------------------------------------------------------------------
    c4_proj = out_root / "case04_c1_long_proj"
    c4_build = out_root / "case04_c1_long_build"
    dur4 = 358  # 5.9667s @ 60fps (exact approved C1 duration!)

    def make_c1_arc_proxy(f: int, n: int) -> Image.Image:
        im = Image.new("RGB", (1920, 1080), (12, 14, 20))
        dr = ImageDraw.Draw(im)
        # Smooth orbital sweep proxy so rhythm_stagnation_check also stays active
        cx = int(660 + (f / n) * 600)
        cy = int(560 - math.sin((f / n) * math.pi) * 90)
        dr.rounded_rectangle((cx - 260, cy - 150, cx + 260, cy + 150), radius=26, fill=(45, 52, 68), outline=(170, 185, 210), width=4)
        # Moving specular bar across chamfer
        sx = cx - 220 + int((f / n) * 440)
        dr.rectangle((sx, cy - 140, sx + 22, cy + 140), fill=(210, 224, 245))
        return im

    c4_film = {
        "schema_version": "3.1",
        "project_id": "case04_c1_5_96s_declared",
        "track": "software",
        "fps": 60,
        "resolution": [1920, 1080],
        "audio_sample_rate": 48000,
        "shots": [{
            "id": "c1_arc",
            "kind": "native_capture",
            "duration_frames": dur4,
            "source_sequence_dir": "src_frames",
            "source_pattern": "frame_%04d.png",
        }],
        "edit": {
            "master_id": "case04",
            "clips": [{
                "clip_id": "act1_c1_reveal",
                "source_kind": "shot",
                "source_id": "c1_arc",
                "src_start_frame": 0,
                "src_end_frame": dur4,
                "intent": "continuous_reveal",
                "max_duration_sec": 7.0,
            }],
            "audio": {"mode": "passthrough", "source_path": "audio_bed.wav"},
        },
        "qa_declarations": {
            "theme": "dark",
            "legibility_checks": {"stamps_sec": [0.5, 3.0, 5.5], "check_outer_bleed": False},
        },
    }
    _build_minimal_project(c4_proj, c4_build, c4_film, make_c1_arc_proxy, dur4)
    r4 = qa_mod.run_qa(out_dir=c4_build, project_path=c4_proj / "film.json", report_dir=reports_dir, case_label="v31_04_good_c1_5_96s_declared")
    g10_4 = next(g for g in r4["gates"] if g["gate_id"] == "shot_duration_distribution")
    results["04_good_c1_5_96s_continuous_reveal"] = {
        "expected": "PASS",
        "actual": r4["overall_status"],
        "matched": (r4["overall_status"] == "PASS" and g10_4["status"] == "PASS"),
        "duration_summary": g10_4["summary"],
    }

    # Case 5: Same 5.96s shot with UNDECLARED standard intent -> MUST return REVIEW (not FAIL!)
    c5_build = out_root / "case05_undeclared_long_review"
    if c5_build.exists():
        shutil.rmtree(c5_build)
    shutil.copytree(c4_build, c5_build)
    p5 = json.loads((c5_build / "edit-plan.json").read_text(encoding="utf-8"))
    p5["edit"]["clips"][0]["intent"] = "standard"
    p5["edit"]["clips"][0]["max_duration_sec"] = None
    (c5_build / "edit-plan.json").write_text(json.dumps(p5, indent=2, ensure_ascii=False), encoding="utf-8")
    import assemble_edit as edit_mod
    (c5_build / "edit" / "case04_video_only.cache_key").write_text(edit_mod.video_clips_cache_key(p5), encoding="utf-8")
    r5 = qa_mod.run_qa(out_dir=c5_build, report_dir=reports_dir, case_label="v31_05_review_undeclared_long")
    g10_5 = next(g for g in r5["gates"] if g["gate_id"] == "shot_duration_distribution")
    results["05_review_undeclared_long_shot"] = {
        "expected": "REVIEW",
        "actual": r5["overall_status"],
        "matched": (r5["overall_status"] == "REVIEW" and g10_5["status"] == "REVIEW"),
        "duration_summary": g10_5["summary"],
        "locating_png": g10_5["evidence"]["clips"][0].get("locating_png"),
    }

    # ------------------------------------------------------------------
    # Case 6: Real native_capture MP4 import smoke test (video+audio MP4 -> timestamp/CFR/AV sync audit -> QA PASS)
    # ------------------------------------------------------------------
    c6_proj = out_root / "case06_native_mp4_proj"
    c6_build = out_root / "case06_native_mp4_build"
    c6_proj.mkdir(parents=True, exist_ok=True)
    # Reuse Case 2's valid 60fps MP4 with audio as a real recorded native-app screen capture MP4!
    native_src_mp4 = c6_proj / "native_recording_60fps.mp4"
    shutil.copy2(c2_build / "mp4" / "case02_master.mp4", native_src_mp4)
    native_wav = c6_proj / "native_audio.wav"
    shutil.copy2(c2_proj / "audio_bed.wav", native_wav)
    c6_film = {
        "schema_version": "3.1",
        "project_id": "case06_native_capture_mp4_smoke",
        "track": "software",
        "fps": 60,
        "resolution": [1920, 1080],
        "audio_sample_rate": 48000,
        "shots": [{
            "id": "native_app_rec",
            "kind": "native_capture",
            "duration_frames": dur2,
            "source_video": "native_recording_60fps.mp4",
            "source_start_sec": 0.0,
            "expected_source_fps": 60,
        }],
        "edit": {
            "master_id": "native_smoke",
            "clips": [{"clip_id": "native_clip", "source_kind": "shot", "source_id": "native_app_rec", "src_start_frame": 0, "src_end_frame": dur2}],
            "audio": {"mode": "passthrough", "source_path": "native_audio.wav"},
        },
        "qa_declarations": {
            "theme": "light",
            "legibility_checks": {"stamps_sec": [0.5, 1.5], "check_outer_bleed": False},
        },
    }
    c6_film_p = c6_proj / "film.json"
    c6_film_p.write_text(json.dumps(c6_film, indent=2, ensure_ascii=False), encoding="utf-8")
    p6 = plan_mod.compile_plan(c6_film_p, c6_build)
    film_mod.run_capture(p6, c6_build, None)
    film_mod.run_mix(p6, c6_build, None)
    film_mod.run_assemble(p6, c6_build)
    r6 = qa_mod.run_qa(out_dir=c6_build, project_path=c6_film_p, report_dir=reports_dir, case_label="v31_06_good_native_capture_mp4")
    cap_man6 = json.loads((c6_build / "ui_captures" / "native_app_rec" / "capture_manifest.json").read_text(encoding="utf-8"))
    results["06_good_native_capture_mp4_import"] = {
        "expected": "PASS",
        "actual": r6["overall_status"],
        "matched": (r6["overall_status"] == "PASS" and cap_man6["source_audit"]["monotonic_pts"] and cap_man6["source_audit"]["is_cfr"]),
        "source_audit": cap_man6["source_audit"],
    }

    # ------------------------------------------------------------------
    # Case 7: 60fps moving phone with 2x-repeated 30Hz inner screen -> MUST FAIL
    # ------------------------------------------------------------------
    c7_proj = out_root / "case07_proj"
    c7_build = out_root / "case07_build"
    dur7 = 120

    def make_moving_phone_30hz(f: int, _n: int) -> Image.Image:
        im = Image.new("RGB", (1920, 1080), (14, 17, 24))
        dr = ImageDraw.Draw(im)
        px0 = 640 + f * 2
        py0 = 160
        pw, ph = 360, 760
        dr.rounded_rectangle((px0 - 14, py0 - 14, px0 + pw + 14, py0 + ph + 14), radius=38, fill=(38, 44, 58), outline=(180, 195, 220), width=4)
        dr.rounded_rectangle((px0, py0, px0 + pw, py0 + ph), radius=24, fill=(10, 14, 22))
        # Inner screen ONLY updates every 2nd frame (30Hz staircase inside 60fps video!)
        ui_tick = (f // 2) * 2
        radius = 28 + int((ui_tick / 120.0) * 140)
        cx, cy = px0 + pw // 2, py0 + ph // 2
        dr.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=(94, 234, 212), outline=(255, 255, 255), width=4)
        bar_w = int((ui_tick / 120.0) * (pw - 60))
        dr.rectangle((px0 + 30, py0 + ph - 90, px0 + 30 + bar_w, py0 + ph - 60), fill=(245, 158, 11))
        return im

    c7_film = {
        "schema_version": "3.1",
        "project_id": "case07_moving_phone_30hz",
        "track": "software",
        "fps": 60,
        "resolution": [1920, 1080],
        "audio_sample_rate": 48000,
        "shots": [{
            "id": "phone_30hz",
            "kind": "native_capture",
            "duration_frames": dur7,
            "source_sequence_dir": "src_frames",
            "source_pattern": "frame_%04d.png",
        }],
        "edit": {
            "master_id": "case07",
            "clips": [{"clip_id": "c7", "source_kind": "shot", "source_id": "phone_30hz", "src_start_frame": 0, "src_end_frame": dur7}],
            "audio": {"mode": "passthrough", "source_path": "audio_bed.wav"},
        },
        "qa_declarations": {
            "theme": "dark",
            "motion_windows": [{
                "label": "Moving phone inner screen (30Hz trap)",
                "start_sec": 0.30,
                "frames": 24,
                "roi": [680, 220, 320, 640],
                "align_roi": True,
                "cadence": "continuous_60hz",
                "min_diff": 0.40,
                "min_active_ratio": 0.65,
                "max_hold_run": 1,
            }],
            "legibility_checks": {"stamps_sec": [0.5, 1.5], "check_outer_bleed": False},
        },
    }
    _build_minimal_project(c7_proj, c7_build, c7_film, make_moving_phone_30hz, dur7)
    r7 = qa_mod.run_qa(out_dir=c7_build, project_path=c7_proj / "film.json", report_dir=reports_dir, case_label="v31_07_bad_30hz_moving_phone")
    g14_7 = next(g for g in r7["gates"] if g["gate_id"] == "screen_motion_cadence_audit")
    results["07_bad_60fps_video_30hz_moving_phone"] = {
        "expected": "FAIL",
        "actual": r7["overall_status"],
        "matched": (r7["overall_status"] == "FAIL" and g14_7["status"] == "FAIL"),
        "cadence_summary": g14_7["summary"],
        "cadence_window": g14_7["evidence"]["windows"][0],
    }

    # ------------------------------------------------------------------
    # Case 8: BAD native_capture MP4 (30fps mismatch + 700ms A/V duration drift) -> MUST REJECT
    # ------------------------------------------------------------------
    c8_proj = out_root / "case08_bad_native_mp4_proj"
    c8_build = out_root / "case08_bad_native_mp4_build"
    c8_proj.mkdir(parents=True, exist_ok=True)
    bad_wav8 = c8_proj / "short_audio.wav"
    _synth_clean_bed_wav(bad_wav8, 1.8)  # 1.8s audio vs 3.5s video -> 1700ms A/V mismatch!
    bad_mp48 = c8_proj / "bad_30fps_av_drift.mp4"
    subprocess.run([
        ffmpeg, "-y", "-v", "error",
        "-i", str(native_src_mp4), "-i", str(bad_wav8),
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", "fps=30", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "24",
        "-c:a", "aac", "-b:a", "192k",
        str(bad_mp48),
    ], check=True)
    c8_film = {
        "schema_version": "3.1",
        "project_id": "case08_bad_native_mp4",
        "track": "software",
        "fps": 60,
        "resolution": [1920, 1080],
        "audio_sample_rate": 48000,
        "shots": [{
            "id": "bad_native_rec",
            "kind": "native_capture",
            "duration_frames": 120,
            "source_video": "bad_30fps_av_drift.mp4",
            "source_start_sec": 0.0,
            "expected_source_fps": 60,
        }],
        "edit": {
            "master_id": "bad_native",
            "clips": [{"clip_id": "c8", "source_kind": "shot", "source_id": "bad_native_rec", "src_start_frame": 0, "src_end_frame": 120}],
            "audio": {"mode": "passthrough", "source_path": "short_audio.wav"},
        },
    }
    c8_film_p = c8_proj / "film.json"
    c8_film_p.write_text(json.dumps(c8_film, indent=2, ensure_ascii=False), encoding="utf-8")
    p8 = plan_mod.compile_plan(c8_film_p, c8_build)
    caught_err = None
    try:
        film_mod.run_capture(p8, c8_build, None)
    except ValueError as exc:
        caught_err = str(exc)
    results["08_bad_native_capture_fps_av_drift"] = {
        "expected": "REJECT",
        "actual": "REJECT" if caught_err else "PASS",
        "matched": bool(caught_err),
        "error_message": caught_err,
    }

    # ------------------------------------------------------------------
    # Case 9: Release-path trap — 4K (3840x2160) MP4 mislabeled as 1080p AND missing color_primaries/color_transfer -> MUST FAIL Gate 2
    # ------------------------------------------------------------------
    c9_dir = out_root / "case09_bad_4k_missing_bt709"
    if c9_dir.exists():
        shutil.rmtree(c9_dir)
    shutil.copytree(c2_build, c9_dir)
    bad_4k_mp4 = c9_dir / "mp4" / "case02_master.mp4"
    tmp_4k = c9_dir / "mp4" / ".tmp_4k_bad.mp4"
    subprocess.run([
        ffmpeg, "-y", "-v", "error",
        "-i", str(bad_4k_mp4),
        "-vf", "scale=3840:2160:flags=bilinear,format=yuv420p,setparams=range=limited:color_primaries=unknown:color_trc=unknown:colorspace=bt709",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-r", "60",
        "-colorspace", "bt709", "-color_range", "tv",
        "-bsf:v", "h264_metadata=colour_primaries=2:transfer_characteristics=2",
        "-c:a", "copy", "-movflags", "+faststart", str(tmp_4k),
    ], check=True)
    tmp_4k.replace(bad_4k_mp4)
    r9 = qa_mod.run_qa(out_dir=c9_dir, report_dir=reports_dir, case_label="v31_09_bad_4k_missing_bt709", save_locating_frames=False)
    g2_9 = next(g for g in r9["gates"] if g["gate_id"] == "video_container_cfr_bt709")
    s9 = g2_9["summary"]
    caught_res = "3840x2160" in s9
    caught_tags = ("color_primaries" in s9) and ("color_transfer" in s9)
    results["09_bad_4k_mislabeled_1080p_missing_bt709"] = {
        "expected": "FAIL",
        "actual": r9["overall_status"],
        "matched": (r9["overall_status"] == "FAIL" and g2_9["status"] == "FAIL" and caught_res and caught_tags),
        "gate2_summary": s9,
    }

    # ------------------------------------------------------------------
    # Case 10: Web dependency cache invalidation (CSS red->blue updates MP4; no-op hits cache; unrelated shot hits cache)
    # ------------------------------------------------------------------
    c10_proj = out_root / "case10_web_cache_proj"
    c10_build = out_root / "case10_web_cache_build"
    if c10_proj.exists():
        shutil.rmtree(c10_proj)
    if c10_build.exists():
        shutil.rmtree(c10_build)
    c10_proj.mkdir(parents=True)
    (c10_proj / "style.css").write_text("#box { position: fixed; inset: 120px; background: rgb(220, 38, 38); }\n", encoding="utf-8")
    (c10_proj / "index.html").write_text(
        """<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="style.css"></head>
<body style="margin:0;background:#111;"><div id="box"></div>
<script>
const cv = document.createElement('canvas'); cv.width = 1920; cv.height = 1080;
window.__FILM_SET_FRAME__ = async () => {
  const ctx = cv.getContext('2d');
  const col = getComputedStyle(document.getElementById('box')).backgroundColor;
  ctx.fillStyle = '#111111'; ctx.fillRect(0,0,1920,1080);
  ctx.fillStyle = col; ctx.fillRect(120,120,1680,840);
  return cv;
};
</script></body></html>""",
        encoding="utf-8",
    )
    (c10_proj / "other.html").write_text(
        """<!doctype html><html><head><meta charset="utf-8"></head><body><script>
const cv = document.createElement('canvas'); cv.width = 1920; cv.height = 1080;
window.__FILM_SET_FRAME__ = async () => {
  const ctx = cv.getContext('2d'); ctx.fillStyle = '#0f172a'; ctx.fillRect(0,0,1920,1080); return cv;
};
</script></body></html>""",
        encoding="utf-8",
    )
    _synth_clean_bed_wav(c10_proj / "bed10.wav", 2.0)
    (c10_proj / "film.json").write_text(json.dumps({
        "schema_version": "3.1", "project_id": "case10_web_cache", "track": "software",
        "fps": 60, "resolution": [1920, 1080], "audio_sample_rate": 48000,
        "ui_sources": {
            "app_main": {"html_path": "index.html", "static_root": ".", "width": 1920, "height": 1080, "dpr": 1, "clock_mode": "virtual_60hz"},
            "app_other": {"html_path": "other.html", "static_root": ".", "width": 1920, "height": 1080, "dpr": 1, "clock_mode": "virtual_60hz"},
        },
        "shots": [
            {"id": "main_shot", "kind": "web_capture", "duration_frames": 60, "ui_source_id": "app_main"},
            {"id": "other_shot", "kind": "web_capture", "duration_frames": 60, "ui_source_id": "app_other"},
        ],
        "edit": {
            "master_id": "c10",
            "clips": [
                {"clip_id": "c10a", "source_kind": "shot", "source_id": "main_shot", "src_start_frame": 0, "src_end_frame": 60},
                {"clip_id": "c10b", "source_kind": "shot", "source_id": "other_shot", "src_start_frame": 0, "src_end_frame": 60},
            ],
            "audio": {"mode": "passthrough", "source_path": "bed10.wav"},
        },
    }, indent=2), encoding="utf-8")

    film_cli = [sys.executable, str(SCRIPT_DIR / "film.py")]
    subprocess.run([*film_cli, "build", "--project", str(c10_proj / "film.json"), "--out", str(c10_build)], check=True)
    subprocess.run([*film_cli, "build-edit", "--project", str(c10_proj / "film.json"), "--out", str(c10_build)], check=True)
    p10_1 = json.loads((c10_build / "edit-plan.json").read_text(encoding="utf-8"))

    # Edit ONLY style.css -> blue
    (c10_proj / "style.css").write_text("#box { position: fixed; inset: 120px; background: rgb(37, 99, 235); }\n", encoding="utf-8")
    out10_2 = subprocess.run([*film_cli, "build", "--project", str(c10_proj / "film.json"), "--out", str(c10_build)], check=True, capture_output=True, text=True)
    subprocess.run([*film_cli, "build-edit", "--project", str(c10_proj / "film.json"), "--out", str(c10_build)], check=True)
    p10_2 = json.loads((c10_build / "edit-plan.json").read_text(encoding="utf-8"))
    png10 = c10_build / "decoded_f30_blue.png"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(c10_build / "mp4/c10_master.mp4"), "-vf", "select=eq(n\\,30)", "-vframes", "1", str(png10)], check=True)
    px_blue = Image.open(png10).getpixel((960, 540))

    # Add dummy file inside build out_dir & re-run unchanged -> must HIT caches
    (c10_build / "temp_scratch.txt").write_text("ignore me", encoding="utf-8")
    out10_3 = subprocess.run([*film_cli, "capture", "--project", str(c10_proj / "film.json"), "--out", str(c10_build)], check=True, capture_output=True, text=True)
    out10_3e = subprocess.run([*film_cli, "assemble", "--project", str(c10_proj / "film.json"), "--out", str(c10_build)], check=True, capture_output=True, text=True)
    p10_3 = json.loads((c10_build / "edit-plan.json").read_text(encoding="utf-8"))

    c10_ok = (
        p10_1["shots"][0]["cache_key"] != p10_2["shots"][0]["cache_key"]
        and p10_1["shots"][1]["cache_key"] == p10_2["shots"][1]["cache_key"]
        and "[capture:web] Cache HIT" in out10_2.stdout
        and px_blue[2] > 180 and px_blue[0] < 70
        and p10_2["shots"][0]["cache_key"] == p10_3["shots"][0]["cache_key"]
        and "[assemble] Video cache HIT" in out10_3e.stdout
        and out10_3.stdout.count("[capture:web] Cache HIT") == 2
    )
    results["10_web_dependency_cache_invalidation"] = {
        "expected": "PASS",
        "actual": "PASS" if c10_ok else "FAIL",
        "matched": c10_ok,
        "main_keys": [p10_1["shots"][0]["cache_key"], p10_2["shots"][0]["cache_key"], p10_3["shots"][0]["cache_key"]],
        "other_keys": [p10_1["shots"][1]["cache_key"], p10_2["shots"][1]["cache_key"]],
        "decoded_pixel_after_css_edit": list(px_blue),
    }

    # ------------------------------------------------------------------
    # Case 11: Curved (catmull_rom + via) delayed zoom_window [3,4] + trajectory_checks gate
    # ------------------------------------------------------------------
    node_bin = shutil.which("node") or "node"
    c11_proj = out_root / "case11_curved_zoom_proj"
    c11_build = out_root / "case11_curved_zoom_build"
    if c11_proj.exists():
        shutil.rmtree(c11_proj)
    if c11_build.exists():
        shutil.rmtree(c11_build)
    c11_proj.mkdir(parents=True)
    c11_cam_plan = {
        "schema_version": "3.1",
        "plan_id": "curved_zoom_4s",
        "canvas": {"width": 1920, "height": 1080},
        "segments": [{
            "id": "curve_move_then_zoom",
            "mode": "follow_subject",
            "t_start": 0.0,
            "t_end": 4.0,
            "path_type": "catmull_rom",
            "speed_profile": "linear",
            "pan_window": [0.0, 4.0],
            "zoom_window": [3.0, 4.0],
            "via": [{"cx": 960, "cy": 360}],
            "from": {"cx": 360, "cy": 540, "scale": 1.0},
            "to": {"cx": 1560, "cy": 540, "scale": 3.0},
            "motion_contract": {
                "follow_target": "teal target marker",
                "why_start_now": "lead motion immediately along arc",
                "peak_speed_at_sec": 3.5,
                "settle_before_read_sec": 4.0,
            },
            "three_questions": {"start_focus": "left", "motion_reveals": "curved pan then 3x push", "end_focus": "right 3x"},
        }],
    }
    (c11_proj / "camera_plan.json").write_text(json.dumps(c11_cam_plan, indent=2), encoding="utf-8")
    cam_mjs_url = (SCRIPT_DIR / "software_camera.mjs").resolve().as_uri()
    c11_eval = json.loads(subprocess.check_output([
        node_bin, "-e",
        f"import({json.dumps(cam_mjs_url)}).then(({{ evaluateCameraAt }}) => {{"
        f"const p = JSON.parse(require('fs').readFileSync({json.dumps(str(c11_proj / 'camera_plan.json'))}, 'utf8'));"
        "const arr = []; for (let f=0; f<=240; f++) { const c = evaluateCameraAt(p, f/60); arr.push({f, cx:c.cx, cy:c.cy, scale:c.scale}); }"
        "console.log(JSON.stringify(arr));});"
    ], text=True))
    max_early_scale_err = max(abs(r["scale"] - 1.0) for r in c11_eval[:181])
    end_scale = c11_eval[240]["scale"]
    mid_cy_moved = abs(c11_eval[120]["cy"] - 360.0) < 1e-3 and abs(c11_eval[120]["cx"] - 960.0) < 1e-3

    # Also render a 4s/60fps preview video centering camera at (cx, cy) with `scale` so trajectory CV check verifies decoded MP4!
    _synth_clean_bed_wav(c11_proj / "bed11.wav", 4.0)
    seq11 = c11_proj / "src_frames"
    seq11.mkdir()
    for row in c11_eval[:240]:
        im = Image.new("RGB", (1920, 1080), (14, 18, 28))
        dr = ImageDraw.Draw(im)
        # Keep marker in screen motion matching (cx, cy) while sizing by exact `scale`!
        rad = int(round(48 * row["scale"]))
        mx = int(round(360 + (row["cx"] - 360) * 0.85))
        my = int(round(row["cy"] + 180))
        dr.ellipse((mx - rad, my - rad, mx + rad, my + rad), fill=(20, 184, 166))
        im.save(seq11 / f"frame_{row['f'] + 1:04d}.png")
    c11_film = {
        "schema_version": "3.1", "project_id": "case11_curved_zoom", "track": "software",
        "fps": 60, "resolution": [1920, 1080], "audio_sample_rate": 48000,
        "shots": [{
            "id": "curve_shot", "kind": "native_capture", "duration_frames": 240,
            "source_sequence_dir": "src_frames", "source_pattern": "frame_%04d.png",
        }],
        "edit": {
            "master_id": "c11",
            "clips": [{"clip_id": "c11", "source_kind": "shot", "source_id": "curve_shot", "src_start_frame": 0, "src_end_frame": 240, "intent": "continuous_reveal", "max_duration_sec": 5.0}],
            "audio": {"mode": "passthrough", "source_path": "bed11.wav"},
        },
        "qa_declarations": {
            "theme": "dark",
            "trajectory_checks": [{
                "label": "Catmull-Rom 3s pan + [3,4]s 1x->3x zoom",
                "start_sec": 0.0, "end_sec": 4.0,
                "target_rgb": [20, 184, 166], "rgb_tol": 48,
                "expected_move_start_sec": 0.02, "move_start_tol_sec": 0.12,
                "expected_scale_start_sec": 3.05, "scale_start_tol_sec": 0.15,
                "expected_settle_sec": 3.98, "settle_tol_sec": 0.15,
            }],
            "legibility_checks": {"stamps_sec": [0.5, 2.0, 3.5], "check_outer_bleed": False},
        },
    }
    (c11_proj / "film.json").write_text(json.dumps(c11_film, indent=2), encoding="utf-8")
    p11 = plan_mod.compile_plan(c11_proj / "film.json", c11_build)
    film_mod.run_capture(p11, c11_build, None)
    film_mod.run_mix(p11, c11_build, None)
    film_mod.run_assemble(p11, c11_build)
    r11 = qa_mod.run_qa(out_dir=c11_build, project_path=c11_proj / "film.json", report_dir=reports_dir, case_label="v31_11_curved_zoom_trajectory", save_locating_frames=False)
    g11_traj = next(g for g in r11["gates"] if g["gate_id"] == "object_trajectory_audit")
    c11_ok = (max_early_scale_err < 1e-6 and abs(end_scale - 3.0) < 1e-6 and mid_cy_moved and r11["overall_status"] == "PASS" and g11_traj["status"] == "PASS")
    results["11_curved_zoom_window_and_trajectory"] = {
        "expected": "PASS",
        "actual": r11["overall_status"],
        "matched": c11_ok,
        "max_early_scale_err_f0_180": max_early_scale_err,
        "end_scale": end_scale,
        "trajectory_summary": g11_traj["summary"],
    }

    # ------------------------------------------------------------------
    # Case 12: 5-case motion_contract audit matrix (omit whole, omit field, out-of-range, valid moving, legal hold)
    # ------------------------------------------------------------------
    c12_root = out_root / "case12_contract_matrix"
    if c12_root.exists():
        shutil.rmtree(c12_root)
    c12_root.mkdir(parents=True)
    c12_cases = [
        ("omit_whole", "REVIEW", {
            "id": "seg_omit", "mode": "push_in_target", "t_start": 0, "t_end": 2,
            "path_type": "linear", "speed_profile": "asym_cruise",
            "from": {"cx": 960, "cy": 540, "scale": 1.0}, "to": {"cx": 1080, "cy": 540, "scale": 1.3},
            "three_questions": {"start_focus": "a", "motion_reveals": "b", "end_focus": "c"},
        }),
        ("omit_field", "REVIEW", {
            "id": "seg_partial", "mode": "push_in_target", "t_start": 0, "t_end": 2,
            "path_type": "linear", "speed_profile": "asym_cruise",
            "from": {"cx": 960, "cy": 540, "scale": 1.0}, "to": {"cx": 1080, "cy": 540, "scale": 1.3},
            "motion_contract": {"follow_target": "knob", "peak_speed_at_sec": 0.6, "settle_before_read_sec": 1.8},
            "three_questions": {"start_focus": "a", "motion_reveals": "b", "end_focus": "c"},
        }),
        ("time_oob", "REVIEW", {
            "id": "seg_oob", "mode": "push_in_target", "t_start": 0, "t_end": 2,
            "path_type": "linear", "speed_profile": "asym_cruise",
            "from": {"cx": 960, "cy": 540, "scale": 1.0}, "to": {"cx": 1080, "cy": 540, "scale": 1.3},
            "motion_contract": {"follow_target": "knob", "why_start_now": "ready", "peak_speed_at_sec": 5.5, "settle_before_read_sec": 1.8},
            "three_questions": {"start_focus": "a", "motion_reveals": "b", "end_focus": "c"},
        }),
        ("valid_moving", "PASS", {
            "id": "seg_valid", "mode": "push_in_target", "t_start": 0, "t_end": 2,
            "path_type": "linear", "speed_profile": "asym_cruise",
            "from": {"cx": 960, "cy": 540, "scale": 1.0}, "to": {"cx": 1080, "cy": 540, "scale": 1.3},
            "motion_contract": {"follow_target": "knob", "why_start_now": "ready", "peak_speed_at_sec": 0.6, "settle_before_read_sec": 1.8},
            "three_questions": {"start_focus": "a", "motion_reveals": "b", "end_focus": "c"},
        }),
        ("legal_hold", "PASS", {
            "id": "seg_hold", "mode": "locked_closeup", "t_start": 0, "t_end": 2,
            "path_type": "linear", "speed_profile": "hold", "readable": True,
            "from": {"cx": 960, "cy": 540, "scale": 1.0}, "to": {"cx": 960, "cy": 540, "scale": 1.0},
            "three_questions": {"start_focus": "a", "motion_reveals": "b", "end_focus": "c"},
        }),
    ]
    c12_sub = {}
    for cname, exp_st, seg_obj in c12_cases:
        cp_f = c12_root / f"{cname}_plan.json"
        cp_f.write_text(json.dumps({"schema_version": "3.1", "canvas": {"width": 1920, "height": 1080}, "segments": [seg_obj]}, indent=2), encoding="utf-8")
        pr = subprocess.run([node_bin, str(SCRIPT_DIR / "software_camera.mjs"), "--plan", str(cp_f), "--fps", "60", "--frames", "120", "--audit"], capture_output=True, text=True)
        aud = json.loads(pr.stdout)
        exp_rc = 0 if exp_st == "PASS" else 2
        c12_sub[cname] = {
            "cli_rc": pr.returncode,
            "cli_status": aud["status"],
            "matched": (pr.returncode == exp_rc and aud["status"] == exp_st),
        }
    # Verify omit_whole also triggers REVIEW in full film.py qa report
    c12_omit_build = c12_root / "qa_omit_build"
    shutil.copytree(c2_build, c12_omit_build)
    p12 = json.loads((c12_omit_build / "edit-plan.json").read_text(encoding="utf-8"))
    p12["project_root"] = str(c12_root)
    p12["shots"][0]["camera_plan_rel"] = "omit_whole_plan.json"
    (c12_omit_build / "edit-plan.json").write_text(json.dumps(p12, indent=2), encoding="utf-8")
    r12 = qa_mod.run_qa(out_dir=c12_omit_build, report_dir=reports_dir, case_label="v31_12_omit_contract_review", save_locating_frames=False)
    g12_dm = next(g for g in r12["gates"] if g["gate_id"] == "director_motion_contract_audit")
    c12_ok = all(v["matched"] for v in c12_sub.values()) and r12["overall_status"] == "REVIEW" and g12_dm["status"] == "REVIEW" and "seg_omit" in g12_dm["summary"] and "motion_contract" in g12_dm["summary"]
    results["12_motion_contract_5_case_matrix"] = {
        "expected": "PASS_AND_REVIEW",
        "actual": r12["overall_status"] if c12_ok else "FAIL",
        "matched": c12_ok,
        "cli_matrix": c12_sub,
        "qa_gate_summary": g12_dm["summary"],
    }

    # ------------------------------------------------------------------
    # Case 13: Creative Brief Contract (4 approach tags + stale asset + unexecutable + <3 options)
    # ------------------------------------------------------------------
    c13_root = out_root / "case13_creative_brief"
    if c13_root.exists():
        shutil.rmtree(c13_root)
    c13_proj = c13_root / "proj"
    c13_proj.mkdir(parents=True, exist_ok=True)
    real_asset = c13_proj / "app" / "index.html"
    real_asset.parent.mkdir(parents=True, exist_ok=True)
    real_asset.write_text("<html><body>demo</body></html>", encoding="utf-8")

    valid_cb = {
        "schema_version": "3.1",
        "product_name": "FixtureApp",
        "track": "software",
        "selection_mode": "three_options_autonomous",
        "evidence": {
            "who": "Editors",
            "pain": "Hard to spot change",
            "proof_moment": "0.5s pulse",
            "core_selling_point": "Instant state lock",
            "available_assets": {
                "app_ui": {"kind": "web_capture", "files": ["app/index.html"]},
            },
        },
        "options": [
            {
                "id": "opt_result", "title": "Result First", "approach_tag": "result_first",
                "executable_with_available_assets": True, "difference_axes": ["reveal_order"],
                "first_impression": "A", "value_action": "B", "lasting_impression": "C", "key_asset_dependency": "app/index.html",
            },
            {
                "id": "opt_relay", "title": "Action Relay", "approach_tag": "action_relay",
                "executable_with_available_assets": True, "difference_axes": ["opening_perspective", "reveal_order"],
                "first_impression": "A", "value_action": "B", "lasting_impression": "C", "key_asset_dependency": "app/index.html",
            },
            {
                "id": "opt_sound", "title": "Sound First", "approach_tag": "sound_first",
                "executable_with_available_assets": True, "difference_axes": ["opening_perspective"],
                "first_impression": "A", "value_action": "B", "lasting_impression": "C", "key_asset_dependency": "app/index.html",
            },
            {
                "id": "opt_return", "title": "Same Scene Return", "approach_tag": "same_scene_return",
                "executable_with_available_assets": True, "difference_axes": ["proof_mechanism"],
                "first_impression": "A", "value_action": "B", "lasting_impression": "C", "key_asset_dependency": "app/index.html",
            },
        ],
        "decision": {
            "selected_option_id": "opt_relay",
            "why_selected": "Best causal clarity.",
            "rejected_tradeoffs": {
                "opt_result": "Less causal linkage.",
                "opt_sound": "Audio secondary here.",
                "opt_return": "Less mobile scale contrast.",
            },
        },
    }

    def _run_c13_variant(vname: str, cb_obj: dict) -> tuple[str, str, str]:
        vb = c13_root / f"build_{vname}"
        shutil.copytree(c2_build, vb)
        vp = json.loads((vb / "edit-plan.json").read_text(encoding="utf-8"))
        vp["project_root"] = str(c13_proj)
        vp["creative_brief"] = cb_obj
        (vb / "edit-plan.json").write_text(json.dumps(vp, indent=2), encoding="utf-8")
        vr = qa_mod.run_qa(out_dir=vb, report_dir=reports_dir, case_label=f"v32_13_{vname}", save_locating_frames=False)
        vg = next(g for g in vr["gates"] if g["gate_id"] == "creative_brief_contract")
        return vr["overall_status"], vg["status"], vg["summary"]

    st_ok = _run_c13_variant("all_4_valid", json.loads(json.dumps(valid_cb)))
    cb_unexec = json.loads(json.dumps(valid_cb))
    cb_unexec["options"][2]["executable_with_available_assets"] = False
    st_unexec = _run_c13_variant("unexecutable", cb_unexec)

    cb_stale = json.loads(json.dumps(valid_cb))
    cb_stale["evidence"]["available_assets"]["app_ui"]["files"] = ["app/deleted_missing.html"]
    st_stale = _run_c13_variant("stale_asset", cb_stale)

    cb_few = json.loads(json.dumps(valid_cb))
    cb_few["options"] = cb_few["options"][:2]
    st_few = _run_c13_variant("too_few", cb_few)

    c13_ok = (
        st_ok[0] == "PASS" and st_ok[1] == "PASS"
        and st_unexec[0] == "REVIEW" and st_unexec[1] == "REVIEW"
        and st_stale[0] == "REVIEW" and st_stale[1] == "REVIEW" and "missing file on disk" in st_stale[2]
        and st_few[0] == "REVIEW" and st_few[1] == "REVIEW"
    )
    results["13_creative_brief_4_approaches_and_stale_asset"] = {
        "expected": "PASS_AND_REVIEW",
        "actual": "PASS_AND_REVIEW" if c13_ok else f"MISMATCH(ok={st_ok[:2]},unexec={st_unexec[:2]},stale={st_stale[:2]},few={st_few[:2]})",
        "matched": c13_ok,
        "subchecks": {"all_4_valid": st_ok, "unexecutable": st_unexec, "stale_asset": st_stale, "too_few": st_few},
    }

    ran_cases = [cid for cid in EXPECTED_CASE_IDS if cid in results and results[cid].get("status") != "SKIPPED"]
    skipped_cases = [cid for cid in EXPECTED_CASE_IDS if cid in results and results[cid].get("status") == "SKIPPED"]
    missing_cases = [cid for cid in EXPECTED_CASE_IDS if cid not in results]

    ran_ok = all(results[cid]["matched"] for cid in ran_cases)
    all_ok = ran_ok and (len(skipped_cases) == 0) and (len(missing_cases) == 0) and (len(results) == len(EXPECTED_CASE_IDS))
    summary = {
        "allow_partial": bool(allow_partial),
        "expected_case_count": len(EXPECTED_CASE_IDS),
        "ran_case_count": len(ran_cases),
        "skipped_cases": skipped_cases,
        "missing_cases": missing_cases,
        "all_ran_cases_matched": ran_ok,
        "all_cases_matched_expected": all_ok,
        "cases": results,
    }
    (out_root / "v31_falsepass_suite_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n=== v3.1 FALSE-PASS & NATIVE-CAPTURE SUITE SUMMARY ({len(ran_cases)}/{len(EXPECTED_CASE_IDS)} ran) ===")
    for cid in EXPECTED_CASE_IDS:
        v = results.get(cid)
        if not v:
            print(f"  MISS | {cid:45s} | missing")
        elif v.get("status") == "SKIPPED":
            print(f"  SKIP | {cid:45s} | expected={v['expected']:8s} actual=SKIPPED ({v.get('reason', '')})")
        else:
            print(f"  {'OK  ' if v['matched'] else 'FAIL'} | {cid:45s} | expected={v['expected']:8s} actual={v['actual']:8s}")
    if skipped_cases:
        print("SKIPPED_CASES:", skipped_cases)
    if missing_cases:
        print("MISSING_CASES:", missing_cases)
    print("ALL_V31_CASES_MATCHED:", all_ok)
    if allow_partial:
        if not ran_ok or missing_cases:
            sys.exit(1)
    elif not all_ok:
        sys.exit(1)
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Run 13-Case False-Pass (20Hz screen, +3dB gain) & Native-Capture Regression Suite")
    ap.add_argument("--wavetrim-build", type=Path, default=None, help="WaveTrim build dir for Case 03 +3dB counterexample")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--allow-partial", action="store_true", help="Permit omitting Case 03 when --wavetrim-build is absent (marks Case 03 SKIPPED and reports ran_ok)")
    args = ap.parse_args()
    run_v31_suite(args.wavetrim_build, args.out, allow_partial=args.allow_partial)


if __name__ == "__main__":
    main()
