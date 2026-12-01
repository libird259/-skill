# `apple-product-film` v3.0 — Apple-Keynote 60fps Hardware Product Film Skill

[简体中文](./README.md) | English

An Agent Skill (compatible with **Antigravity**, **OpenAI Codex**, and **Claude Code**) for building **1080p 60fps BT.709** Apple-Keynote-grade hardware & software product films through a four-module, contract-driven pipeline: real **Blender Cycles OptiX + AgX** dynamic hardware sequences, **32-bit Cryptomatte** behind-subject typography, data-driven transparent RGBA **Bento** cards, **48 kHz** frame-anchored Foley + BGM ducking with zero-aligned WAV stems, and tri-state (`PASS / REVIEW / FAIL`) automated QA.

---

## v3.0 Four-Module Architecture

1. **Module ① — Dynamic Hardware Studio & Sweep Light** (`scripts/plan.py`, `scripts/capture_ui.mjs`, `scripts/cycles_studio_template.py`, `scripts/blender/{studio,animation}.py`)
   - Camera, narrow chamfer sweep light, button travel, monotonic rotor angle, and Headless Chrome live UI screen textures share a unified `60/1 fps` frame clock (`edit-plan.json`).
   - Renders genuine `OptiX + AgX` Cycles sequences with `180°` shutter motion blur, physical `IOR 1.5 / Coat 1.0` cover glass, same-studio multi-device shadows & inter-reflections, relocatable `.blend`, 16-bit half-float `beauty_*.exr`, and **32-bit full-float lossless `crypto_*.exr`** with resumable batched execution.
2. **Module ② — Behind-Subject Typography & Data-Driven Bento** (`scripts/extract_crypto_matte.py`, `scripts/render_overlay.mjs`, `scripts/composite_overlay.py`)
   - Extracts per-frame motion-blurred subject mattes from 32-bit Cryptomatte EXRs (`Over(Plate * Matte32f, Over(Title_RGBA, Plate))`).
   - Renders true 32-bit transparent RGBA overlays (`min_alpha == 0`) via Headless Chrome CDP. Copy/spec edits (`copy.json`, `product_specs.json`) invalidate only the 2D overlay cache — zero 3D re-renders or matte re-extraction.
3. **Module ③ — Master Edit, 48 kHz Foley & BGM Ducking** (`scripts/mix_audio.py`, `scripts/assemble_edit.py`)
   - Strict `1:1` native-speed assembly (no sped-up spec cards), exporting a full 1:1 `edit_frame_map.json`.
   - Anchors Foley cues and BGM ducking windows by `(clip_id, source_local_frame)` (`sample = edit_frame * 800`), delivering **Full Mix MP4**, **Foley-only MP4** (bit-identical video via `-c:v copy`), and **3 zero-aligned 48 kHz WAV stems** (`stem_bgm.wav`, `stem_foley.wav`, `master_mix.wav`).
4. **Module ④ — Tri-State Automated QA & Human Sign-Off** (`scripts/verify_master_mp4.py`, `scripts/run_qa_suite.py`)
   - 9 gates covering `+faststart` / `60/1` CFR / `BT.709`, decoded loudness & duration, BGM identity correlation, hero Foley presence & sub-frame sync, tail flash-frame detection, tail truncation/pop check, cache freshness, required evidence completeness, and a general **tail Foley-vs-BGM balance gate** (flags `REVIEW` and exports matched-gain audition WAVs when sustained Foley overpowers a fading BGM tail).
   - Never prints `ALL GATES PASSED` if any required evidence is missing or any gate is `REVIEW`/`FAIL`.

---

## Quick Start from a Clean Directory (Windows PowerShell)

```powershell
# 0. Verify local Blender / OptiX / Chrome / Node / FFmpeg
python scripts/detect_toolchain.py

# 1. Compile unified frame clock & cache keys
python scripts/film.py plan --project examples/fan/film.json --out build/clean_run

# 2. Capture live UI frames + render Cycles OptiX hardware shots (resumable batches)
python scripts/film.py capture --project examples/fan/film.json --out build/clean_run
python scripts/film.py build --project examples/fan/film.json --out build/clean_run --shot macro_press --batch-size 40
python scripts/film.py build --project examples/fan/film.json --out build/clean_run --shot dual_studio --batch-size 40

# 3. Extract 32-bit mattes, render transparent RGBA overlays & composite
python scripts/film.py build-overlay --project examples/fan/film.json --out build/clean_run

# 4. Mix 48 kHz stems & assemble Full Mix + Foley-only MP4s (pass --bgm on machines without local track)
python scripts/film.py build-edit --project examples/fan/film.json --out build/clean_run --bgm <path/to/music.mp3>

# 5. Run tri-state QA gate
python scripts/film.py qa --project examples/fan/film.json --out build/clean_run --label delivery
```

> **Bundled vs External Assets**: 3D models, UI pages, and overlay HTML for the fan example are bundled in [`examples/fan/`](./examples/fan/ASSETS.md). The local soundtrack (`3strikes_original.mp3`) is intentionally excluded from git; if missing on a new machine, `mix_audio.py` raises an explicit `[ASSET DIAGNOSTIC]` showing how to supply `--bgm <path>`.

---

## Documentation

- [`SKILL.md`](./SKILL.md) — Complete agent workflow, public CLI, failure recovery, and universal vs. example parameter boundaries
- [`references/render_contract.md`](./references/render_contract.md) — Modules ①–④ unified frame clock, EXR/Cryptomatte, RGBA overlay, 48 kHz audio, and QA gate contract
- [`references/marcom_art_direction.md`](./references/marcom_art_direction.md) — Product-agnostic art direction & human review checklist
- [`examples/fan/ASSETS.md`](./examples/fan/ASSETS.md) — Asset provenance, demo disclosures, and Module ③ human listening sign-off record

## Requirements

- Python 3.10+ (`numpy`, `Pillow`)
- Blender 4.5 LTS (`OptiX` GPU + `AgX`)
- Node.js 20+ & Google Chrome
- FFmpeg / ffprobe (`libx264`, `aac`, `ebur128`)

## License

MIT License
