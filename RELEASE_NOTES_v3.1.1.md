# `apple-product-film` v3.1.1 — Bugfix & Director Audit Release

> **历史存档 / Historical archive**：本文件定格 v3.1.1 发布时点的修复与验收数据，不再随版本更新。最新能力见 [`README.md`](./README.md)，完整版本史见 [`CHANGELOG.md`](./CHANGELOG.md)。

## Fixes / 本次修复与校准
1. **P1 — Complete Web Dependency & Local Input Cache Graph (`scripts/plan.py`, `scripts/film.py`, `scripts/assemble_edit.py`, `scripts/composite_overlay.py`)**:
   - Recursively digests external CSS (`@import` / `url()`), JS modules, fonts, images, custom `capture_script` local inputs, and explicit `dependencies` into normalized sorted shot & overlay cache keys, and wires `plate_shot_cache_key` into `video_clips_cache_key` so downstream assembly never returns stale video after frontend edits.
   - Deterministically excludes `build/`, `out/`, `dist/`, `.chrome_*`, `.cdp_60fps_*`, `edit-plan.json`, `qa_report_*`, and `--out` directories when `static_root: "."` is used.
2. **P1 — Independent `zoom_window` Evaluation on Curved `catmull_rom` + `via` Paths (`scripts/software_camera.mjs`)**:
   - Evaluates `(cx, cy)` along spatial path + `pan_window` and evaluates `scale` independently along `zoom_window` / `zoom_speed_profile`, ignoring spatial-only `via` waypoints without `scale`, interpolating `via` points with explicit `scale` along `pZoom`, and preserving legacy behavior when no independent zoom track is declared.
   - WaveTrim's locked 24s camera plan (`camera_plan_24s_B_fluid.json`) uses `linear`, `arc`, and `locked_closeup` (`hold`) — zero `catmull_rom + via` paths, zero frame changes.
3. **P2 — Enforced `motion_contract` Audit in CLI & QA Reports (`scripts/software_camera.mjs`, `scripts/plan.py`, `scripts/verify_master_mp4.py`)**:
   - Audits both `segments` (`segments[i].motion_contract`) and `waypoints` (`waypoints[i].motion_contract` owning outgoing moving span `[waypoints[i].t, waypoints[i+1].t]`) for all 4 required fields (`follow_target`, `why_start_now`, `peak_speed_at_sec`, `settle_before_read_sec`), finite numeric timestamps, explicit `time_base` (`timeline_sec` or `segment_local_sec`), and interval bounds.
   - Emits `REVIEW` (`exit 2` in `software_camera.mjs --audit` and `film.py qa`, plus `director_motion_contract_audit` in `qa_report_*.json`/`.md`) naming exact shot/unit and missing/invalid fields, while keeping legal holds (`locked_closeup` / `hold`) exempt and legacy plans loadable (`ok: true`) with actionable remediation hints.
4. **QA Calibration, Object Trajectory Checks & Director Brief (`scripts/verify_master_mp4.py`, `SKILL.md`, `README*.md`)**:
   - Calibrates `screen_motion_cadence_audit` reporting (`container_fps`, `measurement_window_sec`, `active_change_ratio`, `active_change_pct`, `estimated_change_rate_hz`) so ROI pixel update frequency is cleanly separated from speed-curve conformance.
   - Adds declarative `object_trajectory_audit` (`qa_declarations.trajectory_checks`) verifying when tracked targets start translating, start zooming, and settle in decoded MP4 frames, while retaining `1.0x` real-speed human review for ease aesthetics.
   - Adds the audience/pain/proof question to `SKILL.md` (`"这条片给谁看？他原来遇到了什么麻烦？哪一刻能让他亲自看见或听见产品带来的差别？"`) and syncs bilingual docs.

## Verified Acceptance Results / 验收实测
- **WaveTrim 24s Pure Software Rebuild (Zero Blender, `APF_DISABLE_BLENDER=1`)**: `1920×1080 @ 60/1 CFR`, `1,440` frames, `24.000s`, 4-tag BT.709 (`primaries/transfer/space=bt709, range=tv`), exact `0.00 dB` gain delta, **16/16 QA PASS** (`director_motion_contract_audit` + 15 core/editorial/anti-false-pass gates).
- **Extended v3.1.1 False-Pass & Fix Suite (`scripts/run_v31_falsepass_suite.py`)**: **12/12 PASS** (including web CSS cache invalidation, `catmull_rom` delayed `zoom_window` + trajectory check, and 5-case `motion_contract` audit matrix).
- **8s Fan Hardware+Software Hybrid Suite (`scripts/run_qa_suite.py`)**: **12/12 PASS**.

## Release Assets / 发布附件
- `apple-product-film-v3.1.1.zip` — Clean portable installable Skill package (portability PASS; zero videos, zero external BGM)
- `wavetrim_24s_1080p60_bt709.mp4` — Redistributable 24s Pure-Software 1080p60 4-tag BT.709 master rebuilt under v3.1.1 (`58e6732c…f2e3`)
- `snowtuft_fan_8s_foley_only_1080p60_bt709.mp4` — **纯拟音 / Foley-Only（不含外部原曲）** approved 8s Hardware+Software 1080p60 4-tag BT.709 sample (`92576de7…a438135`)
- `v3.1.1_qa_summary.json` — Combined v3.1.1 QA, regression, and `ffprobe` verification summary
- `SHA256SUMS.txt` — SHA-256 checksums for all release assets
