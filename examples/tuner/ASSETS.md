# PitchLock Guitar Tuner Example — Creative Selection, Asset Provenance & Reproduction (`examples/tuner`)

## 1. Runtime & Asset Provenance Disclosure

| Component | Path | Classification | Details |
|---|---|---|---|
| **Interactive Web App UI** | `app/index.html`, `app/style.css`, `app/server.mjs` | **`web_capture` (real locally runnable app)** | Chromatic arc guitar tuner runnable locally (`node app/server.mjs` at `http://127.0.0.1:4174`), captured at deterministic `60.000fps` virtual clock @ `2.0×` DPR (`1920×1080` supersampled output, **ZERO Blender**). |
| **Acoustic D3 Guitar Audio** | `sources/tuner_demo_6s.wav` (`sources/generate_tuner_audio.py`) | **`synthesized_audio` (MIT original code)** | Deterministic 48 kHz 16-bit stereo Karplus-Strong plucked D3 guitar synthesis: Pluck 1 `-36.0¢` (`143.81 Hz`, `0.15s`), glide `-36¢ → 0.0¢` (`1.85–3.35s`), and RMS-matched confirmation Pluck 3 (`146.83 Hz`, `4.70s`). |
| **Pitch Tracking Input** | `sources/tuner_pitch_track.json` | **`simulated_input`** | 360 frame-indexed samples simulating authentic `~33.3 ms` (`2 frames`) DSP detection latency behind the acoustic string audio. |
| **Editable Brand Overlay** | `overlays/tuner_badge.html` + `copy.json` | **`foreground_overlay`** | Decoupled 32-bit RGBA bottom-right badge (`PitchLock · ±0.1¢ 实时锁准`) so `clean_plate.mp4` remains title-free for post-delivery editing. |

---

## 2. One Selling Point, Three Approaches (`creative_brief.json`)

- **Core Selling Point**: `±0.1¢` real-time chromatic arc needle + strobe lock making *"flat vs. locked in-tune"* unmistakable by ear and eye.
- **Selected Approach (`opt_a_sound_first` — Sound First + Macro Lock)**:
  - Lead with the `-36¢` flat D3 pluck at `0.15s` over a tight `2.10×` dial macro (hiding chrome initially) so ears notice the flatness immediately -> steady macro needle glides cleanly into the emerald `±2¢` lock (`3.38s`) -> smooth pullback (`3.80–4.65s`) reveals the full 6-string instrument for the clean confirmation pluck (`4.70s`).
- **Rejected Trade-Offs**:
  - `opt_b_action_relay` (*Tuning Peg Input → Dial Center Relay*): Sacrifices real hardware authenticity here since no live camera footage of a guitar headstock peg exists.
  - `opt_c_same_scene_return` (*Static 1.00× Full UI Comparison*): Sacrifices shot scale contrast and `390px` mobile-width needle readability.

---

## 3. Attention Handoff Map (`1.0×` Real Speed)

- `0.15s` — **Ear leads**: Audibly flat `-36.0¢` D3 pluck sounds while `2.10×` macro shows only the dark arc dial and amber left-deflected needle.
- `1.88s → 3.38s` — **Eye locks on needle**: Camera stays `0 px/s`; cyan needle tip beacon travels smoothly rightward and snaps into emerald `LOCKED · ±0.1¢` at `0.0¢ / 146.83 Hz`.
- `3.80s → 4.65s` — **Context reveal**: `fast_open_long_settle` pullback anchors the emerald center while revealing the 6-string bar (`D3` lit emerald), waveform strip, and header.
- `4.70s → 6.00s` — **Matched-gain confirmation**: Fresh `146.83 Hz` D3 pluck confirms clean tuning while `PitchLock · ±0.1¢ 实时锁准` enters unobtrusively bottom-right.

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
