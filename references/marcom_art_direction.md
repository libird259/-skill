# Apple Marcom Art Direction & Anti-Cheapness Guide

Distilled from Apple Keynote product films (*iPhone Pro*, *WWDC Meet Liquid Glass*, *Animate with Springs*) and post-mortem audits of common procedural video mistakes.

---

## 1. The Six Deadly Sins of "Cheap AI / Student CG" Videos (Never Do These)

| Dimension | Cheap Failure Pattern | Apple Marcom Standard |
|---|---|---|
| **1. Material & Lighting** | Global bloom/glow halos around everything; same blue-purple rim light on plastic, metal, and glass; blown-out white hotspot erasing button edges. | Zero global bloom. Distinguish materials under the **same** neutral studio softbox solely by roughness & IOR (`anodized metal: metalness 0.89–0.92, roughness 0.32–0.36` + micro-grain vs `smoked glass: metalness 0.15, roughness 0.18, coat 0.35`). |
| **2. Composition & DoF** | Every shot repeats "left text + right boxed card"; macro shot shows fan base, vents, OLED, and 3 subtitles fighting for attention. | **One shot = one focal subject.** Alternate full-bleed kinetic punch cards, tight macro hardware cuts (`60–85 mm`, `f/5.6` optical DoF), and full-height frameless/3D UI focus. |
| **3. 3D CAD Fidelity** | Raw faceted STL triangles, razor-sharp 90° CG edges that catch zero specular highlight, hollow vent holes showing bright studio background inside. | Weld split vertices (`1e-5`), `36°` sharp threshold, `BEVEL (3 segs, harden_normals)` + `WEIGHTED_NORMAL`, dark matte light-trap block inside enclosure, modeled M2 hex-socket screws & rubber gaskets. |
| **4. UI Presentation** | Floating HUD badges bursting outside phone bezels; tiny tilted dashboard unreadable from 10 meters away; glass blur smeared over data charts. | Keep all UI **strictly inside physical device screen bounds** at native Retina aspect ratio (`780×1688`). Push camera in (`FOV 28–30°`) when reading controls/curves. Reserve Liquid Glass refraction for navigation/pills/cards while keeping curves & numbers high-contrast. |
| **5. Typography & Copy** | ALL-CAPS English eyebrow + giant bold title + 2-line paragraph + floating stat pills (`80 MHz / 0 ms / 128×64`) all on screen simultaneously. | **Maximum 2 text elements on screen**: one short declarative headline (`4–8` Chinese chars, e.g., `按一下，换一档。`) + one factual subline (`35 ms 消抖`). Use tight negative tracking (`-0.03em`) and tabular numerals (`tabular-nums`). |
| **6. Color & Studio Mood** | Neon cyan wind lines + purple rim lights + pink glow + mirror floor reflections looking like an esports lobby; red used for decoration. | **Dual-Studio Discipline**: **Dark Graphite Studio (`#060709`)** for sculptural metal/OLED reveals; **Pearl-White Studio (`#efefed`)** for crisp UI & multi-device clarity. Reserve crimson red **exclusively** for genuine alarm/warning states. |

---

## 2. Camera Choreography Archetypes

Use purposeful camera and device choreography synced to musical phrases:

1. **Raking Engraving Glide (Dark Studio, `60–65 mm`)**: Low raking strip light sweeps across debossed logos/vents while camera glides laterally with shallow DoF. Let craftsmanship speak before showing any feature bullets.
2. **Kinetic Weight Punch Card (`1.0–1.5s`)**: Full-frame `#efefed` or `#0b0c0e` solid card with a single metric or promise (`75 KB`, `免 App。`) scaling `1.000 → 1.028` smoothly on a major bass or vocal transient.
3. **Back-to-Front Titanium Rail Whip-Spin**: Start on the matte back glass & multi-ring sapphire camera island → rotate past the side button rail as a vertical light card rolls across the chamfered titanium edge → decelerate smoothly onto the live front display.
4. **360° Orbital Wake Turn + Push-In**: Spin `2π` radians (`1.4–1.5s`) with subtle `sin(π·p)` dolly push-in, landing squarely on an interactive UI morph (e.g., sleep orb FLIP-expanding into active dashboard).
5. **Physical Cause → Digital Effect Continuity**: Show physical button press & release (`key` → `key_down` → `key`) updating hardware OLED first, then cut/pan to the mobile Dynamic Island receiving the polled state update. Never claim instant `0 ms` magic when polling is `1 s`.
6. **Z-Axis 3-Phone Fanning Array**: From a centered hero phone, fan left and right phones outward (`±1.14` units X, `-0.45` Z, counter-rotating from `±160°` to `±22°` yaw) showing three complementary states of the same app (Sleep / Active Control / Timer & Settings).
7. **Tri-Device Orbital Family Resolve (White Studio → Dark Endcard)**: Arc smoothly across Desktop Display + Phone + Physical Hardware showing identical live telemetry (`24.1 °C · 40%`), then match-cut to a quiet Dark Studio hero shot and **freeze the last 90 frames (`1.50s`)** so the presenter can speak naturally.

---

## 3. Studio Lighting Recipes

### Blender Cycles Hardware Rig (Normalized ~2.0 Unit Product Width)
- **Color Management**: `AgX` view transform + `AgX - Medium High Contrast` look. Exposure `-1.05` (full body) to `-1.65` (close macro, preventing screw/cap blowout).
- **Key Diffusion Silk**: Area Rectangle `3.5 × 2.1`, left-front-high `(-2.75, -1.2, 3.7)`, warm-neutral `(1.0, 0.965, 0.935)`, `255–365 W`.
- **Right Edge Rim Strip**: Tall narrow Area `0.44 × 3.90` at `(2.15, 1.35, 1.5)`, cool-steel `(0.84, 0.91, 1.0)`, `290 W`.
- **Overhead Specular Ribbon**: Wide thin Area `3.8 × 0.48` at `(0.25, 2.65, 2.42)`, `115–265 W` to draw a crisp horizon line along top chamfers.
- **Low Frontal Book Fill**: Area `2.5 × 0.78` at `(-1.15, -3.0, 0.62)`, `95 W` so front-panel engravings remain readable without washing out shadows.

### Three.js PMREM Reflection Studio (For Titanium & Glass Devices)
- Build an offscreen `THREE.Scene` with 5 gradient-feathered `MeshBasicMaterial` softbox cards (never harsh point lights, which create tiny pinprick dots on metal rails) and bake via `PMREMGenerator.fromScene(studio, 0.038)`.
- Pair `scene.environmentIntensity = 0.72` (dark studio) / `0.83` (white studio) with 4 `RectAreaLight` strips (`RectAreaLightUniformsLib.init()`).
