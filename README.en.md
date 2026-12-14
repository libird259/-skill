# `apple-product-film` v3.6.0 — Unified 16:9 Landscape 60fps Product Film Skill for Hardware, Software & Hybrid Products

[简体中文](./README.md) | English

A standalone, installable Agent Skill compatible with **Antigravity**, **OpenAI Codex**, and **Claude Code**. Produce keynote-caliber **1080p 60fps BT.709** product films across **3D Hardware**, **Pure Software (zero Blender)**, and **Hardware+Software Linkage** through **one unified CLI ([`scripts/film.py`](./scripts/film.py))**, one shared `60/1 fps` & `48 kHz` frame clock, and a **tri-state QA engine (`PASS / REVIEW / FAIL`)**.

---

## v3.1 Architecture — Three Shot Sources, On-Demand 3D, Anti-False-Pass QA

```
                      ┌──────────────────────────┐
                      │   film.json + copy.json   │
                      │  (schema 3.0 & 3.1)      │
                      └────────────┬─────────────┘
                                   ▼
                      ┌──────────────────────────┐
                      │ scripts/film.py (1 CLI)  │
                      │ edit-plan.json (60fps)   │
                      └────┬───────┬────────┬────┘
                           │       │        │
        ┌──────────────────┘       │        └──────────────────┐
        ▼                          ▼                           ▼
┌──────────────────┐    ┌─────────────────────┐    ┌──────────────────────┐
│  cycles_scene    │    │     web_capture     │    │    native_capture    │
│ Blender OptiX+AgX│    │ Monotonic 60Hz Clock│    │ Recording / Seq Import│
│ EXR + Cryptomatte│    │ (ZERO Blender)      │    │ PTS/CFR/A-V Sync Audit│
└────────┬─────────┘    └──────────┬──────────┘    └───────────┬──────────┘
         └─────────────────────────┼───────────────────────────┘
                                   ▼
         ┌───────────────────────────────────────────────────────┐
         │ Transparent RGBA Overlays (behind / bento / foreground)│
         │ 48 kHz Audio (`bgm_foley` ducking OR `passthrough` 0dB)│
         │ Single-Gen Assembly -> Master + Foley + Clean Plate MP4│
         └─────────────────────────┬─────────────────────────────┘
                                   ▼
         ┌───────────────────────────────────────────────────────┐
         │       Project-specific QA  (PASS / REVIEW / FAIL)      │
         │  · Exact frames, 60/1 CFR, 4-tag BT.709, +faststart   │
         │  · Intent-aware shot duration, freeze guard, 390px QA │
         │  · ROI-aligned 20Hz screen trap + +3dB gain boost trap│
         └──────────────┬────────────────────────┬───────────────┘
                        ▼                        ▼
             video-shotcraft Workbench     Windows JianYing Draft
           (Clean Plate + Editable Layers) (Multi-Track Video/Text/Audio)
```

### What's New Since `v3.0.1`
1. **One Entrypoint for All Three Shot Sources (100% Backwards-Compatible with `v3.0` `film.json`)**
   - `cycles_scene` (with legacy aliases `hardware_macro`, `dual_device_studio`): adds generalized **shallow-arc perspective reveal (`shallow_arc`)** and **constant-cruise straight rail (`linear_dolly`)** camera tracks in `scripts/blender/animation.py`.
   - `web_capture`: captures live interactive web/frontend apps using a **strictly monotonic 60.000fps virtual clock** (`capture_ui_60fps_template.mjs` overriding `performance.now`, `rAF`, `setTimeout`, and CSS/WAAPI `birthVTime`, plus multi-file `static_root` hosting), eliminating 20Hz three-frame stutter while preserving authentic periodic UI updates.
   - `native_capture`: imports native desktop screen recordings (MP4/MOV/MKV) or external frame sequences, auditing monotonic PTS timestamps, actual CFR frame rate, and A/V sync offset via `ffprobe`.
   - **Zero-Blender Software Track**: `detect_toolchain.py` and `film.py` never probe, require, or spawn Blender unless `edit-plan.json` includes at least one 3D shot (verified under `APF_DISABLE_BLENDER=1`).
2. **Product-Agnostic Core & Project-Declared QA Contracts**
   - Removed all fan-specific Foley cue IDs, `480f` assumptions, hardcoded ducking windows, and fixed screen coordinates from `assemble_edit.py`, `mix_audio.py`, and `verify_master_mp4.py`.
   - Shot duration is judged by storyboard `intent` / `max_duration_sec` (approved `5.96s` C1 continuous reveals pass cleanly; undeclared long shots flag `REVIEW` with locating PNG frames; unintentional freezes are still caught by Gate 11).
   - Projects declare their own `qa_declarations` (`theme: dark|light`, `motion_windows`, `same_gain_audit`, `legibility_checks`, `intentional_hold_ranges_sec`).
3. **Two Anti-False-Pass QA Gates**
   - **60fps Container / 20Hz Actual Screen**: Checks both source UI sequences and **2D FFT phase-aligned screen ROIs** in the decoded MP4 (canceling camera/phone motion!) so 3×-repeated 20Hz screens inside smooth 60fps moving shots fail immediately, while smooth 60Hz playheads paired with 1Hz periodic numeric readouts pass cleanly.
   - **Hidden Post-Cut Loudness Boost (`+3 dB`)**: In `passthrough` audio mode, aligns the exact same preserved voiced segments Before vs. After on BOTH lossless `master_mix.wav` (`±0.10 dB`) and decoded MP4 AAC (`±0.45 dB`), plus deleted-duration and splice-seam continuity checks.
4. **Two High-Value Integrations with [`video-shotcraft`](https://github.com/Vincentwei1021/video-shotcraft) (Apache-2.0)**
   - **Storyboarding**: Borrow shot-card motion grammar on demand (e.g., `timeline-travel.md`) while keeping the target product's own design tokens and zero copied TSX code.
   - **Post-Delivery Layer Editing**: `film.py export-workbench` and `film.py export-jianying` generate a title-free clean plate, live editable title/card layers, separate sample-aligned audio tracks, and `handoff_manifest.json` directly from `edit-plan.json`. Standard production and QA remain 100% standalone when neither tool is installed.
5. **Independent Software Camera Track & 4-Layer Motion Choreography (`scripts/software_camera.mjs`)**
   - Start pre-production by answering: **"Who is this film for? What problem did they previously run into? Which exact moment lets them see or hear the difference for themselves?"**—without hardcoding fixed shot counts, runtimes, or live-action footage.
   - Separates **camera (`camera_plan.json`)**, **cursor/gesture**, **UI objects (`ui_choreography.json`)**, and **status/copy overlays** across 5 software director modes (`push_in_target`, `follow_subject`, `control_to_result`, `locked_closeup`, and `light_perspective` returning to `0°` before reading/dragging).
   - Decouples spatial paths (`linear`/`arc`/`catmull_rom` + independent `pan_window`/`zoom_window` even on intermediate `via` waypoints) from speed curves (`fluid_drift_chase_brake`/`fast_open_long_settle`/`asym_cruise`/`precision_dock`/`linear`/`hold`); enforces the 4-field `motion_contract` across both segment and waypoint plans (`REVIEW` in CLI & QA reports when missing or out-of-bounds, while legal holds stay exempt); recursively hashes external CSS/JS/fonts/images, local capture-script inputs, and explicit `dependencies` into shot & assembly cache keys while ignoring `build/`/temp artifacts.
6. **v3.1.1 Calibrated Cadence Reporting & Trajectory Audit**
   - `screen_motion_cadence_audit` separates **container framerate**, **measurement window**, **active ROI change ratio**, and **estimated change rate (`active_ratio * container_fps`)** from speed-curve conformance. Optional `trajectory_checks` verify when tracked targets begin translating, start zooming, and settle in decoded frames, keeping ease aesthetics in `1.0x` human review.
7. **Pre-Storyboard Creative Selection: "One Selling Point, Three Approaches" ([`references/creative_approaches.md`](./references/creative_approaches.md))**
   - Adds a structured creative step between product evidence inspection and the 4-keyframe gate: propose 3 substantively different 3-sentence concepts sharing the same feature and **same available asset pool (all 3 directly executable)**, choose one with concrete trade-off reasoning in `creative_brief.json` (including *result first*, **action relay**, *sound first*, and *same-scene return*), and verify via `creative_brief_contract`.
8. **v3.2.x Apple Optical Zoom, WWDC Spring Physics, 2.5D Depth & Guard Hardening ([`scripts/software_camera.mjs`](./scripts/software_camera.mjs))**
   - Defaults zoom interpolation to **optical exponential scale (`scale_mode: "exponential"`)**, adds analytical damped harmonic curves citing WWDC18 Session 803 & WWDC23 Session 10158 (`apple_keynote_settle`, `apple_smooth`, `apple_snappy`, `apple_spring`), explicit `zoom_window` or duration-proportional `stagger_ratio`, and `evaluateCameraParallax` 2.5D catchlight/parallax telemetry (strictly returning to `0° / 0 px/s` on holds);
   - Hardens `creative_brief_contract` to re-verify on-disk `available_assets` presence at QA time (explicitly bounding its scope vs. 1.0x human semantic review), and expands `plan.py` dependency exclusions for `.next`/`.nuxt`/`.vite`/`_site`/`_build`/`.turbo` plus project `exclude_dirs`.
9. **v3.3.x Expanded Software & 3D Camera Trajectory Library + Engineering Hardening ([`references/camera_trajectories.md`](./references/camera_trajectories.md))**
   - **Software / 2.5D Engine (`scripts/software_camera.mjs`)**: Expands `PATH_TYPES` from 3 to **8** (adding `s_curve`, `orbit_2d`, `l_dogleg`, `spiral_pull`, and `whip_pan`), expands `DIRECTOR_MODES` from 5 to **8** (adding `rack_focus_shift`, `match_cut_hop`, and `reveal_pullback`), adds `whip_snap` & `cinematic_breath` speed curves, and introduces the `focusPlane` / `focus_window` Z-depth pull channel;
   - **3D Hardware / Hybrid Engine (`scripts/blender/animation.py`)**: Adds **6 new 3D trajectories** (`turntable_orbit`, `crane_pedestal`, `macro_slider_parallax`, `spiral_reveal`, `rack_focus_static`, `dolly_zoom_push` with automated `cam_data.lens` keyframes & perspective distance matching) alongside `spline`, `shallow_arc`, and `linear_dolly`, with standalone pure-Python `eval_3d_camera_pose` evaluation;
   - **v3.3.1–v3.3.4 Hardening & Bug Fixes**: Atomic `install --force` with self-overwrite guard, preserved backup on double rename failure, and clean temp removal on first-rename failure; per-frame SHA-256 hashing of `native_capture` PNG sequences; strict `motion_windows[].cadence` enum validation in both `plan.py` and `verify_master_mp4.py` Gate 14; 3D render content/metadata digests in `video_clips_cache_key`; shared `resolve_initial_lens_mm` + separate `Studio_AimTarget` for `rack_focus_static`; `stagger_ratio` honored inside `catmull_rom` `via` splines; `stat`-versioned `_probe_video_dimensions` cache; 13-case regression completeness with `--allow-partial`; and `numpy` in `requirements.lock`.
10. **v3.4.0 Flagship Camera Expansion & Hybrid Showpiece Pipeline ([`references/camera_trajectories.md`](./references/camera_trajectories.md))**
   - **14 3D Trajectories (`scripts/blender/animation.py`)**: Adds `horizon_roll_settle` (`Studio_CamRig` roll without aim drift), `overhead_knolling_drop` (gimbal-safe zenith `-Z` drop), `edge_skim_macro` (115mm `f/2.0` bokeh wipe), `pendulum_swing` (`pendulum` gravity ease), and `portal_dive` (exact pinhole screen-fill approach `d_fill`), plus `export_sweep_sync_track` for frame-exact lighting telemetry;
   - **9 Software Paths + 9 Modes (`scripts/software_camera.mjs`)**: Adds `magnetic_follow` (deadzone-clamped pointer follower), `z_layer_explode` (`evaluateLayerStackTransforms`), `evaluateTactileRecoil` (4–6 frame critically damped micro-snaps), `evaluateSplitWipe` (Before/After optical line), and `evaluateCameraParallax` 3D `sweepSyncTrack` lighting lock;
   - **Hybrid Linkage Tooling (`scripts/film.py`)**: Adds `portal-bridge` (`scripts/portal_bridge.py` C1 cross-dissolve 3D ↔ software transition), `snap-audio` (`scripts/transient_snap.py` 48 kHz continuous-overlap onset detector: snaps `recoil_impulses` on any segment and ±1-frame velocity peaks on non-constant eased/spring curves such as `apple_keynote_settle`, `whip_snap`, `asym_cruise`, and `smooth`, while warning & skipping constant-velocity `linear`/`continuous_through`/`hold`), and `spatial_weave` (`scripts/assemble_edit.py` behind+front 32-bit Cryptomatte composite).
11. **v3.5.0 Flagship Production Lessons & 16:9 Landscape-Only Focus ([`references/software_canvas_film.md`](./references/software_canvas_film.md))**
   - **Laser-Focused 16:9 Landscape Pipeline**: Removes `export-vertical` (`scripts/reframe_vertical.py`) portrait cropping so the skill targets **1920×1080 60fps BT.709** landscape master & clean-plate deliverables exclusively;
   - **Zero-Cut Perimeter Orbit & Peel-Out Primitives (`scripts/software_camera.mjs`)**: Exports `sampleRoundedRectPerimeter` (exact arc-length rounded-rect edge sampler), `evaluateOrbBridgePoint` (continuous card-to-card Bezier hop), `evaluateStaggeredPeelOut` (monotonic one-way peel-out decoupled from `cam.layerExplode`), plus `lightSweepNorm` alias and `continuityAnchor` sweep lock in `evaluateCameraParallax`;
   - **Pipeline Guards & Hardened Cut Continuity QA (`v3.5.2`)**: [`scripts/portal_bridge.py`](./scripts/portal_bridge.py) enforces `>= 2` frames on both inputs and sets `dir_a_lead_range: null` when no lead frames exist; [`scripts/film.py`](./scripts/film.py) adds multi-project `--out` `edit-plan.json` collision detection (`[plan-guard]`); [`scripts/plan.py`](./scripts/plan.py) warns early on missing `copy.json` overlay keys and validates finite non-negative `max_mad`, distinct frames, and non-empty `roi`; [`scripts/verify_master_mp4.py`](./scripts/verify_master_mp4.py) shares `parse_cut_max_mad`, rejects `"Infinity"`/`null`/bad `roi`/identical frames as `REVIEW` without crashing the report, decodes exclusively by exact frame index in memory-bounded batches (`<= 16` frames/pass, safe against shifted PTS), and slices ROI prior to float32 casting.
12. **v3.5.3 Delivery Frame-Clock Verification & QA Buffer Ownership ([`scripts/assemble_edit.py`](./scripts/assemble_edit.py), [`scripts/verify_master_mp4.py`](./scripts/verify_master_mp4.py))**
   - **Per-Frame PTS Clock Verification**: Adds `check_frame_clock` and `ffprobe_streams(..., check_fps=fps)` across both assembly verification and QA Gate 2 (`master` and `foley_only`), catching displaced timestamps on exact frame indices even when container rates still report `60/1`.
   - **Cut Buffer Release, First-Failure Localization & Single-Run Cache Reuse**: Extracts `_evaluate_cut_batch` so decoded pixel buffers are released before the next batch runs, preserves declaration order while pointing gate `frame` at the first failing cut, reuses lossless master mix decoding and `edit_frame_map.json` within one QA pass, and adds unit/memory regressions in [`tests/test_delivery_qa.py`](./tests/test_delivery_qa.py).
13. **v3.5.4 True Cycles Fast Preview Mode ([`scripts/blender/studio.py`](./scripts/blender/studio.py), [`scripts/cycles_studio_template.py`](./scripts/cycles_studio_template.py), [`scripts/film.py`](./scripts/film.py))**
   - **End-to-End `--preview` Wiring**: Wires `--preview` cleanly from CLI through `cycles_studio_template.py` into `configure_cycles_optix`, switches `film.py render --preview` from hardcoded `24` spp to `max(8, shot_samples // 4)`, caps preview light bounces (`max=3`, `diffuse=1`, `glossy=2`, `transmission/transparent=3`), relaxes `adaptive_threshold` to `0.05`, isolates preview vs. final render cache keys, and adds [`tests/test_cycles_preview.py`](./tests/test_cycles_preview.py).
14. **v3.5.5 Per-Clip Soft Transition Support ([`scripts/assemble_edit.py`](./scripts/assemble_edit.py))**
   - **`transition_in` field**: Any clip after the first in `edit.clips` may declare `"transition_in": {"kind": "dissolve"|"fade_black"|"fade_white", "frames": <int>}` to replace the hard cut at its leading edge with an FFmpeg `xfade` soft transition;
   - **`tail_hold_frames` padding**: The sum of all `transition_in.frames` values equals the frames consumed by xfade overlaps. Declaring `"tail_hold_frames": <n>` in the `edit` block causes the assembler to append `tpad=stop_mode=clone` frozen frames at the tail, keeping total duration frame-exact;
   - **Frame-exact guarantee**: `trim=start_frame=0:end_frame=total_frames` hard-clamps the final stream, eliminating the 1-2 frame drift that xfade floating-point duration/offset can introduce. All verification checks (frame count, CFR, BT.709, A/V sync) pass green.
15. **v3.5.6 Upfront `--samples` Validation Before Render Cache Invalidation ([`scripts/film.py`](./scripts/film.py), [`tests/test_cycles_preview.py`](./tests/test_cycles_preview.py))**
   - **Pre-cache `--samples` guard**: `run_render` validates any explicit `--samples` override upfront via `resolve_cycles_render_settings(..., preserve_samples=True)` before probing Blender, writing `cache_key.txt`, or removing `beauty/`, `crypto/`, `display/`, and `frames/`. Invalid values such as `--samples 0` fail immediately while leaving existing cached frames and keys completely intact, covered by a new CLI entrypoint regression test in [`tests/test_cycles_preview.py`](./tests/test_cycles_preview.py).
16. **v3.5.7 End-to-End Soft Transition Compilation & Non-Mutating Filter Chain ([`scripts/plan.py`](./scripts/plan.py), [`scripts/assemble_edit.py`](./scripts/assemble_edit.py), [`tests/test_transitions.py`](./tests/test_transitions.py))**
   - **Compiler preservation & validation**: `compile_plan` now preserves and validates per-clip `transition_in` (`dissolve`, `fade`, `fade_black`, `fade_white`) and `edit.tail_hold_frames`, computing overlap-adjusted `edit_range`, `total_frames`, `total_audio_samples`, and `edit_cache_key`, with `"tail_hold_frames": 6` added to [`examples/fan/film.json`](./examples/fan/film.json) so it compiles to exact 480 frames;
   - **Assembler filtergraph & frame-map fixes**: Extracts `build_transition_chain` iterating original clip indices so merged streams never leak transitions onto subsequent hard cuts, maps `fade_black` to FFmpeg `fadeblack`, normalizes `settb=1/60` per segment, makes `write_frame_map` emit one row per output frame (`0 .. total_frames - 1`), and includes `tail_hold_frames` in `video_clips_cache_key`; verified end-to-end via [`tests/test_transitions.py`](./tests/test_transitions.py) decoding a 36-frame Red→Green dissolve + Green→Blue hard-cut MP4 from the public CLI.
17. **v3.5.8 Strict Pairwise Transition Invariant ([`scripts/plan.py`](./scripts/plan.py), [`scripts/assemble_edit.py`](./scripts/assemble_edit.py), [`tests/test_transitions.py`](./tests/test_transitions.py))**
   - **Reject overlapping 3-clip mixes**: Enforces `in_overlap + out_overlap <= clip_duration` in `compile_plan`, `validate_pairwise_transitions`, `build_transition_chain`, and `write_frame_map` so transitions overlapping simultaneously across three clips are cleanly rejected while exact back-to-back pairwise transitions (e.g., `6 + 6 == 12`) remain supported with lossless `edit_frame_map.json` attribution.

18. **v3.5.9 Partial previews, frame verification and editable handoff**
   - `build --shot macro_press --preview --start 77 --end 80` builds frames 77, 78 and 79. The video and verification report carry a `__f77-80` suffix. Build the full shot before assembly. Numbered native sequences start at 1, round `source_start_sec` to the nearest source frame and hash the selected range for cache checks.
   - QA checks source ownership, transitions and tail holds on every row of `edit_frame_map.json`. The number of checks depends on the project. Watch and listen to the final MP4 at normal speed after technical QA.
   - Workbench and JianYing split the flattened plate at incoming clip boundaries. The incoming clip owns each overlap and the last clip owns the tail hold. Both exporters require the finished mix and, where applicable, a clean plate for editable titles.

19. **v3.6.0 Cinematic Direction Upgrade, Parallel OptiX Workers & Anti-False-Pass Continuity/Audio/Clearance Gates ([`scripts/plan.py`](./scripts/plan.py), [`scripts/verify_master_mp4.py`](./scripts/verify_master_mp4.py), [`schemas/film.schema.json`](./schemas/film.schema.json))**
   - **Parallel Rendering & Physical Material Craft**: `film.py render --workers <N>` runs Cycles OptiX batches across multiple GPU workers cleanly while invalidating legacy pre-v3.6.0 frame caches missing an `observed_state` dict. [`scripts/blender/studio.py`](./scripts/blender/studio.py) adds seamless curved `backdrop_cyc` sweeps and `negative_fill` contrast shaping; [`scripts/mix_audio.py`](./scripts/mix_audio.py) replaces narrow-band sweeps with multi-band turbulent airflow (`fade_in_sec`).
   - **Cinematic Direction & Restraint Rules**: Codifies same-position **Wait-Echo** playback, cross-device **numeric Match Cut** (matching screen neighborhood and scale while keeping dot-matrix vs. glass medium authenticity), the **Highlight Blowout Anti-Pattern** (never equating animated light variance or clipped `RGB > 245` plastic keycaps with higher quality — static key light `B` locked as baseline), **Creative Restraint (`KEEP_AS_IS`)**, and the **4-Pass Native Video Review** workflow inside [`references/`](./references/).
   - **Three Opt-In Generic QA Gates & Evidence Contracts**:
     - **`state_continuity_checks` → `state_continuity_audit`**: Requires runtime/render JSON evidence containing an `"observed_state"` dictionary (rejects `film.json`/`edit-plan.json`/config keys and identical-record self-comparisons; supports multi-record logs via distinct `record_index`/`record_id`). Supports `continuous`, `reset`, `causal_response` (timeline order uses only observed `event_sec`/`response_sec` or `edit_frame_map.json`-mapped `shot_id + local_frame/blender_frame` — never overridden by plan `input_sec` — and explicitly marks render animation samples as timeline ordering rather than physical hardware latency), cross-surface high-MAD `match`, and optional `visual_content_check` NCC rejecting glare washouts and missing wrong-state templates.
     - **`audio_cue_match_checks` → `audio_cue_match_audit`**: Decodes each MP4 AAC stream independently and runs FFT sliding NCC with single-event template autocorrelation sidelobe suppression (flagging `50 ms` double-peaks as `REVIEW` at `min_peak_separation_sec=0.035`, rejecting silence/continuous wind/offset cues). Note: `snr_db` denotes `20*log10(peak_ncc / median_ncc)` matched-filter peak contrast rather than acoustic power SNR.
     - **`frame_edge_clearance_checks` → `frame_edge_clearance_audit`**: Scans every frame (`step=1`) over `[start_frame, end_frame)` in 0-based assembled timeline coordinates; `matte_dir` defaults to `matte_scale_mode="exact"` (rejecting mismatched mask dimensions unless `"stretch"` is opted in) and shares `search_roi`/`exclude_boxes` with all RGB modes.

```jsonc
// Minimal runnable qa_declarations example (0-based assembled edit frame indices)
{
  "qa_declarations": {
    "state_continuity_checks": [
      {
        "label": "device_to_ui_handoff",
        "transition_type": "match",
        "state_key": "gear",
        "from_evidence_path": "renders/shot_a/frames/frame_0080.meta.json",
        "to_evidence_path": "captures/phone_log.json",
        "to_record_index": 2,
        "from_frame": 79,
        "to_frame": 132
      }
    ],
    "audio_cue_match_checks": [
      {
        "label": "hero_tap",
        "cue_kind": "capacitive_glass_tap",
        "search_start_sec": 3.10,
        "search_end_sec": 3.50,
        "expected_sec": 3.267,
        "tol_sec": 0.045,
        "min_peak_separation_sec": 0.035
      }
    ],
    "frame_edge_clearance_checks": [
      {
        "label": "full_reveal_margins",
        "start_frame": 212,
        "end_frame": 276,
        "mode": "target_rgb",
        "target_rgb": [70, 145, 225],
        "rgb_tol": 95,
        "min_top_px": 24,
        "min_left_px": 24,
        "min_right_px": 24
      }
    ]
  }
}
```

---

## Three Production Tracks & Verified Examples

| Track | Unified CLI Entrypoint | Blender Required? | Verified Example in This Repo |
| --- | --- | --- | --- |
| **Pure Software / Desktop Apps** | `film.py check --track software` → `web_capture` / `native_capture` | **NO** (verified under `APF_DISABLE_BLENDER=1`) | [`examples/wavetrim/`](./examples/wavetrim/ASSETS.md) (24s WaveTrim editor, 16/16 QA PASS); [`examples/tuner/`](./examples/tuner/ASSETS.md) (**6s `PitchLock` Guitar Tuner** proving 3-approach brief + optical 2.5D motion, 17/17 QA PASS) |
| **Pure 3D Hardware** | `film.py check --track hardware` → `cycles_scene` (14 3D tracks incl. `horizon_roll_settle` / `edge_skim_macro` / `dolly_zoom_push`) | **Yes** (Blender 4.5 OptiX + AgX) | `macro_press` hardware shot in [`examples/fan/`](./examples/fan/ASSETS.md), plus 60s cold-start C1 `5.96s` shallow-arc reveal benchmark |
| **Hardware + Software Hybrid** | `film.py check --track hybrid` → `cycles_scene` + `web_capture` + 32-bit Cryptomatte | **Yes** (Blender 4.5 OptiX + AgX) | [`examples/fan/`](./examples/fan/ASSETS.md): **8s smart-fan linkage benchmark** (100% backwards-compatible `v3.0` contract, 12/12 regression PASS) |

---

## Quick Start (Windows PowerShell)

### 0. Clean Isolated Install (with Portability Leak Self-Check)
```powershell
python scripts/film.py install --dest <target_skills_dir> --force
```

### Track A: Pure Software Film (`examples/wavetrim`, 24s, Zero Blender)
```powershell
# 1. Software toolchain check (skips Blender completely)
$env:APF_DISABLE_BLENDER='1'
python scripts/film.py check --track software

# 2. Generate redistributable 48 kHz same-gain 24s audio (full 4.75s Before + full 3.04s After, 0.0 dB delta)
python examples/wavetrim/sources/generate_studio_take.py

# 3. Build 60Hz clean plate (with real-PCM waveform-to-emblem morph) -> RGBA brand lockup -> 1080p60 BT.709 assembly -> QA
python scripts/film.py build         --project examples/wavetrim/film.json --out build/wavetrim
python scripts/film.py build-overlay --project examples/wavetrim/film.json --out build/wavetrim
python scripts/film.py build-edit    --project examples/wavetrim/film.json --out build/wavetrim
python scripts/film.py qa            --project examples/wavetrim/film.json --out build/wavetrim --label delivery

# 4. (Optional) Export editable clean-plate + brand layer + camera plan to video-shotcraft Workbench or Windows JianYing
python scripts/film.py export-workbench --project examples/wavetrim/film.json --out build/wavetrim --export-out build/wavetrim/workbench_project
python scripts/film.py export-jianying  --project examples/wavetrim/film.json --out build/wavetrim --export-out build/wavetrim/jianying_draft --draft-name WaveTrim_24s_60fps
```

### Track B: 3D Hardware & Hybrid Linkage (`examples/fan`, 8s, Cycles OptiX + Cryptomatte)
```powershell
# Use --track hardware for pure 3D hardware, or --track hybrid for hardware+software linkage
$env:APF_DISABLE_BLENDER=$null
python scripts/film.py check --track hybrid
python scripts/film.py plan          --project examples/fan/film.json --out build/fan_run
python scripts/film.py capture       --project examples/fan/film.json --out build/fan_run
python scripts/film.py build         --project examples/fan/film.json --out build/fan_run --shot macro_press --batch-size 40
python scripts/film.py build         --project examples/fan/film.json --out build/fan_run --shot dual_studio --batch-size 40
python scripts/film.py build-overlay --project examples/fan/film.json --out build/fan_run
python scripts/film.py build-edit    --project examples/fan/film.json --out build/fan_run --bgm <path/to/music.mp3>
python scripts/film.py qa            --project examples/fan/film.json --out build/fan_run --label delivery
```

### Run Full Regression Suites
```powershell
# Original 12-case 8s fan regression suite (checks compatibility with the sample project)
python scripts/run_qa_suite.py --build build/fan_run --project examples/fan/film.json --out build/qa_suite_fan

# 13-case false-pass & native_capture regression suite (fails if Case 03 missing unless --allow-partial)
python scripts/run_v31_falsepass_suite.py --wavetrim-build build/wavetrim --out build/qa_suite_v31
```

---

## Repository Guide

- [`SKILL.md`](./SKILL.md): Complete agent operating manual, three-source routing, CLI reference, and blind-review protocol
- [`schemas/film.schema.json`](./schemas/film.schema.json): Unified schema for `cycles_scene`, `web_capture`, `native_capture`, and `qa_declarations`
- [`scripts/film.py`](./scripts/film.py): Single public CLI entrypoint
- [`references/`](./references/): Camera trajectory shot book (`camera_trajectories.md`), render contract (`render_contract.md`), creative ideation (`creative_approaches.md`), art direction (`marcom_art_direction.md`), pure-software canvas craft (`software_canvas_film.md`), and continuous-dolly shaders (`hybrid_webgl_shaders.md`)
- [`examples/fan/`](./examples/fan/ASSETS.md): 8s hardware+software linkage benchmark (runs untouched under v3.1)
- [`examples/wavetrim/`](./examples/wavetrim/ASSETS.md): 24s pure-software desktop audio editor showcase (zero Blender, interactive app, same-gain passthrough, real-PCM brand morph)
- [`examples/tuner/`](./examples/tuner/ASSETS.md): 6s pure-software `PitchLock` chromatic guitar tuner (zero Blender, 3-approach `creative_brief.json` + sound-first proof sample)

## Requirements & Upstream Attribution

- **Core (all tracks)**: Python 3.10+ (`numpy`, `Pillow`), Node.js 20+, Google Chrome / Edge, FFmpeg & ffprobe (`libx264`, `aac`, `ebur128`).
- **3D tracks only**: Blender 4.5 LTS with `OptiX` GPU and `AgX`. Pure-software and native-capture tracks require **zero Blender**.
- **Upstream provenance**: Built on [`libird259/-skill@v3.0.1`](https://github.com/libird259/-skill/tree/v3.0.1) (MIT License); storyboarding grammar reference and Motion Workbench manifest compatibility follow [`Vincentwei1021/video-shotcraft`](https://github.com/Vincentwei1021/video-shotcraft) (v1.0.0, Apache-2.0 License, Copyright 2026 Wei Yihao). No upstream TSX code is vendored.

## License

MIT License
