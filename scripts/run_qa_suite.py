#!/usr/bin/env python3
"""Module 4 Self-Contained QA Proof Suite (Zero External Asset Path Dependencies).

Runs `verify_master_mp4.run_qa()` against 9 cases (positive, REVIEW, negative, sign-off invalidation):
  1. good_master_v2                 -> PASS   (clean 8s repaired master)
  2. tail_noise_v1_before           -> REVIEW (exposed 6.83-7.97s airflow hiss over fading BGM + audition WAVs)
  3. bad_wrong_fps_30               -> FAIL   (30fps re-encode)
  4. bad_wrong_bgm                  -> FAIL   (self-contained synthetic wrong BGM groove — zero external path!)
  5. bad_missing_key_foley          -> FAIL   (keycap_bottom_out @ edit f60 / 1.000s muted)
  6. bad_tail_flash_frame           -> FAIL   (bright white flash injected on edit f478 / 7.967s)
  7. bad_stale_cache                -> FAIL   (stale mix_manifest.json edit_cache_key)
  8. bad_missing_evidence           -> FAIL   (missing foley_only.mp4 & mix_manifest; NEVER ALL GATES PASSED)
  9. bad_signoff_invalidated_remix  -> REVIEW (valid v2 human listening sign-off invalidated after audio remix!)
"""
from __future__ import annotations
from pathlib import Path
import argparse
import json
import math
import shutil
import subprocess
import sys
import wave
import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import detect_toolchain  # noqa: E402
import mix_audio as mix_mod  # noqa: E402
import verify_master_mp4 as qa_mod  # noqa: E402


def _make_sparse_clone(src_build: Path, dst_dir: Path, include_files: list[str]) -> None:
    if dst_dir.exists():
        shutil.rmtree(dst_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)
    for rel in include_files:
        sp = src_build / rel
        if sp.exists():
            dp = dst_dir / rel
            dp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sp, dp)


def _write_wav(path: Path, arr: np.ndarray, sr: int = 48000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.round(np.clip(arr, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def _synth_wrong_bgm_wav(path: Path, total_sec: float = 8.0, sr: int = 48000) -> None:
    """Self-contained unrelated 128 BPM electronic synth groove (zero external files!)."""
    n = int(round(total_sec * sr))
    t = np.arange(n, dtype=np.float64) / sr
    beat_sec = 60.0 / 128.0
    phase = np.mod(t, beat_sec)
    kick = 0.35 * np.sin(2.0 * math.pi * (55.0 + 95.0 * np.exp(-phase / 0.035)) * phase) * np.exp(-phase / 0.09)
    chord = (
        0.12 * np.sin(2.0 * math.pi * 220.0 * t)
        + 0.10 * np.sin(2.0 * math.pi * 277.18 * t)
        + 0.09 * np.sin(2.0 * math.pi * 329.63 * t)
    ) * (0.6 + 0.4 * np.sin(2.0 * math.pi * (1.0 / (beat_sec * 2.0)) * t))
    mono = kick + chord
    # Smooth fade out over last 0.4s so ONLY BGM identity fails (not tail pop)
    fout = np.where(t >= total_sec - 0.4, 0.5 * (1.0 + np.cos(math.pi * np.clip((t - (total_sec - 0.4)) / 0.4, 0.0, 1.0))), 1.0)
    mono *= fout
    stereo = np.column_stack([mono * 0.96, mono * 1.0])
    _write_wav(path, stereo, sr)


def _synthesize_noisy_tail_pair(ffmpeg: str, build_dir: Path, dst_dir: Path) -> tuple[Path, Path, Path, Path]:
    """Synthesize the exact v1 exposed-airflow tail counterexample standalone from any clean build."""
    sr = 48000
    bgm = qa_mod.decode_audio_stereo(ffmpeg, build_dir / "audio" / "stem_bgm.wav", sr=sr)
    fol = qa_mod.decode_audio_stereo(ffmpeg, build_dir / "audio" / "stem_foley.wav", sr=sr)
    n = len(fol)

    # Inject v1-style broadband 280-2700Hz airflow hiss from 6.833s to 8.000s (late fade at 7.76s)
    start_s = int(round(6.833333 * sr))
    dur_n = n - start_s
    t = np.arange(dur_n, dtype=np.float64) / sr
    rng = np.random.default_rng(20260301)
    air = mix_mod.fft_bandpass(rng.standard_normal(dur_n), sr, 280.0, 2700.0, tilt_db_per_oct=-3.8)
    air /= max(float(np.max(np.abs(air))), 1e-9)
    ramp = 1.0 - (1.0 - np.clip(t / 0.32, 0.0, 1.0)) ** 3
    fstart = max(0.0, (dur_n / sr) - 0.24)
    fout = np.where(t >= fstart, 0.5 * (1.0 + np.cos(math.pi * np.clip((t - fstart) / 0.24, 0.0, 1.0))), 1.0)
    noisy_g3 = air * (0.12 + 0.88 * ramp) * fout * mix_mod.db_to_lin(-10.5)

    fol_v1 = fol.copy()
    fol_v1[start_s:, 0] = noisy_g3 * 0.62
    fol_v1[start_s:, 1] = noisy_g3 * 0.78
    mix_v1 = mix_mod.soft_true_peak_limit(bgm + fol_v1, ceiling_db=-1.2)

    dst_dir.mkdir(parents=True, exist_ok=True)
    stem_f_v1 = dst_dir / "stem_foley_noisy_tail.wav"
    mix_w_v1 = dst_dir / "master_mix_noisy_tail.wav"
    _write_wav(stem_f_v1, fol_v1, sr)
    _write_wav(mix_w_v1, mix_v1, sr)

    vid_src = build_dir / "mp4" / "snowtuft_film_master.mp4"
    m_mp4_v1 = dst_dir / "master_noisy_tail.mp4"
    f_mp4_v1 = dst_dir / "foley_noisy_tail.mp4"
    for wav_p, out_p in [(mix_w_v1, m_mp4_v1), (stem_f_v1, f_mp4_v1)]:
        subprocess.run([
            ffmpeg, "-y", "-v", "error", "-i", str(vid_src), "-i", str(wav_p),
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2", "-t", "8.0", "-movflags", "+faststart", str(out_p),
        ], check=True)
    return m_mp4_v1, f_mp4_v1, stem_f_v1, mix_w_v1


def run_suite(build_dir: Path, project_path: Path, suite_dir: Path) -> dict:
    tc = detect_toolchain.collect_report()
    ffmpeg = tc["ffmpeg"]["executable"]
    if not ffmpeg:
        raise RuntimeError("FFmpeg required")

    build_dir = build_dir.resolve()
    suite_dir = suite_dir.resolve()
    suite_dir.mkdir(parents=True, exist_ok=True)
    reports_dir = suite_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)

    master_v2 = build_dir / "mp4" / "snowtuft_film_master.mp4"
    foley_v2 = build_dir / "mp4" / "snowtuft_film_foley_only.mp4"

    # Always mux v1 noisy audio onto the current fixed BT.709 master video (-c:v copy) so Case 2 & 9 isolate ONLY tail audio!
    v1_ab_dir = build_dir / "m3_tail_fix_ab"
    if (v1_ab_dir / "stem_foley_v1_before.wav").exists() and (v1_ab_dir / "master_mix_v1_before.wav").exists():
        stem_foley_v1 = v1_ab_dir / "stem_foley_v1_before.wav"
        master_wav_v1 = v1_ab_dir / "master_mix_v1_before.wav"
        synth_dir = suite_dir / "remux_v1_noisy_tail"
        synth_dir.mkdir(parents=True, exist_ok=True)
        master_v1 = synth_dir / "master_noisy_tail_bt709.mp4"
        foley_v1 = synth_dir / "foley_noisy_tail_bt709.mp4"
        for wav_p, out_p in [(master_wav_v1, master_v1), (stem_foley_v1, foley_v1)]:
            subprocess.run([
                ffmpeg, "-y", "-v", "error", "-i", str(master_v2), "-i", str(wav_p),
                "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2", "-t", "8.0", "-movflags", "+faststart", str(out_p),
            ], check=True)
    else:
        master_v1, foley_v1, stem_foley_v1, master_wav_v1 = _synthesize_noisy_tail_pair(
            ffmpeg, build_dir, suite_dir / "synth_v1_noisy_tail"
        )

    base_clone_files = [
        "edit-plan.json",
        "edit/edit_frame_map.json",
        "edit/snowtuft_film_video_only.cache_key",
        "audio/mix_manifest.json",
        "audio/stem_bgm.wav",
        "audio/stem_foley.wav",
        "audio/master_mix.wav",
        "mp4/snowtuft_film_master.mp4",
        "mp4/snowtuft_film_foley_only.mp4",
        "overlays/bento_gears/overlay_manifest.json",
        "overlays/title_behind_dual/overlay_manifest.json",
    ]
    results = {}

    # 1. Good Master (clean 8s v2) -> MUST PASS all 13 gates
    r_good = qa_mod.run_qa(
        out_dir=build_dir, project_path=project_path,
        report_dir=reports_dir, case_label="01_good_master_v2",
    )
    results["01_good_master_v2"] = {
        "expected": "PASS",
        "actual": r_good["overall_status"],
        "banner": r_good["banner"],
        "matched": r_good["overall_status"] == "PASS",
        "non_pass_gates": [f"{g['gate_id']}:{g['status']}" for g in r_good["gates"] if g["status"] != "PASS"],
    }

    # 2. Tail Noise Before-Fix (v1) -> MUST REVIEW on tail_airflow_vs_bgm_balance + export audition WAVs
    v1_clone = suite_dir / "case_02_tail_v1_before"
    _make_sparse_clone(build_dir, v1_clone, [
        "edit-plan.json",
        "edit/edit_frame_map.json",
        "edit/snowtuft_film_video_only.cache_key",
        "audio/mix_manifest.json",
        "audio/stem_bgm.wav",
        "overlays/bento_gears/overlay_manifest.json",
        "overlays/title_behind_dual/overlay_manifest.json",
    ])
    r_v1 = qa_mod.run_qa(
        out_dir=v1_clone, project_path=project_path,
        master_mp4_override=master_v1, foley_mp4_override=foley_v1,
        stem_foley_override=stem_foley_v1, master_wav_override=master_wav_v1,
        report_dir=reports_dir, case_label="02_tail_noise_v1_before",
        save_locating_frames=False,
    )
    tail_gate = next(g for g in r_v1["gates"] if g["gate_id"] == "tail_airflow_vs_bgm_balance")
    results["02_tail_noise_v1_before"] = {
        "expected": "REVIEW",
        "actual": r_v1["overall_status"],
        "banner": r_v1["banner"],
        "matched": (r_v1["overall_status"] == "REVIEW" and tail_gate["status"] == "REVIEW"),
        "non_pass_gates": [f"{g['gate_id']}:{g['status']}" for g in r_v1["gates"] if g["status"] != "PASS"],
        "tail_evidence": tail_gate["evidence"],
    }

    # 3. Counterexample: Wrong Frame Rate (30fps) -> MUST FAIL video_container_cfr_bt709
    bad_fps_mp4 = suite_dir / "bad_wrong_fps_30.mp4"
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(master_v2),
        "-vf", "fps=30", "-c:v", "libx264", "-crf", "22", "-pix_fmt", "yuv420p",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-c:a", "copy", "-movflags", "+faststart", str(bad_fps_mp4),
    ], check=True)
    r_fps = qa_mod.run_qa(
        out_dir=build_dir, project_path=project_path,
        master_mp4_override=bad_fps_mp4, report_dir=reports_dir,
        case_label="03_bad_wrong_fps_30", save_locating_frames=False,
    )
    results["03_bad_wrong_fps_30"] = {
        "expected": "FAIL",
        "actual": r_fps["overall_status"],
        "banner": r_fps["banner"],
        "matched": (
            r_fps["overall_status"] == "FAIL"
            and any(g["gate_id"] == "video_container_cfr_bt709" and g["status"] == "FAIL" for g in r_fps["gates"])
        ),
        "non_pass_gates": [f"{g['gate_id']}:{g['status']}" for g in r_fps["gates"] if g["status"] != "PASS"],
    }

    # 4. Counterexample: Self-Contained Synthetic Wrong BGM (ZERO external path!) -> MUST FAIL bgm_track_identity_and_alignment
    wrong_bgm_wav = suite_dir / "synth_wrong_bgm.wav"
    _synth_wrong_bgm_wav(wrong_bgm_wav, total_sec=8.0, sr=48000)
    bad_bgm_mp4 = suite_dir / "bad_wrong_bgm.mp4"
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(master_v2), "-i", str(wrong_bgm_wav),
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
        "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2", "-t", "8.0", "-movflags", "+faststart", str(bad_bgm_mp4),
    ], check=True)
    r_bgm = qa_mod.run_qa(
        out_dir=build_dir, project_path=project_path,
        master_mp4_override=bad_bgm_mp4, report_dir=reports_dir,
        case_label="04_bad_wrong_bgm", save_locating_frames=False,
    )
    results["04_bad_wrong_bgm"] = {
        "expected": "FAIL",
        "actual": r_bgm["overall_status"],
        "banner": r_bgm["banner"],
        "matched": (
            r_bgm["overall_status"] == "FAIL"
            and any(g["gate_id"] == "bgm_track_identity_and_alignment" and g["status"] == "FAIL" for g in r_bgm["gates"])
        ),
        "non_pass_gates": [f"{g['gate_id']}:{g['status']}" for g in r_bgm["gates"] if g["status"] != "PASS"],
    }

    # 5. Counterexample: Missing Key Foley (mute keycap_bottom_out @ f60 / 1.000s) -> MUST FAIL key_foley_anchor_presence_and_sync
    sr = 48000
    f_arr = qa_mod.decode_audio_stereo(ffmpeg, build_dir / "audio" / "stem_foley.wav", sr=sr)
    f_arr[int(0.95 * sr) : int(1.10 * sr)] = 0.0
    bad_foley_wav = suite_dir / "bad_missing_key_foley.wav"
    bad_foley_mp4 = suite_dir / "bad_missing_key_foley.mp4"
    _write_wav(bad_foley_wav, f_arr, sr)
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(foley_v2), "-i", str(bad_foley_wav),
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
        "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2", "-t", "8.0", "-movflags", "+faststart", str(bad_foley_mp4),
    ], check=True)
    r_sfx = qa_mod.run_qa(
        out_dir=build_dir, project_path=project_path,
        foley_mp4_override=bad_foley_mp4, stem_foley_override=bad_foley_wav,
        report_dir=reports_dir, case_label="05_bad_missing_key_foley", save_locating_frames=False,
    )
    results["05_bad_missing_key_foley"] = {
        "expected": "FAIL",
        "actual": r_sfx["overall_status"],
        "banner": r_sfx["banner"],
        "matched": (
            r_sfx["overall_status"] == "FAIL"
            and any(g["gate_id"] == "key_foley_anchor_presence_and_sync" and g["status"] == "FAIL" for g in r_sfx["gates"])
        ),
        "non_pass_gates": [f"{g['gate_id']}:{g['status']}" for g in r_sfx["gates"] if g["status"] != "PASS"],
    }

    # 6. Counterexample: Tail Flash Frame (white flash on edit f478 / 7.967s) -> MUST FAIL tail_flash_frame_detector
    bad_flash_mp4 = suite_dir / "bad_tail_flash_frame.mp4"
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(master_v2),
        "-vf", "drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='eq(n,478)',scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
        "-c:v", "libx264", "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709:range=tv",
        "-crf", "18", "-pix_fmt", "yuv420p",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
        "-c:a", "copy", "-movflags", "+faststart", str(bad_flash_mp4),
    ], check=True)
    r_flash = qa_mod.run_qa(
        out_dir=build_dir, project_path=project_path,
        master_mp4_override=bad_flash_mp4, report_dir=reports_dir,
        case_label="06_bad_tail_flash_frame", save_locating_frames=False,
    )
    results["06_bad_tail_flash_frame"] = {
        "expected": "FAIL",
        "actual": r_flash["overall_status"],
        "banner": r_flash["banner"],
        "matched": (
            r_flash["overall_status"] == "FAIL"
            and any(g["gate_id"] == "tail_flash_frame_detector" and g["status"] == "FAIL" for g in r_flash["gates"])
        ),
        "non_pass_gates": [f"{g['gate_id']}:{g['status']}" for g in r_flash["gates"] if g["status"] != "PASS"],
    }

    # 7. Counterexample: Stale/Expired Cache -> MUST FAIL cache_freshness_and_manifest_integrity
    stale_dir = suite_dir / "case_07_stale_cache"
    _make_sparse_clone(build_dir, stale_dir, base_clone_files)
    mm_p = stale_dir / "audio" / "mix_manifest.json"
    mm = json.loads(mm_p.read_text(encoding="utf-8"))
    mm["edit_cache_key"] = "deadbeef0000old1"
    mm_p.write_text(json.dumps(mm, indent=2), encoding="utf-8")
    r_stale = qa_mod.run_qa(
        out_dir=stale_dir, project_path=project_path,
        report_dir=reports_dir, case_label="07_bad_stale_cache", save_locating_frames=False,
    )
    results["07_bad_stale_cache"] = {
        "expected": "FAIL",
        "actual": r_stale["overall_status"],
        "banner": r_stale["banner"],
        "matched": (
            r_stale["overall_status"] == "FAIL"
            and any(g["gate_id"] == "cache_freshness_and_manifest_integrity" and g["status"] == "FAIL" for g in r_stale["gates"])
        ),
        "non_pass_gates": [f"{g['gate_id']}:{g['status']}" for g in r_stale["gates"] if g["status"] != "PASS"],
    }

    # 8. Counterexample: Missing Required Evidence -> MUST FAIL & NEVER show ALL GATES PASSED
    miss_dir = suite_dir / "case_08_missing_evidence"
    _make_sparse_clone(build_dir, miss_dir, [
        "edit-plan.json",
        "edit/edit_frame_map.json",
        "audio/stem_bgm.wav",
        "audio/stem_foley.wav",
        "audio/master_mix.wav",
        "mp4/snowtuft_film_master.mp4",
    ])
    r_miss = qa_mod.run_qa(
        out_dir=miss_dir, project_path=project_path,
        report_dir=reports_dir, case_label="08_bad_missing_evidence", save_locating_frames=False,
    )
    results["08_bad_missing_evidence"] = {
        "expected": "FAIL",
        "actual": r_miss["overall_status"],
        "banner": r_miss["banner"],
        "matched": (
            r_miss["overall_status"] == "FAIL"
            and "ALL GATES PASSED" not in r_miss["banner"]
            and r_miss["summary_counts"]["MISSING_EVIDENCE"] >= 2
        ),
        "non_pass_gates": [f"{g['gate_id']}:{g['status']}" for g in r_miss["gates"] if g["status"] != "PASS"],
    }

    # 9. Sign-Off Invalidation Proof: Valid sign-off bound to v2 audio MUST invalidate after a remix!
    so_dir = suite_dir / "case_09_signoff_invalidation"
    _make_sparse_clone(build_dir, so_dir, base_clone_files)
    plan_doc = json.loads((so_dir / "edit-plan.json").read_text(encoding="utf-8"))
    old_signoff = {
        "schema_version": "3.0",
        "edit_cache_key": plan_doc["edit"]["edit_cache_key"],
        "master_mix_sha256": qa_mod.sha256_file(so_dir / "audio" / "master_mix.wav"),
        "stem_foley_sha256": qa_mod.sha256_file(so_dir / "audio" / "stem_foley.wav"),
        "reviewed_by": "user_human_audition",
        "reviewed_at": "2026-12-01T22:33:39+08:00",
        "approved": True,
    }
    (so_dir / "audio" / "human_listening_signoff.json").write_text(json.dumps(old_signoff, indent=2), encoding="utf-8")
    # Now simulate a remix (changing audio bytes by even 0.5 dB / swapping tail without re-signing!)
    shutil.copy2(master_wav_v1, so_dir / "audio" / "master_mix.wav")
    shutil.copy2(stem_foley_v1, so_dir / "audio" / "stem_foley.wav")
    shutil.copy2(master_v1, so_dir / "mp4" / "snowtuft_film_master.mp4")
    shutil.copy2(foley_v1, so_dir / "mp4" / "snowtuft_film_foley_only.mp4")
    r_so = qa_mod.run_qa(
        out_dir=so_dir, project_path=project_path,
        report_dir=reports_dir, case_label="09_bad_signoff_invalidated_remix", save_locating_frames=False,
    )
    so_gate = next(g for g in r_so["gates"] if g["gate_id"] == "tail_airflow_vs_bgm_balance")
    results["09_bad_signoff_invalidated_remix"] = {
        "expected": "REVIEW",
        "actual": r_so["overall_status"],
        "banner": r_so["banner"],
        "matched": (
            r_so["overall_status"] == "REVIEW"
            and so_gate["evidence"].get("signoff_status") == "INVALIDATED_AUDIO_CHANGED"
        ),
        "signoff_status": so_gate["evidence"].get("signoff_status"),
        "non_pass_gates": [f"{g['gate_id']}:{g['status']}" for g in r_so["gates"] if g["status"] != "PASS"],
    }

    # 10. Regression: Missing color_primaries / color_transfer (exact defect found by external audit!) -> MUST FAIL
    bad_color_mp4 = suite_dir / "bad_missing_primaries_trc.mp4"
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(master_v2),
        "-vf", "setparams=color_primaries=unknown:color_trc=unknown:colorspace=bt709:range=limited",
        "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
        "-colorspace", "bt709", "-color_range", "tv",
        "-c:a", "copy", "-movflags", "+faststart", str(bad_color_mp4),
    ], check=True)
    r_col = qa_mod.run_qa(
        out_dir=build_dir, project_path=project_path,
        master_mp4_override=bad_color_mp4, report_dir=reports_dir,
        case_label="10_bad_missing_primaries_trc", save_locating_frames=True,
    )
    col_gate = next(g for g in r_col["gates"] if g["gate_id"] == "video_container_cfr_bt709")
    results["10_bad_missing_primaries_trc"] = {
        "expected": "FAIL",
        "actual": r_col["overall_status"],
        "banner": r_col["banner"],
        "matched": (
            r_col["overall_status"] == "FAIL"
            and col_gate["status"] == "FAIL"
            and "color_primaries" in col_gate["summary"]
            and "color_transfer" in col_gate["summary"]
        ),
        "non_pass_gates": [f"{g['gate_id']}:{g['status']}" for g in r_col["gates"] if g["status"] != "PASS"],
        "summary": col_gate["summary"],
        "evidence_frame": next((g["evidence"]["clips"][0]["locating_png"] for g in r_col["gates"] if g["gate_id"] == "shot_duration_distribution"), None),
    }

    # 11. Regression: Climax Sustained Stagnation (2.0s frozen plateau at 5.5-7.5s) -> MUST REVIEW rhythm_stagnation_check
    bad_stag_mp4 = suite_dir / "bad_climax_stagnation.mp4"
    # Clone frame 329 for 120 frames (2.00s frozen plateau across 5.50s..7.50s) inside exact 480-frame 60fps BT.709 clip
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(master_v2),
        "-filter_complex",
        "[0:v]trim=start_frame=0:end_frame=330,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop=120[v0];"
        "[0:v]trim=start_frame=450:end_frame=480,setpts=PTS-STARTPTS[v1];"
        "[v0][v1]concat=n=2:v=1:a=0,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
        "setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709[vout]",
        "-map", "[vout]", "-map", "0:a:0", "-r", "60",
        "-c:v", "libx264", "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709:range=tv",
        "-crf", "18", "-pix_fmt", "yuv420p",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
        "-c:a", "copy", "-movflags", "+faststart", str(bad_stag_mp4),
    ], check=True)
    r_stag = qa_mod.run_qa(
        out_dir=build_dir, project_path=project_path,
        master_mp4_override=bad_stag_mp4, report_dir=reports_dir,
        case_label="11_bad_climax_stagnation", save_locating_frames=True,
    )
    stag_gate = next(g for g in r_stag["gates"] if g["gate_id"] == "rhythm_stagnation_check")
    results["11_bad_climax_stagnation"] = {
        "expected": "REVIEW",
        "actual": r_stag["overall_status"],
        "banner": r_stag["banner"],
        "matched": (r_stag["overall_status"] == "REVIEW" and stag_gate["status"] == "REVIEW"),
        "non_pass_gates": [f"{g['gate_id']}:{g['status']}" for g in r_stag["gates"] if g["status"] != "PASS"],
        "summary": stag_gate["summary"],
        "evidence_frame": stag_gate["evidence"].get("locating_png"),
    }

    # 12. Regression: Chinese Subtitle Overflow (oversized Chinese text clipping top & right frame boundaries) -> MUST FAIL
    bad_sub_mp4 = suite_dir / "bad_chinese_subtitle_overflow.mp4"
    vf_overflow = (
        "drawtext=fontfile='C\\:/Windows/Fonts/msyhbd.ttc':"
        "text='超长失控中文主标题越界溢出顶端与右边缘测试':"
        "x=420:y=-18:fontsize=118:fontcolor=white:enable='between(n,360,479)',"
        "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
        "setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
    )
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(master_v2),
        "-vf", vf_overflow,
        "-c:v", "libx264", "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709:range=tv",
        "-crf", "18", "-pix_fmt", "yuv420p",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
        "-c:a", "copy", "-movflags", "+faststart", str(bad_sub_mp4),
    ], check=True)
    r_sub = qa_mod.run_qa(
        out_dir=build_dir, project_path=project_path,
        master_mp4_override=bad_sub_mp4, report_dir=reports_dir,
        case_label="12_bad_chinese_subtitle_overflow", save_locating_frames=True,
    )
    sub_gate = next(g for g in r_sub["gates"] if g["gate_id"] == "chinese_typography_legibility")
    results["12_bad_chinese_subtitle_overflow"] = {
        "expected": "FAIL",
        "actual": r_sub["overall_status"],
        "banner": r_sub["banner"],
        "matched": (r_sub["overall_status"] == "FAIL" and sub_gate["status"] == "FAIL"),
        "non_pass_gates": [f"{g['gate_id']}:{g['status']}" for g in r_sub["gates"] if g["status"] != "PASS"],
        "summary": sub_gate["summary"],
        "evidence_frame": sub_gate["evidence"]["overlays"][-1].get("locating_png"),
        "evidence_strip_390px": sub_gate["evidence"].get("phone_390px_strip_png"),
    }

    all_ok = all(v["matched"] for v in results.values())
    summary = {"all_cases_matched_expected": all_ok, "cases": results}
    (suite_dir / "qa_suite_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n=== 12-CASE SELF-CONTAINED QA SUITE SUMMARY ===")
    for k, v in results.items():
        print(f"  {'OK  ' if v['matched'] else 'FAIL'} | {k:34s} | expected={v['expected']:6s} actual={v['actual']:6s} | non_pass={v['non_pass_gates']}")
    print("ALL_CASES_MATCHED:", all_ok)
    if not all_ok:
        sys.exit(1)
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Run Module 4 9-case self-contained QA suite")
    ap.add_argument("--build", type=Path, required=True)
    ap.add_argument("--project", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    run_suite(args.build, args.project, args.out)


if __name__ == "__main__":
    main()
