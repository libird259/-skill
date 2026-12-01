#!/usr/bin/env python3
"""Module 4 QA Proof Suite — Good Master + Real Tail-Noise REVIEW + 6 Negative Counterexamples.

Runs `verify_master_mp4.run_qa()` against:
  1. good_master_v2       -> PASS   (locked 8s repaired master + human listening sign-off)
  2. tail_noise_v1_before -> REVIEW (real pre-fix 6.83-7.97s airflow overpowering fading BGM + audition WAVs)
  3. bad_wrong_fps_30     -> FAIL   (30fps re-encode)
  4. bad_wrong_bgm        -> FAIL   (wrong soundtrack muxed into master)
  5. bad_missing_key_foley-> FAIL   (keycap_bottom_out @ edit f60 / 1.000s muted)
  6. bad_tail_flash_frame -> FAIL   (bright white flash injected on edit f478 / 7.967s)
  7. bad_stale_cache      -> FAIL   (stale mix_manifest.json edit_cache_key)
  8. bad_missing_evidence -> FAIL   (missing foley_only.mp4 & mix_manifest.json; MUST NOT print ALL GATES PASSED)
"""
from __future__ import annotations
from pathlib import Path
import argparse
import json
import shutil
import subprocess
import sys
import wave
import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import detect_toolchain  # noqa: E402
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


def run_suite(build_dir: Path, project_path: Path, suite_dir: Path, alt_bgm: Path | None = None) -> dict:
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
    v1_ab_dir = build_dir / "m3_tail_fix_ab"
    master_v1 = v1_ab_dir / "snowtuft_film_master_v1_before.mp4"
    foley_v1 = v1_ab_dir / "snowtuft_film_foley_only_v1_before.mp4"
    stem_foley_v1 = v1_ab_dir / "stem_foley_v1_before.wav"
    master_wav_v1 = v1_ab_dir / "master_mix_v1_before.wav"

    results = {}

    # 1. Good Master (locked 8s v2) -> MUST PASS
    r_good = qa_mod.run_qa(
        out_dir=build_dir,
        project_path=project_path,
        report_dir=reports_dir,
        case_label="01_good_master_v2",
    )
    results["01_good_master_v2"] = {
        "expected": "PASS",
        "actual": r_good["overall_status"],
        "banner": r_good["banner"],
        "matched": r_good["overall_status"] == "PASS",
        "non_pass_gates": [g["gate_id"] for g in r_good["gates"] if g["status"] != "PASS"],
    }

    # 2. Real Tail Noise Before-Fix (v1) -> MUST REVIEW on tail_airflow_vs_bgm_balance (and emit audition WAVs)
    v1_clone = suite_dir / "case_02_tail_v1_before"
    _make_sparse_clone(build_dir, v1_clone, [
        "edit-plan.json",
        "edit/edit_frame_map.json",
        "edit/snowtuft_film_video_only.cache_key",
        "audio/mix_manifest.json",
        "audio/stem_bgm.wav",
    ])
    # Deliberately omit human_listening_signoff.json in v1_clone because v1 was REJECTED by human listening!
    r_v1 = qa_mod.run_qa(
        out_dir=v1_clone,
        project_path=project_path,
        master_mp4_override=master_v1,
        foley_mp4_override=foley_v1,
        stem_foley_override=stem_foley_v1,
        master_wav_override=master_wav_v1,
        report_dir=reports_dir,
        case_label="02_tail_noise_v1_before",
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
        master_mp4_override=bad_fps_mp4, report_dir=reports_dir, case_label="03_bad_wrong_fps_30",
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

    # 4. Counterexample: Wrong BGM -> MUST FAIL bgm_track_identity_and_alignment
    bad_bgm_mp4 = suite_dir / "bad_wrong_bgm.mp4"
    wrong_audio = alt_bgm if (alt_bgm and alt_bgm.exists()) else None
    if wrong_audio:
        subprocess.run([
            ffmpeg, "-y", "-v", "error", "-i", str(master_v2), "-i", str(wrong_audio),
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2",
            "-af", "afade=t=out:st=7.6:d=0.4", "-t", "8.0", "-movflags", "+faststart", str(bad_bgm_mp4),
        ], check=True)
    else:
        # Fallback: generate a completely unrelated 220Hz/330Hz chord track
        subprocess.run([
            ffmpeg, "-y", "-v", "error", "-i", str(master_v2),
            "-f", "lavfi", "-i", "sine=f=220:r=48000:d=8.0",
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2",
            "-af", "volume=-14dB,afade=t=out:st=7.6:d=0.4", "-t", "8.0", "-movflags", "+faststart", str(bad_bgm_mp4),
        ], check=True)
    r_bgm = qa_mod.run_qa(
        out_dir=build_dir, project_path=project_path,
        master_mp4_override=bad_bgm_mp4, report_dir=reports_dir, case_label="04_bad_wrong_bgm",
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

    # 5. Counterexample: Missing Key Foley (mute keycap_bottom_out @ 1.000s / edit f60) -> MUST FAIL key_foley_anchor_presence_and_sync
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
        report_dir=reports_dir, case_label="05_bad_missing_key_foley",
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

    # 6. Counterexample: Tail Flash Frame (white flash injected on edit f478 / 7.967s) -> MUST FAIL tail_flash_frame_detector
    bad_flash_mp4 = suite_dir / "bad_tail_flash_frame.mp4"
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(master_v2),
        "-vf", "drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='eq(n,478)'",
        "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-c:a", "copy", "-movflags", "+faststart", str(bad_flash_mp4),
    ], check=True)
    r_flash = qa_mod.run_qa(
        out_dir=build_dir, project_path=project_path,
        master_mp4_override=bad_flash_mp4, report_dir=reports_dir, case_label="06_bad_tail_flash_frame",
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
    _make_sparse_clone(build_dir, stale_dir, [
        "edit-plan.json",
        "edit/edit_frame_map.json",
        "edit/snowtuft_film_video_only.cache_key",
        "audio/mix_manifest.json",
        "audio/stem_bgm.wav",
        "audio/stem_foley.wav",
        "audio/master_mix.wav",
        "audio/human_listening_signoff.json",
        "mp4/snowtuft_film_master.mp4",
        "mp4/snowtuft_film_foley_only.mp4",
    ])
    mm_p = stale_dir / "audio" / "mix_manifest.json"
    mm = json.loads(mm_p.read_text(encoding="utf-8"))
    mm["edit_cache_key"] = "deadbeef0000old1"
    mm_p.write_text(json.dumps(mm, indent=2), encoding="utf-8")
    r_stale = qa_mod.run_qa(
        out_dir=stale_dir, project_path=project_path,
        report_dir=reports_dir, case_label="07_bad_stale_cache",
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

    # 8. Counterexample: Missing Required Evidence (no foley_only.mp4, no mix_manifest.json) -> MUST NOT show ALL GATES PASSED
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
        report_dir=reports_dir, case_label="08_bad_missing_evidence",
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

    all_ok = all(v["matched"] for v in results.values())
    summary = {"all_cases_matched_expected": all_ok, "cases": results}
    (suite_dir / "qa_suite_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n=== QA SUITE SUMMARY ===")
    for k, v in results.items():
        print(f"  {'OK  ' if v['matched'] else 'FAIL'} | {k:26s} | expected={v['expected']:6s} actual={v['actual']:6s} | non_pass={v['non_pass_gates']}")
    print("ALL_CASES_MATCHED:", all_ok)
    if not all_ok:
        sys.exit(1)
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Run Module 4 8-case positive/review/negative QA suite")
    ap.add_argument("--build", type=Path, required=True)
    ap.add_argument("--project", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--alt-bgm", type=Path, default=None)
    args = ap.parse_args()
    run_suite(args.build, args.project, args.out, args.alt_bgm)


if __name__ == "__main__":
    main()
