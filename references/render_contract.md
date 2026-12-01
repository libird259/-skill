# Module ① Render & Frame-Clock Contract (`v3.0`)

This document defines the frozen contract between **Module ① (Dynamic Hardware Studio & Sweep Light)** and future Modules ②–④.

## 1. Unified Frame Clock

- **Timeline FPS**: Integer `60` (`60/1` exact timebase), audio sample rate `48000 Hz` (`800` samples per frame).
- **Half-Open Intervals**: Every shot spans `[global_in, global_out)` with `duration_frames = global_out - global_in`.
- **Local vs Blender Frame Mapping**:
  - `local_frame` ranges from `-motion_pad_before` to `duration_frames - 1 + motion_pad_after` (deliverable frames: `0 .. duration_frames - 1`).
  - `blender_frame = local_frame + 1` (deliverable frames: `1 .. duration_frames`, matching Blender's 1-based `%04d` sequence convention).
  - UI capture sequence index: `ui_frame_idx = local_frame + motion_pad_before + 1` (`frame_0001.png .. frame_NNNN.png`), bound in Blender with `image_user.frame_offset = motion_pad_before`, `source = 'SEQUENCE'`, `use_auto_refresh = True`, `colorspace_settings.name = 'sRGB'`.
- **No Unbounded Modulo Wrapping**: Rotor angles are integrated monotonically across frames (`theta(f)` continuous and differentiable for Cycles subframe evaluation at `180°` shutter angle, `motion_blur_shutter = 0.5`).

## 2. Per-Shot Artifact Layout

Under `<out_dir>/shots/<shot_id>/<variant>/`:

| Artifact | Format | Color / Precision | Purpose |
| --- | --- | --- | --- |
| `<shot_id>.blend` | Blender 4.x scene | Relative paths (`//...`) | Editable, relocatable studio scene |
| `beauty/beauty_0001.exr` .. | MultiLayer / RGB OpenEXR (ZIP) | Scene-linear 16-bit half float | High-dynamic-range compositing for Modules ② & ③ |
| `crypto/crypto_0001.exr` .. | MultiLayer OpenEXR (ZIP, lossless) | **32-bit full float** (`Cryptomatte Object` + `Asset`) | Anti-aliased, motion-blurred subject matte extraction |
| `display/display_0001.png` .. | 8-bit PNG | AgX display-referred sRGB | Preview, visual QA, direct H.264/BT.709 delivery |
| `meta/frame_0001.json` .. | JSON | Exact frame/event/variant metadata | Per-frame cache validation & audit trail |
| `<out_dir>/videos/<shot_id>[_<variant>].mp4` | H.264 (`libx264`, `yuv420p`, BT.709, `+faststart`) | `1920×1080`, `60/1 fps`, CFR | Playable delivery & Module ③ edit source |

## 3. Caching & Invalidation

- Each shot compiles a deterministic `cache_key` (SHA-256 of product JSON, GLB file digests, UI HTML digest, shot/studio/camera/event specs, render script hashes, and variant).
- Resuming a partial render skips only frames whose `beauty`, `crypto`, `display`, and `meta` exist and match `cache_key`.
- Any input modification (camera, light, material, model, UI HTML, or events) changes `cache_key` and automatically invalidates stale frames before rendering.
