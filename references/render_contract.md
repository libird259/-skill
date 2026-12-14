# `apple-product-film` v3.0 — Render, Frame-Clock, Overlay, Audio & QA Contract

This document freezes the engineering contract shared across **Modules ①–④**. Any new product onboarded into `apple-product-film` v3.0 implements this contract via its own `film.json`, `product_*.json`, `copy.json`, and `product_specs.json`.

---

## 1. Unified Frame Clock (`edit-plan.json`)

- **Video Timebase**: Integer `60/1` CFR (`1920×1080`, H.264 High, `yuv420p`, `bt709`, `+faststart`).
- **Audio Timebase**: `48000 Hz` stereo (`800` samples per video frame, exact integer ratio).
- **Index Conversions**:
  - Shot global range: 0-based half-open `[global_in, global_out)`.
  - Shot local range: `0 .. duration_frames - 1` (padded during capture/animation by `[-motion_pad_before, duration_frames + motion_pad_after)` for subframe Cycles motion blur).
  - Blender 1-based frame: `blender_frame = local_frame + 1`.
  - UI capture PNG index: `ui_frame_idx = local_frame + motion_pad_before + 1`, loaded in Blender with `source='SEQUENCE'`, `use_auto_refresh=True`, `image_user.frame_offset = motion_pad_before`, `colorspace_settings.name='sRGB'`.
  - Edit timeline mapping (strict `1:1` native speed, zero time-stretch):
    - `edit_frame = clip.edit_range[0] + (source_local_frame - clip.src_range[0])`
    - `time_sec = edit_frame / 60.0`
    - `audio_sample = edit_frame * 800`

---

## 2. Module ① Hardware Studio & Blender 4.x Contract

- **Engine**: Blender 4.5 LTS Cycles with verified `OptiX` GPU + `AgX` (`AgX - Medium High Contrast`) + real `180°` shutter (`motion_blur_shutter = 0.5`).
- **Real Scale & Multi-Part Preservation**: Keep real physical dimensions (meters) and preserve sub-mesh local offsets when scaling imported GLBs.
- **Physical Cover Glass**: Real thickness, `IOR 1.5`, `Coat Weight 1.0`, plus `Light Path → Is Shadow Ray → Transparent BSDF` mix so emissive displays remain noise-free while keeping glass reflections and border GI spill.
- **Per-Shot Output Layout (`<out>/renders/<shot_id>__<variant>/`)**:
  - `<shot_id>.blend` (relative paths `//...`, relocatable)
  - `beauty/beauty_%04d.exr` (16-bit half-float linear OpenEXR, ZIP)
  - `crypto/crypto_%04d.exr` (**32-bit full-float** lossless ZIP MultiLayer OpenEXR with `CryptoObject` + `CryptoAsset` manifests)
  - `display/display_%04d.png` (8-bit AgX display-referred sRGB PNG)
  - `frames/frame_%04d.meta.json` + `cache_key.txt` + `render_metrics.json`

---

## 3. Module ② Typography, Cryptomatte Occlusion & Data-Driven Bento Contract

- **32-Bit Matte Extraction (`scripts/extract_crypto_matte.py`)**:
  - Reads OpenEXR `dataWindow` dimensions directly and extracts anti-aliased, motion-blurred alpha mattes into `<out>/mattes/<overlay_id>/matte_%04d.png`.
  - `matte_cache_key` depends **only** on `plate_shot_cache_key` + `matte_objects` + `duration_frames`.
- **Transparent RGBA Overlays (`scripts/render_overlay.mjs`)**:
  - Drives `overlays/*.html` via Headless Chrome CDP (`Emulation.setDefaultBackgroundColorOverride({0,0,0,0})`) calling `window.__OVERLAY_SET_FRAME__(localFrame, tSec, data)`.
  - Outputs true 32-bit RGBA PNGs (`min_alpha == 0`) to `<out>/overlays/<overlay_id>/frame_%04d.png` + `overlay_manifest.json`.
  - `overlay_cache_key` depends **only** on HTML + `copy.json` + `product_specs.json` + resolution/fps (100% decoupled from 3D renders and mattes).
- **Optical 3-Layer Composite (`scripts/composite_overlay.py`)**:
  - `behind_subject_title`: `Over(Plate * Matte32f, Over(Title_RGBA, Plate))`.
  - `standalone_bento`: Composites transparent RGBA Bento over studio ambient backdrop (`background_color`).

---

## 4. Module ③ Edit Assembly, 48 kHz Foley & BGM Ducking Contract

- **Declarative Edit Block (`film.json -> edit`)**:
  - `clips`: ordered `shot` or `overlay` slices with `[src_start_frame, src_end_frame)` at `speed_ratio = 1.0`.
  - `audio.bgm`: `source_path`, `offset_sec`, `gain_db`, `fade_in_sec`, `fade_out_sec`, and `duck_windows` anchored by `(anchor_clip_id, anchor_source_local_frame)`.
  - `audio.foley_cues`: anchored by `(clip_id, source_local_frame)` (optional `end_source_local_frame` for continuous airflow cues).
- **Zero-Aligned 48 kHz Stems (`<out>/audio/`)**:
  - `stem_bgm.wav`, `stem_foley.wav`, `master_mix.wav` — all stereo 16-bit PCM, `48000 Hz`, starting at exact `sample 0`, exact length `total_frames * 800`.
  - `mix_manifest.json` records `edit_cache_key`, per-cue measured onset/peak time, ducking depth, and `ebur128` LUFS / true peak.
- **Single-Generation Lossless Video Assembly (`scripts/assemble_edit.py`)**:
  - Composites directly from lossless Module ①/② PNG & matte sources into `<out>/edit/<master_id>_video_only.mp4` (`video_cache_key` cached).
  - Muxes `mp4/<master_id>_master.mp4` (Full Mix) and `mp4/<master_id>_foley_only.mp4` (Foley-only) using `-c:v copy` (bit-identical video) + 256 kbps 48 kHz stereo AAC.
  - Exports full 1:1 `edit/edit_frame_map.json` and post-mux `edit/edit_verification.json`.

---

## 5. Module ④ Tri-State QA & Failure-Recovery Contract (`scripts/verify_master_mp4.py`)

| Gate ID | Required | Pass Criterion | Failure / Review Condition |
| --- | --- | --- | --- |
| `required_evidence_completeness` | Yes | All 8 core artifacts exist | `MISSING_EVIDENCE` → overall `FAIL` (never `ALL GATES PASSED`) |
| `video_container_cfr_bt709` | Yes | `moov < mdat`, exact `60/1` CFR, exact frame count, `h264/yuv420p`, **all 4 color tags (`color_primaries=bt709`, `color_transfer=bt709`, `color_space=bt709`, `color_range=tv`)** on BOTH Full Mix & Foley-only MP4s, `-xerror` rc=0 | `FAIL` if any single color tag is missing/wrong |
| `audio_stream_loudness_and_duration` | Yes | `aac/48000/2ch`, `\|Δdur\| <= 0.03s`, 3 exact WAV stems, `-24..-9 LUFS`, `<= -1.0 dBTP` | `FAIL` citing stream/stem/peak violation |
| `bgm_track_identity_and_alignment` | Yes | `master↔stem_bgm r >= 0.72`, `\|lag\| <= 16.7ms`, `stem↔src r >= 0.85` | `FAIL` citing wrong track or offset slip |
| `key_foley_anchor_presence_and_sync` | Yes | Hero cues present (`peak >= -14 dBFS`) and aligned (`\|onset_delta\| <= 8.5 ms`) in `foley_only.mp4` | `FAIL` citing cue ID, edit frame & timestamp |
| `tail_flash_frame_detector` | Yes | No abrupt white/black/glitch spike in final 14 frames | `FAIL` citing exact edit frame & luma jump |
| `tail_truncation_and_last_sfx` | Yes | `last_5ms_max <= 0.015`, `last_50ms_max_jump <= 0.025` on WAV & MP4 | `FAIL` citing end-of-stream pop risk |
| `cache_freshness_and_manifest_integrity` | Yes | `edit_cache_key`, `video_cache_key`, `film_sha256`, `frame_map` all match | `FAIL` citing stale vs expected hash |
| `tail_airflow_vs_bgm_balance` | Yes | In sliding 100ms slices of BGM fade-out (`[T-fade_out, T-0.01s]`), audible Foley (`> -38 dBFS`) stays `<= -2.0 dB` beneath fading BGM (`1-6kHz` & broadband RMS), OR a valid hash-bound `human_listening_signoff.json` (`edit_cache_key` + `master_mix_sha256` + `stem_foley_sha256`) exists | **`REVIEW`** + auto-exports matched-gain `audition_tail_{master,foley}.wav`; any audio remix immediately invalidates old sign-off (`INVALIDATED_AUDIO_CHANGED`) |
| `shot_duration_distribution` | Yes | Every clip `1.0–5.0s`, `speed_ratio == 1.0`, max single-clip share `<= 65%`; saves midpoint locating PNG per clip | `FAIL` citing out-of-range clip |
| `rhythm_stagnation_check` | Yes | 15fps full-film motion check: longest near-static streak `< 1.50s`; saves lowest-motion locating PNG | **`REVIEW`** citing stagnation window & locating frame |
| `composition_whitespace_and_margins` | Yes | Outer 5% border bright-clip `<= 1.5%` on overlay clips & calm negative-space ratio `>= 35%`; saves full-res locating PNGs | **`REVIEW`** citing clipped border or overcrowded clip (subjective framing still human-reviewed) |
| `chinese_typography_legibility` | Yes | Copy/telemetry clearance (`clears_phone`, `clears_oled`, `no_top_clip`, `>= 9px` @ 390px width) + saves 1:1 `390px` phone-width strip | **`REVIEW`** citing overlap/small font (subjective legibility still human-reviewed on 390px strip) |
| `creative_brief_contract` | If declared | `creative_brief.json` completeness + `executable_with_available_assets: true` + on-disk existence of `available_assets.*.files` | **`REVIEW`** citing missing brief fields or stale asset paths |
| `cut_continuity_audit` | If declared | Exact distinct frame-pair MAD within `max_mad` across finite clipped ROIs (`batched_exact_select`) | **`REVIEW`** citing excessive jump / invalid frame or ROI |
| `state_continuity_audit` | If declared | Cross-shot `observed_state` handoff (`continuous`/`match`) & observed timeline `causal_response` ordering mapped via `edit_frame_map.json`, plus NCC vs wrong/glare discrimination | **`FAIL`** on preset/self-record reuse, unexplained jump, negative latency, or glare/wrong-state match; **`MISSING_EVIDENCE`** on absent evidence or declared templates |
| `audio_cue_match_audit` | If declared | Independent decoded-AAC sliding NCC with single-event autocorrelation sidelobe suppression (`snr_db = 20*log10(peak_ncc / median_ncc)` matched-filter contrast, not acoustic power SNR) | **`FAIL`** on silence, continuous wind, or shifted cue timing; **`REVIEW`** on multiple distinct peaks within `min_peak_separation_sec` |
| `frame_edge_clearance_audit` | If declared | Every-frame (`step=1`) foreground silhouette area & edge clearance (`matte_scale_mode="exact"` by default, `"stretch"` opt-in; shared `search_roi`/`exclude_boxes`) | **`FAIL`** on dimension mismatch, any clipped frame, or vanished subject while leaving undeclared macro close-ups unobstructed |
