#!/usr/bin/env python3
"""v3.4 Portal Bridge: Seamless 3D Hardware <-> Software Canvas One-Take Handoff.

Generates a single frame-accurate PNG sequence (`frame_%04d.png`) + `portal_manifest.json` bridging
a 3D Cycles `portal_dive` sequence (`display_%04d.png`) into a 60Hz `web_capture` / `native_capture`
sequence (`frame_%04d.png`), or pulling back cleanly (`software_to_3d`), across a tunable exponential
scale-matched feathered handoff window (`handoff_frames`).
"""
from __future__ import annotations
from pathlib import Path
import argparse
import json
import math
import os
import re
import shutil
import tempfile
import numpy as np
from PIL import Image

NUMBERED_FRAME_RE = re.compile(r"^frame_(\d{4,})\.png$")


def _list_indexed_frames(seq_dir: Path, pat: str) -> list[Path]:
    frames = []
    idx = 1
    while True:
        fp = seq_dir / (pat % idx)
        if not fp.is_file():
            break
        frames.append(fp)
        idx += 1
    if not frames:
        frames = sorted(p for p in seq_dir.iterdir() if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg"))
    if not frames:
        raise FileNotFoundError(f"No sequence frames found in {seq_dir} (pattern={pat!r})")
    return frames


def _load_resized_rgb(path: Path, width: int, height: int) -> np.ndarray:
    with Image.open(path) as raw_im:
        im = raw_im.convert("RGB")
        if im.size != (width, height):
            im = im.resize((width, height), Image.Resampling.LANCZOS)
        return np.asarray(im, dtype=np.float32)


def _zoom_crop_rgb(arr: np.ndarray, zoom_factor: float, width: int, height: int) -> np.ndarray:
    if abs(zoom_factor - 1.0) <= 1e-4:
        return arr
    cw = max(16, int(round(width / max(1.0, zoom_factor))))
    ch = max(16, int(round(height / max(1.0, zoom_factor))))
    x0 = max(0, (width - cw) // 2)
    y0 = max(0, (height - ch) // 2)
    im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB").crop((x0, y0, x0 + cw, y0 + ch))
    return np.asarray(im.resize((width, height), Image.Resampling.LANCZOS), dtype=np.float32)


def build_portal_bridge(
    dir_a: Path,
    dir_b: Path,
    out_dir: Path,
    direction: str = "3d_to_software",
    handoff_frames: int = 12,
    width: int = 1920,
    height: int = 1080,
    pat_a: str = "display_%04d.png",
    pat_b: str = "frame_%04d.png",
) -> dict:
    """Build a continuous portal-handoff sequence combining sequence A and sequence B."""
    frames_a = _list_indexed_frames(Path(dir_a), pat_a)
    frames_b = _list_indexed_frames(Path(dir_b), pat_b)
    seq1, seq2 = frames_a, frames_b
    if len(seq1) < 2 or len(seq2) < 2:
        raise ValueError(
            f"portal_bridge requires at least 2 frames in both dir_a and dir_b "
            f"(got dir_a={len(seq1)}, dir_b={len(seq2)})"
        )

    hf = max(2, min(int(handoff_frames), len(seq1), len(seq2)))
    lead_a = seq1[:-hf]
    blend_a = seq1[-hf:]
    blend_b = seq2[:hf]
    tail_b = seq2[hf:]

    out_path = Path(out_dir)
    out_resolved = out_path.resolve()
    if out_resolved == Path(dir_a).resolve() or out_resolved == Path(dir_b).resolve():
        raise ValueError(f"portal_bridge out_dir must differ from input directories: {out_path}")
    out_path.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=".portal_stage_", dir=str(out_path)))
    out_idx = 0
    keep_stage_for_backup = False

    try:
        def _emit_img(rgb_arr: np.ndarray) -> None:
            nonlocal out_idx
            out_idx += 1
            out_f = stage_dir / f"frame_{out_idx:04d}.png"
            Image.fromarray(np.clip(np.round(rgb_arr), 0, 255).astype(np.uint8), mode="RGB").save(out_f)

        for p in lead_a:
            _emit_img(_load_resized_rgb(p, width, height))

        for k in range(hf):
            u = (k + 0.5) / hf
            alpha = 0.5 - 0.5 * math.cos(math.pi * u)  # Smooth C1 feather cross-dissolve
            z_a = math.pow(1.06, u) if direction == "3d_to_software" else math.pow(0.94, u)
            z_b = math.pow(1.06, 1.0 - u) if direction == "software_to_3d" else 1.0
            img_a = _zoom_crop_rgb(_load_resized_rgb(blend_a[k], width, height), max(1.0, z_a), width, height)
            img_b = _zoom_crop_rgb(_load_resized_rgb(blend_b[k], width, height), max(1.0, z_b), width, height)
            blended = (1.0 - alpha) * img_a + alpha * img_b
            _emit_img(blended)

        for p in tail_b:
            _emit_img(_load_resized_rgb(p, width, height))

        manifest = {
            "schema_version": "3.5",
            "direction": direction,
            "handoff_frames": hf,
            "lead_frames": len(lead_a),
            "tail_frames": len(tail_b),
            "total_frames": out_idx,
            "resolution": [width, height],
            "pattern": "frame_%04d.png",
            "source_frame_map": {
                "dir_a_total_frames": len(frames_a),
                "dir_b_total_frames": len(frames_b),
                "dir_a_lead_range": [0, len(lead_a) - 1] if lead_a else None,
                "handoff_bridge_range": [len(lead_a), len(lead_a) + hf - 1],
                "dir_b_offset_in_bridge": len(lead_a),
                "dir_b_tail_start_local": hf,
            },
        }
        (stage_dir / "portal_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        # Verify full staged output before modifying out_path
        for idx in range(1, out_idx + 1):
            sf = stage_dir / f"frame_{idx:04d}.png"
            if not sf.is_file() or sf.stat().st_size <= 0:
                raise RuntimeError(f"Portal bridge staged frame missing/empty: {sf}")

        # Transactional 2-phase commit with full rollback so partial replacements never leave mixed old/new outputs
        backup_dir = stage_dir / "_backup"
        backup_dir.mkdir(exist_ok=True)
        new_names = [f"frame_{idx:04d}.png" for idx in range(1, out_idx + 1)] + ["portal_manifest.json"]
        stale_names = [
            existing.name
            for existing in out_path.iterdir()
            if existing.is_file()
            and (m := NUMBERED_FRAME_RE.match(existing.name))
            and int(m.group(1)) > out_idx
        ]
        affected_existing = [name for name in (*new_names, *stale_names) if (out_path / name).is_file()]

        moved_to_backup: list[str] = []
        placed_new: list[str] = []
        try:
            for name in affected_existing:
                os.replace(out_path / name, backup_dir / name)
                moved_to_backup.append(name)
            for name in new_names:
                os.replace(stage_dir / name, out_path / name)
                placed_new.append(name)
        except Exception as commit_err:
            rollback_errors: list[str] = []
            for name in reversed(placed_new):
                try:
                    dst = out_path / name
                    if dst.exists():
                        dst.unlink()
                except Exception as exc:
                    rollback_errors.append(f"unlink {name}: {exc}")
            for name in reversed(moved_to_backup):
                try:
                    src_bak = backup_dir / name
                    if src_bak.exists():
                        os.replace(src_bak, out_path / name)
                except Exception as exc:
                    rollback_errors.append(f"restore {name}: {exc}")
            if rollback_errors:
                preserved = out_path / ".portal_rollback_backup"
                if preserved.exists():
                    preserved = out_path / f".portal_rollback_backup_{os.getpid()}"
                try:
                    os.replace(backup_dir, preserved)
                    preserved_msg = str(preserved.resolve())
                except Exception:
                    keep_stage_for_backup = True
                    preserved_msg = str(backup_dir.resolve())
                raise RuntimeError(
                    f"Portal bridge commit failed ({commit_err}) and rollback hit error(s) ({'; '.join(rollback_errors)}). "
                    f"Backup preserved at: {preserved_msg}"
                ) from commit_err
            raise
    finally:
        if keep_stage_for_backup:
            for item in stage_dir.iterdir():
                if item.name == "_backup":
                    continue
                try:
                    if item.is_dir():
                        shutil.rmtree(item, ignore_errors=True)
                    else:
                        item.unlink()
                except Exception:
                    pass
        else:
            shutil.rmtree(stage_dir, ignore_errors=True)

    print(f"[portal-bridge] Built {out_idx} frames ({direction}, handoff={hf}f) -> {out_path}")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="Bridge 3D Hardware portal_dive & 2D/2.5D Software sequence seamlessly.")
    ap.add_argument("--dir-a", type=Path, required=True)
    ap.add_argument("--dir-b", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--direction", choices=["3d_to_software", "software_to_3d"], default="3d_to_software")
    ap.add_argument("--handoff-frames", type=int, default=12)
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--pat-a", type=str, default="display_%04d.png")
    ap.add_argument("--pat-b", type=str, default="frame_%04d.png")
    args = ap.parse_args()
    build_portal_bridge(
        args.dir_a, args.dir_b, args.out,
        direction=args.direction, handoff_frames=args.handoff_frames,
        width=args.width, height=args.height, pat_a=args.pat_a, pat_b=args.pat_b,
    )


if __name__ == "__main__":
    main()
