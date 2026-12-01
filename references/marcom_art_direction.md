# Apple Marcom Art Direction & Case-Law Aesthetic Checklist (v2.0)

Combines Apple Keynote studio craft (*iPhone Pro*, *WWDC Meet Liquid Glass*, *Animate with Springs*) with battle-tested case-law rhythm & legibility rules (`R1–R4`, `Q1–Q11`) absorbed from `video-shotcraft`.

---

## 1. The Six Deadly Sins of "Cheap AI / Student CG" Videos

| Dimension | Cheap Failure Pattern | Apple Marcom Standard |
|---|---|---|
| **1. Material & Lighting** | Global bloom/glow halos; identical neon rim light on plastic, metal, and glass; blown-out white hotspot erasing button edges. | Zero global bloom. Distinguish materials under the **same** neutral softbox solely by roughness & IOR (`anodized metal: metalness 0.89–0.92, roughness 0.32–0.36` + micro-grain vs `smoked glass: metalness 0.15, roughness 0.18, coat 0.35`). |
| **2. Composition & DoF** | Repeating "left text + right boxed card"; macro shot fighting across 4 subjects at once. | **One shot = one focal subject.** Alternate full-bleed kinetic punch cards, tight macro hardware cuts (`60–85 mm`, `f/5.6`), and full-height frameless/3D UI focus. |
| **3. 3D CAD Fidelity** | Faceted STL triangles, razor-sharp 90° edges catching zero specular, hollow vents exposing bright background. | Weld split vertices (`1e-5`), `36°` sharp threshold, `BEVEL (3 segs, harden_normals)` + `WEIGHTED_NORMAL`, dark matte light-trap core, modeled M2 hex-socket screws & gaskets. |
| **4. UI Presentation** | Floating HUD badges escaping phone bezels; tiny tilted dashboard unreadable at 10 m; blurred charts. | Keep all UI **strictly inside physical screen bounds** at native `2×` Retina (`780×1688`). Push camera in (`FOV 28–30°`) for curves/controls. |
| **5. Typography & Copy** | Eyebrow + giant title + 2-line paragraph + floating stat pills all competing at once. | **Max 2 text elements on screen**: 1 crisp headline (`>= 56 px`, recommended `60–68 px`) + 1 factual subline (`>= 32 px`). Negative tracking (`-0.03em`) + `tabular-nums`. |
| **6. Color & Studio Mood** | Neon wind lines + purple rims + esports floor mirror; red used decoratively. | **Dual-Studio Discipline**: **Dark Graphite (`#060709`)** for sculptural hardware/OLED; **Pearl-White (`#efefed`)** for effortless UI clarity. Reserve crimson **exclusively** for real warning states. |

---

## 2. Case-Law Rhythm, Readability & Sound Rules (Absorbed from `video-shotcraft`)

Evaluate every film against these numbered checks during self-check & blind subagent review:

- **R1 (Hold Budget)**: Every brand wordmark, title punch card, or information-bearing settle MUST hold motionless **`>= 1.0s`** before cutting; final endcard freezes **`>= 1.5s`** (`90` frames) for presenter handoff.
- **R2 (Acceleration Over Linear Speed)**: Never use linear constant-speed slides. Use Apple critically-damped springs or quintic curves; multi-element reveals accelerate via physical metaphor and settle **`>= 0.5s`**.
- **R3 (Err on Slower Pacing)**: Opening hero arc **`>= 3.0s`**; real UI interactions run at human-comprehensible speed so viewers can follow every tap and state change.
- **R4 (Beat Sync Timing ≠ Camera Jitter)**: Full-screen camera slams / flash cuts are capped at **`<= 3` per film** (spaced `>= 16` beats apart). All other beat hits animate element-level motion only—never pump the whole camera on every kick drum.
- **Q2 (Downsample, Never Upscale 3D Text)**: Capture UI textures at `2×–4×` final on-screen size and downsample in WebGL2 (`anisotropy = max`, mipmaps enabled). Never upscale a blurry 1× screenshot.
- **Q3 (Zero Unmotivated Camera Shake)**: Disable handheld jitter on clean product/UI shots.
- **Q4 (Clipped Single-Subject Specular)**: Specular sheen sweeps must stay clipped strictly inside the element's rounded boundary (`border-radius` / SDF mask) and occur at most once per hero moment—never broadcast sparkle glints across every card.
- **Q11 (480px Mobile Legibility Floor)**: Verify on a `480px`-wide thumbnail that every intended caption is effortlessly readable (**headline `>= 56 px`**, **subline/URL `>= 32 px`** in 1080p final pixels).
- **S1 (Acoustic Peak-Frame Pinning)**: Align tactile clicks, air whooshes, and alert chimes by subtracting each sound file's measured acoustic peak offset (`start_frame = target_beat_frame - round(peak_sec * 60)`), then pass the mix through `alimiter=limit=0.95` to prevent PA speaker clipping.

---

## 3. Studio Lighting Recipes

### Blender Cycles Hardware Rig (Normalized ~2.0 Unit Product Width)
- **Color Management**: `AgX` + `AgX - Medium High Contrast`, exposure `-1.05` (hero) to `-1.65` (macro).
- **Key Diffusion Silk**: Area `3.5 × 2.1` at `(-2.75, -1.2, 3.7)`, warm-neutral `(1.0, 0.965, 0.935)`, `255–365 W`.
- **Right Edge Rim Strip**: Tall narrow Area `0.44 × 3.90` at `(2.15, 1.35, 1.5)`, cool-steel `(0.84, 0.91, 1.0)`, `290 W`.
- **Overhead Specular Ribbon**: Wide thin Area `3.8 × 0.48` at `(0.25, 2.65, 2.42)`, `115–265 W`.
- **Low Frontal Book Fill**: Area `2.5 × 0.78` at `(-1.15, -3.0, 0.62)`, `95 W` so front engravings catch crisp depth.
