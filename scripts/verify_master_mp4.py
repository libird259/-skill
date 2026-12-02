#!/usr/bin/env python3
"""apple-product-film v3.0 Automated QA Gate Engine (PASS / REVIEW / FAIL).

Verifies an assembled Module 3 delivery against `edit-plan.json` and produces:
  - Structured JSON (`qa_report_<label>.json`)
  - Human-readable Markdown (`qa_report_<label>.md`)
  - Locating frame PNGs (`locating_frames/<label>_*.png`, including 390px Chinese legibility strip)
  - Matched-gain audition WAVs on tail balance REVIEW

13 Gates (9 core engineering & audio gates + 4 blueprint editorial/visual gates):
  1. required_evidence_completeness      (FAIL/MISSING_EVIDENCE — never ALL GATES PASSED if missing)
  2. video_container_cfr_bt709           (moov<mdat, 60/1 CFR, exact frames, H.264/yuv420p/BT.709, -xerror)
  3. audio_stream_loudness_and_duration  (48kHz stereo AAC, A/V dur sync, 3 zero-aligned WAVs, LUFS/dBTP)
  4. bgm_track_identity_and_alignment    (waveform correlation + lag vs stem_bgm & source BGM)
  5. key_foley_anchor_presence_and_sync  (isolated Foley-only MP4 hero cue presence & <=8.5ms onset sync)
  6. tail_flash_frame_detector           (final 24 frames continuity & white/black flash detection)
  7. tail_truncation_and_last_sfx        (WAV vs MP4 last 5ms/50ms zero taper & last audible Foley)
  8. cache_freshness_and_manifest_integrity (plan, mix_manifest, frame_map, video cache key match)
  9. tail_airflow_vs_bgm_balance         (general fade-out sliding-window check -> REVIEW + audition WAVs;
                                          human_listening_signoff.json validated strictly by edit_cache_key
                                          AND SHA-256 of master_mix.wav + stem_foley.wav)
 10. shot_duration_distribution          (clip length bounds, zero speed-up, midpoint locating frames)
 11. rhythm_stagnation_check             (15fps full-film motion check + lowest-motion locating frame)
 12. composition_whitespace_and_margins  (5% border margin clip guard + breathing space + locating frames)
 13. chinese_typography_legibility       (copy/telemetry checks + 390px phone-width locating strip)
"""
from __future__ import annotations
from pathlib import Path
import argparse
import hashlib
import json
import math
import struct
import subprocess
import sys
import wave
import numpy as np
from PIL import Image, ImageDraw, ImageFont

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


def extract_frames_to_dict(ffmpeg: str, mp4: Path, frame_indices: list[int], out_dir: Path, prefix: str) -> dict[int, Path]:
    uniq = sorted({f for f in frame_indices if f >= 0})
    if not uniq:
        return {}
    out_dir.mkdir(parents=True, exist_ok=True)
    sel = "+".join(f"eq(n\\,{f})" for f in uniq)
    tmp_pat = out_dir / f"_tmp_{prefix}_%03d.png"
    subprocess.run(
        [ffmpeg, "-y", "-v", "error", "-i", str(mp4), "-vf", f"select={sel}", "-fps_mode", "passthrough", str(tmp_pat)],
        check=True,
    )
    mapping: dict[int, Path] = {}
    for idx, fnum in enumerate(uniq, start=1):
        src = out_dir / f"_tmp_{prefix}_{idx:03d}.png"
        dst = out_dir / f"{prefix}_f{fnum:04d}.png"
        if src.exists():
            src.replace(dst)
            mapping[fnum] = dst
    return mapping


def validate_human_signoff(signoff_path: Path, edit_cache_key: str, master_wav: Path, stem_foley_wav: Path) -> tuple[str, dict | None, str]:
    """Verify human listening sign-off is strictly bound to exact audited audio hashes.

    Any change to film.json (edit_cache_key) OR audio DSP/mix (master_mix.wav / stem_foley.wav SHA-256)
    immediately invalidates the old sign-off so an unheard remix can never inherit an old approval.
    """
    if not signoff_path.exists():
        return "MISSING", None, "No human_listening_signoff.json recorded."
    try:
        so = json.loads(signoff_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return "INVALID_FORMAT", None, f"Could not parse signoff JSON: {exc}"
    if so.get("approved") is not True:
        return "NOT_APPROVED", so, "Signoff file has approved != true."

    cur_m_sha = sha256_file(master_wav) if master_wav.exists() else None
    cur_f_sha = sha256_file(stem_foley_wav) if stem_foley_wav.exists() else None

    mismatches = []
    if so.get("edit_cache_key") != edit_cache_key:
        mismatches.append(f"edit_cache_key ({so.get('edit_cache_key')} != {edit_cache_key})")
    if not so.get("master_mix_sha256") or so.get("master_mix_sha256") != cur_m_sha:
        mismatches.append(
            f"master_mix_sha256 ({str(so.get('master_mix_sha256'))[:12]} != {str(cur_m_sha)[:12]})"
        )
    if not so.get("stem_foley_sha256") or so.get("stem_foley_sha256") != cur_f_sha:
        mismatches.append(
            f"stem_foley_sha256 ({str(so.get('stem_foley_sha256'))[:12]} != {str(cur_f_sha)[:12]})"
        )

    if mismatches:
        return "INVALIDATED_AUDIO_CHANGED", so, "Old human sign-off invalidated after audio change: " + "; ".join(mismatches)
    return "VALID", so, f"Human listening sign-off verified for exact audio hashes ({so.get('reviewed_at')})."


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
    save_locating_frames: bool = True,
) -> dict:
    tc = _get_toolchain()
    ffmpeg = tc["ffmpeg"]["executable"]
    ffprobe = tc["ffprobe"]
    if not ffmpeg or not ffprobe:
        raise RuntimeError("FFmpeg / ffprobe required for v3.0 QA")

    out_dir = out_dir.resolve()
    rep_dir = (report_dir or (out_dir / "qa")).resolve()
    rep_dir.mkdir(parents=True, exist_ok=True)
    loc_dir = rep_dir / "locating_frames"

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

    # Gate 2: Video container (+faststart), CFR frame rate, frame count, strict 4-tag BT.709, -xerror decode
    master_probe = None
    foley_probe = None
    if not master_mp4.exists():
        add_gate("video_container_cfr_bt709", "MISSING_EVIDENCE", "master_mp4 missing", {"path": str(master_mp4)})
    else:
        master_probe = edit_mod.ffprobe_streams(ffprobe, master_mp4)
        probe = master_probe
        fs_ok, atoms = check_faststart(master_mp4)
        dec = subprocess.run([ffmpeg, "-v", "error", "-xerror", "-i", str(master_mp4), "-f", "null", "-"], capture_output=True, text=True)
        v = probe["video"]
        avg_out = v.get("avg_frame_rate") or subprocess.check_output(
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
        if v["codec"] != "h264" or v["pix_fmt"] != "yuv420p":
            errs.append(f"codec/pix_fmt {v['codec']}/{v['pix_fmt']} != h264/yuv420p")
        for tag_key, exp_val in (
            ("color_primaries", "bt709"),
            ("color_transfer", "bt709"),
            ("color_space", "bt709"),
            ("color_range", "tv"),
        ):
            if v.get(tag_key) != exp_val:
                errs.append(f"master {tag_key}={v.get(tag_key)!r} != {exp_val!r}")
        if dec.returncode != 0:
            errs.append(f"ffmpeg -xerror decode failed: {dec.stderr.strip()[:200]}")

        # Also strictly verify Foley-only MP4 video tags & faststart when present
        foley_fs_ok = None
        if foley_mp4.exists():
            foley_probe = edit_mod.ffprobe_streams(ffprobe, foley_mp4)
            fv = foley_probe["video"]
            foley_fs_ok, _ = check_faststart(foley_mp4)
            if not foley_fs_ok:
                errs.append("foley_only_mp4 moov not before mdat")
            if fv["nb_read_frames"] != exp_frames or fv["r_frame_rate"] != f"{fps}/1":
                errs.append(f"foley_only_mp4 frames/fps {fv['nb_read_frames']}@{fv['r_frame_rate']} != {exp_frames}@{fps}/1")
            for tag_key, exp_val in (
                ("color_primaries", "bt709"),
                ("color_transfer", "bt709"),
                ("color_space", "bt709"),
                ("color_range", "tv"),
            ):
                if fv.get(tag_key) != exp_val:
                    errs.append(f"foley_only {tag_key}={fv.get(tag_key)!r} != {exp_val!r}")

        add_gate(
            "video_container_cfr_bt709",
            "PASS" if not errs else "FAIL",
            "Video container, 60/1 CFR, strict 4-tag BT.709 (primaries/transfer/space/tv), and -xerror decode OK." if not errs else "; ".join(errs),
            {
                "master_sha256": sha256_file(master_mp4),
                "foley_only_sha256": sha256_file(foley_mp4) if foley_mp4.exists() else None,
                "faststart": fs_ok,
                "foley_only_faststart": foley_fs_ok,
                "video": v,
                "foley_only_video": foley_probe["video"] if foley_probe else None,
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

    # Gate 4: BGM track identity & alignment
    if master_st is None or not stem_bgm_wav.exists():
        add_gate("bgm_track_identity_and_alignment", "MISSING_EVIDENCE", "Need both master_mp4 and stem_bgm.wav to verify BGM identity", {})
    else:
        bgm_st = decode_audio_stereo(ffmpeg, stem_bgm_wav, sr=sr)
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

    # Gate 5: Hero Foley anchor presence & sub-frame sync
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

    # Gate 8: Cache freshness & manifest integrity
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

    # Gate 9: Tail Foley/Airflow vs Fading BGM Balance + Hash-Bound Human Listening Sign-Off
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

        signoff_path = out_dir / "audio" / "human_listening_signoff.json"
        so_status, so_doc, so_msg = validate_human_signoff(signoff_path, ed["edit_cache_key"], master_wav, stem_foley_wav)
        signoff_valid = (so_status == "VALID")

        audition_files = {}
        if needs_review or so_status == "INVALIDATED_AUDIO_CHANGED":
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

        if so_status == "INVALIDATED_AUDIO_CHANGED":
            add_gate(
                "tail_airflow_vs_bgm_balance",
                "REVIEW",
                f"{so_msg} Re-audition required on exported matched-gain tail clips.",
                {
                    "fade_out_window_sec": [round(t_win_start, 3), round(t_win_end, 3)],
                    "worst_slice": worst_slice,
                    "signoff_status": so_status,
                    "signoff_message": so_msg,
                    "audition_clips": audition_files,
                },
                required=True,
                timestamp_sec=worst_slice["window_sec"],
            )
        elif needs_review and not signoff_valid:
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
                    "signoff_status": so_status,
                    "audition_clips": audition_files,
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
                    f"Foley RMS={worst_slice['foley_rms_db']} dBFS, 1-6kHz delta={worst_slice['foley_over_bgm_1k_6k_db']:+.1f} dB) | "
                    f"signoff={so_status}"
                ),
                {
                    "fade_out_window_sec": [round(t_win_start, 3), round(t_win_end, 3)],
                    "worst_slice": worst_slice,
                    "signoff_status": so_status,
                    "signoff_message": so_msg,
                    "human_signoff": so_doc if signoff_valid else None,
                },
                required=True,
            )

    # ---- Blueprint Editorial & Visual Gates (10..13) with Locating Frames ----
    clips = ed.get("clips", [])
    n_vid_actual = master_probe["video"]["nb_read_frames"] if master_probe else exp_frames

    # Choose representative settled edit frame per clip for locating frames
    clip_mids: dict[str, int] = {}
    for cl in clips:
        e0, e1 = int(cl["edit_range"][0]), int(cl["edit_range"][1])
        # Use ~65% into each clip so entrances/presses/transitions have settled cleanly
        ef = min(max(0, n_vid_actual - 1), e0 + int((e1 - e0) * 0.65))
        clip_mids[cl["clip_id"]] = ef

    loc_files: dict[int, Path] = {}
    if master_mp4.exists() and n_vid_actual >= exp_frames:
        loc_files = extract_frames_to_dict(ffmpeg, master_mp4, list(clip_mids.values()), loc_dir, f"{case_label}_clip")

    # Gate 10: Shot Duration Distribution (镜头时长分布)
    dur_errs = []
    clip_stats = []
    for cl in clips:
        d_sec = float(cl["duration_sec"])
        share = round(d_sec / max(exp_sec, 1e-6), 3)
        sp = float(cl.get("speed_ratio", 1.0))
        mf = clip_mids[cl["clip_id"]]
        clip_stats.append({
            "clip_id": cl["clip_id"],
            "duration_sec": d_sec,
            "share": share,
            "speed_ratio": sp,
            "locating_frame": mf,
            "locating_png": str(loc_files[mf]) if mf in loc_files else None,
        })
        if d_sec < 1.0:
            dur_errs.append(f"{cl['clip_id']} too short ({d_sec}s < 1.0s comprehension floor)")
        if d_sec > 5.0:
            dur_errs.append(f"{cl['clip_id']} too long ({d_sec}s > 5.0s single-shot ceiling)")
        if abs(sp - 1.0) > 1e-3:
            dur_errs.append(f"{cl['clip_id']} non-1:1 speed_ratio={sp}")
        if len(clips) >= 2 and share > 0.65:
            dur_errs.append(f"{cl['clip_id']} dominates timeline ({share*100:.1f}% > 65%)")
    add_gate(
        "shot_duration_distribution",
        "PASS" if not dur_errs else "FAIL",
        f"{len(clips)} clips well-distributed (1.0–5.0s, 1:1 native speed): " + ", ".join(f"{c['clip_id']}={c['duration_sec']}s" for c in clip_stats)
        if not dur_errs else "; ".join(dur_errs),
        {"clips": clip_stats},
        frame=[c["locating_frame"] for c in clip_stats],
    )

    # Gate 11: Rhythm Stagnation Check (节奏停滞 — 1.5s sliding-window mean MAD, immune to H.264 IDR keyframe refresh!)
    if not master_mp4.exists():
        add_gate("rhythm_stagnation_check", "MISSING_EVIDENCE", "master_mp4 missing", {})
    else:
        raw15 = subprocess.check_output([
            ffmpeg, "-v", "error", "-i", str(master_mp4),
            "-vf", "fps=15,scale=320:180,format=rgb24", "-f", "rawvideo", "-",
        ])
        arr15 = np.frombuffer(raw15, dtype=np.uint8).reshape(-1, 180, 320, 3).astype(np.float32)
        mads15 = [float(np.abs(arr15[i] - arr15[i - 1]).mean()) for i in range(1, len(arr15))]
        win_len = min(22, len(mads15))  # ~1.47s window @ 15fps
        win_means = [float(np.mean(mads15[i : i + win_len])) for i in range(max(1, len(mads15) - win_len + 1))]
        min_idx = int(np.argmin(win_means)) if win_means else 0
        min_win_mad = round(win_means[min_idx] if win_means else 0.0, 4)
        stag_t0 = round(min_idx / 15.0, 3)
        stag_t1 = round((min_idx + win_len) / 15.0, 3)
        stag_mid_sec = round((stag_t0 + stag_t1) * 0.5, 3)
        stag_ef = min(max(0, n_vid_actual - 1), int(round(stag_mid_sec * fps)))
        stag_png = None
        if save_locating_frames and n_vid_actual >= exp_frames:
            sm = extract_frames_to_dict(ffmpeg, master_mp4, [stag_ef], loc_dir, f"{case_label}_rhythm")
            stag_png = str(sm[stag_ef]) if stag_ef in sm else None

        stag_review = (win_len >= 18 and min_win_mad < 0.18)
        add_gate(
            "rhythm_stagnation_check",
            "REVIEW" if stag_review else "PASS",
            f"Lowest 1.5s motion window mean MAD={min_win_mad} (>= 0.18 floor; full-film mean={round(float(np.mean(mads15)) if mads15 else 0.0, 2)})."
            if not stag_review
            else f"Detected sustained stagnation plateau ({stag_t0:.2f}-{stag_t1:.2f}s, mean MAD={min_win_mad} < 0.18) at edit f{stag_ef}; human pacing review needed.",
            {
                "sample_fps": 15,
                "window_sec": [stag_t0, stag_t1],
                "min_1.5s_window_mean_mad": min_win_mad,
                "full_film_mean_mad": round(float(np.mean(mads15)) if mads15 else 0.0, 3),
                "locating_frame": stag_ef,
                "locating_time_sec": stag_mid_sec,
                "locating_png": stag_png,
            },
            timestamp_sec=[stag_t0, stag_t1] if stag_review else stag_mid_sec,
            frame=stag_ef,
        )

    # Gate 12: Composition Whitespace & Safe Margins (构图留白)
    if not loc_files:
        add_gate("composition_whitespace_and_margins", "MISSING_EVIDENCE", "Could not decode representative clip locating frames.", {})
    else:
        comp_rows = []
        comp_issues = []
        for cl in clips:
            cid = cl["clip_id"]
            mf = clip_mids[cid]
            if mf not in loc_files:
                continue
            im = np.asarray(Image.open(loc_files[mf]).convert("RGB"), dtype=np.float32)
            H_im, W_im, _ = im.shape
            luma = 0.299 * im[..., 0] + 0.587 * im[..., 1] + 0.114 * im[..., 2]
            # Outer 5% safe border
            my, mx = int(H_im * 0.05), int(W_im * 0.05)
            border_mask = np.zeros((H_im, W_im), dtype=bool)
            border_mask[:my, :] = True
            border_mask[H_im - my :, :] = True
            border_mask[:, :mx] = True
            border_mask[:, W_im - mx :] = True
            # On dark-studio graphic/dual clips, bright clipped text/UI (>180 luma) must not bleed into outer 5%
            is_overlay_clip = (cl["source_kind"] == "overlay")
            edge_bright_pct = round(float(np.mean(luma[border_mask] > 180.0) * 100.0), 3)
            # Low-gradient calm negative-space breathing ratio (Sobel-like quick grad < 6.0)
            gx = np.abs(np.diff(luma, axis=1, prepend=luma[:, :1]))
            gy = np.abs(np.diff(luma, axis=0, prepend=luma[:1, :]))
            calm_pct = round(float(np.mean((gx + gy) < 6.0) * 100.0), 1)
            comp_rows.append({
                "clip_id": cid,
                "locating_frame": mf,
                "locating_png": str(loc_files[mf]),
                "outer_5pct_bright_pct": edge_bright_pct,
                "calm_whitespace_pct": calm_pct,
            })
            if is_overlay_clip and edge_bright_pct > 1.5:
                comp_issues.append(f"{cid} has bright UI/text bleeding into 5% safe margin ({edge_bright_pct}%)")
            if calm_pct < 35.0:
                comp_issues.append(f"{cid} low breathing/whitespace ratio ({calm_pct}% < 35%)")

        add_gate(
            "composition_whitespace_and_margins",
            "REVIEW" if comp_issues else "PASS",
            f"All {len(comp_rows)} clip locating frames pass 5% safe-margin & breathing-space checks (calm whitespace "
            + "/".join(f"{r['calm_whitespace_pct']}%" for r in comp_rows) + "); aesthetic balance remains human-verified."
            if not comp_issues else "; ".join(comp_issues),
            {
                "clips": comp_rows,
                "human_review_note": "Numeric border-margin and negative-space ratios verified; subjective framing & lighting taste still require human visual inspection on locating frames.",
            },
            frame=[r["locating_frame"] for r in comp_rows],
        )

    # Gate 13: Chinese Typography Legibility (中文可读性 + 390px 手机宽度定位图)
    ov_by_id = {o["id"]: o for o in plan.get("overlays", [])}
    text_clips = [cl for cl in clips if cl["source_kind"] == "overlay"]
    if not text_clips or not loc_files:
        add_gate("chinese_typography_legibility", "MISSING_EVIDENCE", "No decoded overlay locating frames available for Chinese legibility audit.", {})
    else:
        leg_rows = []
        leg_hard_fails = []
        leg_reviews = []
        strip_imgs = []
        fail_frames = []
        fail_times = []
        for cl in text_clips:
            sid = cl["source_id"]
            ov = ov_by_id.get(sid, {})
            mf = clip_mids[cl["clip_id"]]
            ov_man_p = out_dir / ov.get("overlay_rel_dir", f"overlays/{sid}") / "overlay_manifest.json"
            tel = None
            if ov_man_p.exists():
                try:
                    tel = json.loads(ov_man_p.read_text(encoding="utf-8")).get("layout_telemetry")
                except Exception:
                    tel = None
            copy_obj = ov.get("copy", {})
            cjk_texts = [v for v in copy_obj.values() if isinstance(v, str) and any("\u4e00" <= ch <= "\u9fff" for ch in v)]
            row = {
                "clip_id": cl["clip_id"],
                "overlay_id": sid,
                "locating_frame": mf,
                "locating_time_sec": round(mf / fps, 4),
                "locating_png": str(loc_files[mf]) if mf in loc_files else None,
                "chinese_strings": cjk_texts,
                "telemetry": tel,
            }
            if tel:
                if tel.get("clears_phone_x684") is False:
                    leg_hard_fails.append(f"{sid} Chinese headline overlaps companion phone (telemetry)")
                if tel.get("clears_oled_y370") is False:
                    leg_hard_fails.append(f"{sid} Chinese headline overlaps OLED readout (telemetry)")
                if tel.get("no_top_clip") is False:
                    leg_hard_fails.append(f"{sid} Chinese headline clips top edge (telemetry)")
                if tel.get("font_px"):
                    phone_px = round(float(tel["font_px"]) * (390.0 / exp_w), 2)
                    row["phone_390px_font_px"] = phone_px
                    if phone_px < 9.0:
                        leg_reviews.append(f"{sid} headline small at 390px width ({phone_px}px < 9px)")
            if mf in loc_files:
                im_pil = Image.open(loc_files[mf]).convert("RGB")
                strip_imgs.append((f"{sid} (f{mf})", im_pil))
                # Direct decoded pixel check: detect bright Chinese glyph pixels (>200 luma) clipping outer 2.5% boundary!
                arr_ov = np.asarray(im_pil, dtype=np.float32)
                H_ov, W_ov, _ = arr_ov.shape
                luma_ov = 0.299 * arr_ov[..., 0] + 0.587 * arr_ov[..., 1] + 0.114 * arr_ov[..., 2]
                by, bx = int(H_ov * 0.025), int(W_ov * 0.025)
                edge_bleeds = {
                    "top_2.5pct": round(float(np.mean(luma_ov[:by, :] > 200.0) * 100.0), 3),
                    "bottom_2.5pct": round(float(np.mean(luma_ov[H_ov - by :, :] > 200.0) * 100.0), 3),
                    "left_2.5pct": round(float(np.mean(luma_ov[:, :bx] > 200.0) * 100.0), 3),
                    "right_2.5pct": round(float(np.mean(luma_ov[:, W_ov - bx :] > 200.0) * 100.0), 3),
                }
                row["outer_2.5pct_glyph_bleed_pct"] = edge_bleeds
                breached = [k for k, val in edge_bleeds.items() if val > 0.30]
                if breached:
                    leg_hard_fails.append(
                        f"{sid} decoded Chinese text/graphic overflows frame edge ({', '.join(f'{k}={edge_bleeds[k]}%' for k in breached)}) at edit f{mf} ({mf/fps:.3f}s)"
                    )
                    fail_frames.append(mf)
                    fail_times.append(round(mf / fps, 4))
            leg_rows.append(row)

        strip_path = None
        if strip_imgs:
            pw, ph, pad, cap = 390, 219, 14, 30
            st = Image.new("RGB", (pw * len(strip_imgs) + pad * (len(strip_imgs) + 1), ph + cap + pad * 2), (10, 12, 18))
            dr = ImageDraw.Draw(st)
            try:
                fnt = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 16)
            except Exception:
                fnt = ImageFont.load_default()
            for idx, (lb, im) in enumerate(strip_imgs):
                x = pad + idx * (pw + pad)
                dr.text((x + 2, pad), f"390px 1:1 — {lb}", fill=(230, 240, 255), font=fnt)
                st.paste(im.resize((pw, ph), Image.Resampling.LANCZOS), (x, pad + cap))
            strip_path = loc_dir / f"{case_label}_chinese_legibility_390px.png"
            st.save(strip_path)

        leg_status = "FAIL" if leg_hard_fails else ("REVIEW" if leg_reviews else "PASS")
        leg_summary = (
            "; ".join(leg_hard_fails + leg_reviews)
            if (leg_hard_fails or leg_reviews)
            else f"Checked {len(leg_rows)} Chinese overlay clip(s) (telemetry + 2.5% boundary overflow pixel guard + 390px locating strip saved); visual occlusion readability remains human-verified."
        )
        add_gate(
            "chinese_typography_legibility",
            leg_status,
            leg_summary,
            {
                "overlays": leg_rows,
                "phone_390px_strip_png": str(strip_path) if strip_path else None,
                "human_review_note": "Inspect the saved 390px phone-width strip to confirm instant 1st-glance Chinese readability and natural occlusion overlap.",
            },
            timestamp_sec=fail_times or None,
            frame=fail_frames or [r["locating_frame"] for r in leg_rows],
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
        banner = "QA REVIEW REQUIRED — HUMAN AUDITION/VISUAL REVIEW NEEDED BEFORE RELEASE"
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
            "Creative pacing & visual composition (camera sweep path, shadow legibility, focal separation on locating frames).",
            "Material authenticity (confirm real PLA/aluminum/glass look vs unintended synthetic gloss).",
            "Musical feel & Foley timbre taste (natural BGM ducking feel, mechanical vs capacitive contrast, tail clean fade).",
            "Mobile-width Chinese readability (inspect locating_frames/*_chinese_legibility_390px.png at 1:1 390px width).",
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
        parts = []
        if g["timestamp_sec"] is not None:
            parts.append(f"t={g['timestamp_sec']}s")
        if g["frame"] is not None:
            parts.append(f"f={g['frame']}")
        tf = " / ".join(parts) if parts else "-"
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
    ap.add_argument("--report-dir", type=Path, default=None, help="Directory for QA JSON/MD reports and locating frames")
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
