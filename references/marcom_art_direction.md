# Apple Marcom Art Direction & Production Principles (`v3.0`)

General creative & visual standards applicable to **any** physical hardware product film produced with `apple-product-film`. For pre-storyboard concept ideation ("one selling point, three approaches" including Action Relay across control and response ends), see [`creative_approaches.md`](./creative_approaches.md), and for the full 9-trajectory 3D shot catalog (`turntable_orbit`, `crane_pedestal`, `macro_slider_parallax`, `spiral_reveal`, `rack_focus_static`, `dolly_zoom_push`, etc.), see [`camera_trajectories.md`](./camera_trajectories.md). Product-specific values (e.g., product colors, angles, PWM tables) live strictly inside each project folder.

---

## 1. Visual Honesty & Studio Craft (Product-Agnostic)

| Dimension | Failure Pattern to Avoid | v3.0 Studio Standard |
| --- | --- | --- |
| **Materials** | Turning real plastic into fake anodized metal; inventing non-existent fasteners or ribs; flat plastic sheen. | Shade each real material honestly under `AgX`: matte/satin PLA stays `metallic=0.0` with subtle roughness variation; only real metal parts use metallic shaders. |
| **Optical & MoCo Motion** | Wide-angle geometric barrel distortion; linear constant-speed pans; mushy motion blur hiding chamfer tolerances. | Favor **85mm–100mm cine tele-macro focal lengths** to compress planes cleanly; pair **180° shutter** on lyrical slow MoCo drifts (`0.8%–1.5%`) with narrower **90°–135° shutter** on fast macro/mechanical arcs; elongate ease-out deceleration (~2× ease-in) and stagger focus/card settle by **4–6 frames**. |
| **Lighting & Sweep** | Whole frame brightening uniformly; specular hotspot washing out a keycap or display right during interaction; confusing higher animated light/pixel variance with better quality; harsh floor glare competing with the subject. | Use broad softboxes, curved seamless studio cycloramas (`backdrop_cyc`), and negative-fill absorbers (`negative_fill`) to carve bevel gradients cleanly. Verify light-matte materials (`R/G/B > 0.7`, e.g. pink/white caps) keep near-white clip (`RGB > 245`) near **0%** at cap center so color & chamfer form stay intact. |
| **Glass & Live UI** | Static painted screen textures; blown-out screen glare erasing digits; flat stickers pasted in post. | Capture live UI sequences via Headless Chrome (`sRGB`), mount behind real-thickness physical `IOR 1.5 / Coat 1.0` glass (`Is Shadow Ray → Transparent BSDF` bypass), preserving both glass reflections, legible readouts, and real GI spill onto adjacent bezels. |
| **Multi-Device Framing** | Compositing two devices separately in post; cropping a companion screen against frame edges; forcing cramped dual-screen side-by-sides during micro actions. | Establish shared room layout only when context demands it (`cycles_scene`); during control-to-effect proof, either shoot both inside one true Cycles scene (`10%` safe margins) or use **Action Relay** (`creative_approaches.md`)—shooting control end and response end at their best scales on matched eyelines and authentic firmware latency. |
| **Behind-Subject Typography** | Hard-edged chroma masks haloing around motion-blurred moving parts; headlines colliding with screen readouts. | Extract per-frame alpha mattes from **32-bit full-float Cryptomatte** so 180° shutter-blurred silhouettes sit cleanly in front of rising baseline-masked headlines. Always clear UI readouts and test long-copy wrapping. |
| **2D Bento Spec Cards** | Cluttered progress bars, status badges, duplicate labels, or fake counting numbers (`0% → 10% → 72%`) that imply nonexistent hardware states. | Strip to pure essentials: 1 title + 1 tabular hero readout + explicit unit + 1 true-proportion visual diagram + quiet/highlighted discrete mode cards. Roll **only real discrete values** inside a feathered vertical mask, and verify readability shrunk down to **390–480px phone width**. |
| **Narrative & Sound** | Cutting directly between contradictory hardware states; speeding up spec cards to hit runtime; generic loud clicks or exposed white-noise hiss when music fades out. | Separate contradictory live states with a native-speed (`1:1`) spec card. Anchor mechanical & capacitive Foley by source frame, differentiate materials by timbre, gently pre-duck BGM before hero tactile moments, and keep sustained airflow/ambience cleanly beneath the BGM tail fade-out. |

---

## 2. Verification & Human Review Checklist

Automated QA (`scripts/verify_master_mp4.py`) handles deterministic engineering checks. **Always visually and audibly verify these human-judgment criteria before locking a cut:**

1. **Silent Comprehension Test**: Watch hardware shots muted with no subtitles—can a first-time viewer immediately follow the press, screen response, and mechanical feedback?
2. **Phone-Width Glance Test (`390–480px`)**: Shrink every Bento/spec card to mobile width—does the active mode pop on the first glance and the core diagram explain what changed on the second glance?
3. **1:1 Occlusion Edge Crop**: Inspect a native 1:1 crop where a moving 3D silhouette overlaps typography to confirm zero haloing or stair-stepping.
4. **Real-Time Dual Listening (`Full Mix` + `Foley-only`)**: Listen at identical playback volume to verify tactile click alignment, natural BGM ducking recovery, distinct mechanical vs. capacitive textures, and a noise-free tail fade-out (recording sign-off in `audio/human_listening_signoff.json`).
