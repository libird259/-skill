---
name: apple-product-film
description: >-
  End-to-end production workflow (v2.0 Fusion) for creating Apple-Keynote-grade 60fps 3D hardware
  & software promotional films (PPT-ready H.264/BT.709 MP4 + editable Windows JianYing draft +
  video-shotcraft Motion Workbench bridge). Combines offline Blender Cycles OptiX + AgX ray-traced
  studio plates (16-bit depth parallax & projective display homography), live Chrome Retina UI
  captures, product design-token extraction, Three.js WebGL2 4x MSAA 3D Titanium phone spins,
  peak-aligned tactile SFX, and automated + blind-subagent QA. Prefer this skill whenever the
  project involves physical 3D hardware/CAD/GLB models, photoreal Cycles studio lighting, 3D phone
  choreography, or 60fps keynote showcase films; pair with `video-shotcraft` for its 124+ SaaS/UI
  shot recipe cards and browser Motion Workbench editing.
---

# Apple-Grade 3D Product Film Production Skill (`apple-product-film` v2.0)

Produce authentic **Apple Marcom / Keynote-caliber 1080p60 product films** uniting **offline Blender Cycles hardware ray-tracing**, **realtime WebGL2 3D Titanium device spins**, **live Retina UI captures**, and **post-production editability** (Windows 剪映多轨草稿 + `video-shotcraft` Motion Workbench bridge).

---

## Dual-Skill Routing Boundary (`apple-product-film` ↔ `video-shotcraft`)

When both `apple-product-film` and `video-shotcraft` are installed, avoid engine conflict using this rule:
- **Use `apple-product-film` as primary orchestrator** when the product includes **real 3D hardware / CAD / STL / GLB**, requires **photoreal Blender Cycles macro plates**, **3D Titanium phone whip-spins**, or **fast 60fps BT.709 PPT keynote masters**.
- **Borrow from `video-shotcraft` on demand**:
  - Browse `video-shotcraft/references/shots/` (`124+` recipe cards) for editorial typography, telemetry counters (`DigitRoll`), `PageCam` 2.5D UI glide, and rhythm patterns.
  - Use [bridge_to_workbench.mjs](./scripts/bridge_to_workbench.mjs) to open any rendered 60fps clean plate inside `video-shotcraft`'s visual `Motion Workbench` (`http://localhost:5198`) or mix with Remotion shot cards.
- **Use `video-shotcraft` as primary orchestrator** for **pure web / SaaS / desktop software** promos that have no 3D physical hardware and prioritize Remotion TSX templates (e.g., *Ink Press*).

---

## Core Architectural Principle: Hybrid Ray-Tracing + WebGL2 + Editable Post

1. **Physical Hardware Close-Ups & Hero Shots → Offline Blender Cycles (`OptiX` + `AgX`)**
   - Render real CAD/STL/GLB geometry at `2304×1296` with welded vertices, `BEVEL + WEIGHTED_NORMAL` edges, object-space micro-bead-blast bump/roughness, dark interior light traps, and modeled M2 hex fasteners ([cycles_studio_template.py](./scripts/cycles_studio_template.py)).
   - Export **16-bit RG-packed inverse depth maps** (`_depth16.png`, 65,536 levels), physical press variants (`key.png` / `key_down.png`), and `projection.json` screen-corner coordinates.
2. **Product Visual DNA First → Design Token Extraction**
   - Run [extract_design_tokens.mjs](./scripts/extract_design_tokens.mjs) on the real product HTML/URL before choosing title/accent colors so every punch card, accent bar, and glass card inherits the product's authentic design language.
3. **3D Device Spin & Multi-Device Choreography → Three.js WebGL2 (`HalfFloatType`, `4× MSAA`)**
   - Use SDF-rounded zero-artifact bezels, WWDC23 critically-damped springs, angular-velocity directional shutter blur (no green/magenta fringe overload), and Dark/Pearl-White dual-studio alternation ([hybrid_webgl_shaders.md](./references/hybrid_webgl_shaders.md)).
4. **Editable Tri-Deliverable + Windows JianYing Draft + Workbench Bridge**
   - Drive every cut, caption, and peak-aligned SFX from a single `timeline.json`.
   - Render both `master_60fps.mp4` (`with BGM + peak-aligned SFX`), instant zero-reencode `master_60fps_no_bgm_sfx.mp4` (`--dual-masters`), and `clean_plate_60fps.mp4` (`plate` mode).
   - Export an immediately editable **Windows 剪映专业版 multi-track draft** via [export_jianying_win.py](./scripts/export_jianying_win.py) and/or a `Motion Workbench` project via [bridge_to_workbench.mjs](./scripts/bridge_to_workbench.mjs).

Read before writing scene/shader code:
- Art direction, `R1–R4 / Q1–Q11` case-law aesthetic checklist & lighting: [marcom_art_direction.md](./references/marcom_art_direction.md)
- 16-bit silhouette-guarded 2.5D plate, OLED homography, SDF bezel & spring math: [hybrid_webgl_shaders.md](./references/hybrid_webgl_shaders.md)

---

## Mandatory 8-Step Production Pipeline

### Step 1: Toolchain Discovery, Design Tokens & Real-Feature Audit
1. Run [detect_toolchain.py](./scripts/detect_toolchain.py) (`blender.exe` is auto-discovered even when absent from `PATH`).
2. Run [extract_design_tokens.mjs](./scripts/extract_design_tokens.mjs) against the real web UI to capture `design_tokens.json`.
3. Audit actual firmware/source/CAD files. **Never invent unimplemented specs** (`0 ms` latency, fake auto-speedup, etc.).

### Step 2: Sample-Accurate Audio Analysis & Single-Source `timeline.json`
- Always use the user's original soundtrack when provided. Run [analyze_audio_beats.py](./scripts/analyze_audio_beats.py) to snap kick/vocal transients to exact `1/60s` frames.
- Author `timeline.json` (single source of truth for WebGL2 renderer, JianYing exporter, Workbench bridge, and QA gate), respecting **R1–R4**:
  - Opening hero arc `>= 3.0s`, brand lockup hold `>= 1.0s`, endcard freeze `>= 1.5s` (`90` frames).
  - Full-screen camera slams `<= 3` across the entire film (spaced `>= 16` beats); all other beat hits animate element-level motion only.
  - Main narrative captions `>= 56 px` (`60–68 px` recommended), secondary lines `>= 32 px` (`Q11`).

### Step 3: Live Chrome Retina UI Capture
- Capture genuine CSS Liquid Glass scrolling, WAAPI FLIP morphs, Dynamic Island toasts, and interactive charts at `2×` Retina (`780×1688` mobile, `2240×1560` desktop).

### Step 4: Offline Blender Cycles Studio Plates (`OptiX` + `AgX` + `RG16` Depth)
- Render hardware macro & hero plates with [cycles_studio_template.py](./scripts/cycles_studio_template.py) and inspect every `.png` with `read_file` before compositing.

### Step 5: Hybrid WebGL2 Preview Stills & Director Critique
- Run `node render_60fps_server.mjs preview --root <dir>` to capture 16–24 keyframes in seconds.
- Build a `480px`-calibrated contact sheet via [verify_master_mp4.py](./scripts/verify_master_mp4.py) and inspect both the sheet and `>= 4` full-res `1920×1080` frames with `read_file`.

### Step 6: Full 60fps Master + Clean Plate + Peak-Aligned SFX Encode
- Run `full --dual-masters --sfx-manifest timeline.json` to emit `with_bgm.mp4` + zero-reencode `no_bgm_sfx.mp4` (`bt709`, `crf 17`, `alimiter=0.95`, `+faststart`).
- Optionally run `plate` mode to emit `clean_plate_60fps.mp4` (no baked subtitles/audio).

### Step 7: Editable Post-Production Exports (Windows JianYing Draft & Workbench)
- Run [export_jianying_win.py](./scripts/export_jianying_win.py) to generate a self-contained Windows 剪映专业版 multi-track draft (`底片` sliced per shot + `主标题`/`副标题` editable text tracks + `BGM` + non-overlapping `SFX1..N` lanes).
- Optionally run [bridge_to_workbench.mjs](./scripts/bridge_to_workbench.mjs) so the user can visually tweak captions/zoom/timing in `video-shotcraft`'s `Motion Workbench` (`http://localhost:5198`).

### Step 8: Automated QA Gate + Clean-Context Blind Subagent Review
1. Run [verify_master_mp4.py](./scripts/verify_master_mp4.py) (`--mp4`, `--timeline`, `--ref-audio`, `--stills`, `--sheet`) and confirm `ALL GATES PASSED`.
2. Before final delivery, launch a clean-context `research` subagent (no author confirmation bias!) to independently review the contact sheet, 1:1 keyframes, and `timeline.json` against `R1–R4` and `Q1–Q11` with frame-level pass/fail evidence. Fix any critical findings before handing off.
