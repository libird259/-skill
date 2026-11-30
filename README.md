# `apple-product-film` — Apple Keynote 60fps 3D Product Film Skill

An Agent Skill (compatible with **Antigravity**, **OpenAI Codex**, and **Claude Code**) for end-to-end production of **Apple-Keynote-grade 1080p 60fps 3D hardware & software promotional films** (PowerPoint-ready H.264 / BT.709 MP4).

---

## Key Capabilities

- **Hybrid Ray-Tracing + Realtime WebGL2 Pipeline**:
  - **Offline Blender Cycles (`OptiX GPU` + `AgX - Medium High Contrast`)**: Renders real project CAD/STL/GLB geometry at `2304×1296` with welded vertices, `BEVEL + WEIGHTED_NORMAL` machined chamfers, procedural micro-bead-blast grain, modeled fasteners, and **16-bit RG-packed inverse depth maps** (`65,536` levels) (`scripts/cycles_studio_template.py`).
  - **Silhouette-Guarded 2.5D Parallax & Projective Homography (`references/hybrid_webgl_shaders.md`)**: Eliminates depth banding & foreground edge tearing while projecting live firmware/OLED pixel frames onto curved/recessed glass cutouts via `Matrix3` homography.
  - **Live Chrome Retina UI Capture**: Drives the real web/app UI deterministically to capture genuine CSS Liquid Glass scrolling, WAAPI FLIP morphs, Dynamic Island toasts, and interactive chart scrubbing.
  - **Three.js WebGL2 `4× MSAA HalfFloat` Device Choreography**: Rounded Titanium phone whip-spins, SDF-rounded zero-artifact bezels, WWDC23 critically-damped springs, and clean angular-velocity directional shutter blur.
- **Sample-Accurate Audio & Mastering (`scripts/analyze_audio_beats.py`, `scripts/render_60fps_server.mjs`)**: Multi-band STFT transient extractor snapped to `1/60s` frames + FFmpeg explicit `bt709` TV-range `libx264 -crf 17` + `alimiter` safe 48 kHz stereo AAC + `+faststart`.
- **Automated Technical & Visual QA Gate (`scripts/verify_master_mp4.py`)**: Verifies `moov < mdat` faststart layout, strict constant `60.0 fps` CFR, zero FFmpeg `-xerror` decode issues, original soundtrack correlation, highlight blowout warnings, endcard freeze stability, and builds 24-shot review contact sheets.

---

## Quick Install

Clone directly into your agent's skills folder:

```bash
# Antigravity / Shared Agent Standard
git clone https://github.com/libird259/-skill.git ~/.agents/skills/apple-product-film

# OpenAI Codex
git clone https://github.com/libird259/-skill.git ~/.codex/skills/apple-product-film

# Antigravity Global Config
git clone https://github.com/libird259/-skill.git ~/.gemini/config/skills/apple-product-film
```

## Requirements

- Python 3.10+ (`numpy`, `Pillow`, `imageio-ffmpeg`)
- Node.js 20+ & Three.js + Google Chrome (ANGLE D3D11 WebGL2)
- Blender 4.x+ (Cycles GPU recommended for photorealistic hardware studio plates; auto-discovered via `scripts/detect_toolchain.py`)

## License

MIT
