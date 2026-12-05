# WaveTrim Example — Asset Provenance, Motion-Grammar Adaptation & Editable Layer Boundaries

## 1. Runtime & Classification
- **Shot source classification**: `web_capture` (WaveTrim runs locally in Chromium via `node app/server.mjs` at `http://127.0.0.1:4173`, captured deterministically at `60.000fps` using `scripts/capture_ui_60fps_template.mjs` monotonic virtual clock at `2.0×` Retina DPR — **ZERO Blender**).
- **Audio source**: Redistributable 48 kHz 16-bit stereo studio rhythmic acoustic take generated deterministically by `sources/generate_studio_take.py` (original project code, MIT License).
  - `sources/studio_take_raw.wav` (`4.750 s`, peak `-3.0 dBFS`): Phrase 1 (`0.04–1.55 s`) + awkward dead pause (`1.55–3.25 s`, `1.70 s`) + Phrase 2 (`3.25–4.75 s`).
  - `sources/studio_take_cut.wav` (`3.042 s`, peak `-3.0 dBFS`, **`0.00 dB` gain delta**): exact ripple cut `[1.55, 3.25]` with `8 ms` cosine crossfade.
  - `sources/wavetrim_24s_audio.wav` (`24.000 s`): Full Before playback (`0.25–5.00 s`) + clean transition + full After playback (`16.25–19.292 s`, splice crossing at `17.800 s`, identical `0.00 dB` gain, unmasked) + tail (`sources/wavetrim_18s_audio.wav` retained for 18s A/B legacy comparison).

## 2. Upstream Reference Adaptation (`video-shotcraft`) & A/B Camera Proof
- **Upstream repository**: `Vincentwei1021/video-shotcraft` (`version 1.0.0`, **Apache-2.0**, Copyright 2026 Wei Yihao)
- **Referenced shot recipe card**: `references/shots/data/timeline-travel.md`
- **Which motion relationship was borrowed**: The **horizontal timeline spatial push-travel-settle relationship** (entering a dense timeline from macro overview and settling onto an event point without jarring whip cuts), paired with Figma's *push → lock → pull* staging and Frame.io's 4-layer separation (`camera_plan_B.json` + `ui_choreography.json`).
- **Continuous-shot 3-question brief**:
  1. *Where does the viewer look first?* Full daylight WaveTrim canvas (`1.00×`), playhead sweeping linearly across Phrase 1 into the glaring `1.70 s` silence gap (`0.85–5.60 s`).
  2. *What does the motion reveal mid-move?* Shallow-arc `push_in_target` (`6.08–7.30 s`) enters the `[0.71s..4.60s]` close-up framing left tail + `1.55s` emerald target anchor + gap + right first cluster and **settles to `0 px/s` BEFORE drag completes**.
  3. *What settles clearly readable at landing?* Camera stays **100% locked (`locked_closeup`, `7.30–11.78 s`)** across the staggered 4-layer ripple cut (`Del` clears amber curtain first → ONLY right waveform glides left over 30 frames with `precision_dock` zero bounce → emerald badge appears only after dock) and across the playhead crossing `1.55 s` (`11.55 s`), then smoothly pulls back (`control_to_result`, `11.78–12.65 s`) so the viewer sees the full `4.75s → 3.04s` shortening.
- **Controlled 6.5s A/B Result (`render_ab_samples.py`)**: Sample A (`camera_plan_A.json`, locked close-up) proved that `0 px/s` stillness during the cut makes tracking the right waveform's first cluster effortless; Sample B (`camera_plan_B.json`, directed camera) won for the 18s master because it preserves 100% of A's locked stillness across the fine cut and seam crossing while adding wide before/after context.
- **Product-specific adaptations**: Preserved WaveTrim's daylight-studio tokens (`#f3f5f8` app chrome, `#121822` track lane, `#14b8a6` teal PCM wave, `#f59e0b` amber selection, `#10b981` emerald splice). No upstream TSX code was copied into this repository.

## 3. Editable Project & Layer Boundaries (Camera Track, UI Timing, Workbench & JianYing)
| Element | Status | Where to Edit |
|---|---|---|
| Software camera track (waypoints, arc, zoom, blur) | **Editable JSON Plan** (`camera_plan_B.json` / `camera_plan_A.json`) | Edit JSON + validate via `node scripts/software_camera.mjs --plan ... --audit`, then re-run `film.py build` (automatically bundled in Workbench `motion_plans/`) |
| 4-layer UI timing (drag, curtain clear, 30f right-wave dock, badge delay) | **Editable JSON Plan** (`ui_choreography.json`) | Edit timestamps/durations in `ui_choreography.json`, then re-run `film.py build` (automatically bundled in Workbench `motion_plans/`) |
| WaveTrim app chrome, decoded PCM waveform, staggered ripple-cut | **Baked in Clean Plate** (`edit/wavetrim_18s_clean_plate.mp4`) | Re-captured cleanly on any `camera_plan.json` / `ui_choreography.json` / `app/index.html` edit |
| End summary card (`WaveTrim · 波纹剪辑`, `04.75s → 03.04s`, 2-line spec, gain bar) | **Live Editable Layer** (`overlays/summary_card.html` + `copy.json` + Workbench `captions` + JianYing `主标题/副标题`) | Edit `copy.json` (0 re-capture!) OR edit text / color / font size / `posX` / `posY` directly in `video-shotcraft` Workbench or JianYing |
| Before/After 48 kHz passthrough audio (`master_mix.wav`) | **Separate Sample-Aligned Audio Track** | Replace or remix on Workbench / JianYing audio track (preserve `0.0 dB` gain for fair Before/After comparison) |
