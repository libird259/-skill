# WaveTrim Example — Asset Provenance, Shotcraft Adaptation & Editable Layer Boundaries

## 1. Runtime & Classification
- **Shot source classification**: `web_capture` (WaveTrim runs locally in Chromium via `node app/server.mjs` at `http://127.0.0.1:4173`, captured deterministically at `60.000fps` using `scripts/capture_ui_60fps_template.mjs` monotonic virtual clock — **ZERO Blender**).
- **Audio source**: Redistributable 48 kHz 16-bit stereo studio rhythmic acoustic take generated deterministically by `sources/generate_studio_take.py` (original project code, MIT License).
  - `sources/studio_take_raw.wav` (`4.750 s`, peak `-3.0 dBFS`): Phrase 1 (`0.04–1.55 s`) + awkward dead pause (`1.55–3.25 s`, `1.70 s`) + Phrase 2 (`3.25–4.75 s`).
  - `sources/studio_take_cut.wav` (`3.042 s`, peak `-3.0 dBFS`, **`0.00 dB` gain delta**): exact ripple cut `[1.55, 3.25]` with `8 ms` cosine crossfade.
  - `sources/wavetrim_18s_audio.wav` (`18.000 s`): Before playback (`0.85–5.60 s`) + UI click cues (`6.45 / 7.65 / 9.55 s`) + After playback (`12.10–15.142 s`, splice hit at `13.650 s`, identical `0.00 dB` gain, unmasked).

## 2. Upstream Reference Adaptation (`video-shotcraft`)
- **Upstream repository**: `Vincentwei1021/video-shotcraft` (`version 1.0.0`, **Apache-2.0**, Copyright 2026 Wei Yihao)
- **Referenced shot recipe card**: `references/shots/data/timeline-travel.md`
- **Continuous-shot 3-question brief**:
  1. *Where does the viewer look first?* Full daylight WaveTrim canvas (`1.00×`), playhead sweeping across Phrase 1 into the flat `1.70 s` silence gap (`0.85–5.60 s`).
  2. *What does the motion reveal mid-move?* Three-stage `timeline-travel` push-in (`[0, 0.15, 0.88, 1] → [0, 0.055, 0.90, 1]`) brings the real `0.25s/0.50s` ruler ticks and flat gap to hero scale, then glides cleanly to frame both `剪除选区 Del` and the amber curtain without clipping any toolbar chrome.
  3. *What settles clearly readable at landing?* Camera holds **100% steady** across selection (`6.40–8.20 s`) and ripple-cut (`8.85–10.60 s`) so the viewer watches the right waveform physically slide closed (`04.75 s → 03.04 s`), then tracks the playhead straight across the `1.55 s` emerald splice seam (`13.65 s`) and pulls back to overview (`16.35–18.00 s`).
- **Product-specific adaptations**: Replaced abstract changelog cards with WaveTrim's real PCM waveform & toolbar; preserved WaveTrim's own daylight-studio design tokens (`#f3f5f8` app chrome, `#121822` track lane, `#14b8a6` teal PCM wave, `#f59e0b` amber selection, `#10b981` emerald splice). No upstream TSX code was copied into this repository.

## 3. Baked Plate vs. Editable Layer Boundaries (for Workbench & JianYing)
| Element | Status | Where to Edit |
|---|---|---|
| WaveTrim app chrome, decoded PCM waveform, drag selection, cursor path, ripple-cut animation, playhead | **Baked in Clean Plate** (`edit/wavetrim_18s_clean_plate.mp4`) | Re-run `film.py capture` after modifying `app/index.html` or `capture_wavetrim_clean_plate.mjs` |
| End summary card (`WaveTrim · 波纹剪辑`, `04.75s → 03.04s`, 2-line spec, gain bar) | **Live Editable Layer** (`overlays/summary_card.html` + `copy.json` + Workbench `captions` track + JianYing `主标题/副标题`) | Edit `copy.json` (0 re-capture!) OR edit text / color / font size / `posX` / `posY` directly in `video-shotcraft` Workbench or JianYing |
| Before/After 48 kHz passthrough audio (`master_mix.wav`) | **Separate Sample-Aligned Audio Track** | Replace or remix on Workbench / JianYing audio track (preserve `0.0 dB` gain for fair Before/After comparison) |
