# Example Project Assets, Provenance & Sign-Off (`examples/fan`)

This example demonstrates **apple-product-film v3.0 (Modules ①–④)** on a desktop smart fan. All parameters inside `examples/fan/` are **product-specific** and should be replaced—not blindly copied—when onboarding a new product.

---

## 1. Repo-Bundled vs External Local-Machine Assets

| File | Location / Availability | Asset Kind | Provenance & Fidelity |
| --- | --- | --- | --- |
| `assets/snowtuft_fan_real.glb` | **Repo-bundled** | `real_asset` | Real CAD/mesh export of the desktop smart fan (`210 × 150 × 158 mm`), preserving all 7 original material slots (`ObsidianViolet`, `PearlSakura`, `LavenderMount`, `BrushedSteel`, `SapphireBlade`, `GlowingOLED`, `SakuraButton`). Real 3D-printed PLA parts stay honestly matte/satin (`metallic=0.0`); only the real Ø7 mm hollow-cup motor barrel (`BrushedSteel`) is metallic. Zero invented screws or geometry. |
| `assets/companion_phone_demo.glb` | **Repo-bundled** | `demo_asset` | **Explicitly a demo stand-in prop** rebuilt deterministically via `examples/fan/build_demo_asset.py` (`71.5 × 147.6 × 8.1 mm`, grounded at `Z = 0.0`). Used in `dual_studio` to validate dual-device contact shadows, occlusion, and inter-reflection; does not claim shipping handset specs. |
| `ui/assets/g1_24.1.png`, `g2_24.1.png`, `g3_24.1.png` | **Repo-bundled** | `real_asset` | Real captured `128×64` SSD1306 OLED firmware sprite strips (`24.1°C`, Gear 1 `15%`, Gear 2 `40%`, Gear 3 `80%`), stepped frame-deterministically by `ui/oled.html` (`window.__FILM_SET_FRAME__`). |
| `ui/assets/mobile_g1.jpg`, `mobile_g2_top.png`, `mobile_g3.jpg` | **Repo-bundled** | `real_asset` | Real captured mobile control interface rendered by `ui/phone.html`. |
| `copy.json`, `product_specs.json`, `overlays/*.html` | **Repo-bundled** | `real_asset` | Editable copy (`"一触疾风"`, `"三档风力"`), real firmware PWM duty table (`15% / 40% / 80%`, `PWM 占空比`), and pure-2D HTML/SVG transparent RGBA overlay templates. |
| `../../../../fan_ppt/apple_flagship_60s/3strikes_original.mp3` | **External local machine only (NOT committed to git)** | `external_bgm` | User's local project soundtrack (`3strikes_original.mp3`, offset `9.217s`). On any machine that does not have this local file, `scripts/mix_audio.py` emits an explicit `[ASSET DIAGNOSTIC]` instructing the user/agent to pass `--bgm <path/to/track.mp3>` or update `edit.audio.bgm.source_path`. |

---

## 2. Illustrative Kinematics Disclosure

- **Button Press (`macro_press`)**: Press starts `src f66`, bottoms out `-1.2 mm` at `src f78`, holds `f78..f83`, rebounds `f83..f97`.
- **OLED Refresh & Wireless Latency**: `macro_press` OLED updates `+2f` (`33.3 ms`, `src f80`) matching ~35 ms firmware debounce; `dual_studio` OLED & rotor respond `+4f` (`66.7 ms`, `src f50`) after phone tap (`src f46`).
- **Rotor Angular Speed**: `12 → 34 rad/s` (`macro_press`) and `12 → 46 rad/s` (`dual_studio`) are **illustrative** so individual blades stay readable and produce authentic Cycles `180°` shutter motion blur at 60 fps rather than strobing/aliasing.

---

## 3. Module ③ Human Listening Sign-Off Record (Fan-Specific Tail Fix)

- **Incident (v1)**: During Module ③ listening review, the `dual_airflow_g3` cue (`6.833–7.97s`) exposed `1.0–3.5 kHz` broadband hiss (`-76.0 dB`) over the fading BGM tail (`7.58–7.97s`).
- **Fan-Specific Fix (`377d555`)**: Sculpted `dual_airflow_g3` in `examples/fan` to warm low-mid aerodynamic spin-up (`< 960 Hz`, `1.5–4.5 kHz` cut `-79.4 dB`) fading cleanly ahead of BGM (`7.90s`), while keeping the video stream untouched (`-c:v copy`).
- **Human Sign-Off**: Approved by user real-time audition on `2026-12-01` (recorded in `<out>/audio/human_listening_signoff.json` bound to `edit_cache_key`).
- **Generalization Rule**: The global QA gate (`tail_airflow_vs_bgm_balance`) intentionally checks **only** the product-agnostic acoustic ratio of sustained tail Foley vs. fading BGM (`REVIEW` + audition WAV export)—it does **not** impose this fan's `< 960 Hz` bandwidth onto other products.

---

## 4. Rebuild Demo Phone Prop

```powershell
& "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe" --background --python examples\fan\build_demo_asset.py
```
