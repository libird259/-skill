#!/usr/bin/env python3
"""apple-product-film v3.0 Automated QA Gate Engine (PASS / REVIEW / FAIL).

Verifies an assembled Module 3 delivery against `edit-plan.json` and produces:
  - Structured JSON (`qa_report_<label>.json`)
  - Human-readable Markdown (`qa_report_<label>.md`)
  - Locating frame PNGs (`locating_frames/<label>_*.png`, including 390px Chinese legibility strip)
  - Matched-gain audition WAVs on tail balance REVIEW

Core checks plus project-specific motion, continuity and audio checks:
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
import shutil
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
import plan as plan_mod  # noqa: E402

_TC_CACHE: dict | None = None
ALLOWED_MOTION_CADENCES = ("continuous_60hz", "periodic_1hz")


def _get_toolchain() -> dict:
    global _TC_CACHE
    if _TC_CACHE is None:
        _TC_CACHE = detect_toolchain.collect_report(include_blender=False, track="software")
    return _TC_CACHE


_DIM_CACHE: dict[str, tuple[tuple[int, int, int], tuple[int, int]]] = {}


def _probe_video_dimensions(mp4: Path) -> tuple[int, int]:
    resolved = mp4.resolve()
    st = resolved.stat()
    version_sig = (st.st_mtime_ns, st.st_size, st.st_ino)
    key = str(resolved)
    cached = _DIM_CACHE.get(key)
    if cached is not None and cached[0] == version_sig:
        return cached[1]
    tc = _get_toolchain()
    ffprobe = tc.get("ffprobe") or shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("ffprobe unavailable to verify decoded video dimensions")
    raw = subprocess.check_output([
        ffprobe, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(resolved),
    ], text=True, encoding="utf-8").strip().splitlines()[0]
    w_s, h_s = raw.split("x", 1)
    dims = (int(w_s), int(h_s))
    _DIM_CACHE[key] = (version_sig, dims)
    return dims


def _decode_video_window_rgb(ffmpeg: str, mp4: Path, start_sec: float, count: int, width: int = 1920, height: int = 1080) -> np.ndarray:
    """Decode `count` consecutive RGB24 frames starting at `start_sec`, verifying actual stream dimensions."""
    actual_w, actual_h = _probe_video_dimensions(mp4)
    if (actual_w, actual_h) != (int(width), int(height)):
        raise ValueError(
            f"Stream dimensions of {mp4.name} are {actual_w}x{actual_h}, expected {int(width)}x{int(height)}"
        )
    raw = subprocess.check_output([
        ffmpeg, "-v", "error", "-ss", f"{start_sec:.5f}", "-i", str(mp4),
        "-vframes", str(count), "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ])
    frame_bytes = int(height) * int(width) * 3
    buf = np.frombuffer(raw, dtype=np.uint8)
    if frame_bytes <= 0 or len(buf) % frame_bytes != 0:
        raise ValueError(
            f"Decoded byte length {len(buf)} is not divisible by frame size {frame_bytes} ({int(width)}x{int(height)}x3)"
        )
    actual_n = len(buf) // frame_bytes
    if actual_n > int(count):
        raise ValueError(
            f"Decoded frame count {actual_n} exceeds requested {int(count)} for {mp4.name}"
        )
    return buf.reshape(actual_n, int(height), int(width), 3)


def _decode_exact_frames_rgb(
    ffmpeg: str, mp4: Path, frame_indices: list[int], width: int = 1920, height: int = 1080
) -> dict[int, np.ndarray]:
    """Decode a batch of exact 0-based frames cleanly via one single FFmpeg `select` pass."""
    sorted_idx = sorted({int(i) for i in frame_indices})
    if not sorted_idx:
        return {}
    actual_w, actual_h = _probe_video_dimensions(mp4)
    if (actual_w, actual_h) != (int(width), int(height)):
        raise ValueError(f"Stream dimensions of {mp4.name} are {actual_w}x{actual_h}, expected {int(width)}x{int(height)}")
    sel = "+".join(f"eq(n\\,{i})" for i in sorted_idx)
    raw = subprocess.check_output([
        ffmpeg, "-v", "error", "-i", str(mp4), "-vf", f"select={sel}",
        "-fps_mode", "passthrough", "-vframes", str(len(sorted_idx)),
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ])
    frame_bytes = int(width) * int(height) * 3
    buf = np.frombuffer(raw, dtype=np.uint8)
    expected_n = len(sorted_idx)
    if len(buf) != expected_n * frame_bytes:
        raise ValueError(f"Expected {expected_n} frame(s) ({expected_n * frame_bytes} bytes), got {len(buf)} bytes from {mp4.name}")
    frames = buf.reshape(expected_n, int(height), int(width), 3)
    return {idx: frames[k] for k, idx in enumerate(sorted_idx)}


def _decode_exact_frame_pair_rgb(
    ffmpeg: str, mp4: Path, idx_a: int, idx_b: int, width: int = 1920, height: int = 1080
) -> tuple[np.ndarray, np.ndarray]:
    """Decode two distinct exact 0-based frames via `select` filter in one FFmpeg pass."""
    a, b = int(idx_a), int(idx_b)
    if a == b:
        raise ValueError(f"Refusing identical frame comparison (frame_a={a}, frame_b={b})")
    dec = _decode_exact_frames_rgb(ffmpeg, mp4, [a, b], width=width, height=height)
    return dec[a], dec[b]


def _validate_cut_roi(roi, width: int, height: int) -> tuple[tuple[int, int, int, int] | None, str | None]:
    """Validate ROI `[x, y, w, h]` against canvas dimensions, returning `(clipped_box, error_msg)`."""
    if roi is None:
        return None, None
    if not isinstance(roi, (list, tuple)) or len(roi) != 4 or any(
        type(v) not in (int, float) or not math.isfinite(v) for v in roi
    ):
        return None, f"invalid roi={roi!r} for frame size {width}x{height} (expected [x, y, w, h] numbers)"
    rx, ry, rw, rh = [int(v) for v in roi]
    x0, y0 = max(0, rx), max(0, ry)
    x1, y1 = min(int(width), rx + rw), min(int(height), ry + rh)
    if rw <= 0 or rh <= 0 or x1 <= x0 or y1 <= y0:
        return None, f"roi={roi!r} has empty intersection with frame size {width}x{height}"
    return (x0, y0, x1, y1), None


def _phase_corr_shift(ref_gray: np.ndarray, cur_gray: np.ndarray, max_shift: int = 28) -> tuple[int, int]:
    """Pure-NumPy 2D FFT phase correlation to estimate integer (dy, dx) rigid shift between consecutive ROIs."""
    r = ref_gray - float(np.mean(ref_gray))
    c = cur_gray - float(np.mean(cur_gray))
    wy = np.hanning(r.shape[0])[:, None]
    wx = np.hanning(r.shape[1])[None, :]
    win = wy * wx
    fr = np.fft.rfft2(r * win)
    fc = np.fft.rfft2(c * win)
    cps = fr * np.conj(fc)
    denom = np.abs(cps)
    cps = np.where(denom > 1e-8, cps / np.maximum(denom, 1e-8), 0.0)
    corr = np.fft.irfft2(cps, s=r.shape)
    h, w = corr.shape
    # Restrict search strictly to [-max_shift, +max_shift] using vectorized NumPy slicing
    lim_y = min(max_shift, h // 4)
    lim_x = min(max_shift, w // 4)
    ys = np.arange(-lim_y, lim_y + 1)
    xs = np.arange(-lim_x, lim_x + 1)
    sub = corr[np.ix_(ys % h, xs % w)]
    flat = int(np.argmax(sub))
    best_dy = int(ys[flat // sub.shape[1]])
    best_dx = int(xs[flat % sub.shape[1]])
    # Sign convention: positive (dy, dx) means cur shifted by (-dy, -dx) relative to ref; rolling cur by (+dy, +dx) aligns it to ref
    return best_dy, best_dx


def _aligned_roi_diffs(frames_rgb: np.ndarray, roi: list[int], align_roi: bool = False) -> tuple[list[float], list[list[int]]]:
    """Compute consecutive frame-to-frame MAD inside `roi=[x,y,w,h]`, optionally canceling rigid camera/device drift."""
    H, W = frames_rgb.shape[1], frames_rgb.shape[2]
    x, y, rw, rh = [int(v) for v in roi]
    x = max(0, min(W - 4, x))
    y = max(0, min(H - 4, y))
    rw = max(4, min(W - x, rw))
    rh = max(4, min(H - y, rh))

    pad = 24 if align_roi else 0
    sx0, sy0 = max(0, x - pad), max(0, y - pad)
    sx1, sy1 = min(W, x + rw + pad), min(H, y + rh + pad)
    ix0, iy0 = x - sx0, y - sy0

    diffs: list[float] = []
    shifts: list[list[int]] = []
    for i in range(1, len(frames_rgb)):
        prev_patch = frames_rgb[i - 1, sy0:sy1, sx0:sx1].astype(np.float32)
        cur_patch = frames_rgb[i, sy0:sy1, sx0:sx1].astype(np.float32)
        if align_roi:
            # Estimate shift on a slightly expanded frame (captures device bezel/frame motion cleanly!)
            g0 = 0.299 * prev_patch[..., 0] + 0.587 * prev_patch[..., 1] + 0.114 * prev_patch[..., 2]
            g1 = 0.299 * cur_patch[..., 0] + 0.587 * cur_patch[..., 1] + 0.114 * cur_patch[..., 2]
            dy, dx = _phase_corr_shift(g0, g1, max_shift=min(pad, 24))
            shifts.append([int(dy), int(dx)])
            # Evaluate strictly inside inner ROI after shifting cur back onto prev
            cx0 = max(0, min(cur_patch.shape[1] - rw, ix0 - dx))
            cy0 = max(0, min(cur_patch.shape[0] - rh, iy0 - dy))
            a = prev_patch[iy0 : iy0 + rh, ix0 : ix0 + rw]
            b = cur_patch[cy0 : cy0 + rh, cx0 : cx0 + rw]
            # Trim 6px inner margin to ignore sub-pixel anti-aliased bezel edge jitter
            m = min(6, rw // 8, rh // 8)
            diff_val = float(np.abs(a[m : rh - m, m : rw - m] - b[m : rh - m, m : rw - m]).mean())
        else:
            shifts.append([0, 0])
            a = prev_patch[iy0 : iy0 + rh, ix0 : ix0 + rw]
            b = cur_patch[iy0 : iy0 + rh, ix0 : ix0 + rw]
            diff_val = float(np.abs(a - b).mean())
        diffs.append(round(diff_val, 4))
    return diffs, shifts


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


def _project_input_errors(plan: dict, project: Path) -> list[str]:
    """Compare the files used to compile the plan, including deleted inputs."""
    errors = []
    root = project.resolve().parent
    hashes = {}

    def check(label, rel, expected):
        if not rel or not expected:
            return
        path = root / rel
        if not path.is_file():
            errors.append(f"{label} missing: {rel}")
            return
        if path not in hashes:
            hashes[path] = sha256_file(path)
        if hashes[path] != expected:
            errors.append(f"{label} modified since compile_plan: {rel}")

    check("film.json", project.resolve(), plan.get("film_sha256"))
    for key in ("copy", "product_specs", "creative_brief"):
        check(key, plan.get(f"{key}_rel"), plan.get(f"{key}_sha256"))
    for product in plan.get("products", {}).values():
        for key in ("spec", "model"):
            check(key, product.get(f"{key}_rel"), product.get(f"{key}_sha256"))
    audio = (plan.get("edit") or {}).get("audio", {})
    source = audio.get("source_path")
    if source and audio.get("source_sha256_16"):
        path = root / source
        if not path.is_file() or sha256_file(path)[:16] != audio["source_sha256_16"]:
            errors.append(f"Passthrough audio missing or modified since compile_plan: {source}")
    for item in [*plan.get("ui_sources", {}).values(), *plan.get("shots", []), *plan.get("overlays", [])]:
        for key in ("html", "camera_plan", "ui_choreography", "capture_script", "source_video"):
            check(key, item.get(f"{key}_rel"), item.get(f"{key}_sha256"))
        for dep in item.get("dependencies", []):
            check("dependency", dep["path"], dep["sha256"])
        if item.get("source_sequence_rel") and item.get("source_sequence_sha256"):
            try:
                digest, _ = plan_mod.sequence_digest(
                    root / item["source_sequence_rel"], item["source_pattern"],
                    item.get("source_first_frame", 1), item["source_sequence_file_count"],
                )
            except OSError as exc:
                errors.append(f"Shot '{item['id']}' source sequence unavailable: {exc}")
            else:
                if digest != item["source_sequence_sha256"]:
                    errors.append(f"Shot '{item['id']}' source sequence modified since compile_plan")
    return errors


def _read_manifest(path: Path) -> tuple[dict, str | None]:
    """Keep unrelated QA checks running when a manifest is truncated or malformed."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {}, f"Cannot read {path.name}: {exc}"
    if not isinstance(value, dict):
        return {}, f"Invalid {path.name}: expected a JSON object"
    return value, None


def _frame_map_error(plan: dict, frame_map: dict) -> str | None:
    """Check frame ownership and timing while allowing additional producer metadata."""
    count = plan["edit"]["total_frames"]
    rows = frame_map.get("frames")
    if not isinstance(rows, list) or frame_map.get("total_frames") != count or len(rows) != count:
        return f"edit_frame_map count mismatch (expected {count} rows)"
    try:
        expected = edit_mod.build_frame_map(plan)["frames"]
    except (KeyError, TypeError, ValueError) as exc:
        return f"Cannot reconstruct edit_frame_map: {exc}"
    if len(expected) != count:
        return "compiled clip ranges do not match edit.total_frames"
    optional = {"transition_in", "outgoing_clip_id", "outgoing_source_local_frame", "tail_hold"}
    for i, (actual, wanted) in enumerate(zip(rows, expected)):
        if not isinstance(actual, dict):
            return f"Invalid edit_frame_map row at frame {i}"
        for key in wanted.keys() | optional:
            if actual.get(key) != wanted.get(key):
                return f"edit_frame_map differs from plan at frame {i} ({key})"
    return None


def _rhythm_diffs(ffmpeg: str, master: Path) -> list[float]:
    """Keep only consecutive 15 Hz samples in memory, even for long masters."""
    cmd = [ffmpeg, "-v", "error", "-i", str(master), "-vf", "fps=15,scale=320:180,format=rgb24",
           "-f", "rawvideo", "-"]
    diffs = []
    previous = None
    size = 320 * 180 * 3
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        while data := proc.stdout.read(size):
            if len(data) != size:
                raise ValueError("Incomplete frame during rhythm analysis")
            current = np.frombuffer(data, dtype=np.uint8).astype(np.float32)
            if previous is not None:
                diffs.append(float(np.abs(current - previous).mean()))
            previous = current
        if proc.wait():
            raise subprocess.CalledProcessError(proc.returncode, cmd)
    return diffs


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


def max_corr_with_lag(a: np.ndarray, b: np.ndarray, max_lag: int = 240, step: int = 1) -> tuple[float, int]:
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


def _lookup_dotted_field(doc: dict, field_path: str) -> tuple[bool, object]:
    cur: object = doc
    for part in field_path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def _match_record_id(item: dict, target_id: str) -> bool:
    return any(
        item.get(k) is not None and str(item.get(k)) == target_id
        for k in ("record_id", "id", "frame", "local_frame", "blender_frame")
    )


def _read_observed_state_evidence(
    path_str: str | None,
    state_key: str,
    field_path: str | None,
    *,
    record_id: str | int | None = None,
    record_index: int | None = None,
    disallowed_paths: set[Path] | None = None,
) -> tuple[bool, object, dict | str, dict | None, bool]:
    """Load strictly observed runtime/render state JSON evidence (never preset configs).

    Returns `(ok, val, rec_or_err, resolved_meta, is_missing_evidence)`.
    """
    if not path_str:
        return False, None, "evidence_path omitted", None, True
    if record_id is not None and record_index is not None:
        return False, None, "specify at most one of record_id or record_index, not both", None, False

    ep = Path(path_str)
    dis_err = plan_mod.is_disallowed_evidence_path(ep, disallowed_paths=disallowed_paths)
    if dis_err:
        return False, None, dis_err, None, False
    if not ep.is_file():
        return False, None, f"missing evidence file '{ep.name}'", None, True
    try:
        doc = json.loads(ep.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, None, f"unreadable evidence '{ep.name}': {exc}", None, True
    if not isinstance(doc, dict):
        return False, None, f"invalid evidence '{ep.name}': expected JSON object", None, False
    if "shots" in doc and ("schema_version" in doc or "qa_declarations" in doc):
        return False, None, f"'{ep.name}' is a project/plan document and cannot serve as observed evidence", None, False

    canon_path = str(ep.resolve())
    rec: dict | None = None
    resolved_meta: dict | None = None
    if isinstance(doc.get("observed_state"), dict):
        if record_index is not None:
            if isinstance(record_index, bool) or not isinstance(record_index, int) or record_index != 0:
                return (
                    False,
                    None,
                    f"single-record file '{ep.name}' only contains index 0 (got record_index={record_index!r})",
                    None,
                    False,
                )
        if record_id is not None:
            if not _match_record_id(doc, str(record_id)):
                return False, None, f"record_id={record_id!r} not found in single-record file '{ep.name}'", None, False
        rec = doc
        rid_val = doc.get("record_id") if doc.get("record_id") is not None else doc.get("id")
        resolved_meta = {
            "path": canon_path,
            "file": ep.name,
            "container": "root",
            "index": 0,
            "record_id": rid_val,
        }
    else:
        log_key: str | None = None
        log_rows = None
        for lk in ("records", "frames", "samples"):
            if isinstance(doc.get(lk), list):
                log_key = lk
                log_rows = doc[lk]
                break
        if log_rows is None or log_key is None:
            return False, None, f"'{ep.name}' missing required 'observed_state' object or capture log array", None, False
        hit_idx: int | None = None
        if record_index is not None:
            if isinstance(record_index, bool) or not isinstance(record_index, int) or not (0 <= record_index < len(log_rows)):
                return False, None, f"record_index={record_index!r} out of range for '{ep.name}' (len={len(log_rows)})", None, False
            cand = log_rows[record_index]
            rec = cand if isinstance(cand, dict) else None
            hit_idx = record_index
        elif record_id is not None:
            target_id = str(record_id)
            hits = [
                (idx_r, item)
                for idx_r, item in enumerate(log_rows)
                if isinstance(item, dict) and _match_record_id(item, target_id)
            ]
            if not hits:
                return False, None, f"record_id={record_id!r} not found in '{ep.name}'", None, False
            if len(hits) > 1:
                return (
                    False,
                    None,
                    f"ambiguous/duplicate record_id={record_id!r} matched {len(hits)} rows (indices {[h[0] for h in hits]}) in '{ep.name}'",
                    None,
                    False,
                )
            hit_idx, rec = hits[0]
        elif len(log_rows) == 1 and isinstance(log_rows[0], dict):
            hit_idx = 0
            rec = log_rows[0]
        else:
            return False, None, f"multi-record log '{ep.name}' requires record_index or record_id", None, False

        rid_val = rec.get("record_id") if isinstance(rec, dict) and rec.get("record_id") is not None else (rec.get("id") if isinstance(rec, dict) else None)
        resolved_meta = {
            "path": canon_path,
            "file": ep.name,
            "container": log_key,
            "index": hit_idx,
            "record_id": rid_val,
        }

    if not isinstance(rec, dict) or not isinstance(rec.get("observed_state"), dict):
        return False, None, f"selected record in '{ep.name}' missing required 'observed_state' dict", resolved_meta, False

    obs = rec["observed_state"]
    if field_path:
        fs = field_path.strip()
        if "." in fs:
            if fs != "observed_state" and not fs.startswith("observed_state."):
                return False, None, f"evidence field '{fs}' must read inside 'observed_state'", resolved_meta, False
            sub_path = fs[len("observed_state."):] if fs.startswith("observed_state.") else ""
            if sub_path:
                ok, val = _lookup_dotted_field(obs, sub_path)
            else:
                ok, val = True, obs
        else:
            ok, val = _lookup_dotted_field(obs, fs)
        if not ok:
            return False, None, f"missing '{fs}' inside observed_state of '{ep.name}'", resolved_meta, True
    else:
        if state_key not in obs:
            return False, None, f"observed '{state_key}' absent in '{ep.name}'", resolved_meta, True
        val = obs[state_key]

    if val is None or (isinstance(val, str) and not val.strip()):
        return False, None, f"observed '{field_path or state_key}' is null/empty in '{ep.name}'", resolved_meta, True
    return True, val, rec, resolved_meta, False


def _resolve_observed_event_time(
    rec: dict,
    fps: int,
    frame_map_doc: dict | None,
    *,
    clip_id_hint: str | None = None,
    occurrence_hint: int | None = None,
    total_frames: int | None = None,
) -> tuple[float | None, str | None, int | None, str | None, bool]:
    """Resolve assembled timeline timestamp strictly from observed evidence (+ edit_frame_map for source frames).

    Returns `(t_sec, provenance, edit_frame, err_msg, is_missing_evidence)`.
    """
    max_sec = (total_frames / fps) if (total_frames is not None and total_frames > 0) else None
    for tk in ("event_sec", "response_sec"):
        tv = rec.get(tk)
        if tv is not None:
            if type(tv) not in (int, float) or not math.isfinite(tv):
                return None, None, None, f"invalid {tk}={tv!r} in observed evidence", False
            tf = float(tv)
            if tf < 0.0 or (max_sec is not None and tf > max_sec + 1e-6):
                return (
                    None,
                    None,
                    None,
                    f"{tk}={tf:.4f}s outside assembled timeline range [0.0000s, {max_sec:.4f}s]",
                    False,
                )
            return tf, f"observed_{tk}", None, None, False

    for fk in ("edit_frame", "frame"):
        if fk in rec and rec.get(fk) is not None:
            fv = rec.get(fk)
            if isinstance(fv, bool) or not isinstance(fv, int):
                return (
                    None,
                    None,
                    None,
                    f"invalid {fk}={fv!r} in observed evidence (expected integer)",
                    False,
                )
            if fv < 0 or (total_frames is not None and fv >= total_frames):
                hi_label = f"[0, {total_frames - 1}]" if (total_frames is not None and total_frames > 0) else "empty timeline"
                return (
                    None,
                    None,
                    None,
                    f"{fk}={fv} outside assembled timeline frame range {hi_label}",
                    False,
                )
            return fv / fps, f"observed_{fk}", fv, None, False

    shot_id = rec.get("shot_id")
    lf = rec.get("local_frame")
    if lf is None and not isinstance(rec.get("blender_frame"), bool) and isinstance(rec.get("blender_frame"), int):
        lf = int(rec["blender_frame"]) - 1
    if isinstance(shot_id, str) and shot_id and not isinstance(lf, bool) and isinstance(lf, int):
        if not isinstance(frame_map_doc, dict) or not isinstance(frame_map_doc.get("frames"), list):
            return None, None, None, f"edit_frame_map.json required to map {shot_id}:f{lf} onto assembled timeline", True

        clip_to_sources: dict[str, set[str]] = {}
        for cl in (frame_map_doc.get("clips") or []):
            if isinstance(cl, dict) and isinstance(cl.get("clip_id"), str) and isinstance(cl.get("source_id"), str):
                clip_to_sources.setdefault(cl["clip_id"], set()).add(cl["source_id"])
        for r in frame_map_doc["frames"]:
            if isinstance(r, dict) and isinstance(r.get("clip_id"), str):
                s_set = clip_to_sources.setdefault(r["clip_id"], set())
                for sk in ("source_id", "plate_shot_id"):
                    if isinstance(r.get(sk), str) and r.get(sk):
                        s_set.add(r[sk])

        matches: list[tuple[dict, str]] = []
        for row in frame_map_doc["frames"]:
            if not isinstance(row, dict) or row.get("tail_hold"):
                continue
            primary_hit = (
                (row.get("source_id") == shot_id or row.get("plate_shot_id") == shot_id)
                and row.get("source_local_frame") == lf
                and (not clip_id_hint or row.get("clip_id") == clip_id_hint)
            )
            out_cid = row.get("outgoing_clip_id")
            outgoing_hit = (
                isinstance(out_cid, str)
                and row.get("outgoing_source_local_frame") == lf
                and shot_id in clip_to_sources.get(out_cid, set())
                and (not clip_id_hint or out_cid == clip_id_hint)
            )
            if primary_hit:
                matches.append((row, "primary"))
            elif outgoing_hit:
                matches.append((row, "outgoing_transition"))

        if not matches:
            return None, None, None, f"source {shot_id}:local_f{lf} has no active occurrence in edit_frame_map.json", True
        if occurrence_hint is not None:
            if isinstance(occurrence_hint, bool) or not isinstance(occurrence_hint, int) or not (0 <= occurrence_hint < len(matches)):
                return (
                    None,
                    None,
                    None,
                    f"occurrence={occurrence_hint} out of range for {shot_id}:local_f{lf} (found {len(matches)} occurrence(s))",
                    False,
                )
            chosen_row, chosen_role = matches[occurrence_hint]
        elif len(matches) > 1:
            ef_list = [int(m[0]["edit_frame"]) for m in matches if isinstance(m[0].get("edit_frame"), int)]
            return (
                None,
                None,
                None,
                f"ambiguous edit_frame_map occurrences for {shot_id}:local_f{lf} -> edit frames {ef_list}; declare clip_id or occurrence selector",
                False,
            )
        else:
            chosen_row, chosen_role = matches[0]
        ef = int(chosen_row["edit_frame"])
        if total_frames is not None and not (0 <= ef < total_frames):
            hi_label = f"[0, {total_frames - 1}]" if total_frames > 0 else "empty timeline"
            return (
                None,
                None,
                None,
                f"edit_frame={ef} outside assembled timeline frame range {hi_label}",
                False,
            )
        return ef / fps, f"render_animation_sample:{chosen_role}", ef, None, False

    return None, None, None, "missing observed event timestamp (event_sec / response_sec / shot_id+local_frame)", True


def _grayscale_ncc(patch_a: np.ndarray, patch_b: np.ndarray) -> float:
    a = patch_a.astype(np.float64)
    b = patch_b.astype(np.float64)
    sa = float(np.std(a))
    sb = float(np.std(b))
    if sa < 1e-6 or sb < 1e-6:
        return 0.0
    return float(np.mean((a - float(np.mean(a))) * (b - float(np.mean(b)))) / (sa * sb))


def _load_gray_patch(path: Path, target_wh: tuple[int, int]) -> np.ndarray:
    with Image.open(path) as raw_im:
        im = raw_im.convert("L")
        if im.size != target_wh:
            im = im.resize(target_wh, Image.Resampling.BILINEAR)
        return np.asarray(im, dtype=np.float32)


def _audit_state_continuity(
    checks: list[dict],
    ffmpeg: str,
    master_mp4: Path,
    exp_w: int,
    exp_h: int,
    fps: int,
    total_frames: int,
    loc_dir: Path,
    save_locating_frames: bool,
    *,
    project_root: Path | None = None,
    disallowed_paths: set[Path] | None = None,
    frame_map_doc: dict | None = None,
) -> tuple[str, str, dict, list[float], list[int]]:
    need_frames: set[int] = set()
    for chk in checks:
        if not isinstance(chk, dict):
            continue
        vc = chk.get("visual_content_check")
        if isinstance(vc, dict) and not isinstance(vc.get("frame"), bool) and isinstance(vc.get("frame"), int) and 0 <= vc["frame"] < total_frames:
            need_frames.add(vc["frame"])
        if (
            chk.get("transition_type") == "match"
            and not isinstance(chk.get("from_frame"), bool) and isinstance(chk.get("from_frame"), int)
            and not isinstance(chk.get("to_frame"), bool) and isinstance(chk.get("to_frame"), int)
            and 0 <= chk["from_frame"] < total_frames and 0 <= chk["to_frame"] < total_frames
        ):
            need_frames.add(chk["from_frame"])
            need_frames.add(chk["to_frame"])

    frame_cache: dict[int, np.ndarray] = {}
    if need_frames and master_mp4.exists():
        needed = sorted(need_frames)
        for off in range(0, len(needed), 16):
            frame_cache.update(_decode_exact_frames_rgb(ffmpeg, master_mp4, needed[off : off + 16], width=exp_w, height=exp_h))

    rows: list[dict] = []
    fail_msgs: list[str] = []
    missing_msgs: list[str] = []
    times: list[float] = []
    frames_out: list[int] = []

    for pos, chk in enumerate(checks):
        lbl = str(chk.get("label") if isinstance(chk, dict) and chk.get("label") else f"state_check_{pos}")
        val_errs = plan_mod.validate_state_continuity_check(
            chk, exp_w, exp_h, total_frames,
            project_root=project_root, disallowed_paths=disallowed_paths, owner=f"state_check_{pos}",
        )
        if val_errs:
            rows.append({"label": lbl, "status": "FAIL", "errors": val_errs})
            fail_msgs.append("; ".join(val_errs))
            continue

        ttype = str(chk.get("transition_type", "continuous"))
        skey = str(chk.get("state_key", "state"))
        fpath = chk.get("resolved_from_evidence_path") or chk.get("from_evidence_path")
        tpath = chk.get("resolved_to_evidence_path") or chk.get("to_evidence_path")
        if project_root is not None:
            if fpath and not Path(fpath).is_absolute():
                fpath = str((project_root / fpath).resolve())
            if tpath and not Path(tpath).is_absolute():
                tpath = str((project_root / tpath).resolve())

        f_ok, f_val, f_rec, f_meta, f_is_miss = _read_observed_state_evidence(
            fpath, skey, chk.get("from_evidence_field"),
            record_id=chk.get("from_record_id"), record_index=chk.get("from_record_index"),
            disallowed_paths=disallowed_paths,
        )
        t_ok, t_val, t_rec, t_meta, t_is_miss = _read_observed_state_evidence(
            tpath, skey, chk.get("to_evidence_field"),
            record_id=chk.get("to_record_id"), record_index=chk.get("to_record_index"),
            disallowed_paths=disallowed_paths,
        )

        row: dict = {
            "label": lbl,
            "transition_type": ttype,
            "state_key": skey,
            "from_observed": f_val if f_ok else None,
            "to_observed": t_val if t_ok else None,
            "from_resolved_record": f_meta,
            "to_resolved_record": t_meta,
            "pixel_mad": None,
            "visual_check": None,
            "status": "PASS",
            "errors": [],
        }

        if not f_ok or not t_ok:
            # Selector / structural / ambiguity errors are hard FAIL; absent files or null fields are MISSING_EVIDENCE
            only_missing = (f_ok or f_is_miss) and (t_ok or t_is_miss)
            row["status"] = "MISSING_EVIDENCE" if only_missing else "FAIL"
            if not f_ok:
                row["errors"].append(f"from side: {f_rec}")
            if not t_ok:
                row["errors"].append(f"to side: {t_rec}")
            if row["status"] == "FAIL":
                fail_msgs.append(f"{lbl}: " + "; ".join(row["errors"]))
            else:
                missing_msgs.append(f"{lbl}: " + "; ".join(row["errors"]))
            rows.append(row)
            continue

        assert f_meta is not None and t_meta is not None
        if (
            f_meta["path"].lower(), f_meta["container"], f_meta["index"]
        ) == (
            t_meta["path"].lower(), t_meta["container"], t_meta["index"]
        ):
            msg = (
                f"from and to resolved to the exact same evidence record "
                f"({f_meta['file']}#{f_meta['container']}[{f_meta['index']}])"
            )
            row["status"] = "FAIL"
            row["errors"].append(msg)
            fail_msgs.append(f"{lbl}: {msg}")
            rows.append(row)
            continue

        assert isinstance(f_rec, dict) and isinstance(t_rec, dict)
        exp_from = chk.get("expected_from_value")
        exp_to = chk.get("expected_to_value")
        if exp_from is not None and f_val != exp_from:
            row["errors"].append(f"from {skey}={f_val!r} != expected {exp_from!r}")
        if exp_to is not None and t_val != exp_to:
            row["errors"].append(f"to {skey}={t_val!r} != expected {exp_to!r}")

        if ttype in ("continuous", "match"):
            if f_val != t_val:
                row["errors"].append(f"unexplained state jump ({skey}: {f_val!r} -> {t_val!r})")
        elif ttype == "causal_response":
            # Strictly read timeline timestamps from observed evidence records (never override with plan input_sec)
            in_sec, in_src, in_ef, in_err, in_miss = _resolve_observed_event_time(
                f_rec, fps, frame_map_doc,
                clip_id_hint=chk.get("from_clip_id"), occurrence_hint=chk.get("from_occurrence"),
                total_frames=total_frames,
            )
            resp_sec, resp_src, resp_ef, resp_err, resp_miss = _resolve_observed_event_time(
                t_rec, fps, frame_map_doc,
                clip_id_hint=chk.get("to_clip_id"), occurrence_hint=chk.get("to_occurrence"),
                total_frames=total_frames,
            )
            if in_err or resp_err or in_sec is None or resp_sec is None:
                is_miss_only = (in_err is None or in_miss) and (resp_err is None or resp_miss)
                row["status"] = "MISSING_EVIDENCE" if is_miss_only else "FAIL"
                for em in (in_err, resp_err):
                    if em:
                        row["errors"].append(em)
                if row["status"] == "FAIL":
                    fail_msgs.append(f"{lbl}: " + "; ".join(row["errors"]))
                else:
                    missing_msgs.append(f"{lbl}: " + "; ".join(row["errors"]))
                rows.append(row)
                continue
            min_lat = float(chk["min_latency_sec"]) if chk.get("min_latency_sec") is not None else 0.0
            if in_ef is not None and resp_ef is not None:
                delta_frames: int | None = int(resp_ef) - int(in_ef)
                raw_lat_sec = delta_frames / float(fps)
                latency_ok = (
                    math.isfinite(min_lat)
                    and min_lat >= 0.0
                    and delta_frames >= 0
                    and (min_lat == 0.0 or (delta_frames > 0 and raw_lat_sec >= min_lat))
                )
            else:
                delta_frames = None
                a_sec = float(in_sec)
                b_sec = float(resp_sec)
                raw_lat_sec = b_sec - a_sec
                if not (math.isfinite(a_sec) and math.isfinite(b_sec) and math.isfinite(min_lat)) or min_lat < 0.0 or b_sec < a_sec:
                    latency_ok = False
                elif min_lat == 0.0:
                    latency_ok = True
                elif b_sec == a_sec:
                    latency_ok = False
                else:
                    ulp_tol = 2.0 * (math.ulp(a_sec) + math.ulp(b_sec) + math.ulp(min_lat))
                    latency_ok = (raw_lat_sec >= min_lat) or ((min_lat - raw_lat_sec) <= ulp_tol)
            row["latency_sec"] = round(raw_lat_sec, 6)
            row["min_latency_sec"] = round(min_lat, 6)
            if delta_frames is not None:
                row["latency_frames"] = delta_frames
            row["timeline_sources"] = {
                "from": in_src,
                "to": resp_src,
                "from_edit_frame": in_ef,
                "to_edit_frame": resp_ef,
                "delta_edit_frames": delta_frames,
            }
            if (in_src and in_src.startswith("render_animation_sample")) or (resp_src and resp_src.startswith("render_animation_sample")):
                row["provenance_note"] = "render_animation_sample verifies assembled animation timeline order, not physical hardware latency."
            if not latency_ok:
                delta_tag = f" [{delta_frames:+d}f]" if delta_frames is not None else ""
                row["errors"].append(
                    f"response precedes input or violates min latency (latency={raw_lat_sec:+.6f}s{delta_tag}, min={min_lat:.6f}s)"
                )

        if isinstance(chk.get("from_frame"), int) and isinstance(chk.get("to_frame"), int):
            fa = frame_cache.get(chk["from_frame"])
            fb = frame_cache.get(chk["to_frame"])
            if fa is not None and fb is not None:
                roi_b, roi_err = _validate_cut_roi(chk.get("roi"), exp_w, exp_h)
                if not roi_err and roi_b is not None:
                    x0, y0, x1, y1 = roi_b
                    fa, fb = fa[y0:y1, x0:x1], fb[y0:y1, x0:x1]
                row["pixel_mad"] = round(float(np.abs(fa.astype(np.float32) - fb.astype(np.float32)).mean()), 3)

        vc = chk.get("visual_content_check")
        if isinstance(vc, dict):
            vf = vc.get("frame")
            if vf not in frame_cache:
                row["status"] = "MISSING_EVIDENCE"
                row["errors"].append(f"visual_content_check frame {vf} missing from master_mp4")
                missing_msgs.append(f"{lbl}: {row['errors'][-1]}")
                rows.append(row)
                continue
            roi_b, roi_err = _validate_cut_roi(vc.get("roi"), exp_w, exp_h)
            if roi_err or roi_b is None:
                row["errors"].append(f"visual_content_check invalid roi: {roi_err or 'missing'}")
            else:
                x0, y0, x1, y1 = roi_b
                exp_p = Path(vc.get("resolved_expected_template_path") or vc.get("expected_template_path") or "")
                wrong_ps = [Path(p) for p in (vc.get("resolved_wrong_template_paths") or vc.get("wrong_template_paths") or [])]
                if not exp_p.is_file():
                    row["status"] = "MISSING_EVIDENCE"
                    row["errors"].append(f"missing expected_template_path '{exp_p.name}'")
                    missing_msgs.append(f"{lbl}: {row['errors'][-1]}")
                    rows.append(row)
                    continue
                missing_wrong = [wp.name for wp in wrong_ps if not wp.is_file()]
                if missing_wrong:
                    row["status"] = "MISSING_EVIDENCE"
                    row["errors"].append(f"missing declared wrong_template_paths: {missing_wrong}")
                    missing_msgs.append(f"{lbl}: {row['errors'][-1]}")
                    rows.append(row)
                    continue

                patch_rgb = frame_cache[vf][y0:y1, x0:x1]
                patch_gray = (
                    0.299 * patch_rgb[..., 0] + 0.587 * patch_rgb[..., 1] + 0.114 * patch_rgb[..., 2]
                ).astype(np.float32)
                patch_std = float(np.std(patch_gray))
                min_std = float(vc.get("min_luma_std", 4.0))
                exp_tmpl = _load_gray_patch(exp_p, (x1 - x0, y1 - y0))
                exp_ncc = round(_grayscale_ncc(patch_gray, exp_tmpl), 4)
                wrong_nccs = [round(_grayscale_ncc(patch_gray, _load_gray_patch(wp, (x1 - x0, y1 - y0))), 4) for wp in wrong_ps]
                max_wrong = max(wrong_nccs) if wrong_nccs else -1.0
                margin = round(exp_ncc - max_wrong, 4) if wrong_nccs else None
                min_ncc = float(vc.get("min_expected_corr", 0.55))
                min_margin = float(vc.get("min_margin", 0.08))
                row["visual_check"] = {
                    "frame": vf,
                    "roi": [x0, y0, x1 - x0, y1 - y0],
                    "luma_std": round(patch_std, 2),
                    "expected_ncc": exp_ncc,
                    "wrong_nccs": wrong_nccs,
                    "margin": margin,
                }
                if patch_std < min_std:
                    row["errors"].append(f"ROI washed out / glare (luma_std={patch_std:.2f} < {min_std})")
                elif exp_ncc < min_ncc:
                    row["errors"].append(f"expected visual template mismatch (ncc={exp_ncc} < {min_ncc})")
                elif wrong_nccs and margin is not None and margin < min_margin:
                    row["errors"].append(
                        f"ROI does not discriminate expected state from wrong/glare template (exp={exp_ncc}, wrong_max={max_wrong}, margin={margin} < {min_margin})"
                    )
                if save_locating_frames:
                    loc_dir.mkdir(parents=True, exist_ok=True)
                    safe_l = "".join(c if c.isalnum() or c in "-_" else "_" for c in lbl)[:32]
                    vis = Image.fromarray(frame_cache[vf]).copy()
                    drw = ImageDraw.Draw(vis)
                    drw.rectangle([x0, y0, x1, y1], outline=(255, 64, 64) if row["errors"] else (64, 224, 128), width=3)
                    vis.resize((960, 540)).save(loc_dir / f"state_{pos}_{safe_l}_f{vf}.png")

        if row["errors"] and row["status"] == "PASS":
            row["status"] = "FAIL"
            fail_msgs.append(f"{lbl}: " + "; ".join(row["errors"]))
            for key_f in ("to_frame", "from_frame"):
                if isinstance(chk.get(key_f), int):
                    frames_out.append(chk[key_f])
                    times.append(round(chk[key_f] / fps, 3))
                    break
        rows.append(row)

    frame_cache.clear()
    status = "FAIL" if fail_msgs else ("MISSING_EVIDENCE" if missing_msgs else "PASS")
    summary = (
        f"Verified {len(rows)} semantic state handoff(s) from observed runtime/visual evidence."
        if status == "PASS" else "; ".join(fail_msgs + missing_msgs)
    )
    return status, summary, {"checks": rows}, times, frames_out


def _load_audio_cue_template(chk: dict, sr: int) -> tuple[np.ndarray | None, str | None]:
    wav_p = chk.get("resolved_reference_wav_path") or chk.get("reference_wav_path")
    if wav_p:
        p = Path(wav_p)
        if not p.is_file():
            return None, f"missing reference_wav_path '{p.name}'"
        with wave.open(str(p), "rb") as wf:
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            wsr = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
        if sw != 2:
            return None, f"unsupported reference WAV sample width {sw*8}-bit (expected 16-bit PCM)"
        arr = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
        mono = arr.reshape(-1, ch).mean(axis=1)
        if wsr != sr and len(mono) > 1:
            t_old = np.linspace(0.0, 1.0, len(mono))
            n_new = max(2, int(round(len(mono) * sr / wsr)))
            mono = np.interp(np.linspace(0.0, 1.0, n_new), t_old, mono)
        return mono, None

    ck = chk.get("cue_kind")
    rng = np.random.default_rng(int(chk.get("seed", 2026)))
    if ck == "mechanical_switch_click":
        return mix_mod.synth_mechanical_switch_click(sr, rng), None
    if ck == "mechanical_switch_release":
        return mix_mod.synth_mechanical_switch_release(sr, rng), None
    if ck == "capacitive_glass_tap":
        return mix_mod.synth_capacitive_glass_tap(sr, rng), None
    if ck == "wireless_sync_confirm":
        return mix_mod.synth_wireless_sync_confirm(sr), None
    if ck == "ui_reel_tick":
        return mix_mod.synth_ui_reel_tick(sr, rng), None
    return None, f"missing reference_wav_path or unknown cue_kind={ck!r}"


def _sliding_norm_corr(sig: np.ndarray, tmpl_unit: np.ndarray, *, min_signal_rms: float) -> np.ndarray:
    m = len(tmpl_unit)
    n_fft = 1 << int(math.ceil(math.log2(len(sig) + m)))
    dot_valid = np.fft.irfft(np.fft.rfft(sig, n_fft) * np.fft.rfft(tmpl_unit[::-1], n_fft), n_fft)[m - 1 : len(sig)]
    cs = np.concatenate(([0.0], np.cumsum(sig)))
    cs2 = np.concatenate(([0.0], np.cumsum(sig * sig)))
    win_sum = cs[m:] - cs[:-m]
    win_sq = cs2[m:] - cs2[:-m]
    win_var = np.maximum(win_sq - (win_sum * win_sum) / m, 0.0)
    win_rms = np.sqrt(np.maximum(win_sq / m, 0.0))
    ncc = np.where(win_rms >= min_signal_rms, np.abs(dot_valid) / np.maximum(np.sqrt(win_var), 1e-9), 0.0)
    if len(win_rms) == 0 or float(np.max(win_rms)) < min_signal_rms:
        ncc[:] = 0.0
    return ncc


def _audit_audio_cue_match(checks: list[dict], master_mono: np.ndarray, sr: int) -> tuple[str, str, dict, list[float]]:
    rows: list[dict] = []
    fail_msgs: list[str] = []
    review_msgs: list[str] = []
    times: list[float] = []
    n_total = len(master_mono)

    for pos, chk in enumerate(checks):
        lbl = str(chk.get("label") if isinstance(chk, dict) and chk.get("label") else f"audio_cue_{pos}")
        val_errs = plan_mod.validate_audio_cue_match_check(chk, owner=f"audio_cue_{pos}")
        if val_errs:
            msg = "; ".join(val_errs)
            fail_msgs.append(msg)
            rows.append({"label": lbl, "status": "FAIL", "error": msg})
            continue

        tmpl, err = _load_audio_cue_template(chk, sr)
        if err or tmpl is None or len(tmpl) < 4:
            fail_msgs.append(f"{lbl}: {err or 'invalid empty cue template'}")
            rows.append({"label": lbl, "status": "FAIL", "error": err or "empty template"})
            continue

        tmpl0 = tmpl.astype(np.float64) - float(np.mean(tmpl))
        tnorm = float(np.linalg.norm(tmpl0))
        if tnorm < 1e-8:
            fail_msgs.append(f"{lbl}: zero-energy cue template")
            rows.append({"label": lbl, "status": "FAIL", "error": "zero-energy template"})
            continue
        tmpl_unit = tmpl0 / tnorm
        m = len(tmpl_unit)

        t0 = float(chk.get("search_start_sec", 0.0))
        t1 = float(chk["search_end_sec"]) if chk.get("search_end_sec") is not None else (n_total / sr)
        s0 = max(0, min(n_total - m, int(round(t0 * sr))))
        s1 = max(s0 + m + 1, min(n_total, int(round(t1 * sr)) + m))
        seg = master_mono[s0:s1].astype(np.float64)
        if len(seg) < m:
            fail_msgs.append(f"{lbl}: search window shorter than template ({len(seg)} < {m})")
            rows.append({"label": lbl, "status": "FAIL", "error": "short search window"})
            continue

        min_sig_rms = float(chk.get("min_signal_rms", 0.002))
        ncc = _sliding_norm_corr(seg, tmpl_unit, min_signal_rms=min_sig_rms)

        pk_idx = int(np.argmax(ncc))
        pk_ncc = float(ncc[pk_idx])
        det_sec = round((s0 + pk_idx) / sr, 4)
        med_floor = max(float(np.median(ncc)), 1e-6)
        snr_db = round(20.0 * math.log10(max(pk_ncc, 1e-9) / med_floor), 2)

        # Single-event template autocorrelation envelope so min_peak_separation_sec (e.g. 35ms)
        # detects distinct repeated events separated by 50ms even when < template duration (60ms),
        # while suppressing natural single-event sidelobes inside long templates.
        pad_self = np.concatenate((np.zeros(m), tmpl_unit, np.zeros(m)))
        self_ncc = _sliding_norm_corr(pad_self, tmpl_unit, min_signal_rms=1e-9)
        c0 = m
        half_span = np.maximum(
            self_ncc[c0 : c0 + m],
            self_ncc[c0 : c0 - m : -1],
        )
        # ±2ms neighborhood dilation absorbs slight AAC time/phase quantisation around sidelobes
        rad = max(1, int(round(0.002 * sr)))
        sl_bound = np.empty(m, dtype=np.float64)
        for d in range(m):
            sl_bound[d] = float(np.max(half_span[max(0, d - rad) : min(m, d + rad + 1)]))

        min_sep = max(1, int(round(float(chk.get("min_peak_separation_sec", 0.035)) * sr)))
        lags = np.abs(np.arange(len(ncc)) - pk_idx)
        cand = lags >= min_sep
        sl_ceil = np.where(lags < m, np.minimum(0.95, 1.15 * sl_bound[np.minimum(lags, m - 1)] * pk_ncc + 0.08), 0.0)
        eff_sec = np.where(cand & ((lags >= m) | (ncc > sl_ceil)), ncc, 0.0)

        sec_idx = int(np.argmax(eff_sec)) if np.any(cand) else pk_idx
        sec_ncc = float(eff_sec[sec_idx]) if np.any(cand) else 0.0
        sec_sec = round((s0 + sec_idx) / sr, 4) if sec_ncc > 0.0 else None
        uniq_ratio = round(pk_ncc / max(sec_ncc, 1e-6), 3)

        min_ncc = float(chk.get("min_ncc", 0.32))
        min_snr = float(chk.get("min_snr_db", 9.0))
        min_uniq = float(chk.get("min_uniqueness_ratio", 1.35))
        exp_sec = chk.get("expected_sec")
        tol_sec = float(chk.get("tol_sec", 0.050))

        row = {
            "label": lbl,
            "detected_sec": det_sec,
            "expected_sec": exp_sec,
            "peak_ncc": round(pk_ncc, 4),
            "snr_db": snr_db,
            "snr_db_definition": "20*log10(peak_ncc / median_ncc) matched-filter correlation contrast (not acoustic power SNR)",
            "second_ncc": round(sec_ncc, 4),
            "second_sec": sec_sec,
            "uniqueness_ratio": uniq_ratio,
            "status": "PASS",
        }
        if pk_ncc < min_ncc or snr_db < min_snr:
            row["status"] = "FAIL"
            msg = f"{lbl}: no distinct acoustic cue in [{t0:.2f}, {t1:.2f}]s (peak_ncc={pk_ncc:.3f} < {min_ncc}, snr={snr_db:.1f}dB < {min_snr}dB)"
            row["error"] = msg
            fail_msgs.append(msg)
            times.append(det_sec)
        elif np.any(cand) and uniq_ratio < min_uniq:
            row["status"] = "REVIEW"
            msg = f"{lbl}: ambiguous multiple similar cue peaks in [{t0:.2f}, {t1:.2f}]s (primary={det_sec:.4f}s, second={sec_sec}s, uniqueness={uniq_ratio:.2f} < {min_uniq})"
            row["error"] = msg
            review_msgs.append(msg)
            times.append(det_sec)
        elif exp_sec is not None and abs(det_sec - float(exp_sec)) > tol_sec:
            row["status"] = "FAIL"
            msg = f"{lbl}: cue detected at {det_sec:.4f}s != expected {float(exp_sec):.4f}s (±{tol_sec:.3f}s)"
            row["error"] = msg
            fail_msgs.append(msg)
            times.append(det_sec)
        rows.append(row)

    status = "FAIL" if fail_msgs else ("REVIEW" if review_msgs else "PASS")
    summary = (
        f"Matched {len(rows)} audio cue(s) directly in decoded final MP4 AAC audio."
        if status == "PASS" else "; ".join(fail_msgs + review_msgs)
    )
    return status, summary, {"cues": rows}, times


def _apply_roi_and_excludes(mask: np.ndarray, chk: dict) -> np.ndarray:
    h, w = mask.shape
    sr_roi = chk.get("search_roi")
    if sr_roi is not None:
        rx, ry, rw, rh = [int(v) for v in sr_roi]
        x0, y0 = max(0, rx), max(0, ry)
        x1, y1 = min(w, rx + rw), min(h, ry + rh)
        clipped = np.zeros_like(mask)
        clipped[y0:y1, x0:x1] = mask[y0:y1, x0:x1]
        mask = clipped
    for eb in (chk.get("exclude_boxes") or []):
        ex, ey, ew, eh = [int(v) for v in eb]
        mask[max(0, ey) : min(h, ey + eh), max(0, ex) : min(w, ex + ew)] = False
    return mask


def _compute_subject_mask(rgb: np.ndarray, chk: dict) -> np.ndarray:
    mode = str(chk.get("mode", "luma_above"))
    if mode == "luma_above":
        luma = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
        mask = luma >= float(chk.get("threshold", 45.0))
    elif mode == "luma_below":
        luma = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
        mask = luma <= float(chk.get("threshold", 200.0))
    elif mode == "target_rgb":
        trgb = np.array(chk["target_rgb"], dtype=np.float32)
        mask = np.max(np.abs(rgb.astype(np.float32) - trgb), axis=-1) <= float(chk.get("rgb_tol", 48.0))
    elif mode == "diff_from_border":
        bg = np.median(np.concatenate([rgb[0, :, :], rgb[-1, :, :], rgb[:, 0, :], rgb[:, -1, :]], axis=0), axis=0)
        mask = np.max(np.abs(rgb.astype(np.float32) - bg.astype(np.float32)), axis=-1) >= float(chk.get("color_tol", 28.0))
    elif mode == "matte_dir":
        raise ValueError("matte_dir requires external PNG alpha loader (handled per-frame)")
    else:
        raise ValueError(f"Unsupported frame_edge_clearance mode={mode!r}")

    return _apply_roi_and_excludes(mask, chk)


def _audit_frame_edge_clearance(
    checks: list[dict],
    ffmpeg: str,
    master_mp4: Path,
    exp_w: int,
    exp_h: int,
    fps: int,
    loc_dir: Path,
    save_locating_frames: bool,
    *,
    total_frames: int | None = None,
) -> tuple[str, str, dict, list[int], list[float]]:
    actual_w, actual_h = _probe_video_dimensions(master_mp4)
    if (actual_w, actual_h) != (int(exp_w), int(exp_h)):
        raise ValueError(f"Stream dimensions of {master_mp4.name} are {actual_w}x{actual_h}, expected {exp_w}x{exp_h}")
    frame_bytes = int(exp_w) * int(exp_h) * 3
    rows: list[dict] = []
    fail_msgs: list[str] = []
    fail_frames: list[int] = []
    fail_times: list[float] = []

    for pos, chk in enumerate(checks):
        lbl = str(chk.get("label") if isinstance(chk, dict) and chk.get("label") else f"edge_check_{pos}")
        val_errs = plan_mod.validate_frame_edge_clearance_check(chk, exp_w, exp_h, total_frames, owner=f"edge_check_{pos}")
        if val_errs:
            msg = "; ".join(val_errs)
            fail_msgs.append(msg)
            rows.append({"label": lbl, "passed": False, "violation_count": 1, "first_violation": {"reason": msg}, "errors": val_errs})
            continue

        sf = int(chk["start_frame"])
        ef = int(chk["end_frame"])
        min_area = int(chk.get("min_area_px", 32))
        edges_req = {
            "top": chk.get("min_top_px"),
            "bottom": chk.get("min_bottom_px"),
            "left": chk.get("min_left_px"),
            "right": chk.get("min_right_px"),
        }

        cmd = [
            ffmpeg, "-v", "error", "-i", str(master_mp4),
            "-vf", f"select=between(n\\,{sf}\\,{ef - 1})",
            "-fps_mode", "passthrough", "-vframes", str(ef - sf),
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            min_obs = {"top": None, "bottom": None, "left": None, "right": None}
            violations: list[dict] = []
            worst_score = 10**9
            worst_frame = sf
            worst_rgb = None
            worst_bbox = None
            scanned = 0

            try:
                assert proc.stdout is not None
                for idx_f in range(sf, ef):
                    raw = proc.stdout.read(frame_bytes)
                    if len(raw) != frame_bytes:
                        fail_msgs.append(f"{lbl}: short stream read at frame {idx_f}")
                        break
                    scanned += 1
                    rgb = np.frombuffer(raw, dtype=np.uint8).reshape(exp_h, exp_w, 3)
                    if chk.get("mode") == "matte_dir":
                        mdir = Path(chk.get("resolved_matte_dir") or chk.get("matte_dir") or "")
                        pat = str(chk.get("matte_pattern", "frame_{frame:04d}.png"))
                        mp = mdir / pat.format(frame=idx_f, local_frame=idx_f - sf)
                        if not mp.is_file():
                            msg = f"missing matte file '{mp.name}' for f{idx_f}"
                            violations.append({"frame": idx_f, "reason": msg})
                            continue
                        with Image.open(mp) as mim:
                            scale_mode = str(chk.get("matte_scale_mode", "exact"))
                            if mim.size != (exp_w, exp_h):
                                if scale_mode == "stretch":
                                    mim = mim.resize((exp_w, exp_h), Image.Resampling.NEAREST)
                                else:
                                    msg = (
                                        f"matte '{mp.name}' dimensions {mim.size[0]}x{mim.size[1]} != expected {exp_w}x{exp_h} "
                                        "(pass matte_scale_mode='stretch' to allow scaling)"
                                    )
                                    violations.append({"frame": idx_f, "reason": msg})
                                    if -10000 < worst_score:
                                        worst_score = -10000
                                        worst_frame = idx_f
                                        worst_rgb = rgb.copy()
                                        worst_bbox = None
                                    continue
                            alpha = np.asarray(mim.getchannel("A") if "A" in mim.getbands() else mim.convert("L"))
                            mask = _apply_roi_and_excludes(alpha >= int(chk.get("alpha_threshold", 128)), chk)
                    else:
                        mask = _compute_subject_mask(rgb, chk)
                    ys, xs = np.where(mask)
                    if len(xs) < min_area:
                        msg = f"missing target at f{idx_f} (area={len(xs)} < {min_area})"
                        violations.append({"frame": idx_f, "reason": msg})
                        if -10000 < worst_score:
                            worst_score = -10000
                            worst_frame = idx_f
                            worst_rgb = rgb.copy()
                            worst_bbox = None
                        continue

                    x0, x1 = int(xs.min()), int(xs.max())
                    y0, y1 = int(ys.min()), int(ys.max())
                    clr = {
                        "top": y0,
                        "bottom": (exp_h - 1) - y1,
                        "left": x0,
                        "right": (exp_w - 1) - x1,
                    }
                    for ek, val in clr.items():
                        if min_obs[ek] is None or val < min_obs[ek]:
                            min_obs[ek] = val

                    frame_deficits = []
                    min_slack = 10**9
                    for ek, req in edges_req.items():
                        if req is None:
                            continue
                        slack = clr[ek] - int(req)
                        if slack < min_slack:
                            min_slack = slack
                        if slack < 0:
                            frame_deficits.append(f"{ek}={clr[ek]}px < {int(req)}px")
                    if min_slack == 10**9:
                        min_slack = min(clr.values())

                    if frame_deficits:
                        violations.append({"frame": idx_f, "reason": ", ".join(frame_deficits), "clearance": clr})
                    if min_slack < worst_score:
                        worst_score = min_slack
                        worst_frame = idx_f
                        worst_rgb = rgb.copy()
                        worst_bbox = (x0, y0, x1, y1)
            finally:
                if proc.stdout:
                    proc.stdout.close()
                stderr_out = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
                if proc.stderr:
                    proc.stderr.close()
                rc = proc.wait()
                if rc != 0:
                    fail_msgs.append(f"{lbl}: ffmpeg decode error ({stderr_out[:120]})")

        if save_locating_frames and worst_rgb is not None:
            loc_dir.mkdir(parents=True, exist_ok=True)
            safe_l = "".join(c if c.isalnum() or c in "-_" else "_" for c in lbl)[:32]
            vis = Image.fromarray(worst_rgb)
            drw = ImageDraw.Draw(vis)
            if worst_bbox is not None:
                drw.rectangle(list(worst_bbox), outline=(255, 48, 48) if violations else (64, 224, 128), width=3)
            vis.resize((960, 540)).save(loc_dir / f"edge_clearance_{pos}_{safe_l}_f{worst_frame}.png")

        passed = (scanned == (ef - sf)) and not violations
        rows.append({
            "label": lbl,
            "frame_range": [sf, ef],
            "frames_scanned": scanned,
            "step": 1,
            "min_clearances_px": min_obs,
            "worst_frame": worst_frame,
            "violation_count": len(violations),
            "first_violation": violations[0] if violations else None,
            "passed": passed,
        })
        if not passed and violations:
            v0 = violations[0]
            fail_msgs.append(f"{lbl}: f{v0['frame']} {v0['reason']} ({len(violations)} offending frame(s) out of {scanned})")
            fail_frames.append(v0["frame"])
            fail_times.append(round(v0["frame"] / fps, 3))

    status = "FAIL" if fail_msgs else "PASS"
    summary = (
        f"Verified every frame (step=1) across {len(rows)} declared clearance window(s)."
        if status == "PASS" else "; ".join(fail_msgs)
    )
    return status, summary, {"windows": rows}, fail_frames, fail_times


def _evaluate_cut_batch(
    ffmpeg: str, master_mp4: Path, batch: list[dict], exp_w: int, exp_h: int,
    cut_rows: list, cut_reviews: list[str],
) -> int:
    """Keep decoded frames and array views local to this batch."""
    batch_indices = sorted({i for c in batch for i in (c["idx_a"], c["idx_b"])})
    frame_cache = _decode_exact_frames_rgb(ffmpeg, master_mp4, batch_indices, exp_w, exp_h)
    for vc in batch:
        fa = frame_cache[vc["idx_a"]]
        fb = frame_cache[vc["idx_b"]]
        if vc["roi_box"] is not None:
            x0, y0, x1, y1 = vc["roi_box"]
            fa = fa[y0:y1, x0:x1]
            fb = fb[y0:y1, x0:x1]
        diff = np.abs(fa.astype(np.float32) - fb.astype(np.float32))
        mad = round(float(diff.mean()), 4)
        max_px = round(float(diff.max()), 1)
        passed = mad <= vc["max_mad"]
        row = {
            "label": vc["label"],
            "frame_a": vc["idx_a"],
            "frame_b": vc["idx_b"],
            "mad": mad,
            "max_mad": vc["max_mad"],
            "max_channel_diff": max_px,
            "passed": passed,
        }
        if vc["roi_box"] is not None:
            x0, y0, x1, y1 = vc["roi_box"]
            row["roi"] = vc["roi_raw"]
            row["clipped_roi"] = [x0, y0, x1 - x0, y1 - y0]
        cut_rows[vc["position"]] = row
        if not passed:
            cut_reviews.append(f"{vc['label']} (f{vc['idx_a']}->f{vc['idx_b']}) MAD={mad} > {vc['max_mad']}")
    return len(frame_cache)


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
        master_probe = edit_mod.ffprobe_streams(ffprobe, master_mp4, check_fps=fps)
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
        if v["frame_clock"]["error"]:
            errs.append(f"master frame {v['frame_clock']['frame']}: {v['frame_clock']['error']}")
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
            foley_probe = edit_mod.ffprobe_streams(ffprobe, foley_mp4, check_fps=fps)
            fv = foley_probe["video"]
            foley_fs_ok, _ = check_faststart(foley_mp4)
            if not foley_fs_ok:
                errs.append("foley_only_mp4 moov not before mdat")
            if fv["frame_clock"]["error"]:
                errs.append(f"foley_only frame {fv['frame_clock']['frame']}: {fv['frame_clock']['error']}")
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
        audio_mode = ed.get("audio", {}).get("mode", "bgm_foley")
        if audio_mode == "foley_only":
            lufs_lo, lufs_hi = (-40.0, -6.0)
        elif audio_mode == "passthrough":
            lufs_lo, lufs_hi = (-34.0, -6.0)
        else:
            lufs_lo, lufs_hi = (-24.0, -9.0)
        tp_ceil = -0.5 if audio_mode == "passthrough" else -1.0
        if lufs is None or not (lufs_lo <= lufs <= lufs_hi):
            a_errs.append(f"integrated LUFS {lufs} outside [{lufs_lo}, {lufs_hi}]")
        if tp is None or tp > tp_ceil:
            a_errs.append(f"true peak {tp} dBFS exceeds {tp_ceil} dBTP ceiling")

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

    # Multiple gates inspect the same lossless mix during a single QA run.
    mix_samples = None

    def read_master_mix() -> np.ndarray:
        nonlocal mix_samples
        if mix_samples is None:
            mix_samples = decode_audio_stereo(ffmpeg, master_wav, sr=sr)
        return mix_samples

    # Gate 4: BGM / Master track identity & alignment (adaptive window + passthrough / foley_only support)
    audio_mode = ed.get("audio", {}).get("mode", "bgm_foley")
    if audio_mode in ("passthrough", "foley_only"):
        if master_st is None or not master_wav.exists():
            add_gate("bgm_track_identity_and_alignment", "MISSING_EVIDENCE", f"Need both master_mp4 and master_mix.wav in {audio_mode} mode", {})
        else:
            mw_ref = read_master_mix()
            ds = 4
            m_12k = master_st.mean(axis=1)[::ds]
            r_12k = mw_ref.mean(axis=1)[::ds]
            corr_mp, lag_mp = max_corr_with_lag(r_12k, m_12k, max_lag=240, step=1)
            lag_mp_ms = round(lag_mp / (sr / ds) * 1000.0, 2)
            b_errs = []
            if corr_mp < 0.90:
                b_errs.append(f"{audio_mode} master_mp4 vs master_mix.wav correlation too low ({corr_mp} < 0.90)")
            if abs(lag_mp_ms) > 16.7:
                b_errs.append(f"{audio_mode} audio lag {lag_mp_ms} ms exceeds 1 frame")
            add_gate(
                "bgm_track_identity_and_alignment",
                "PASS" if not b_errs else "FAIL",
                f"{audio_mode} audio identity & sync verified (master_mp4↔master_mix.wav r={corr_mp}, lag={lag_mp_ms}ms)." if not b_errs else "; ".join(b_errs),
                {"audio_mode": audio_mode, "corr_master_vs_wav": corr_mp, "lag_ms": lag_mp_ms},
            )
    elif master_st is None or not stem_bgm_wav.exists():
        add_gate("bgm_track_identity_and_alignment", "MISSING_EVIDENCE", "Need both master_mp4 and stem_bgm.wav to verify BGM identity", {})
    else:
        bgm_st = decode_audio_stereo(ffmpeg, stem_bgm_wav, sr=sr)
        ds = 4
        m_12k = master_st.mean(axis=1)[::ds]
        b_12k = bgm_st.mean(axis=1)[::ds]
        win_t0 = 2.70 if exp_sec >= 7.5 else round(exp_sec * 0.15, 2)
        win_t1 = 7.40 if exp_sec >= 7.5 else round(exp_sec * 0.90, 2)
        w0 = min(len(m_12k), int(win_t0 * (sr // ds)))
        w1 = min(len(m_12k), len(b_12k), int(win_t1 * (sr // ds)))
        corr_master_bgm, lag_mb = max_corr_with_lag(b_12k[w0:w1], m_12k[w0:w1], max_lag=240, step=1)
        lag_mb_ms = round(lag_mb / (sr / ds) * 1000.0, 2)

        bgm_cfg = ed["audio"]["bgm"]
        bgm_src = Path(bgm_cfg.get("resolved_path", "")) if bgm_cfg.get("resolved_path") else None
        corr_stem_src = None
        if bgm_src and bgm_src.exists():
            raw_ref = mix_mod.decode_bgm_stereo(ffmpeg, bgm_src, float(bgm_cfg.get("offset_sec", 0.0)), exp_samples, sr)
            r_12k = raw_ref.mean(axis=1)[::ds]
            corr_stem_src, _ = max_corr_with_lag(r_12k[w0:w1], b_12k[w0:w1], max_lag=240, step=1)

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
                "window_sec": [win_t0, win_t1],
                "corr_master_vs_stem_bgm": corr_master_bgm,
                "lag_master_vs_stem_ms": lag_mb_ms,
                "corr_stem_bgm_vs_source": corr_stem_src,
                "source_bgm_present": bool(bgm_src and bgm_src.exists()),
            },
            timestamp_sec=[win_t0, win_t1] if b_errs else None,
        )

    # Gate 5: Hero Foley anchor presence & sub-frame sync
    if audio_mode == "passthrough" and not ed["audio"].get("foley_cues"):
        add_gate(
            "key_foley_anchor_presence_and_sync",
            "PASS",
            "Audio passthrough mode (no discrete Foley cues; continuous source-to-master A/V sync verified in Gate 3 & Gate 15).",
            {"audio_mode": "passthrough", "hero_cues": []},
        )
    elif not foley_mp4.exists():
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
        mw_st = read_master_mix()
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

        foley_lbl = f"{last_foley_sec}s" if last_foley_sec is not None else "n/a (passthrough)"
        add_gate(
            "tail_truncation_and_last_sfx",
            "PASS" if not t_errs else "FAIL",
            f"Clean zero tail taper (mp4 last5ms={mp4_tail['last_5ms_max']}, last audible Foley={foley_lbl})." if not t_errs else "; ".join(t_errs),
            {"mp4_tail": mp4_tail, "wav_tail": wav_tail, "last_audible_foley_sec": last_foley_sec},
            timestamp_sec=round(exp_sec - 0.025, 3) if t_errs else None,
        )

    # Gate 8: Cache freshness & manifest integrity
    fm_doc, map_error = _read_manifest(frame_map_path)
    map_error = map_error or _frame_map_error(plan, fm_doc)
    if not mix_manifest_path.is_file() or not frame_map_path.is_file():
        add_gate("cache_freshness_and_manifest_integrity", "MISSING_EVIDENCE", "Missing mix_manifest.json or edit_frame_map.json", {})
    else:
        mm, mix_error = _read_manifest(mix_manifest_path)
        c_errs = []
        if mix_error:
            c_errs.append(mix_error)
        elif mm.get("edit_cache_key") != ed["edit_cache_key"]:
            c_errs.append(
                f"stale audio cache: mix_manifest.edit_cache_key='{mm.get('edit_cache_key')}' != edit-plan='{ed['edit_cache_key']}'"
            )
        if map_error:
            c_errs.append(map_error)
        has_3d_shots = any(
            s.get("is_3d", s.get("kind") in ("cycles_scene", "hardware_macro", "dual_device_studio"))
            for s in plan.get("shots", [])
        )
        vkey_file = out_dir / "edit" / f"{master_id}_video_only.cache_key"
        exp_vkey = edit_mod.video_clips_cache_key(plan, out_dir=out_dir)
        if not vkey_file.is_file():
            c_errs.append(f"Missing video cache key: {vkey_file.name}")
        elif not has_3d_shots or (out_dir / "renders").exists():
            cur_vkey = vkey_file.read_text(encoding="utf-8", errors="replace").strip()
            if cur_vkey != exp_vkey:
                c_errs.append(f"stale video cache: video_only.cache_key='{cur_vkey}' != expected '{exp_vkey}'")
        if project_path:
            c_errs.extend(_project_input_errors(plan, project_path))

        add_gate(
            "cache_freshness_and_manifest_integrity",
            "PASS" if not c_errs else "FAIL",
            f"All manifests and cache keys match edit_cache_key={ed['edit_cache_key']}." if not c_errs else "; ".join(c_errs),
            {
                "plan_edit_cache_key": ed["edit_cache_key"],
                "mix_manifest_cache_key": mm.get("edit_cache_key"),
                "expected_video_cache_key": exp_vkey,
                "frame_map_rows": len(fm_doc["frames"]) if isinstance(fm_doc.get("frames"), list) else 0,
            },
        )

    # Gate 9: Tail Foley/Airflow vs Fading BGM Balance + Hash-Bound Human Listening Sign-Off
    if audio_mode in ("passthrough", "foley_only"):
        add_gate(
            "tail_airflow_vs_bgm_balance",
            "PASS",
            f"{audio_mode} audio mode (no BGM bed fading over synthesized Foley); tail silence verified in Gate 7.",
            {"audio_mode": audio_mode},
            required=True,
        )
    elif bgm_st is None or not stem_foley_wav.exists() or master_st is None:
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

    # ---- Blueprint Editorial & Visual Gates (10..15) with Project-Declared Contracts ----
    qa_decl = plan.get("qa_declarations") or {}
    theme = qa_decl.get("theme", "dark")
    clips = ed.get("clips", [])
    n_vid_actual = master_probe["video"]["nb_read_frames"] if master_probe else exp_frames

    # Choose representative settled edit frame per clip for locating frames
    clip_mids: dict[str, int] = {}
    for cl in clips:
        e0, e1 = int(cl["edit_range"][0]), int(cl["edit_range"][1])
        ef = min(max(0, n_vid_actual - 1), e0 + int((e1 - e0) * 0.65))
        clip_mids[cl["clip_id"]] = ef

    comp_probe_frames = [int(x) for x in (qa_decl.get("composition_probe_frames") or [])]
    extract_targets = sorted(set(list(clip_mids.values()) + [min(max(0, n_vid_actual - 1), f) for f in comp_probe_frames]))

    loc_files: dict[int, Path] = {}
    if master_mp4.exists() and n_vid_actual >= exp_frames:
        loc_files = extract_frames_to_dict(ffmpeg, master_mp4, extract_targets, loc_dir, f"{case_label}_clip")

    # Gate 10: Shot Duration Distribution (intent-aware — hard FAIL on non-1:1 speed or <0.5s, REVIEW on undeclared long shots)
    dur_hard_fails = []
    dur_reviews = []
    review_times = []
    review_frames = []
    clip_stats = []
    for cl in clips:
        d_sec = float(cl["duration_sec"])
        share = round(d_sec / max(exp_sec, 1e-6), 3)
        sp = float(cl.get("speed_ratio", 1.0))
        intent = cl.get("intent", "standard")
        max_dur = cl.get("max_duration_sec")
        if max_dur is None:
            max_dur = 5.0 if intent == "standard" else 8.0
        max_dur = float(max_dur)
        mf = clip_mids[cl["clip_id"]]
        e0_sec = round(int(cl["edit_range"][0]) / fps, 3)
        e1_sec = round(int(cl["edit_range"][1]) / fps, 3)
        clip_stats.append({
            "clip_id": cl["clip_id"],
            "intent": intent,
            "duration_sec": d_sec,
            "max_duration_sec": max_dur,
            "edit_sec_range": [e0_sec, e1_sec],
            "share": share,
            "speed_ratio": sp,
            "locating_frame": mf,
            "locating_png": str(loc_files[mf]) if mf in loc_files else None,
        })
        if abs(sp - 1.0) > 1e-3:
            dur_hard_fails.append(f"{cl['clip_id']} non-1:1 speed_ratio={sp}")
        if d_sec < 0.5:
            dur_hard_fails.append(f"{cl['clip_id']} too short ({d_sec}s < 0.5s comprehension floor)")
        if d_sec > max_dur + 1e-6:
            dur_reviews.append(
                f"{cl['clip_id']} ({intent}) exceeds {max_dur:.1f}s ceiling ({d_sec:.2f}s @ {e0_sec:.2f}-{e1_sec:.2f}s); inspect locating frame f{mf}"
            )
            review_times.extend([e0_sec, e1_sec])
            review_frames.append(mf)
        if len(clips) >= 2 and intent == "standard" and share > 0.65:
            dur_reviews.append(f"{cl['clip_id']} dominates timeline ({share*100:.1f}% > 65%)")

    dur_status = "FAIL" if dur_hard_fails else ("REVIEW" if dur_reviews else "PASS")
    add_gate(
        "shot_duration_distribution",
        dur_status,
        f"{len(clips)} clip(s) match storyboard intent & 1:1 native speed: " + ", ".join(f"{c['clip_id']}={c['duration_sec']}s" for c in clip_stats)
        if dur_status == "PASS" else "; ".join(dur_hard_fails + dur_reviews),
        {"clips": clip_stats},
        timestamp_sec=review_times or None,
        frame=review_frames or [c["locating_frame"] for c in clip_stats],
    )

    # Gate 11: Rhythm Stagnation Check (unintended freeze detection; excludes declared intentional_hold_ranges_sec)
    if not master_mp4.exists():
        add_gate("rhythm_stagnation_check", "MISSING_EVIDENCE", "master_mp4 missing", {})
    else:
        mads15 = _rhythm_diffs(ffmpeg, master_mp4)
        win_len = min(22, len(mads15))  # ~1.47s window @ 15fps
        hold_ranges = list(qa_decl.get("intentional_hold_ranges_sec") or [])
        if ed.get("tail_hold_frames"):
            hold_ranges.append([(exp_frames - ed["tail_hold_frames"]) / fps, exp_frames / fps])

        def _overlaps_intentional_hold(t0: float, t1: float) -> bool:
            for hr in hold_ranges:
                h0, h1 = float(hr[0]), float(hr[1])
                if max(t0, h0) < min(t1, h1):
                    return True
            return False

        cand_windows = []
        for i in range(len(mads15) - win_len + 1 if win_len else 0):
            wt0 = round(i / 15.0, 3)
            wt1 = round((i + win_len) / 15.0, 3)
            if _overlaps_intentional_hold(wt0, wt1):
                continue
            cand_windows.append((float(np.mean(mads15[i : i + win_len])), i, wt0, wt1))

        if cand_windows:
            min_win_val, min_idx, stag_t0, stag_t1 = min(cand_windows, key=lambda x: x[0])
            min_win_mad = round(min_win_val, 4)
        else:
            min_win_mad, min_idx, stag_t0, stag_t1 = 0.0, 0, 0.0, round(win_len / 15.0, 3)

        stag_mid_sec = round((stag_t0 + stag_t1) * 0.5, 3)
        stag_ef = min(max(0, n_vid_actual - 1), int(round(stag_mid_sec * fps)))
        stag_png = None
        if save_locating_frames and n_vid_actual >= exp_frames:
            sm = extract_frames_to_dict(ffmpeg, master_mp4, [stag_ef], loc_dir, f"{case_label}_rhythm")
            stag_png = str(sm[stag_ef]) if stag_ef in sm else None

        has_stag_window = (win_len >= 18 and bool(cand_windows))
        stag_review = (has_stag_window and min_win_mad < 0.18)
        full_mean_mad = round(float(np.mean(mads15)) if mads15 else 0.0, 3)
        if not has_stag_window:
            stag_msg = (
                f"Skipped rhythm stagnation window check (<18 non-hold 15fps frames evaluated; "
                f"full-film mean MAD={round(full_mean_mad, 2)})."
            )
        elif stag_review:
            stag_msg = f"Detected unintended stagnation plateau ({stag_t0:.2f}-{stag_t1:.2f}s, mean MAD={min_win_mad} < 0.18) at edit f{stag_ef}; human pacing review needed."
        else:
            stag_msg = f"Lowest non-hold 1.5s motion window mean MAD={min_win_mad} (>= 0.18 floor; full-film mean={round(full_mean_mad, 2)})."
        add_gate(
            "rhythm_stagnation_check",
            "REVIEW" if stag_review else "PASS",
            stag_msg,
            {
                "sample_fps": 15,
                "stagnation_window_evaluated": has_stag_window,
                "excluded_intentional_holds_sec": hold_ranges,
                "window_sec": [stag_t0, stag_t1],
                "min_1.5s_window_mean_mad": min_win_mad,
                "full_film_mean_mad": full_mean_mad,
                "locating_frame": stag_ef,
                "locating_time_sec": stag_mid_sec,
                "locating_png": stag_png,
            },
            timestamp_sec=[stag_t0, stag_t1] if stag_review else stag_mid_sec,
            frame=stag_ef,
        )

    # Gate 12: Composition Negative Space & Safe Margins (theme-aware: dark studio vs light desktop canvas)
    if not loc_files:
        add_gate("composition_whitespace_and_margins", "MISSING_EVIDENCE", "Could not decode representative clip locating frames.", {})
    else:
        comp_rows = []
        comp_issues = []
        comp_targets: list[tuple[str, int, bool]] = []
        if comp_probe_frames:
            for pf in comp_probe_frames:
                ef = min(max(0, n_vid_actual - 1), pf)
                comp_targets.append((f"probe_f{ef}", ef, False))
        else:
            for cl in clips:
                cid = cl["clip_id"]
                comp_targets.append((cid, clip_mids[cid], cl["source_kind"] == "overlay"))

        for cid, mf, is_overlay_clip in comp_targets:
            if mf not in loc_files:
                continue
            im = np.asarray(Image.open(loc_files[mf]).convert("RGB"), dtype=np.float32)
            H_im, W_im, _ = im.shape
            luma = 0.299 * im[..., 0] + 0.587 * im[..., 1] + 0.114 * im[..., 2]
            my, mx = int(H_im * 0.05), int(W_im * 0.05)
            border_mask = np.zeros((H_im, W_im), dtype=bool)
            border_mask[:my, :] = True
            border_mask[H_im - my :, :] = True
            border_mask[:, :mx] = True
            border_mask[:, W_im - mx :] = True
            edge_bright_pct = round(float(np.mean(luma[border_mask] > 180.0) * 100.0), 3)
            edge_dark_pct = round(float(np.mean(luma[border_mask] < 35.0) * 100.0), 3)
            gx = np.abs(np.diff(luma, axis=1, prepend=luma[:, :1]))
            gy = np.abs(np.diff(luma, axis=0, prepend=luma[:1, :]))
            calm_pct = round(float(np.mean((gx + gy) < 6.0) * 100.0), 1)
            comp_rows.append({
                "clip_id": cid,
                "theme": theme,
                "locating_frame": mf,
                "locating_png": str(loc_files[mf]),
                "outer_5pct_bright_pct": edge_bright_pct,
                "outer_5pct_dark_pct": edge_dark_pct,
                "calm_whitespace_pct": calm_pct,
                "calm_negative_space_pct": calm_pct,
            })
            if theme == "dark" and is_overlay_clip and edge_bright_pct > 1.5:
                comp_issues.append(f"{cid} has bright UI/text bleeding into 5% safe margin ({edge_bright_pct}%)")
            if calm_pct < 35.0:
                comp_issues.append(f"{cid} low visual breathing-space ratio ({calm_pct}% < 35%)")

        space_lbl = "calm negative-space" if theme == "light" else "calm dark-canvas space"
        add_gate(
            "composition_whitespace_and_margins",
            "REVIEW" if comp_issues else "PASS",
            f"All {len(comp_rows)} locating frame(s) pass {theme}-theme safe-margin & breathing-space checks ({space_lbl} "
            + "/".join(f"{r['calm_negative_space_pct']}%" for r in comp_rows) + "); aesthetic balance remains human-verified."
            if not comp_issues else "; ".join(comp_issues),
            {
                "theme": theme,
                "clips": comp_rows,
                "human_review_note": "Numeric border-margin and negative-space ratios verified; subjective framing, card clearance, and visual taste still require human visual inspection on locating frames.",
            },
            frame=[r["locating_frame"] for r in comp_rows],
        )

    # Gate 13: Typography & 390px Mobile-Width Legibility (product-agnostic, reads project qa_declarations!)
    ov_by_id = {o["id"]: o for o in plan.get("overlays", [])}
    leg_cfg = qa_decl.get("legibility_checks") or {}
    declared_stamps = [float(x) for x in leg_cfg.get("stamps_sec") or []]
    declared_assertions = leg_cfg.get("telemetry_assertions") or []
    min_390_px = float(leg_cfg.get("min_font_px_390", 9.0))
    check_outer_bleed = leg_cfg.get("check_outer_bleed", theme == "dark")

    text_clips = [cl for cl in clips if cl["source_kind"] == "overlay"]
    if not text_clips and not declared_stamps:
        # Pure-software or shot-only films without explicit stamps: sample evenly across master_mp4 for 390px strip
        if master_mp4.exists() and n_vid_actual >= exp_frames:
            declared_stamps = [round(float(x), 3) for x in np.linspace(min(0.4, exp_sec * 0.1), max(0.5, exp_sec - 0.4), min(6, max(3, int(exp_sec // 3))))]

    if (not text_clips and not declared_stamps) or not master_mp4.exists():
        add_gate("chinese_typography_legibility", "MISSING_EVIDENCE", "No decoded overlay or declared locating frames available for legibility audit.", {})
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
                # Project-declared telemetry assertions first
                explicit_keys = set()
                for asrt in declared_assertions:
                    if asrt.get("overlay_id") in (None, sid):
                        k = asrt["key"]
                        explicit_keys.add(k)
                        if k in tel and tel.get(k) != asrt.get("expected", True):
                            leg_hard_fails.append(asrt.get("message") or f"{sid} failed telemetry assertion '{k}' ({tel.get(k)} != {asrt.get('expected', True)})")
                # Generic boolean clearance guard (compatible with any `clears_*` / `no_top_clip` key without hardcoding product names!)
                for k, v in tel.items():
                    if k in explicit_keys:
                        continue
                    if (k.startswith("clears_") or k == "no_top_clip") and v is False:
                        leg_hard_fails.append(f"{sid} layout clearance check '{k}' failed (telemetry)")
                if tel.get("font_px"):
                    phone_px = round(float(tel["font_px"]) * (390.0 / exp_w), 2)
                    row["phone_390px_font_px"] = phone_px
                    if phone_px < min_390_px:
                        leg_reviews.append(f"{sid} headline small at 390px width ({phone_px}px < {min_390_px}px)")
            if mf in loc_files:
                im_pil = Image.open(loc_files[mf]).convert("RGB")
                if not declared_stamps:
                    strip_imgs.append((f"{sid} (f{mf})", im_pil))
                if check_outer_bleed:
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
                            f"{sid} decoded text/graphic overflows frame edge ({', '.join(f'{k}={edge_bleeds[k]}%' for k in breached)}) at edit f{mf} ({mf/fps:.3f}s)"
                        )
                        fail_frames.append(mf)
                        fail_times.append(round(mf / fps, 4))
            leg_rows.append(row)

        # Extract declared 390px inspection stamps directly from master_mp4 when provided
        if declared_stamps and n_vid_actual >= exp_frames:
            stamp_frames = [min(max(0, n_vid_actual - 1), int(round(ts * fps))) for ts in declared_stamps]
            stamp_map = extract_frames_to_dict(ffmpeg, master_mp4, stamp_frames, loc_dir, f"{case_label}_390")
            for ts, ef in zip(declared_stamps, stamp_frames):
                if ef in stamp_map:
                    im_pil = Image.open(stamp_map[ef]).convert("RGB")
                    strip_imgs.append((f"{ts:.2f}s (f{ef})", im_pil))
                    if not text_clips:
                        leg_rows.append({
                            "clip_id": "declared_stamp",
                            "locating_frame": ef,
                            "locating_time_sec": ts,
                            "locating_png": str(stamp_map[ef]),
                        })

        strip_path = None
        if strip_imgs:
            pw, ph, pad, cap = 390, 219, 14, 30
            cols = min(len(strip_imgs), 2 if len(strip_imgs) > 4 else len(strip_imgs))
            rows_n = (len(strip_imgs) + cols - 1) // cols
            st = Image.new("RGB", (pw * cols + pad * (cols + 1), (ph + cap) * rows_n + pad * (rows_n + 1)), (10, 12, 18))
            dr = ImageDraw.Draw(st)
            try:
                fnt = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 16)
            except Exception:
                fnt = ImageFont.load_default()
            for idx, (lb, im) in enumerate(strip_imgs):
                r_i, c_i = divmod(idx, cols)
                x = pad + c_i * (pw + pad)
                y = pad + r_i * (ph + cap + pad)
                dr.text((x + 2, y), f"390px 1:1 — {lb}", fill=(230, 240, 255), font=fnt)
                st.paste(im.resize((pw, ph), Image.Resampling.LANCZOS), (x, y + cap))
            strip_path = loc_dir / f"{case_label}_chinese_legibility_390px.png"
            st.save(strip_path)

        leg_status = "FAIL" if leg_hard_fails else ("REVIEW" if leg_reviews else "PASS")
        leg_summary = (
            "; ".join(leg_hard_fails + leg_reviews)
            if (leg_hard_fails or leg_reviews)
            else f"Checked {len(leg_rows)} legibility target(s) ({len(strip_imgs)} frame(s) rendered to 390px mobile-width strip); visual readability remains human-verified."
        )
        add_gate(
            "chinese_typography_legibility",
            leg_status,
            leg_summary,
            {
                "overlays": leg_rows,
                "phone_390px_strip_png": str(strip_path) if strip_path else None,
                "human_review_note": "Inspect the saved 390px phone-width strip to confirm instant 1st-glance readability, clean selection/playhead tracking, and zero text overlap.",
            },
            timestamp_sec=fail_times or None,
            frame=fail_frames or [r["locating_frame"] for r in leg_rows],
        )

    # Gate 14 (Project-Declared): Screen / Playhead Motion Cadence Audit (catches 60fps video with 20Hz repeated screen frames!)
    motion_windows = qa_decl.get("motion_windows") or []
    if motion_windows:
        if not master_mp4.exists():
            add_gate("screen_motion_cadence_audit", "MISSING_EVIDENCE", "master_mp4 missing for motion cadence audit", {})
        else:
            mw_rows = []
            mw_fails = []
            mw_times = []
            for mw in motion_windows:
                lbl = mw["label"]
                ss = float(mw["start_sec"])
                n_f = int(mw.get("frames", 24))
                roi = mw.get("roi", [0, 0, exp_w, exp_h])
                align_roi = bool(mw.get("align_roi", False))
                cadence = mw.get("cadence", "continuous_60hz")
                min_diff = float(mw.get("min_diff", 0.35))
                min_active_ratio = float(mw.get("min_active_ratio", 0.65))
                max_hold_allowed = int(mw.get("max_hold_run", 1))

                # Optional source UI capture cadence check
                src_audit = None
                if mw.get("source_capture_dir"):
                    sdir = out_dir / mw["source_capture_dir"]
                    if sdir.exists():
                        s_start = int(mw.get("source_start_frame", 1))
                        s_imgs = []
                        for k in range(s_start, s_start + n_f):
                            fp = sdir / f"frame_{k:04d}.png"
                            if fp.exists():
                                s_imgs.append(np.asarray(Image.open(fp).convert("RGB"), dtype=np.float32))
                        if len(s_imgs) >= 4:
                            s_diffs = [round(float(np.abs(s_imgs[i] - s_imgs[i - 1]).mean()), 4) for i in range(1, len(s_imgs))]
                            s_act = sum(1 for d in s_diffs if d > min_diff)
                            s_ratio = round(s_act / len(s_diffs), 3)
                            src_audit = {
                                "source_dir": str(sdir),
                                "container_fps": fps,
                                "active": s_act,
                                "total_steps": len(s_diffs),
                                "active_ratio": s_ratio,
                                "active_change_ratio": s_ratio,
                                "active_change_pct": round(s_ratio * 100.0, 1),
                                "effective_hz": round(s_ratio * fps, 1),
                                "estimated_change_rate_hz": round(s_ratio * fps, 1),
                                "sample_diffs": s_diffs[:12],
                            }
                            if cadence == "continuous_60hz" and s_ratio < min_active_ratio:
                                mw_fails.append(
                                    f"'{lbl}' source UI sequence shows low-Hz stutter (container={fps}fps, active={s_act}/{len(s_diffs)} [{round(s_ratio*100,1)}%], est_change_rate={s_ratio*fps:.1f}Hz)"
                                )
                                mw_times.append(ss)

                # Decoded MP4 ROI-aligned cadence check
                try:
                    frames_arr = _decode_video_window_rgb(ffmpeg, master_mp4, ss, n_f, width=exp_w, height=exp_h)
                except ValueError as exc:
                    mw_fails.append(f"'{lbl}' decoded stream mismatch: {exc}")
                    mw_times.append(ss)
                    continue
                actual_n = int(frames_arr.shape[0])
                diffs, shifts = _aligned_roi_diffs(frames_arr, roi, align_roi=align_roi)
                active_flags = [d > min_diff for d in diffs]
                active_cnt = sum(1 for a in active_flags if a)
                active_ratio = round(active_cnt / max(1, len(diffs)), 3)
                active_pct = round(active_ratio * 100.0, 1)
                eff_hz = round(active_ratio * fps, 1)
                win_end = round(ss + actual_n / fps, 4)

                # Longest consecutive held/duplicate run
                max_hold = 0
                cur_hold = 0
                for a in active_flags:
                    if not a:
                        cur_hold += 1
                        max_hold = max(max_hold, cur_hold)
                    else:
                        cur_hold = 0

                frame_by_frame_updated = (
                    bool(active_ratio >= min_active_ratio and max_hold <= max_hold_allowed)
                    if cadence == "continuous_60hz"
                    else None
                )
                row = {
                    "label": lbl,
                    "start_sec": ss,
                    "measurement_window_sec": [round(ss, 4), win_end],
                    "frames": actual_n,
                    "container_fps": fps,
                    "roi": roi,
                    "align_roi": align_roi,
                    "cadence": cadence,
                    "min_diff": min_diff,
                    "active_steps": active_cnt,
                    "total_steps": len(diffs),
                    "active_ratio": active_ratio,
                    "active_change_ratio": active_ratio,
                    "active_change_pct": active_pct,
                    "frame_by_frame_updated": frame_by_frame_updated,
                    "effective_hz": eff_hz,
                    "estimated_change_rate_hz": eff_hz,
                    "metric_meaning": "estimated_change_rate_hz = active_change_ratio * container_fps (measures ROI pixel updates only; distinct from container_fps and speed-curve conformance)",
                    "speed_curve_intent_note": "Cadence check verifies frame-to-frame ROI pixel updates only; speed-curve timing & aesthetic ease still require trajectory_checks and 1.0x human review.",
                    "max_hold_run": max_hold,
                    "sample_diffs": diffs[:15],
                    "sample_shifts": shifts[:8] if align_roi else None,
                    "source_sequence_audit": src_audit,
                }
                mw_rows.append(row)

                if cadence == "continuous_60hz":
                    if active_ratio < min_active_ratio or max_hold > max_hold_allowed:
                        mw_fails.append(
                            f"'{lbl}' decoded ROI cadence failed (window={ss:.2f}-{win_end:.2f}s, container={fps}fps, active={active_cnt}/{len(diffs)} [{active_pct}%], est_change_rate={eff_hz}Hz, max_hold_run={max_hold}; align_roi={align_roi})"
                        )
                        mw_times.append(ss)
                elif cadence == "periodic_1hz":
                    min_tr = int(mw.get("min_transitions", 1))
                    max_tr = int(mw.get("max_transitions", max(4, int(actual_n / fps * 3))))
                    if not (min_tr <= active_cnt <= max_tr):
                        mw_fails.append(
                            f"'{lbl}' periodic_1hz transitions={active_cnt} outside expected [{min_tr}, {max_tr}] in window {ss:.2f}-{win_end:.2f}s @ {fps}fps container"
                        )
                        mw_times.append(ss)
                else:
                    mw_fails.append(
                        f"'{lbl}' has unsupported cadence {cadence!r} (expected one of {', '.join(ALLOWED_MOTION_CADENCES)})"
                    )
                    mw_times.append(ss)

            win_descs = [
                f"{r['label']} [window={r['measurement_window_sec'][0]:.2f}-{r['measurement_window_sec'][1]:.2f}s, container={fps}fps, active={r['active_steps']}/{r['total_steps']} ({r['active_change_pct']}%), est_change_rate={r['effective_hz']}Hz]"
                for r in mw_rows
            ]
            add_gate(
                "screen_motion_cadence_audit",
                "PASS" if not mw_fails else "FAIL",
                f"All {len(mw_rows)} ROI cadence window(s) passed @ {fps}fps container ("
                + "; ".join(win_descs)
                + "); ROI pixel updates verified — speed-curve intent still requires trajectory_checks / 1.0x human review."
                if not mw_fails else "; ".join(mw_fails),
                {
                    "container_fps": fps,
                    "windows": mw_rows,
                    "human_review_note": "Estimated change rate (active_change_ratio * container_fps) confirms per-frame ROI updates, not speed-curve aesthetics; inspect at 1.0x real speed.",
                },
                timestamp_sec=mw_times or None,
            )

    # Gate 14b (Project-Declared): Trackable Object Start / Zoom / Settle Trajectory Audit
    traj_checks = qa_decl.get("trajectory_checks") or []
    if traj_checks:
        if not master_mp4.exists():
            add_gate("object_trajectory_audit", "MISSING_EVIDENCE", "master_mp4 missing for trajectory audit", {})
        else:
            traj_rows = []
            traj_fails = []
            traj_times = []
            for tc_cfg in traj_checks:
                lbl = tc_cfg["label"]
                t0 = float(tc_cfg.get("start_sec", 0.0))
                t1 = float(tc_cfg.get("end_sec", exp_sec))
                n_cnt = max(2, int(round((t1 - t0) * fps)) + 1)
                try:
                    frames_arr = _decode_video_window_rgb(ffmpeg, master_mp4, t0, n_cnt, width=exp_w, height=exp_h).astype(np.float32)
                except ValueError as exc:
                    traj_fails.append(f"'{lbl}' decoded stream mismatch: {exc}")
                    traj_times.append(t0)
                    continue
                actual_n = int(frames_arr.shape[0])

                roi_t = tc_cfg.get("roi", [0, 0, exp_w, exp_h])
                rx, ry, rw, rh = [int(v) for v in roi_t]
                rx = max(0, min(exp_w - 4, rx))
                ry = max(0, min(exp_h - 4, ry))
                rw = max(4, min(exp_w - rx, rw))
                rh = max(4, min(exp_h - ry, rh))
                patches = frames_arr[:, ry : ry + rh, rx : rx + rw, :]

                min_area = int(tc_cfg.get("min_area_px", 16))
                if tc_cfg.get("target_rgb") is not None:
                    trgb = np.array(tc_cfg["target_rgb"], dtype=np.float32)
                    rtol = float(tc_cfg.get("rgb_tol", 48.0))
                    masks = np.max(np.abs(patches - trgb), axis=-1) <= rtol
                else:
                    luma = 0.299 * patches[..., 0] + 0.587 * patches[..., 1] + 0.114 * patches[..., 2]
                    if tc_cfg.get("luma_max") is not None:
                        masks = luma <= float(tc_cfg["luma_max"])
                    else:
                        masks = luma >= float(tc_cfg.get("luma_min", 170.0))

                cxs: list[float | None] = []
                cys: list[float | None] = []
                diams: list[float | None] = []
                for idx_f in range(actual_n):
                    ys_i, xs_i = np.where(masks[idx_f])
                    if len(xs_i) < min_area:
                        cxs.append(None)
                        cys.append(None)
                        diams.append(None)
                    else:
                        cxs.append(float(np.mean(xs_i)) + rx)
                        cys.append(float(np.mean(ys_i)) + ry)
                        diams.append(math.sqrt(float(len(xs_i))))

                valid_diams = [d for d in diams[: min(6, len(diams))] if d is not None]
                base_diam = float(np.median(valid_diams)) if valid_diams else None
                scale_ratios = [
                    (round(d / base_diam, 4) if (d is not None and base_diam and base_diam > 0) else None)
                    for d in diams
                ]

                move_step_px = float(tc_cfg.get("move_step_px", 1.2))
                move_init_px = float(tc_cfg.get("move_init_px", 4.0))
                scale_chg_tol = float(tc_cfg.get("scale_change_tol", 0.08))
                settle_step_px = float(tc_cfg.get("settle_step_px", 0.8))
                settle_scale_step = float(tc_cfg.get("settle_scale_step", 0.02))

                step_dists = [0.0]
                for i in range(1, actual_n):
                    if cxs[i] is not None and cxs[i - 1] is not None:
                        step_dists.append(math.hypot(cxs[i] - cxs[i - 1], cys[i] - cys[i - 1]))
                    else:
                        step_dists.append(0.0)

                actual_move_start = None
                for i in range(1, actual_n):
                    cum = (
                        math.hypot(cxs[i] - cxs[0], cys[i] - cys[0])
                        if (cxs[i] is not None and cxs[0] is not None)
                        else 0.0
                    )
                    if step_dists[i] >= move_step_px or cum >= move_init_px:
                        actual_move_start = round(t0 + i / fps, 4)
                        break

                actual_scale_start = None
                for i in range(1, actual_n - 1):
                    sr_i = scale_ratios[i]
                    sr_n = scale_ratios[i + 1]
                    if sr_i is not None and sr_n is not None:
                        if abs(sr_i - 1.0) >= scale_chg_tol and abs(sr_n - 1.0) >= scale_chg_tol:
                            actual_scale_start = round(t0 + i / fps, 4)
                            break

                scale_steps = [0.0]
                for i in range(1, actual_n):
                    if scale_ratios[i] is not None and scale_ratios[i - 1] is not None:
                        scale_steps.append(abs(scale_ratios[i] - scale_ratios[i - 1]))
                    else:
                        scale_steps.append(0.0)

                last_active_idx = 0
                for i in range(1, actual_n):
                    if step_dists[i] > settle_step_px or scale_steps[i] > settle_scale_step:
                        last_active_idx = i
                actual_settle_sec = round(t0 + last_active_idx / fps, 4)

                early_max_scale_dev = None
                if tc_cfg.get("expected_scale_start_sec") is not None:
                    exp_zs = float(tc_cfg["expected_scale_start_sec"])
                    cut_i = max(1, min(actual_n, int(round((exp_zs - t0) * fps))))
                    devs = [abs(r - 1.0) for r in scale_ratios[:cut_i] if r is not None]
                    if devs:
                        early_max_scale_dev = round(max(devs), 4)

                row_t = {
                    "label": lbl,
                    "window_sec": [t0, t1],
                    "frames_checked": actual_n,
                    "container_fps": fps,
                    "baseline_diam_px": round(base_diam, 2) if base_diam else None,
                    "actual_move_start_sec": actual_move_start,
                    "actual_scale_start_sec": actual_scale_start,
                    "actual_settle_sec": actual_settle_sec,
                    "early_max_scale_deviation": early_max_scale_dev,
                    "end_scale_ratio": next((r for r in reversed(scale_ratios) if r is not None), None),
                }
                traj_rows.append(row_t)

                if tc_cfg.get("expected_move_start_sec") is not None:
                    exp_ms = float(tc_cfg["expected_move_start_sec"])
                    tol_ms = float(tc_cfg.get("move_start_tol_sec", 0.25))
                    if actual_move_start is None or abs(actual_move_start - exp_ms) > tol_ms:
                        traj_fails.append(f"'{lbl}' move start {actual_move_start}s != expected {exp_ms}s (±{tol_ms}s)")
                        traj_times.append(actual_move_start if actual_move_start is not None else t0)

                if tc_cfg.get("expected_scale_start_sec") is not None:
                    exp_ss = float(tc_cfg["expected_scale_start_sec"])
                    tol_ss = float(tc_cfg.get("scale_start_tol_sec", 0.20))
                    if actual_scale_start is None or abs(actual_scale_start - exp_ss) > tol_ss:
                        traj_fails.append(f"'{lbl}' scale/zoom start {actual_scale_start}s != expected {exp_ss}s (±{tol_ss}s; early_max_dev={early_max_scale_dev})")
                        traj_times.append(actual_scale_start if actual_scale_start is not None else exp_ss)

                if tc_cfg.get("expected_settle_sec") is not None:
                    exp_st = float(tc_cfg["expected_settle_sec"])
                    tol_st = float(tc_cfg.get("settle_tol_sec", 0.20))
                    if abs(actual_settle_sec - exp_st) > tol_st:
                        traj_fails.append(f"'{lbl}' settle time {actual_settle_sec}s != expected {exp_st}s (±{tol_st}s)")
                        traj_times.append(actual_settle_sec)

            add_gate(
                "object_trajectory_audit",
                "PASS" if not traj_fails else "FAIL",
                f"Verified {len(traj_rows)} trackable object trajectory window(s) ("
                + "; ".join(f"{r['label']}: move@{r['actual_move_start_sec']}s, zoom@{r['actual_scale_start_sec']}s, settle@{r['actual_settle_sec']}s" for r in traj_rows)
                + "); aesthetic smoothness remains 1.0x human-reviewed."
                if not traj_fails else "; ".join(traj_fails),
                {
                    "trajectories": traj_rows,
                    "human_review_note": "Trajectory audit checks start/zoom/settle timestamps quantitatively; ease aesthetics still require 1.0x real-speed human review.",
                },
                timestamp_sec=traj_times or None,
            )

    # Gate 14c (Project-Declared Camera Plans): Director Motion Contract Audit (surfaces REVIEW with shot & field names)
    cam_shots = [s for s in (plan.get("shots") or []) if s.get("camera_plan_rel") or s.get("camera_plan_audit")]
    if cam_shots:
        node_bin = shutil.which("node")
        cam_script = SCRIPT_DIR / "software_camera.mjs"
        proj_root = Path(plan.get("project_root", "")) if plan.get("project_root") else None
        cam_rows = []
        cam_fails = []
        cam_reviews = []
        for cs in cam_shots:
            audit_doc = None
            cp_rel = cs.get("camera_plan_rel")
            cp_file = (proj_root / cp_rel).resolve() if (proj_root and cp_rel) else None
            if cp_file and cp_file.exists() and node_bin and cam_script.exists():
                proc = subprocess.run(
                    [node_bin, str(cam_script), "--plan", str(cp_file), "--fps", str(fps), "--frames", str(cs["duration_frames"]), "--audit"],
                    capture_output=True, text=True, encoding="utf-8",
                )
                if proc.stdout.strip():
                    audit_doc = json.loads(proc.stdout)
            if audit_doc is None:
                audit_doc = cs.get("camera_plan_audit")
            if audit_doc is None:
                cam_reviews.append(f"shot '{cs['id']}' camera_plan '{cp_rel}': unable to run audit (no node/cached audit)")
                continue

            cam_rows.append({"shot_id": cs["id"], "camera_plan_rel": cp_rel, "audit": audit_doc})
            for iss in (audit_doc.get("issues") or []):
                cam_fails.append(f"shot '{cs['id']}' ({cp_rel}): {iss}")
            for r_item in (audit_doc.get("review_items") or []):
                cam_reviews.append(
                    f"shot '{cs['id']}' -> {r_item.get('target_id')} [{r_item.get('field')}]: {r_item.get('message')}"
                )
            if not audit_doc.get("review_items") and audit_doc.get("warnings"):
                for w in audit_doc["warnings"]:
                    cam_reviews.append(f"shot '{cs['id']}': {w}")

        dm_status = "FAIL" if cam_fails else ("REVIEW" if cam_reviews else "PASS")
        add_gate(
            "director_motion_contract_audit",
            dm_status,
            f"All {len(cam_rows)} camera plan(s) have complete finite motion_contract + 3-question storyboard fields."
            if dm_status == "PASS" else "; ".join(cam_fails + cam_reviews),
            {
                "camera_plans": cam_rows,
                "human_review_note": "Verify any REVIEW items above by adding missing motion_contract fields or adjusting out-of-range timestamps.",
            },
            required=True,
        )

    # Gate 15 (Project-Declared): Same-Gain Before/After Audio Audit (catches +3 dB sneak boost on lossless WAV & decoded AAC!)
    sga = qa_decl.get("same_gain_audit") or {}
    if sga.get("enabled"):
        if not master_wav.exists() or master_st is None:
            add_gate("same_gain_before_after_audit", "MISSING_EVIDENCE", "Need master_mix.wav and master_mp4 for same-gain audit", {})
        else:
            mw_st_full = read_master_mix()
            wav_mono = mw_st_full.mean(axis=1)
            aac_mono = master_st.mean(axis=1)

            def _seg_metrics(sig: np.ndarray, t0: float, t1: float) -> tuple[float, float]:
                i0, i1 = max(0, int(round(t0 * sr))), min(len(sig), int(round(t1 * sr)))
                s = sig[i0:i1]
                pk = round(20.0 * math.log10(max(float(np.max(np.abs(s))) if len(s) else 1e-9, 1e-9)), 3)
                rm = rms_db(s)
                return pk, rm

            pairs = [(sga["before_voiced_sec"], sga["after_voiced_sec"], "primary_voiced")]
            if sga.get("before_voiced_sec_2") and sga.get("after_voiced_sec_2"):
                pairs.append((sga["before_voiced_sec_2"], sga["after_voiced_sec_2"], "secondary_voiced"))

            wav_pk_tol = float(sga.get("wav_peak_tol_db", 0.10))
            wav_rms_tol = float(sga.get("wav_rms_tol_db", 0.10))
            aac_pk_tol = float(sga.get("aac_peak_tol_db", 0.45))
            aac_rms_tol = float(sga.get("aac_rms_tol_db", 0.45))

            sg_fails = []
            pair_reports = []
            for bef, aft, pname in pairs:
                wp_a, wr_a = _seg_metrics(wav_mono, float(bef[0]), float(bef[1]))
                wp_b, wr_b = _seg_metrics(wav_mono, float(aft[0]), float(aft[1]))
                ap_a, ar_a = _seg_metrics(aac_mono, float(bef[0]), float(bef[1]))
                ap_b, ar_b = _seg_metrics(aac_mono, float(aft[0]), float(aft[1]))

                wp_d = round(wp_b - wp_a, 3)
                wr_d = round(wr_b - wr_a, 3)
                ap_d = round(ap_b - ap_a, 3)
                ar_d = round(ar_b - ar_a, 3)

                pair_reports.append({
                    "pair": pname,
                    "before_sec": bef,
                    "after_sec": aft,
                    "lossless_wav": {"before_peak": wp_a, "after_peak": wp_b, "peak_delta_db": wp_d, "before_rms": wr_a, "after_rms": wr_b, "rms_delta_db": wr_d},
                    "decoded_aac": {"before_peak": ap_a, "after_peak": ap_b, "peak_delta_db": ap_d, "before_rms": ar_a, "after_rms": ar_b, "rms_delta_db": ar_d},
                })
                if abs(wp_d) > wav_pk_tol or abs(wr_d) > wav_rms_tol:
                    sg_fails.append(f"{pname} lossless WAV gain drift (peak={wp_d:+.2f} dB, rms={wr_d:+.2f} dB; tol=±{wav_pk_tol}/{wav_rms_tol} dB)")
                if abs(ap_d) > aac_pk_tol or abs(ar_d) > aac_rms_tol:
                    sg_fails.append(f"{pname} decoded AAC gain drift (peak={ap_d:+.2f} dB, rms={ar_d:+.2f} dB; tol=±{aac_pk_tol}/{aac_rms_tol} dB)")

            # Deleted duration & splice seam verification
            splice_ev = {}
            raw_p = Path(sga["resolved_source_raw_wav"]) if sga.get("resolved_source_raw_wav") else None
            cut_p = Path(sga["resolved_source_cut_wav"]) if sga.get("resolved_source_cut_wav") else None
            if raw_p and raw_p.exists() and cut_p and cut_p.exists() and sga.get("deleted_range_sec"):
                with wave.open(str(raw_p), "rb") as wf:
                    raw_dur = wf.getnframes() / wf.getframerate()
                with wave.open(str(cut_p), "rb") as wf:
                    cut_dur = wf.getnframes() / wf.getframerate()
                d0, d1 = float(sga["deleted_range_sec"][0]), float(sga["deleted_range_sec"][1])
                xfade = float(sga.get("crossfade_sec", 0.008))
                exp_removed = (d1 - d0) + xfade
                actual_removed = round(raw_dur - cut_dur, 4)
                dur_err_ms = round(abs(actual_removed - exp_removed) * 1000.0, 2)
                splice_ev["deleted_duration_check"] = {
                    "raw_dur_sec": round(raw_dur, 4),
                    "cut_dur_sec": round(cut_dur, 4),
                    "expected_removed_sec": round(exp_removed, 4),
                    "actual_removed_sec": actual_removed,
                    "error_ms": dur_err_ms,
                }
                if dur_err_ms > 25.0:
                    sg_fails.append(f"deleted duration mismatch ({actual_removed}s vs expected {exp_removed:.4f}s)")

            if sga.get("splice_edit_sec") is not None:
                sp_t = float(sga["splice_edit_sec"])
                sp_i = int(round(sp_t * sr))
                win = wav_mono[max(0, sp_i - 480) : min(len(wav_mono), sp_i + 480)]
                max_step = round(float(np.max(np.abs(np.diff(win)))) if len(win) > 1 else 0.0, 5)
                splice_ev["splice_seam_continuity"] = {
                    "splice_edit_sec": sp_t,
                    "max_sample_step": max_step,
                }
                if max_step > 0.15:
                    sg_fails.append(f"splice click/discontinuity at {sp_t:.3f}s (max_step={max_step} > 0.15)")

            add_gate(
                "same_gain_before_after_audit",
                "PASS" if not sg_fails else "FAIL",
                f"Verified exact same-gain Before/After across {len(pair_reports)} aligned voiced window(s) (lossless WAV + decoded AAC + splice seam OK)."
                if not sg_fails else "; ".join(sg_fails),
                {"pairs": pair_reports, "splice_audit": splice_ev},
                timestamp_sec=[float(sga["after_voiced_sec"][0]), float(sga["after_voiced_sec"][1])] if sg_fails else None,
            )

    # Gate 16 (Project-Declared Creative Brief): Evidence + Three Approaches + On-Disk Asset Presence Audit
    cb = plan.get("creative_brief")
    if isinstance(cb, dict):
        cb_reviews = []
        ev = cb.get("evidence") or {}
        for req_ev in ("who", "pain", "proof_moment", "core_selling_point"):
            val = ev.get(req_ev)
            if not isinstance(val, str) or not val.strip():
                cb_reviews.append(f"evidence.{req_ev} missing/empty")

        proj_root = Path(plan["project_root"]) if plan.get("project_root") else None
        avail_assets = ev.get("available_assets")
        checked_assets = 0
        if isinstance(avail_assets, dict) and proj_root is not None:
            for ak, ainfo in sorted(avail_assets.items()):
                if not isinstance(ainfo, dict):
                    continue
                files_list = ainfo.get("files")
                if not isinstance(files_list, list):
                    continue
                for rel_f in files_list:
                    rel_s = str(rel_f or "").strip()
                    if not rel_s:
                        continue
                    checked_assets += 1
                    fp = (proj_root / rel_s).resolve()
                    if not fp.exists() or not fp.is_file():
                        cb_reviews.append(
                            f"evidence.available_assets.{ak} missing file on disk: '{rel_s}' (same-asset executability is stale)"
                        )

        sel_mode = cb.get("selection_mode", "three_options_autonomous")
        opts = cb.get("options") or []
        dec = cb.get("decision") or {}
        valid_axes = {"opening_perspective", "reveal_order", "proof_mechanism"}

        if sel_mode != "user_directed":
            if not isinstance(opts, list) or len(opts) < 3:
                cb_reviews.append(f"expected >= 3 creative options (got {len(opts) if isinstance(opts, list) else 0})")
            else:
                sigs = set()
                opt_ids = []
                for idx_o, opt in enumerate(opts):
                    oid = str(opt.get("id") or f"opt_{idx_o}")
                    opt_ids.append(oid)
                    for req_f in ("id", "title", "first_impression", "value_action", "lasting_impression", "key_asset_dependency"):
                        v_f = opt.get(req_f)
                        if not isinstance(v_f, str) or not v_f.strip():
                            cb_reviews.append(f"option '{oid}' missing '{req_f}'")
                    if opt.get("executable_with_available_assets") is not True:
                        cb_reviews.append(f"option '{oid}' must set executable_with_available_assets=true (all 3 options must be executable with current available_assets)")
                    axes = [a for a in (opt.get("difference_axes") or []) if a in valid_axes]
                    if not axes:
                        cb_reviews.append(f"option '{oid}' missing difference_axes in {sorted(valid_axes)}")
                    sigs.add((str(opt.get("approach_tag") or ""), tuple(sorted(axes))))
                if len(sigs) < 2:
                    cb_reviews.append("options lack substantive structural difference across (approach_tag, difference_axes)")

                sel_id = dec.get("selected_option_id")
                if not sel_id or sel_id not in opt_ids:
                    cb_reviews.append(f"decision.selected_option_id ({sel_id!r}) must match one of {opt_ids}")
                if not isinstance(dec.get("why_selected"), str) or not dec["why_selected"].strip():
                    cb_reviews.append("decision.why_selected missing/empty")
                rej = dec.get("rejected_tradeoffs") or {}
                if not isinstance(rej, dict) or len(rej) < 2:
                    cb_reviews.append(f"decision.rejected_tradeoffs must cover the other options (>= 2 entries, got {len(rej) if isinstance(rej, dict) else 0})")
                else:
                    for oid in opt_ids:
                        if oid != sel_id and (not isinstance(rej.get(oid), str) or not rej[oid].strip()):
                            cb_reviews.append(f"decision.rejected_tradeoffs missing explanation for '{oid}'")

        cb_status = "REVIEW" if cb_reviews else "PASS"
        add_gate(
            "creative_brief_contract",
            cb_status,
            f"Verified creative_brief schema, {len(opts)} executable option(s), and {checked_assets} declared asset file(s) on disk ({sel_mode}, selected='{dec.get('selected_option_id')}'); semantic video-to-option fidelity remains 1.0x human/blind-reviewed."
            if cb_status == "PASS" else "; ".join(cb_reviews),
            {
                "selection_mode": sel_mode,
                "option_ids": [o.get("id") for o in opts] if isinstance(opts, list) else [],
                "selected_option_id": dec.get("selected_option_id"),
                "checked_asset_files": checked_assets,
                "verification_scope": "schema_completeness_and_on_disk_asset_existence_only",
                "human_review_note": "Machine QA verifies brief completeness and on-disk asset presence at QA time; verifying that rendered video shots actually realize the chosen approach remains 1.0x human/blind-reviewed.",
                "review_reasons": cb_reviews,
            },
            required=True,
        )

    # Opt-in Gate 17 (Project-Declared): Zero-Cut Continuity MAD Audit
    cut_checks = (qa_decl or {}).get("cut_continuity_checks") or []
    if cut_checks:
        if not master_mp4.exists() or not frame_map_path.exists():
            add_gate(
                "cut_continuity_audit",
                "MISSING_EVIDENCE",
                "Need master_mp4 and edit_frame_map.json for cut_continuity_checks",
                {},
            )
        elif map_error:
            add_gate("cut_continuity_audit", "MISSING_EVIDENCE", map_error, {})
        else:
            n_fm = len(fm_doc["frames"])
            v_info = (master_probe or {}).get("video") or {}
            bounds = plan_mod.plate_ranges(ed)
            cut_rows = [None] * len(cut_checks)
            cut_reviews = []
            valid_checks = []
            for position, chk in enumerate(cut_checks):
                if not isinstance(chk, dict):
                    msg = f"cut_continuity_checks[{position}]: expected an object"
                    cut_rows[position] = {"label": f"check {position}", "passed": False, "error": msg}
                    cut_reviews.append(msg)
                    continue
                lbl = str(chk.get("label") or f"{chk.get('from_clip_id', '?')}->{chk.get('to_clip_id', '?')}")
                max_mad, mad_err = plan_mod.parse_cut_max_mad(chk)
                raw_a = chk.get("frame_a")
                raw_b = chk.get("frame_b")

                idx_a = None
                idx_b = None
                idx_err = None
                if raw_a is not None:
                    if isinstance(raw_a, bool) or not isinstance(raw_a, int):
                        idx_err = f"{lbl}: invalid non-integer frame_a={raw_a!r}"
                    else:
                        idx_a = int(raw_a)
                elif isinstance(chk.get("from_clip_id"), str) and chk["from_clip_id"] in bounds:
                    idx_a = bounds[chk["from_clip_id"]][1] - 1

                if raw_b is not None:
                    if isinstance(raw_b, bool) or not isinstance(raw_b, int):
                        idx_err = idx_err or f"{lbl}: invalid non-integer frame_b={raw_b!r}"
                    else:
                        idx_b = int(raw_b)
                elif isinstance(chk.get("to_clip_id"), str) and chk["to_clip_id"] in bounds:
                    idx_b = bounds[chk["to_clip_id"]][0]

                if mad_err:
                    msg = f"{lbl}: {mad_err}"
                    cut_rows[position] = {"label": lbl, "frame_a": idx_a, "frame_b": idx_b, "max_mad": chk.get("max_mad"), "passed": False, "error": msg}
                    cut_reviews.append(msg)
                    continue
                if idx_err:
                    cut_rows[position] = {"label": lbl, "frame_a": raw_a, "frame_b": raw_b, "passed": False, "error": idx_err}
                    cut_reviews.append(idx_err)
                    continue
                if idx_a is None or idx_b is None:
                    msg = f"{lbl}: could not resolve frame indices ({idx_a}, {idx_b})"
                    cut_rows[position] = {"label": lbl, "frame_a": idx_a, "frame_b": idx_b, "passed": False, "error": msg}
                    cut_reviews.append(msg)
                    continue
                if not (0 <= idx_a < n_fm) or not (0 <= idx_b < n_fm):
                    msg = f"{lbl}: frame index out of range (frame_a={idx_a}, frame_b={idx_b}, total_frames={n_fm})"
                    cut_rows[position] = {"label": lbl, "frame_a": idx_a, "frame_b": idx_b, "passed": False, "error": msg}
                    cut_reviews.append(msg)
                    continue
                if idx_a == idx_b:
                    msg = f"{lbl}: identical frame indices rejected (frame_a={idx_a}, frame_b={idx_b}); two distinct frames are required"
                    cut_rows[position] = {"label": lbl, "frame_a": idx_a, "frame_b": idx_b, "passed": False, "error": msg}
                    cut_reviews.append(msg)
                    continue

                roi_raw = chk.get("roi")
                roi_box, roi_err = _validate_cut_roi(roi_raw, exp_w, exp_h)
                if roi_err:
                    msg = f"{lbl}: {roi_err}"
                    cut_rows[position] = {
                        "label": lbl, "frame_a": idx_a, "frame_b": idx_b,
                        "roi": roi_raw, "frame_size": [exp_w, exp_h], "passed": False, "error": msg,
                    }
                    cut_reviews.append(msg)
                    continue

                valid_checks.append({
                    "position": position,
                    "label": lbl, "idx_a": idx_a, "idx_b": idx_b,
                    "max_mad": max_mad, "roi_raw": roi_raw, "roi_box": roi_box,
                })

            MAX_CUT_BATCH_FRAMES = 16
            check_batches: list[list[dict]] = []
            cur_batch: list[dict] = []
            cur_frames: set[int] = set()
            for vc in valid_checks:
                needed = {vc["idx_a"], vc["idx_b"]}
                if cur_batch and len(cur_frames | needed) > MAX_CUT_BATCH_FRAMES:
                    check_batches.append(cur_batch)
                    cur_batch = [vc]
                    cur_frames = set(needed)
                else:
                    cur_batch.append(vc)
                    cur_frames |= needed
            if cur_batch:
                check_batches.append(cur_batch)

            decode_mode = "batched_exact_select" if valid_checks else "none"
            total_decoded = 0
            for batch in check_batches:
                total_decoded += _evaluate_cut_batch(ffmpeg, master_mp4, batch, exp_w, exp_h, cut_rows, cut_reviews)

            cc_status = "REVIEW" if cut_reviews else "PASS"
            located = next((r for r in cut_rows if not r["passed"]), cut_rows[0])
            first_f = located.get("frame_b")
            if type(first_f) is not int or not 0 <= first_f < n_fm:
                first_f = None
            add_gate(
                "cut_continuity_audit",
                cc_status,
                f"Verified {len(cut_rows)} declared zero-cut transition(s) within MAD threshold ({decode_mode})."
                if cc_status == "PASS" else "; ".join(cut_reviews),
                {
                    "cuts": cut_rows,
                    "decode_mode": decode_mode,
                    "decoded_frame_count": total_decoded,
                    "decode_batches": len(check_batches),
                    "confirmed_cfr": v_info.get("frame_clock", {}).get("confirmed", False),
                    "review_reasons": cut_reviews,
                },
                required=True,
                frame=first_f,
            )

    # Opt-in Gate 18 (Project-Declared): Cross-Shot State Continuity & Visual Content Audit
    state_checks = (qa_decl or {}).get("state_continuity_checks") or []
    if state_checks:
        need_mp4 = any(isinstance(c, dict) and (c.get("visual_content_check") or c.get("transition_type") == "match") for c in state_checks)
        if need_mp4 and not master_mp4.exists():
            add_gate("state_continuity_audit", "MISSING_EVIDENCE", "master_mp4 missing for state visual continuity check", {})
        else:
            proj_r = Path(plan["project_root"]) if plan.get("project_root") else (project_path.resolve().parent if project_path else None)
            dis_paths: set[Path] = {plan_path.resolve()}
            if project_path:
                dis_paths.add(project_path.resolve())
            if proj_r is not None:
                for rk in ("film_rel", "copy_rel", "creative_brief_rel", "product_specs_rel"):
                    if plan.get(rk):
                        dis_paths.add((proj_r / plan[rk]).resolve())
            sc_status, sc_sum, sc_ev, sc_times, sc_frames = _audit_state_continuity(
                state_checks, ffmpeg, master_mp4, exp_w, exp_h, fps, exp_frames, loc_dir, save_locating_frames,
                project_root=proj_r, disallowed_paths=dis_paths, frame_map_doc=fm_doc if fm_doc else None,
            )
            add_gate(
                "state_continuity_audit",
                sc_status,
                sc_sum,
                sc_ev,
                required=True,
                timestamp_sec=sc_times or None,
                frame=sc_frames or None,
            )

    # Opt-in Gate 19 (Project-Declared): Independent Decoded-MP4 Acoustic Cue Match Audit
    audio_cue_checks = (qa_decl or {}).get("audio_cue_match_checks") or []
    if audio_cue_checks:
        if master_st is None or len(master_st) == 0:
            add_gate("audio_cue_match_audit", "MISSING_EVIDENCE", "Decoded master_mp4 audio stream unavailable", {})
        else:
            ac_status, ac_sum, ac_ev, ac_times = _audit_audio_cue_match(audio_cue_checks, master_st.mean(axis=1), sr)
            add_gate(
                "audio_cue_match_audit",
                ac_status,
                ac_sum,
                ac_ev,
                required=True,
                timestamp_sec=ac_times or None,
            )

    # Opt-in Gate 20 (Project-Declared): Every-Frame (step=1) Subject Edge Clearance Audit
    edge_checks = (qa_decl or {}).get("frame_edge_clearance_checks") or []
    if edge_checks:
        if not master_mp4.exists():
            add_gate("frame_edge_clearance_audit", "MISSING_EVIDENCE", "master_mp4 missing for frame_edge_clearance_audit", {})
        else:
            ec_status, ec_sum, ec_ev, ec_frames, ec_times = _audit_frame_edge_clearance(
                edge_checks, ffmpeg, master_mp4, exp_w, exp_h, fps, loc_dir, save_locating_frames,
                total_frames=exp_frames,
            )
            add_gate(
                "frame_edge_clearance_audit",
                ec_status,
                ec_sum,
                ec_ev,
                required=True,
                timestamp_sec=ec_times or None,
                frame=ec_frames or None,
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

    is_pure_sw = bool(plan and plan.get("track") == "software" and not plan.get("requires_blender"))
    is_passthrough = bool(plan and (plan.get("edit") or {}).get("audio", {}).get("mode") == "passthrough")
    if is_pure_sw:
        human_notes = [
            "Silent comprehension & visual hierarchy (confirm viewers immediately see the UI state, selection/focus, and result without audio).",
            "Canvas framing and legibility (check that cards leave the active UI and result visible).",
            "Listen to both full segments at matched gain and check the splice."
            if plan.get("qa_declarations", {}).get("same_gain_audit") else "Listen at normal speed for action timing, balance and the tail fade.",
            "Mobile-width readability (inspect locating_frames/*_chinese_legibility_390px.png at 1:1 390px width).",
        ]
    else:
        human_notes = [
            "Creative pacing & visual composition (camera sweep path, shadow legibility, focal separation on locating frames).",
            "Material authenticity (confirm realistic industrial surface finish vs unintended synthetic gloss).",
            "Audio balance & feel (confirm natural musical/voice/Foley balance and clean tail fade)."
            if is_passthrough else "Musical feel & Foley timbre taste (natural BGM ducking feel, mechanical vs capacitive contrast, tail clean fade).",
            "Mobile-width readability (inspect locating_frames/*_chinese_legibility_390px.png at 1:1 390px width).",
        ]

    report = {
        "schema_version": "3.1",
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
        "human_judgment_required": human_notes,
    }

    cb_doc = plan.get("creative_brief") if isinstance(plan, dict) else None
    if isinstance(cb_doc, dict):
        dec = cb_doc.get("decision") or {}
        report["creative_selection"] = {
            "product_name": cb_doc.get("product_name"),
            "selection_mode": cb_doc.get("selection_mode"),
            "evidence": cb_doc.get("evidence"),
            "selected_option_id": dec.get("selected_option_id"),
            "why_selected": dec.get("why_selected"),
            "rejected_tradeoffs": dec.get("rejected_tradeoffs"),
            "options_summary": [
                {
                    "id": o.get("id"),
                    "title": o.get("title"),
                    "approach_tag": o.get("approach_tag"),
                    "difference_axes": o.get("difference_axes"),
                }
                for o in (cb_doc.get("options") or [])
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
    if isinstance(cb_doc, dict):
        dec = cb_doc.get("decision") or {}
        lines.extend([
            "",
            "## Creative Direction & Selection",
            "",
            f"- **Mode**: `{cb_doc.get('selection_mode', 'unknown')}` | **Selected**: `{dec.get('selected_option_id')}`",
            f"- **Why Selected**: {dec.get('why_selected', '')}",
            "",
            "| Option | Approach | Difference Axes | Trade-Off / Status |",
            "| --- | --- | --- | --- |",
        ])
        rej = dec.get("rejected_tradeoffs") or {}
        for o in (cb_doc.get("options") or []):
            oid = o.get("id")
            st = "**SELECTED**" if oid == dec.get("selected_option_id") else f"Rejected: {rej.get(oid, '-')}"
            lines.append(f"| `{oid}` ({o.get('title', '')}) | `{o.get('approach_tag', '')}` | {', '.join(o.get('difference_axes') or [])} | {st} |")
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
