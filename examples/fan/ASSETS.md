# Example Project Assets & Spec Honesty (`examples/fan`)

This example demonstrates **apple-product-film v3.0 Module ①** using real hardware & UI assets where available, and clearly marked rebuildable demo assets where a companion prop is needed.

## Asset Provenance

| File | Asset Kind | Provenance & Fidelity |
| --- | --- | --- |
| `assets/snowtuft_fan_real.glb` | `real_asset` | Real CAD/mesh export of the desktop smart fan (`210 × 150 × 158 mm`), retaining its original 7 material slots (`ObsidianViolet`, `PearlSakura`, `LavenderMount`, `BrushedSteel`, `SapphireBlade`, `GlowingOLED`, `SakuraButton`). Real 3D-printed PLA plastic parts are shaded honestly as matte/satin PLA (`metallic=0.0`); only the real Ø7 mm hollow-cup motor barrel (`BrushedSteel`) is metallic. Zero invented screws or geometry. |
| `assets/companion_phone_demo.glb` | `demo_asset` | **Explicitly a demo stand-in prop** generated deterministically by `examples/fan/build_demo_asset.py` (`71.5 × 147.6 × 8.1 mm`, resting cleanly at `Z = 0.0`). Used in `dual_studio` solely to verify dual-device same-studio contact shadows, occlusion, and inter-reflection. Do not mistake its dimensions or chassis styling for a specific shipping handset specification. |
| `ui/assets/g1_24.1.png`, `ui/assets/g2_24.1.png` | `real_asset` | Real captured 128×64 SSD1306 OLED firmware sprite strips (`24.1°C`, Gear 1 `15%` and Gear 2 `40%`), rendered frame-deterministically by `ui/oled.html` via Headless Chrome (`window.__FILM_SET_FRAME__`). |
| `ui/assets/mobile_g2_top.png` | `real_asset` | Real captured web control interface rendered by `ui/phone.html` via Headless Chrome. |

## Illustrative Kinematics Disclosure

- **Button Press Timing (`macro_press`)**: Starts at `local_frame=66`, reaches full `-1.2 mm` bottom-out at `local_frame=78`, holds `78..83`, rebounds `83..97`.
- **OLED Refresh Latency**: Switches from Gear 1 (`15%`) to Gear 2 (`40%`) at `local_frame=80` (`+2` frames / `33.3 ms` after bottom-out, representing typical 35 ms firmware debounce + I²C OLED refresh).
- **Rotor Angular Velocity**: Accelerates from `12 rad/s` to `34 rad/s` starting at `local_frame=80` over 22 frames. This angular speed is **illustrative** so individual blades remain clearly readable and exhibit authentic Cycles 180° shutter motion blur at 60 fps (actual real-world no-load RPM of a 716 hollow-cup motor is much higher and would strobe/alias at 60 fps without lower-speed visualization).

## Rebuild Demo Asset

```powershell
& "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe" --background --python examples\fan\build_demo_asset.py
```
