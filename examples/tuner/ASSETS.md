# PitchLock Guitar Tuner Example — Creative Selection, Asset Provenance & Reproduction (`examples/tuner`)

## 1. Runtime & Asset Provenance Disclosure

| Component | Path | Classification | Details |
|---|---|---|---|
| **Interactive Web App UI** | `app/index.html`, `app/style.css`, `app/server.mjs` | **`web_capture` (real locally runnable app)** | Chromatic arc guitar tuner runnable locally (`node app/server.mjs` at `http://127.0.0.1:4174`), captured at deterministic `60.000fps` virtual clock @ `2.0×` DPR (`1920×1080` supersampled output, **ZERO Blender**). |
| **Acoustic D3 Guitar Audio** | `sources/tuner_demo_6s.wav` (`sources/generate_tuner_audio.py`) | **`synthesized_audio` (MIT original code)** | Deterministic 48 kHz 16-bit stereo Karplus-Strong plucked D3 guitar synthesis: Pluck 1 `-36.0¢` (`143.81 Hz`, `0.15s`), glide `-36¢ → 0.0¢` (`1.85–3.35s`), and RMS-matched confirmation Pluck 3 (`146.83 Hz`, `4.70s`). |
| **Pitch Tracking Input** | `sources/tuner_pitch_track.json` | **`simulated_input`** | 360 frame-indexed samples simulating authentic `~33.3 ms` (`2 frames`) DSP detection latency behind the acoustic string audio. |
| **Editable Brand Overlay** | `overlays/tuner_badge.html` + `copy.json` | **`foreground_overlay`** | Decoupled 32-bit RGBA bottom-right badge (`PitchLock · 已对准 D3`) so `clean_plate.mp4` remains title-free for post-delivery editing. |

### Precision & Threshold Distinction (No Unmeasured Precision Claims)
- **Display resolution (`读数显示位数`)**: `0.1¢` numeric formatting (`-36.0 ¢` -> `+0.0 ¢`).
- **UI green lock threshold (`界面锁定阈值`)**: `|cents| <= 2.0¢` (`t >= 3.20s`) turns the dial emerald and reveals `已对准 D3`.
- **Measured detector accuracy (`实测检测精度`)**: **Not claimed here.** Because this pure-software example feeds disclosed `simulated_input` (`sources/tuner_pitch_track.json` with `~33.3 ms` / 2-frame simulated DSP lag), claiming real acoustic detector precision would require live DSP benchmark measurements. On-screen copy strictly says `已对准 D3` alongside the `0.0 ¢` readout.

---

## 2. One Selling Point, Three Approaches (`creative_brief.json`)

- **Core Selling Point**: Real-time arc needle (`0.1¢` display resolution) and `±2.0¢` emerald lock feedback making *"flat -> 已对准 D3"* unmistakable by ear and eye (driven by disclosed `simulated_input`; no unmeasured detector precision claim).
- **Selected Approach (`opt_a_sound_first` — Sound First + Macro Strobe Stop -> 4.70s Repluck Proof)**:
  - Lead with the `-36.0¢` flat D3 pluck at `0.15s` over a tight `4.60×` upper strobe arc macro (`0.00–0.90s`) anchored against fixed `-20` / `0` ticks -> reveal `D3 / -36.0¢` cleanly (`0.90–1.55s`, dwelling `0.30s` before pitch rises) -> `2.45×` locked hold captures authentic strobe deceleration and stop (`3.38s`, emerald `已对准 D3`) -> optical exponential + 2.5D glass-depth pullback (`3.75–4.40s`) settles over a `0.30s` calm flat waveform baseline before `4.70s` repluck jumps the emerald wave while the centered needle refuses to move (`5.20s` `.snappy` badge lockup).
- **Rejected Trade-Offs (All 3 Options Executable With Current Available Assets)**:
  - `opt_b_action_relay` (*Live Waveform Onset -> Dial Needle Relay*): Executable right now with existing `#live-wave-cv`, dial SVG, synthesized audio, and pitch track, but cutting from bottom waveform to upper dial introduces an extra cut inside 6s and splits attention away from the continuous `-36.0¢ -> 0.0¢` needle glide (`optional_future_asset_variant` notes headstock peg filming if live hardware becomes available).
  - `opt_c_same_scene_return` (*Static 1.00× Full UI Comparison*): Executable right now, but sacrifices shot scale contrast and `390px` mobile-width needle readability.

---

## 3. Attention Handoff Map (`1.0×` Real Speed)

- `0.00s → 0.90s` — **Beat 1 (Strobe drift macro)**: `4.60×` macro shows amber strobe ticks sliding left past the stationary `-20` tick and `0` diamond as `-36.0¢` flat D3 rings (`0.15s`).
- `0.90s → 1.85s` — **Reveal & Dwell**: `apple_keynote_settle` opens smoothly to `2.45×` (`1.55s`), holding `0.30s` so `D3 / -36.0 ¢` reads cleanly before modulation begins.
- `1.85s → 3.75s` — **Beat 2 (Authentic stop)**: Camera holds `0 px/s`; strobe ticks slow and stop dead at `3.38s` (`已对准 D3`), letting the ring sustain.
- `3.75s → 4.40s` — **2.5D Glass Pullback**: Optical exponential zoom + 4-frame axis stagger pulls smoothly to `1.35×` with glass bezel glint and dock parallax, settling cleanly to `0°` / `0 px/s` at `4.40s`.
- `4.40s → 6.00s` — **Beat 3 (Repluck proof)**: `0.30s` calm flat waveform (`4.40–4.70s`) leaps instantly on the `4.70s` confirmation pluck while the centered needle stays motionless; `PitchLock · 已对准 D3` snaps in at `5.20s`.

---

## 4. Zero-Blender Reproduction Commands

```powershell
$env:APF_DISABLE_BLENDER='1'
python scripts/film.py check         --track software
python examples/tuner/sources/generate_tuner_audio.py
node   scripts/software_camera.mjs   --plan examples/tuner/camera_plan.json --fps 60 --frames 360 --audit
python scripts/film.py build         --project examples/tuner/film.json --out build/tuner
python scripts/film.py build-overlay --project examples/tuner/film.json --out build/tuner
python scripts/film.py build-edit    --project examples/tuner/film.json --out build/tuner
python scripts/film.py qa            --project examples/tuner/film.json --out build/tuner --label delivery
```
