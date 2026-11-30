---
name: apple-product-film
description: >-
  End-to-end production workflow for creating Apple-Keynote-grade 60fps 3D hardware & software
  promotional films (PPT-ready H.264/BT.709 MP4). Combines offline Blender Cycles OptiX + AgX
  ray-traced studio plates (with 16-bit depth parallax & projective display homography), live
  Chrome Retina UI screen captures, Three.js WebGL2 4x MSAA 3D device choreography, sample-accurate
  music transient cutting, and automated technical/visual QA. Activate whenever the user asks to
  generate, upgrade, or polish a product promo video, launch film, demo reel, or Apple-style 3D
  showcase.
---

# Apple-Grade 3D Product Film Production Skill (`apple-product-film`)

Produce authentic **Apple Marcom / Keynote-caliber 1080p60 product films** that showcase both **physical industrial design** and **real software/UI interactions** without "student CG / glowing PPT" cheapness.

---

## Core Architectural Principle: Hybrid Ray-Tracing + Realtime WebGL2

Never rely on pure WebGL rasterization for macro hardware close-ups, and never fake software UI with static hand-drawn mockups:

1. **Physical Hardware Close-Ups & Hero Shots → Offline Blender Cycles (`OptiX` + `AgX`)**
   - Render real project CAD/STL/GLB geometry in Blender Cycles at `1.2×` oversampling (`2304×1296`) with welded vertices, `BEVEL + WEIGHTED_NORMAL` machined edges, object-space micro-bead-blast bump/roughness, dark interior light traps behind vents, and modeled M2 hex-socket fasteners/gaskets.
   - Export **16-bit RG-packed inverse depth maps** (`_depth16.png`), physical actuation variants (`key.png` / `key_down.png`), and exact `world_to_camera_view` screen-corner coordinates (`projection.json`).
   - Animate subtle camera dolly/parallax in WebGL using a **silhouette-guarded 16-bit 2.5D depth shader** while projecting live firmware/OLED pixel buffers onto the physical glass cutout via `Matrix3` homography.
2. **Software Interactions → Live Deterministic Chrome Retina Captures**
   - Run the project's actual web/app UI in headless Chrome at Retina resolution (`780×1688` mobile, `2240×1560` desktop).
   - Override random mocks/timers with a deterministic state controller to record real CSS `backdrop-filter` Liquid Glass scrolling, WAAPI FLIP morphs, optimistic counters, Dynamic Island toasts, and interactive chart scrubbing at native aspect ratio.
3. **3D Device Spin & Multi-Device Formations → Three.js WebGL2 (`HalfFloatType`, `4× MSAA`)**
   - Map captured Retina frames onto true 3D rounded Titanium devices (multi-ring sapphire lenses, chamfered side buttons, animated glass specular sheen).
   - Drive motion with **Apple critically-damped springs** or quintic curves, pairing angular velocity (`dθ/dt`) with subtle directional shutter blur (never heavy RGB glitch fringes).
   - Alternate **Dark Cyclorama** (for hardware reveal & dramatic flips) with **Pearl-White Cyclorama** (for effortless UI & typography legibility).

Read these reference manuals before writing scene or shader code:
- Art direction, anti-cheapness rules, lighting & typography: [marcom_art_direction.md](./references/marcom_art_direction.md)
- Upgraded 16-bit depth plate shader, OLED homography, rounded bezel SDF & spring math: [hybrid_webgl_shaders.md](./references/hybrid_webgl_shaders.md)

---

## Mandatory 7-Step Production Pipeline

### Step 1: Toolchain Discovery & Real-Feature Audit
1. Run [detect_toolchain.py](./scripts/detect_toolchain.py) first (`blender` is often installed at `C:\Program Files\Blender Foundation\Blender *\blender.exe` even when absent from `PATH`).
2. Audit the user's **actual source code, firmware, CAD/STL/GLB, and UI files** to compile a verified feature & dimension sheet.
   - **Strict Integrity Rule**: Never invent unimplemented metrics (e.g., never claim `0 ms` network latency or auto-speedup if firmware uses manual gear control). Use exact byte sizes, sampling intervals, and real enclosure geometry.
3. Perform targeted web searches (`search_web`) for product-category visual benchmarks (e.g., Apple iPhone Pro / WWDC *Meet Liquid Glass* / Teenage Engineering / Leica studio lighting & choreography) tailored to the product's form factor.

### Step 2: Sample-Accurate Soundtrack Analysis & Beat Sheet
- **Always use the user's original audio file** when provided—never substitute cheap synthesized MIDI/sine music.
- Run [analyze_audio_beats.py](./scripts/analyze_audio_beats.py) on the audio file to extract BPM, low-band (`30–150 Hz`) kick hits, mid-band (`150–2500 Hz`) vocal/hook transients, and natural phrase breaks for clean fade-outs.
- Author a `storyboard_beats.md` mapping every cut (`0.01s` precision, snapped to `1/60s` frames) so **one shot = one clear action + one legible takeaway**, ending with **1.5 seconds (90 frames) of frozen endcard** for live presentation handoff.

### Step 3: Capture Authentic Retina Software Clips
- Launch local HTTP + Chrome CDP to capture every real UI feature into lossless/high-quality frame sequences (`ui_clips/clip_<feature>/`).
- Ensure persistent UI toasts (e.g., Dynamic Island notifications) stay open long enough (`>= 1.8s` on screen) for the audience to read comfortably.

### Step 4: Render Offline Blender Cycles Studio Plates
- Copy and adapt [cycles_studio_template.py](./scripts/cycles_studio_template.py) for the project's CAD/GLB model and run via `"<blender_exe>" -b -P cycles_studio.py`.
- Inspect every generated `.png` plate in `plates/` with `read_file` immediately:
  - Verify machined bevels catch clean specular strips without blowing out (`exposure` around `-1.0` to `-1.7` under `AgX - Medium High Contrast`).
  - Verify engravings/vents have rich ambient occlusion and zero mesh faceting.

### Step 5: Assemble Hybrid WebGL2 Director Timeline & Preview Stills
- Build the scene timeline combining:
  - Cycles 2.5D hardware plates + homography display overlay,
  - Stark full-bleed kinetic typography punch cards (`letterSpacing: '-0.03em'`, tabular numerals),
  - Three.js 4× MSAA 3D device spins, single-feature UI close-ups, and multi-device hero formations.
- Run [render_60fps_server.mjs](./scripts/render_60fps_server.mjs) in `preview` mode first (`node render_60fps_server.mjs preview`) to render 20–24 keyframe stills in seconds.

### Step 6: Mandatory Visual Director Critique Loop (Do Not Skip!)
- Generate a contact sheet (`24镜头总览.jpg`) and inspect both the contact sheet **and at least 4 full-resolution `1920×1080` keyframes** using `read_file`.
- Check ruthlessly against the 6 failure modes in [marcom_art_direction.md](./references/marcom_art_direction.md):
  1. Blown-out highlights washing out buttons, screws, or numbers?
  2. Bezel corner triangulation glitches, Z-fighting, or clipped Dynamic Island?
  3. Subtitle overlapping UI controls or competing with 3+ text blocks at once?
  4. Real enclosure geometry faithfully represented (correct proportions, shaft angle, fasteners)?
  5. Motion blur clean (directional shutter blur, not heavy green/magenta chromatic ghosts)?
  6. Dark/white studio transitions intentional and readable from the back row of a lecture hall?
- Fix every visual defect and re-run `preview` before committing to the full 3,600-frame encode.

### Step 7: Full 60fps Master Encode & Automated QA Gate
1. Run `node render_60fps_server.mjs full` to pipe all 60fps frames into FFmpeg (`libx264 -crf 17`, explicit `bt709` TV-range tags, `yuv420p`, `48 kHz 256k AAC`, `-movflags +faststart`).
2. Run [verify_master_mp4.py](./scripts/verify_master_mp4.py) on the output MP4 to verify:
   - `moov` atom precedes `mdat` (instant PowerPoint playback),
   - Exact constant frame rate (`60/1 fps`) and exact frame count,
   - Zero FFmpeg `-xerror` decode errors and explicit `bt709` signaling,
   - Audio waveform correlation `> 0.98` against original soundtrack + zero `0 dBFS` clipping,
   - Final 1.5s visual freeze stability.
