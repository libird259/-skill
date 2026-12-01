#!/usr/bin/env python3
"""apple-product-film v3.0 Automated QA Gate Engine (PASS / REVIEW / FAIL).

Verifies an assembled Module 3 delivery against `edit-plan.json` and produces both
structured JSON (`qa_report.json`) and readable Markdown (`qa_report.md`).

Design guarantees:
- Strict tri-state verdict: PASS | REVIEW | FAIL.
- NEVER prints `ALL GATES PASSED` when any required artifact is missing, or any gate
  is `MISSING_EVIDENCE`, `REVIEW`, or `FAIL`.
- Reports exact failing gate ID, timestamp/frame, and numeric evidence for:
  1. Required evidence completeness
  2. Video container (+faststart), CFR frame rate, frame count, H.264/yuv420p/BT.709, -xerror decode
  3. Audio stream spec, decoded A/V duration alignment, WAV stem zero-point length, LUFS & true peak
  4. BGM track identity & alignment (catches wrong music / shifted offset)
  5. Hero Foley anchor presence & sub-frame sync (catches missing key SFX or drift)
  6. Tail flash-frame detector (catches single-frame white/black/glitch flash near end)
  7. Tail truncation & last SFX check (catches abrupt end-of-stream pop)
  8. Cache freshness & manifest integrity (catches stale/expired cache after input edits)
  9. Tail Foley-vs-BGM perceptual balance (marks REVIEW + exports matched-gain audition WAVs
     when sustained Foley/airflow overpowers a fading BGM tail — general acoustic rule,
     never hardcoding product-specific filter cutoffs).
"""
from __future__ import annotations
from pathlib import Path
import argparse
import hashlib
import json
import math
import re
import struct
import subprocess
import sys
import wave
import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import detect_toolchain  # noqa: E402
import assemble_edit as edit_mod  # noqa: E402
import mix_audio as mix_mod  # noqa: E402

_TC_CACHE: dict | None = None


def _get_toolchain() -> dict:
    global _TC_CACHE
    if _TC_CACHE is None:
        _TC_CACHE = detect_toolchain.collect_report()
    return _TC_CACHE


def iter_atoms(blob: bytes):
    pos = 0
    while pos + 8 <= len(blob):
        size, kind = struct.unpack_from(">I4s", blob, pos)
        hdr = 8
        if size == 1:
            size = struct.unpack_from(">Q", blob, pos + 8)[0]
            hdr = 16
        elif size == 0:
            size = len(blob) - pos
        if size < hdr:
            raise ValueError(f"Invalid MP4 atom size at {pos}: {kind!r}")
        yield kind.decode("latin1"), blob[pos + hdr : pos + size]
        pos += size


def check_faststart(mp4: Path) -> tuple[bool, list[str]]:
    data = mp4.read_bytes()
    names = [k for k, _ in iter_atoms(data)]
    ok = ("moov" in names and "mdat" in names and names.index("moov") < names.index("mdat"))
    return ok, names


def decode_audio_stereo(ffmpeg: str, path: Path, sr: int = 48000) -> np.ndarray:
    cmd = [ffmpeg, "-v", "error", "-i", str(path), "-vn", "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"]
    raw = subprocess.check_output(cmd)
    arr = np.frombuffer(raw, dtype=np.float32).astype(np.float64)
    n = len(arr) // 2
    return arr[: n * 2].reshape(n, 2)


def write_wav_pcm16(path: Path, stereo: np.ndarray, sr: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.round(np.clip(stereo, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rms_db(x: np.ndarray) -> float:
    if len(x) == 0:
        return -120.0
    return round(float(20.0 * math.log10(max(float(np.sqrt(np.mean(x ** 2))), 1e-9))), 2)


def band_rms_db(mono: np.ndarray, sr: int, lo_hz: float, hi_hz: float) -> float:
    if len(mono) < 64:
        return -120.0
    win = np.hanning(len(mono))
    sp = np.abs(np.fft.rfft(mono * win)) / len(mono)
    fr = np.fft.rfftfreq(len(mono), 1.0 / sr)
    mask = (fr >= lo_hz) & (fr <= hi_hz)
    if not np.any(mask):
        return -120.0
    val = float(np.sqrt(np.mean(sp[mask] ** 2)))
    return round(float(20.0 * math.log10(max(val, 1e-12))), 2)


def max_corr_with_lag(a: np.ndarray, b: np.ndarray, max_lag: int = 240, step: int = 4) -> tuple[float, int]:
    n = min(len(a), len(b))
    if n < max_lag * 2 + 1000:
        return 0.0, 0
    a_c = a[max_lag : n - max_lag]
    a_c = a_c - np.mean(a_c)
    na = float(np.linalg.norm(a_c))
    if na < 1e-9:
        return 0.0, 0
    best_r, best_lag = -1.0, 0
    for lag in range(-max_lag, max_lag + 1, step):
        b_c = b[max_lag + lag : n - max_lag + lag]
        b_c = b_c - np.mean(b_c)
        nb = float(np.linalg.norm(b_c))
        if nb < 1e-9:
            continue
        r = float(np.dot(a_c, b_c) / (na * nb))
        if r > best_r:
            best_r, best_lag = r, lag
    return round(best_r, 4), best_lag


def run_qa(
    out_dir: Path,
    project_path: Path | None = None,
    master_mp4_override: Path | None = None,
    foley_mp4_override: Path | None = None,
    stem_foley_override: Path | None = None,
    stem_bgm_override: Path | None = None,
    master_wav_override: Path | None = None,
    report_dir: Path | None = None,
    case_label: str = "delivery",
) -> dict:
    tc = _get_toolchain()
    ffmpeg = tc["ffmpeg"]["executable"]
    ffprobe = tc["ffprobe"]
    if not ffmpeg or not ffprobe:
        raise RuntimeError("FFmpeg / ffprobe required for v3.0 QA")

    out_dir = out_dir.resolve()
    rep_dir = (report_dir or (out_dir / "qa")).resolve()
    rep_dir.mkdir(parents=True, exist_ok=True)

    plan_path = out_dir / "edit-plan.json"
    gates: list[dict] = []

    def add_gate(
        gate_id: str,
        status: str,
        summary: str,
        evidence: dict,
        required: bool = True,
        timestamp_sec: float | list[float] | None = None,
        frame: int | list[int] | None = None,
    ) -> None:
        gates.append({
            "gate_id": gate_id,
            "required": required,
            "status": status,
            "timestamp_sec": timestamp_sec,
            "frame": frame,
            "summary": summary,
            "evidence": evidence,
        })

    if not plan_path.exists():
        add_gate(
            "required_evidence_completeness",
            "MISSING_EVIDENCE",
            f"Missing compiled edit-plan.json at {plan_path}",
            {"missing": [str(plan_path)]},
        )
        return _finalize_report(rep_dir, case_label, tc, gates, None)

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    ed = plan.get("edit")
    if not ed:
        add_gate(
            "required_evidence_completeness",
            "MISSING_EVIDENCE",
            "edit-plan.json does not contain a compiled 'edit' block",
            {"plan_path": str(plan_path)},
        )
        return _finalize_report(rep_dir, case_label, tc, gates, plan)

    fps = int(plan["fps"])
    sr = int(plan["audio_sample_rate"])
    exp_w, exp_h = int(plan["resolution"][0]), int(plan["resolution"][1])
    exp_frames = int(ed["total_frames"])
    exp_samples = int(ed["total_audio_samples"])
    exp_sec = round(exp_frames / fps, 4)
    master_id = ed["master_id"]

    master_mp4 = (master_mp4_override or (out_dir / "mp4" / f"{master_id}_master.mp4")).resolve()
    foley_mp4 = (foley_mp4_override or (out_dir / "mp4" / f"{master_id}_foley_only.mp4")).resolve()
    frame_map_path = out_dir / "edit" / "edit_frame_map.json"
    mix_manifest_path = out_dir / "audio" / "mix_manifest.json"
    stem_bgm_wav = (stem_bgm_override or (out_dir / "audio" / "stem_bgm.wav")).resolve()
    stem_foley_wav = (stem_foley_override or (out_dir / "audio" / "stem_foley.wav")).resolve()
    master_wav = (master_wav_override or (out_dir / "audio" / "master_mix.wav")).resolve()

    # Gate 1: Required evidence completeness
    req_files = {
        "master_mp4": master_mp4,
        "foley_only_mp4": foley_mp4,
        "edit_plan": plan_path,
        "edit_frame_map": frame_map_path,
        "mix_manifest": mix_manifest_path,
        "stem_bgm_wav": stem_bgm_wav,
        "stem_foley_wav": stem_foley_wav,
        "master_mix_wav": master_wav,
    }
    missing = {k: str(v) for k, v in req_files.items() if not v.exists()}
    if missing:
        add_gate(
            "required_evidence_completeness",
            "MISSING_EVIDENCE",
            f"Missing {len(missing)} required delivery artifact(s): {', '.join(missing.keys())}",
            {"missing": missing},
        )
    else:
        add_gate(
            "required_evidence_completeness",
            "PASS",
            f"All {len(req_files)} required delivery artifacts exist on disk.",
            {"checked_count": len(req_files)},
        )

    # Gate 2: Video container (+faststart), CFR frame rate, frame count, BT.709, -xerror decode
    master_probe = None
    if not master_mp4.exists():
        add_gate("video_container_cfr_bt709", "MISSING_EVIDENCE", "master_mp4 missing", {"path": str(master_mp4)})
    else:
        master_probe = edit_mod.ffprobe_streams(ffprobe, master_mp4)
        probe = master_probe
        fs_ok, atoms = check_faststart(master_mp4)
        dec = subprocess.run([ffmpeg, "-v", "error", "-xerror", "-i", str(master_mp4), "-f", "null", "-"], capture_output=True, text=True)
        v = probe["video"]
        # Also query avg_frame_rate directly
        avg_out = subprocess.check_output(
            [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate", "-of", "default=nw=1:nk=1", str(master_mp4)],
            text=True,
        ).strip()
        errs = []
        if not fs_ok:
            errs.append(f"moov not before mdat (atoms={atoms})")
        if v["width"] != exp_w or v["height"] != exp_h:
            errs.append(f"resolution {v['width']}x{v['height']} != {exp_w}x{exp_h}")
        if v["r_frame_rate"] != f"{fps}/1" or avg_out != f"{fps}/1":
            errs.append(f"frame rate r={v['r_frame_rate']} avg={avg_out} != {fps}/1 CFR")
        if v["nb_read_frames"] != exp_frames:
            errs.append(f"frame count {v['nb_read_frames']} != expected {exp_frames}")
        if v["codec"] != "h264" or v["pix_fmt"] != "yuv420p" or v["color_space"] != "bt709":
            errs.append(f"codec/color {v['codec']}/{v['pix_fmt']}/{v['color_space']} != h264/yuv420p/bt709")
        if dec.returncode != 0:
            errs.append(f"ffmpeg -xerror decode failed: {dec.stderr.strip()[:200]}")

        add_gate(
            "video_container_cfr_bt709",
            "PASS" if not errs else "FAIL",
            "Video container, 60/1 CFR, BT.709, and strict decode OK." if not errs else "; ".join(errs),
            {
                "faststart": fs_ok,
                "video": v,
                "avg_frame_rate": avg_out,
                "expected_fps": f"{fps}/1",
                "expected_frames": exp_frames,
                "xerror_rc": dec.returncode,
            },
        )

    # Gate 3: Audio stream spec, decoded A/V duration, WAV stems, LUFS & True Peak
    master_st = None
    foley_st = None
    bgm_st = None
    if not master_mp4.exists():
        add_gate("audio_stream_loudness_and_duration", "MISSING_EVIDENCE", "master_mp4 missing", {})
    else:
        probe = master_probe or edit_mod.ffprobe_streams(ffprobe, master_mp4)
        a = probe.get("audio")
        master_st = decode_audio_stereo(ffmpeg, master_mp4, sr=sr)
        dec_aud_sec = round(len(master_st) / sr, 4)
        loud = mix_mod.measure_loudness_ebur128(ffmpeg, master_mp4)
        a_errs = []
        if not a:
            a_errs.append("no audio stream present in master_mp4")
        else:
            if a["codec"] != "aac" or a["sample_rate"] != sr or a["channels"] != 2:
                a_errs.append(f"audio spec {a['codec']}/{a['sample_rate']}Hz/{a['channels']}ch != aac/{sr}Hz/2ch")
            if abs(dec_aud_sec - exp_sec) > 0.03:
                a_errs.append(f"decoded audio duration {dec_aud_sec}s != expected {exp_sec}s")
        lufs = loud.get("integrated_lufs")
        tp = loud.get("true_peak_dbfs")
        if lufs is None or not (-24.0 <= lufs <= -9.0):
            a_errs.append(f"integrated LUFS {lufs} outside [-24.0, -9.0]")
        if tp is None or tp > -1.0:
            a_errs.append(f"true peak {tp} dBFS exceeds -1.0 dBTP ceiling")

        stem_info = {}
        for nm, sp in [("stem_bgm.wav", stem_bgm_wav), ("stem_foley.wav", stem_foley_wav), ("master_mix.wav", master_wav)]:
            if not sp.exists():
                a_errs.append(f"missing stem {nm}")
            else:
                with wave.open(str(sp), "rb") as wf:
                    nf, wsr, nch = wf.getnframes(), wf.getframerate(), wf.getnchannels()
                stem_info[nm] = {"samples": nf, "sr": wsr, "ch": nch, "dur_sec": round(nf / wsr, 4)}
                if nf != exp_samples or wsr != sr or nch != 2:
                    a_errs.append(f"{nm} length/spec mismatch ({nf} @ {wsr}Hz/{nch}ch != {exp_samples} @ {sr}Hz/2ch)")

        add_gate(
            "audio_stream_loudness_and_duration",
            "PASS" if not a_errs else "FAIL",
            f"Audio 48kHz stereo AAC, {dec_aud_sec}s, {lufs} LUFS, {tp} dBTP, and 3 zero-aligned WAV stems OK." if not a_errs else "; ".join(a_errs),
            {"audio_stream": a, "decoded_audio_sec": dec_aud_sec, "loudness": loud, "stems": stem_info},
        )

    # Gate 4: BGM track identity & alignment (catches wrong BGM or shifted track!)
    if master_st is None or not stem_bgm_wav.exists():
        add_gate("bgm_track_identity_and_alignment", "MISSING_EVIDENCE", "Need both master_mp4 and stem_bgm.wav to verify BGM identity", {})
    else:
        bgm_st = decode_audio_stereo(ffmpeg, stem_bgm_wav, sr=sr)
        # Downsample 4x -> 12kHz for fast lag correlation over the main BGM groove (2.7s..7.4s)
        ds = 4
        m_12k = master_st.mean(axis=1)[::ds]
        b_12k = bgm_st.mean(axis=1)[::ds]
        w0 = min(len(m_12k), int(2.70 * (sr // ds)))
        w1 = min(len(m_12k), len(b_12k), int(7.40 * (sr // ds)))
        corr_master_bgm, lag_mb = max_corr_with_lag(b_12k[w0:w1], m_12k[w0:w1], max_lag=240, step=4)
        lag_mb_ms = round(lag_mb / (sr / ds) * 1000.0, 2)

        bgm_cfg = ed["audio"]["bgm"]
        bgm_src = Path(bgm_cfg.get("resolved_path", "")) if bgm_cfg.get("resolved_path") else None
        corr_stem_src = None
        if bgm_src and bgm_src.exists():
            raw_ref = mix_mod.decode_bgm_stereo(ffmpeg, bgm_src, float(bgm_cfg.get("offset_sec", 0.0)), exp_samples, sr)
            r_12k = raw_ref.mean(axis=1)[::ds]
            corr_stem_src, _ = max_corr_with_lag(r_12k[w0:w1], b_12k[w0:w1], max_lag=240, step=4)

        b_errs = []
        if corr_master_bgm < 0.72:
            b_errs.append(f"master_mp4 vs stem_bgm.wav correlation too low ({corr_master_bgm} < 0.72 — wrong BGM or mismatched mix!)")
        if abs(lag_mb_ms) > 16.7:
            b_errs.append(f"master_mp4 BGM lag {lag_mb_ms} ms exceeds 1 frame")
        if corr_stem_src is not None and corr_stem_src < 0.85:
            b_errs.append(f"stem_bgm.wav vs source BGM correlation too low ({corr_stem_src} < 0.85)")

        add_gate(
            "bgm_track_identity_and_alignment",
            "PASS" if not b_errs else "FAIL",
            f"BGM identity & sync verified (master↔stem r={corr_master_bgm}, lag={lag_mb_ms}ms, stem↔src r={corr_stem_src})." if not b_errs else "; ".join(b_errs),
            {
                "window_sec": [2.7, 7.4],
                "corr_master_vs_stem_bgm": corr_master_bgm,
                "lag_master_vs_stem_ms": lag_mb_ms,
                "corr_stem_bgm_vs_source": corr_stem_src,
                "source_bgm_present": bool(bgm_src and bgm_src.exists()),
            },
            timestamp_sec=[2.7, 7.4] if b_errs else None,
        )

    # Gate 5: Hero Foley anchor presence & sub-frame sync (catches missing key SFX or drift!)
    if not foley_mp4.exists():
        add_gate(
            "key_foley_anchor_presence_and_sync",
            "MISSING_EVIDENCE",
            f"Missing foley_only MP4 ({foley_mp4}); cannot verify isolated key Foley anchors.",
            {"expected_path": str(foley_mp4)},
        )
    else:
        foley_st = decode_audio_stereo(ffmpeg, foley_mp4, sr=sr)
        f_mono = foley_st.mean(axis=1)
        hero_cues = [
            c for c in ed["audio"]["foley_cues"]
            if c.get("end_source_local_frame") is None and float(c.get("gain_db", -20.0)) >= -6.0
        ]
        cue_results = []
        f_errs = []
        fail_times = []
        fail_frames = []
        for cue in hero_cues:
            anchor = float(cue["time_sec"])
            ef = int(cue["edit_frame"])
            i0 = max(0, int((anchor - 0.025) * sr))
            i1 = min(len(f_mono), int((anchor + 0.065) * sr))
            seg = f_mono[i0:i1]
            pk_val = float(np.max(np.abs(seg))) if len(seg) else 0.0
            pk_db = round(20.0 * math.log10(max(pk_val, 1e-9)), 2)
            pk_i = i0 + int(np.argmax(np.abs(seg))) if len(seg) else i0
            onset_i = i0 + int(np.argmax(np.abs(seg) >= 0.15 * pk_val)) if pk_val > 0 else i0
            onset_ms = round((onset_i / sr - anchor) * 1000.0, 2)
            res = {
                "cue_id": cue["cue_id"],
                "source_local_frame": int(cue["source_local_frame"]),
                "edit_frame": ef,
                "anchor_sec": round(anchor, 4),
                "peak_dbfs": pk_db,
                "onset_delta_ms": onset_ms,
            }
            cue_results.append(res)
            if pk_db < -14.0:
                f_errs.append(f"missing/muted hero Foley '{cue['cue_id']}' at edit f{ef} ({anchor:.3f}s): peak={pk_db} dBFS < -14.0 dBFS")
                fail_times.append(round(anchor, 3))
                fail_frames.append(ef)
            elif abs(onset_ms) > 8.5:
                f_errs.append(f"hero Foley '{cue['cue_id']}' out of sync at edit f{ef} ({anchor:.3f}s): onset_delta={onset_ms} ms (> 8.5 ms)")
                fail_times.append(round(anchor, 3))
                fail_frames.append(ef)

        add_gate(
            "key_foley_anchor_presence_and_sync",
            "PASS" if not f_errs else "FAIL",
            f"All {len(hero_cues)} hero Foley anchors present and aligned within <= 8.5 ms." if not f_errs else "; ".join(f_errs),
            {"hero_cues": cue_results},
            timestamp_sec=fail_times or None,
            frame=fail_frames or None,
        )

    # Gate 6: Tail flash-frame detector (final 24 frames of master_mp4)
    if not master_mp4.exists():
        add_gate("tail_flash_frame_detector", "MISSING_EVIDENCE", "master_mp4 missing", {})
    else:
        probe = master_probe or edit_mod.ffprobe_streams(ffprobe, master_mp4)
        n_vid = probe["video"]["nb_read_frames"]
        tail_n = min(24, n_vid)
        start_f = max(0, n_vid - tail_n)
        raw = subprocess.check_output([
            ffmpeg, "-v", "error", "-i", str(master_mp4),
            "-vf", f"select=gte(n\\,{start_f}),scale=320:180,format=rgb24",
            "-fps_mode", "passthrough", "-f", "rawvideo", "-",
        ])
        arr = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 180, 320, 3).astype(np.float32)
        lumas = arr.mean(axis=(1, 2, 3))
        mads = [float(np.abs(arr[i] - arr[i - 1]).mean()) for i in range(1, len(arr))]

        flash_hits = []
        # Check last 14 frames for abrupt flash/glitch frames (white/black flash or single-frame jump)
        check_start = max(1, len(arr) - 14)
        for idx in range(check_start, len(arr)):
            ef = start_f + idx
            mad_prev = float(np.abs(arr[idx] - arr[idx - 1]).mean())
            mad_next = float(np.abs(arr[idx + 1] - arr[idx]).mean()) if idx + 1 < len(arr) else mad_prev
            luma_cur = float(lumas[idx])
            luma_prev = float(lumas[idx - 1])
            is_spike = (mad_prev > 22.0 and mad_next > 22.0)
            is_tail_white_or_black = (mad_prev > 22.0 and (luma_cur > 200.0 or (luma_cur < 3.0 and luma_prev > 18.0)))
            if is_spike or is_tail_white_or_black:
                flash_hits.append({
                    "edit_frame": ef,
                    "time_sec": round(ef / fps, 4),
                    "luma": round(luma_cur, 2),
                    "luma_prev": round(luma_prev, 2),
                    "mad_from_prev": round(mad_prev, 2),
                })

        add_gate(
            "tail_flash_frame_detector",
            "PASS" if not flash_hits else "FAIL",
            f"Final {tail_n} frames visually continuous (max MAD={round(max(mads) if mads else 0.0, 2)})." if not flash_hits
            else f"Detected {len(flash_hits)} tail flash/glitch frame(s) at edit frame(s) {[h['edit_frame'] for h in flash_hits]}.",
            {
                "inspected_edit_range": [start_f, n_vid],
                "max_tail_mad": round(max(mads) if mads else 0.0, 2),
                "flash_hits": flash_hits,
            },
            timestamp_sec=[h["time_sec"] for h in flash_hits] or None,
            frame=[h["edit_frame"] for h in flash_hits] or None,
        )

    # Gate 7: Tail truncation / end-of-stream pop & last SFX check (WAV vs MP4)
    if master_st is None or not master_wav.exists():
        add_gate("tail_truncation_and_last_sfx", "MISSING_EVIDENCE", "Need master_mp4 and master_mix.wav", {})
    else:
        mw_st = decode_audio_stereo(ffmpeg, master_wav, sr=sr)
        def tail_stats(x: np.ndarray) -> dict:
            m = x.mean(axis=1)
            n = len(m)
            last5 = m[max(0, n - int(0.005 * sr)) :]
            last50 = m[max(0, n - int(0.050 * sr)) :]
            return {
                "last_sample": round(float(m[-1]), 6) if n else 0.0,
                "last_5ms_max": round(float(np.max(np.abs(last5))), 5) if len(last5) else 0.0,
                "last_50ms_max_jump": round(float(np.max(np.abs(np.diff(last50)))), 5) if len(last50) > 1 else 0.0,
            }

        mp4_tail = tail_stats(master_st)
        wav_tail = tail_stats(mw_st)
        last_foley_sec = None
        if foley_st is not None:
            fm = foley_st.mean(axis=1)
            aud = np.where(np.abs(fm) >= 0.004)[0]
            last_foley_sec = round(float(aud[-1]) / sr, 4) if len(aud) else 0.0

        t_errs = []
        if mp4_tail["last_5ms_max"] > 0.015 or wav_tail["last_5ms_max"] > 0.015:
            t_errs.append(f"non-zero tail truncation risk (mp4={mp4_tail['last_5ms_max']}, wav={wav_tail['last_5ms_max']} > 0.015)")
        if mp4_tail["last_50ms_max_jump"] > 0.025 or wav_tail["last_50ms_max_jump"] > 0.025:
            t_errs.append(f"end-of-stream pop/click jump detected (mp4={mp4_tail['last_50ms_max_jump']}, wav={wav_tail['last_50ms_max_jump']})")

        add_gate(
            "tail_truncation_and_last_sfx",
            "PASS" if not t_errs else "FAIL",
            f"Clean zero tail taper (mp4 last5ms={mp4_tail['last_5ms_max']}, last audible Foley={last_foley_sec}s)." if not t_errs else "; ".join(t_errs),
            {"mp4_tail": mp4_tail, "wav_tail": wav_tail, "last_audible_foley_sec": last_foley_sec},
            timestamp_sec=round(exp_sec - 0.025, 3) if t_errs else None,
        )

    # Gate 8: Cache freshness & manifest integrity (catches stale/expired cache!)
    if not mix_manifest_path.exists() or not frame_map_path.exists():
        add_gate("cache_freshness_and_manifest_integrity", "MISSING_EVIDENCE", "Missing mix_manifest.json or edit_frame_map.json", {})
    else:
        mm = json.loads(mix_manifest_path.read_text(encoding="utf-8"))
        fm_doc = json.loads(frame_map_path.read_text(encoding="utf-8"))
        c_errs = []
        if mm.get("edit_cache_key") != ed["edit_cache_key"]:
            c_errs.append(
                f"stale audio cache: mix_manifest.edit_cache_key='{mm.get('edit_cache_key')}' != edit-plan='{ed['edit_cache_key']}'"
            )
        if fm_doc.get("total_frames") != exp_frames or len(fm_doc.get("frames", [])) != exp_frames:
            c_errs.append(f"edit_frame_map count mismatch ({len(fm_doc.get('frames', []))} != {exp_frames})")
        vkey_file = out_dir / "edit" / f"{master_id}_video_only.cache_key"
        exp_vkey = edit_mod.video_clips_cache_key(plan)
        if vkey_file.exists():
            cur_vkey = vkey_file.read_text(encoding="utf-8").strip()
            if cur_vkey != exp_vkey:
                c_errs.append(f"stale video cache: video_only.cache_key='{cur_vkey}' != expected '{exp_vkey}'")
        if project_path and project_path.exists():
            cur_film_sha = sha256_file(project_path)
            if cur_film_sha != plan.get("film_sha256"):
                c_errs.append(
                    f"film.json modified since edit-plan.json was compiled (plan={plan.get('film_sha256', '')[:12]} vs disk={cur_film_sha[:12]})"
                )

        add_gate(
            "cache_freshness_and_manifest_integrity",
            "PASS" if not c_errs else "FAIL",
            f"All manifests and cache keys match edit_cache_key={ed['edit_cache_key']}." if not c_errs else "; ".join(c_errs),
            {
                "plan_edit_cache_key": ed["edit_cache_key"],
                "mix_manifest_cache_key": mm.get("edit_cache_key"),
                "expected_video_cache_key": exp_vkey,
                "frame_map_rows": len(fm_doc.get("frames", [])),
            },
        )

    # Gate 9: Perceptual Advisory Gate — Tail Foley/Airflow vs Fading BGM Balance
    # General acoustic rule (NOT hardcoded product Hz filters!): when BGM fades out at tail,
    # if audible Foley broadband/high-mid energy noticeably overpowers the fading music, mark REVIEW
    # and export matched-gain audition clips for human ears.
    if bgm_st is None or not stem_foley_wav.exists() or master_st is None:
        add_gate(
            "tail_airflow_vs_bgm_balance",
            "MISSING_EVIDENCE",
            "Need stem_bgm.wav, stem_foley.wav, and master_mp4 for tail balance audit.",
            {},
            required=True,
        )
    else:
        sf_st = decode_audio_stereo(ffmpeg, stem_foley_wav, sr=sr)
        fade_out = float(ed["audio"]["bgm"].get("fade_out_sec", 0.40))
        # Slide 100ms windows (40ms hop) across the BGM fade-out tail [T - fade_out, T - 0.01]
        # so an early loud BGM beat cannot mask late-fade exposed airflow/static!
        t_win_start = max(0.0, exp_sec - max(0.32, fade_out))
        t_win_end = max(t_win_start + 0.10, exp_sec - 0.01)
        f_mono_full = sf_st.mean(axis=1)
        b_mono_full = bgm_st.mean(axis=1)

        worst_slice = None
        cur_t = t_win_start
        while cur_t + 0.095 <= t_win_end:
            s0 = int(cur_t * sr)
            s1 = min(len(f_mono_full), len(b_mono_full), int((cur_t + 0.10) * sr))
            fl = f_mono_full[s0:s1]
            bl = b_mono_full[s0:s1]
            f_rms = rms_db(fl)
            b_rms = rms_db(bl)
            f_hm = band_rms_db(fl, sr, 1000.0, 6000.0)
            b_hm = band_rms_db(bl, sr, 1000.0, 6000.0)
            over_hm = round(f_hm - b_hm, 2)
            over_rms = round(f_rms - b_rms, 2)
            # General perceptual trigger: during BGM fade-out, audible sustained Foley (> -38 dBFS)
            # rising within 2 dB of (or louder than) fading BGM warrants human REVIEW audition.
            triggered = (f_rms > -38.0) and (over_hm > -2.0 or over_rms > -2.0)
            cand = {
                "window_sec": [round(cur_t, 3), round(cur_t + 0.10, 3)],
                "foley_rms_db": f_rms,
                "bgm_rms_db": b_rms,
                "foley_1k_6k_db": f_hm,
                "bgm_1k_6k_db": b_hm,
                "foley_over_bgm_1k_6k_db": over_hm,
                "foley_over_bgm_rms_db": over_rms,
                "triggered": triggered,
            }
            if worst_slice is None or (cand["triggered"] and not worst_slice["triggered"]) or (
                cand["triggered"] == worst_slice["triggered"] and cand["foley_over_bgm_1k_6k_db"] > worst_slice["foley_over_bgm_1k_6k_db"]
            ):
                worst_slice = cand
            cur_t += 0.04

        assert worst_slice is not None
        needs_review = bool(worst_slice["triggered"])

        # Check optional human listening sign-off bound to this exact edit_cache_key
        signoff_path = out_dir / "audio" / "human_listening_signoff.json"
        signoff = None
        if signoff_path.exists():
            try:
                so = json.loads(signoff_path.read_text(encoding="utf-8"))
                if so.get("edit_cache_key") == ed["edit_cache_key"] and so.get("approved") is True:
                    signoff = so
            except Exception:
                signoff = None

        audition_files = {}
        if needs_review:
            a0 = max(0, int((exp_sec - 1.50) * sr))
            a1 = min(len(master_st), len(sf_st), int(exp_sec * sr))
            aud_m = rep_dir / f"{case_label}_audition_tail_master.wav"
            aud_f = rep_dir / f"{case_label}_audition_tail_foley.wav"
            write_wav_pcm16(aud_m, master_st[a0:a1], sr)
            write_wav_pcm16(aud_f, sf_st[a0:a1], sr)
            audition_files = {
                "tail_master_wav": str(aud_m),
                "tail_foley_wav": str(aud_f),
                "window_sec": [round(a0 / sr, 2), round(a1 / sr, 2)],
                "gain_offset_db": 0.0,
            }

        if needs_review and not signoff:
            add_gate(
                "tail_airflow_vs_bgm_balance",
                "REVIEW",
                (
                    f"During BGM fade-out ({worst_slice['window_sec'][0]:.2f}-{worst_slice['window_sec'][1]:.2f}s), "
                    f"audible Foley/airflow (RMS={worst_slice['foley_rms_db']} dBFS, 1-6kHz={worst_slice['foley_1k_6k_db']} dB) "
                    f"overpowers fading BGM (RMS={worst_slice['bgm_rms_db']} dBFS, 1-6kHz delta={worst_slice['foley_over_bgm_1k_6k_db']:+.1f} dB). "
                    f"Matched-gain audition clips exported for human review."
                ),
                {
                    "fade_out_window_sec": [round(t_win_start, 3), round(t_win_end, 3)],
                    "peak_exposure_slice": worst_slice,
                    "audition_clips": audition_files,
                    "human_signoff": None,
                },
                required=True,
                timestamp_sec=worst_slice["window_sec"],
            )
        else:
            add_gate(
                "tail_airflow_vs_bgm_balance",
                "PASS",
                (
                    f"Tail Foley recedes cleanly beneath fading BGM across {t_win_start:.2f}-{t_win_end:.2f}s "
                    f"(worst slice {worst_slice['window_sec'][0]:.2f}-{worst_slice['window_sec'][1]:.2f}s: "
                    f"Foley RMS={worst_slice['foley_rms_db']} dBFS, 1-6kHz delta={worst_slice['foley_over_bgm_1k_6k_db']:+.1f} dB)"
                    + (f" + human listening sign-off recorded ({signoff.get('reviewed_at')})." if signoff else ".")
                ),
                {
                    "fade_out_window_sec": [round(t_win_start, 3), round(t_win_end, 3)],
                    "worst_slice": worst_slice,
                    "human_signoff": signoff,
                },
                required=True,
            )

    return _finalize_report(rep_dir, case_label, tc, gates, plan)


def _finalize_report(rep_dir: Path, case_label: str, tc: dict, gates: list[dict], plan: dict | None) -> dict:
    has_fail = any(g["required"] and g["status"] in ("FAIL", "MISSING_EVIDENCE") for g in gates)
    has_review = any(g["status"] == "REVIEW" for g in gates)
    if has_fail:
        verdict = "FAIL"
        banner = "QA FAILED — REQUIRED GATE FAILED OR MISSING EVIDENCE"
    elif has_review:
        verdict = "REVIEW"
        banner = "QA REVIEW REQUIRED — HUMAN AUDITION NEEDED BEFORE RELEASE"
    else:
        verdict = "PASS"
        banner = "ALL GATES PASSED"

    report = {
        "schema_version": "3.0",
        "case_label": case_label,
        "overall_status": verdict,
        "banner": banner,
        "environment": {
            "platform": tc.get("platform"),
            "python": tc.get("python", {}).get("version"),
            "blender": tc.get("blender", {}).get("version"),
            "optix_devices": tc.get("blender", {}).get("optix_devices", []),
            "ffmpeg": tc.get("ffmpeg", {}).get("executable"),
        },
        "summary_counts": {
            "PASS": sum(1 for g in gates if g["status"] == "PASS"),
            "REVIEW": sum(1 for g in gates if g["status"] == "REVIEW"),
            "FAIL": sum(1 for g in gates if g["status"] == "FAIL"),
            "MISSING_EVIDENCE": sum(1 for g in gates if g["status"] == "MISSING_EVIDENCE"),
        },
        "gates": gates,
        "human_judgment_required": [
            "Creative pacing & visual composition (camera sweep path, shadow legibility, focal separation).",
            "Material authenticity (confirm real PLA/aluminum/glass look vs unintended synthetic gloss).",
            "Musical feel & Foley timbre taste (natural BGM ducking feel, mechanical vs capacitive contrast, tail clean fade).",
            "Mobile-width typographic readability (390-480px visual glance check on Bento & behind-subject occlusion).",
        ],
    }

    json_p = rep_dir / f"qa_report_{case_label}.json"
    md_p = rep_dir / f"qa_report_{case_label}.md"
    json_p.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        f"# QA Report — `{case_label}`",
        "",
        f"**Verdict**: `{verdict}` — **{banner}**",
        "",
        f"Counts: `PASS={report['summary_counts']['PASS']}`, `REVIEW={report['summary_counts']['REVIEW']}`, `FAIL={report['summary_counts']['FAIL']}`, `MISSING_EVIDENCE={report['summary_counts']['MISSING_EVIDENCE']}`",
        "",
        "| Gate | Status | Time / Frame | Summary |",
        "| --- | --- | --- | --- |",
    ]
    for g in gates:
        tf = "-"
        if g["timestamp_sec"] is not None or g["frame"] is not None:
            tf = f"t={g['timestamp_sec']}s / f={g['frame']}"
        lines.append(f"| `{g['gate_id']}` | **{g['status']}** | {tf} | {g['summary']} |")
    lines.extend(["", "## Still Requires Human Judgment", ""])
    for item in report["human_judgment_required"]:
        lines.append(f"- {item}")
    md_p.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"[QA:{case_label}] {banner} | counts={report['summary_counts']} -> {json_p}")
    for g in gates:
        if g["status"] != "PASS":
            print(f"  [{g['status']}] {g['gate_id']} (t={g['timestamp_sec']}, f={g['frame']}): {g['summary']}")
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description="apple-product-film v3.0 Automated QA Gate Engine")
    ap.add_argument("--out", type=Path, required=True, help="Build output directory containing edit-plan.json")
    ap.add_argument("--project", type=Path, default=None, help="Optional path to film.json for cache-freshness check")
    ap.add_argument("--mp4", type=Path, default=None, help="Override master MP4 path")
    ap.add_argument("--foley-mp4", type=Path, default=None, help="Override Foley-only MP4 path")
    ap.add_argument("--stem-foley", type=Path, default=None, help="Override stem_foley.wav path")
    ap.add_argument("--stem-bgm", type=Path, default=None, help="Override stem_bgm.wav path")
    ap.add_argument("--master-wav", type=Path, default=None, help="Override master_mix.wav path")
    ap.add_argument("--report-dir", type=Path, default=None, help="Directory for QA JSON/MD reports and audition clips")
    ap.add_argument("--label", type=str, default="delivery", help="Case label for report filenames")
    ap.add_argument("--no-fail-exit", action="store_true", help="Exit 0 even on REVIEW/FAIL (useful for test harnesses)")
    args = ap.parse_args()

    rep = run_qa(
        out_dir=args.out,
        project_path=args.project,
        master_mp4_override=args.mp4,
        foley_mp4_override=args.foley_mp4,
        stem_foley_override=args.stem_foley,
        stem_bgm_override=args.stem_bgm,
        master_wav_override=args.master_wav,
        report_dir=args.report_dir,
        case_label=args.label,
    )
    if not args.no_fail_exit and rep["overall_status"] != "PASS":
        sys.exit(2 if rep["overall_status"] == "REVIEW" else 1)


if __name__ == "__main__":
    main()
