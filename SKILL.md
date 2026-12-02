---
name: apple-product-film
description: >-
  End-to-end production workflow (v3.0) for creating Apple-Keynote-grade 1080p 60fps hardware &
  software product films. Unifies real Blender Cycles OptiX + AgX dynamic hardware sequences (with
  real 180° shutter motion blur, physical IOR 1.5 cover glass, and 32-bit Cryptomatte), Headless
  Chrome frame-indexed UI screen textures and transparent RGBA typography/Bento overlays, 48 kHz
  frame-anchored Foley + BGM ducking with zero-aligned WAV stems, single-generation lossless
  assembly (Full Mix + Foley-only MP4), and tri-state PASS/REVIEW/FAIL automated QA. Prefer this
  skill whenever the project involves real physical 3D hardware/CAD/GLB models, photoreal Cycles
  studio lighting, occluded behind-subject typography, or 60fps keynote showcase films; pair with
  `video-shotcraft` for pure SaaS/web promos or Remotion shot cards.
---

# `apple-product-film` v3.0 — Dynamic Cycles Studio, Occluded Motion Layer & Master Mix Skill

Build authentic **1080p 60fps BT.709 Apple-Keynote-caliber product films** through a four-module, contract-driven, resumable pipeline where **camera, sweep lighting, mechanical actuators, live UI screens, behind-subject typography, and 48 kHz Foley share one exact frame clock (`60/1 fps`, `800 audio samples/frame`)**.

> **v3.0 Architecture Rule (Retiring v2.0 Hacks):** Do **NOT** fake hardware motion with 2.5D depth parallax, Three.js hardware stand-ins, post-process fake motion blur, or green-screen composited multi-device shots. Render physical hardware, multi-device contact shadows, inter-reflections, and shutter motion blur inside **Blender Cycles (`OptiX` + `AgX`)**.

---

## 1. Dual-Skill Routing (`apple-product-film` ↔ `video-shotcraft`)

- **Use `apple-product-film` v3.0 as primary orchestrator** when the deliverable features **real 3D hardware (GLB/CAD)**, physical lighting sweeps, multi-device same-studio shots, real OLED/mobile glass reflections, or behind-subject 32-bit Cryptomatte title occlusion.
- **Use `video-shotcraft` as primary orchestrator** for **pure web / SaaS / software** films without 3D hardware, or when Remotion TSX templates / browser Motion Workbench are primary.

---

## 2. General Production Rules (Product-Agnostic)

Apply these rules to **every** hardware product (do **not** copy product-specific parameters from `examples/fan/`):

1. **Unified Frame Clock (`edit-plan.json`)**:
   - Timeline: integer `60/1` CFR (`1920×1080`), audio `48000 Hz` stereo (`800 samples/frame`).
   - Indexing: global `[in, out)`, shot local `[0, duration_frames)`, Blender 1-based `blender_frame = local_frame + 1`, edit mapping `edit_frame = clip.edit_range[0] + (source_local_frame - clip.src_range[0])`.
   - Never apply non-1:1 speed-up to spec/Bento cards just to fit a target duration; trim readable contiguous segments instead.
2. **Authentic Materials & Real Geometry**:
   - Keep real material classes honest (e.g., matte/satin plastic stays `metallic=0.0`; only real metal parts use metallic shading). Never invent fake screws or undocumented hardware features.
   - If a companion prop or kinematic speed is illustrative/demo-only, explicitly mark it in `product_*.json` (`asset_kind: "demo_asset"`) and `ASSETS.md`.
3. **Cycles Studio & Blender 4.x Safeguards**:
   - Require verified `OptiX` GPU + `AgX` (`AgX - Medium High Contrast`) for final renders; preview tests must be explicitly flagged `--preview`.
   - Always render UI screen textures via Headless Chrome deterministic frame stepping (`window.__FILM_SET_FRAME__`) and bind in Blender with `source='SEQUENCE'`, `use_auto_refresh=True`, `colorspace_settings.name='sRGB'`.
   - Physical display cover glass uses real thickness, `IOR 1.5`, `Coat Weight 1.0`, and an `Is Shadow Ray → Transparent BSDF` bypass so emissive UI reads cleanly without shadow-ray noise while retaining real specular reflections and border GI spill.
   - Export **16-bit half-float linear `beauty_*.exr`** and **32-bit full-float lossless ZIP `crypto_*.exr`** (`Cryptomatte Object` + `Asset`), plus AgX `display_*.png` and relocatable relative-path `.blend` (`//...`).
   - Batch long GPU renders (`--batch-size 30..45`) to avoid command timeouts and allow clean resume.
4. **Decoupled 2D Motion & Occlusion Layer**:
   - Extract per-frame mattes from 32-bit Cryptomatte EXRs once (`matte_cache_key` depends ONLY on 3D `shot_cache_key` + `matte_objects`).
   - Render transparent 32-bit RGBA (`min_alpha == 0`) HTML/SVG overlays via Headless Chrome CDP (`window.__OVERLAY_SET_FRAME__`). Copy edits invalidate **only** `overlay_cache_key` + composite, never 3D renders or mattes.
   - Behind-subject optical composite formula: `Over(Plate * Matte32f, Over(Title_RGBA, Plate))`.
   - Data-driven Bento cards must read real values from `product_specs.json`, use discrete masked slot rolls (never showing fake intermediate integers between real discrete modes), and pass a **390–480px mobile-width legibility check**.
5. **Narrative Continuity & Audio Discipline**:
   - Separate conflicting hardware states (e.g., different starting gear levels) with an overview/spec card so viewers always understand cause and feedback.
   - 规格页若承接上一镜的操作，优先用观众刚看到的数值建立衔接。
   - Anchor every hero Foley sound by `(clip_id, source_local_frame)` so edits automatically remap sample offsets (`sample = edit_frame * 800`).
   - Duck BGM slightly *before* hero tactile transients and recover smoothly; differentiate physical switch clicks from capacitive glass touches by timbre.
   - Deliver **Full Mix MP4**, **Foley-only MP4** (bit-identical video via `-c:v copy`), and **3 zero-aligned 48 kHz WAV stems** (`stem_bgm.wav`, `stem_foley.wav`, `master_mix.wav`).

---

## 3. Public CLI Pipeline (Modules ① → ④)

All stages run through one public entry point: [`scripts/film.py`](./scripts/film.py).

### Environment Check
```powershell
python scripts/detect_toolchain.py
```

### Module ① — Compile Plan, Capture Live UI, Render Cycles OptiX & Encode Shot MP4s
```powershell
# 1) Compile film.json + product*.json + copy.json + product_specs.json -> edit-plan.json
python scripts/film.py plan --project examples/fan/film.json --out build/run1

# 2) Capture deterministic UI PNG sequences via Headless Chrome
python scripts/film.py capture --project examples/fan/film.json --out build/run1

# 3) Fast preview pass first (inspect frames with read_file before committing full 1080p60!)
python scripts/film.py render --project examples/fan/film.json --out build/run1 --shot macro_press --preview --samples 24 --start 64 --end 88

# 4) Full 1080p60 OptiX render (resumable in 40-frame batches) + encode BT.709 MP4 + verify
python scripts/film.py build --project examples/fan/film.json --out build/run1 --shot macro_press --batch-size 40
python scripts/film.py build --project examples/fan/film.json --out build/run1 --shot dual_studio --batch-size 40
```

### Module ② — 32-Bit Cryptomatte Extraction, Transparent RGBA Overlays & Optical Composite
```powershell
# Build all overlays (or pass --overlay title_behind_dual / --overlay bento_gears)
python scripts/film.py build-overlay --project examples/fan/film.json --out build/run1
```
- **Copy edit fast path**: edit `copy.json` and re-run `build-overlay --overlay <id>`. 3D renders and 32-bit mattes hit cache (`0` re-renders).

### Module ③ — Frame-Anchored Audio Mix, Zero-Aligned Stems & Dual-MP4 Assembly
```powershell
# Uses film.json BGM path, or pass --bgm <path/to/track.mp3> on any new machine
python scripts/film.py build-edit --project examples/fan/film.json --out build/run1 --bgm <path/to/music.mp3>
```
- **Audio-only fast path**: if `edit.clips` did not change, `assemble_edit.py` detects `video_cache_key` HIT and copies the existing `*_video_only.mp4` directly (`-c:v copy`) without re-encoding video.

### Module ④ — Automated Tri-State QA (`PASS` / `REVIEW` / `FAIL`)
```powershell
python scripts/film.py qa --project examples/fan/film.json --out build/run1 --label delivery
```

### Key Inputs & Outputs Summary
| Module | Key Inputs | Primary Outputs under `<out>/` |
| --- | --- | --- |
| ① Hardware Studio | `film.json`, `product_*.json`, `.glb`, `ui/*.html` | `edit-plan.json`, `ui_frames/*`, `renders/<shot>__default/{*.blend, beauty/*.exr, crypto/*.exr, display/*.png}`, `mp4/<shot>.mp4` |
| ② Motion & Occlusion | `copy.json`, `product_specs.json`, `overlays/*.html`, Module ① `crypto/*.exr` & `display/*.png` | `mattes/<ov>/matte_*.png`, `overlays/<ov>/frame_*.png` (32-bit RGBA), `mp4/<ov>.mp4` |
| ③ Edit & Mix | Module ①/② lossless source frames, `edit` timeline & audio cues, BGM track | `edit/edit_frame_map.json`, `edit/edit_verification.json`, `audio/{stem_bgm,stem_foley,master_mix}.wav`, `audio/mix_manifest.json`, `mp4/<master>_master.mp4`, `mp4/<master>_foley_only.mp4` |
| ④ QA Gate | All Module ③ artifacts + `edit-plan.json` + optional `audio/human_listening_signoff.json` | `qa/qa_report_<label>.{json,md}` + optional matched-gain `*_audition_tail_*.wav` on `REVIEW` |

---

## 4. Failure Recovery & Diagnostics

- **Interrupted Cycles Render**: Re-run the exact same `film.py render ... --batch-size 40` command. Completed frames matching `cache_key` (`beauty` + `crypto` + `display` + `meta`) are skipped automatically.
- **Stale Cache After Input Edit**: Modifying camera, lights, GLB, UI HTML, copy, or audio updates its scoped SHA-256 cache key and automatically invalidates ONLY the affected downstream cache. Running `film.py qa` without rebuilding catches stale manifests (`cache_freshness_and_manifest_integrity: FAIL`).
- **Missing External Soundtrack (`[ASSET DIAGNOSTIC]`)**: Repo-bundled assets live under `examples/fan/`. Third-party/local music tracks (e.g., `3strikes_original.mp3`) are intentionally **not** committed to git. If missing on a clean machine, `mix_audio.py` exits with an `[ASSET DIAGNOSTIC]` explaining the exact missing path and how to pass `--bgm <your_track.mp3>`.
- **Relocated `.blend` Project**: All `.blend` files save relative paths (`//...`). Copy the project and `<out>` directories preserving relative layout, or re-run `film.py render` to refresh paths.
- **OptiX Unavailable**: Final renders fail closed instead of silently falling back to CPU. Use `--preview --allow-cpu-preview` only for small low-sample framing previews and clearly mark outputs as CPU preview.

---

## 5. Adapting to Your Next Product (General vs `examples/fan`)

| Scope | Universal Contract (`scripts/`, `references/`, `schemas/`) | Fan Example Only (`examples/fan/`) |
| --- | --- | --- |
| **3D Assets & Materials** | GLB loader preserving sub-part offsets, honest PBR rules, cover glass `IOR 1.5 / Coat 1.0` | `snowtuft_fan_real.glb`, `companion_phone_demo.glb` (`demo_asset`), matte sakura/obsidian PLA colors |
| **Kinematics & UI** | Unified frame clock, monotonic rotor integration, `window.__FILM_SET_FRAME__` | 1.2 mm keycap travel, `+2f` OLED debounce, `15% / 40% / 80%` PWM duty table, illustrative `12→34→46 rad/s` |
| **Overlays** | 32-bit Cryptomatte matte extraction, transparent RGBA CDP renderer, 390px legibility check | `"一触疾风"`, `"三档风力"`, `PWM 占空比`, `dual_studio` safe coordinates (`x>684, y<370`) |
| **Audio & Tail QA** | Frame-anchored Foley, BGM ducking envelope, general tail Foley-vs-BGM `REVIEW` gate | `3strikes_original.mp3` @ `9.217s`, fan-specific `<960 Hz` warm airflow synthesis & `human_listening_signoff.json` |

Do **not** hardcode fan-specific filter frequencies or fan dimensions into global scripts or QA rules when onboarding a new product.

---

## 6. Automated QA Gates vs Human Judgment

Read full specifications in [`references/render_contract.md`](./references/render_contract.md) and [`references/marcom_art_direction.md`](./references/marcom_art_direction.md).

- **Automated QA (`verify_master_mp4.py`)** enforces 13 gates: 9 core engineering & audio gates (container/CFR/BT.709, decoded loudness/duration, BGM identity correlation, hero Foley presence & sub-frame sync `<= 8.5 ms`, tail flash-frame detection, tail truncation/pop check, cache freshness, required evidence completeness, and general **tail Foley-vs-BGM balance `REVIEW`** with matched-gain audition WAV export) + 4 blueprint editorial/visual gates (`shot_duration_distribution`, `rhythm_stagnation_check`, `composition_whitespace_and_margins`, `chinese_typography_legibility` with saved locating frames and 390px phone-width strip).
- **Strict Honesty & Sign-Off Scope Rule**: Missing any required artifact yields `MISSING_EVIDENCE` (`overall_status: FAIL`); tail balance exceedance or editorial alerts yield `REVIEW`. Neither can **ever** print `ALL GATES PASSED`. `human_listening_signoff.json` is bound to `edit_cache_key` **plus** exact SHA-256 digests of `master_mix.wav` and `stem_foley.wav`—any remix automatically invalidates old sign-offs (`INVALIDATED_AUDIO_CHANGED`).
- **Always Requires Human Eyes & Ears**:
  1. Visual composition, light sweep storytelling, and shadow/edge separation (`macro_press` / `dual_studio` frames inspected via `read_file`).
  2. Material authenticity against the real physical device.
  3. Mobile-width (`390–480px`) Bento and title legibility glance test.
  4. Real-time playback listening of Full Mix, Foley-only, and any exported tail audition WAVs (recorded in `audio/human_listening_signoff.json` bound to `edit_cache_key`).
