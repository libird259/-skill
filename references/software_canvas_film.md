# Pure-Software Product Film & Motion Direction Guide (Zero-Blender Track)

> **版本语境说明 / Version note**：本文写作于 v3.5.0 时点，方法论仍适用；最新字段契约与门禁以 [`../SKILL.md`](../SKILL.md) 与 [`../CHANGELOG.md`](../CHANGELOG.md) 为准。

Use this guide when `track = software` (desktop apps, audio/video editors, code/design tools, SaaS web apps) or when directing the UI layer of a `hybrid` film. Never launch Blender or force an obsidian hardware studio / phone-bezel wrapper onto a native desktop or web software tool.

---

## 1. Signature Visual Object & 4-Keyframe Phone-Width Gate (Before Full Render)

Start pre-production with evidence & three genuinely distinct creative options ([`creative_approaches.md`](./creative_approaches.md)):
- **"Who is this film for? What problem did they previously run into? Which exact moment lets them see or hear the difference for themselves?"** *(这条片给谁看？他原来遇到了什么麻烦？哪一刻能让他亲自看见或听见产品带来的差别？)*
- Before locking K1–K4, propose **3 substantively different approaches** around the same feature/facts (differing in opening perspective, reveal order, or proof mechanism—e.g. *result first*, *action relay*, *sound first*, *same-scene return*) and record the chosen option + trade-offs in `creative_brief.json` (`creative_brief_path` in `film.json`).
- Never hardcode fixed shot counts, fixed total durations, or mandatory live-action scenes. Let creative decisions grow from the product and its proof.

A great software film never looks like **"four zoom levels of the same application screenshot."** Before building a full master:

1. **Pick One Signature Visual Object** unique to the product (e.g., WaveTrim's waveform-and-silence space; a design tool's live vector/layout frame; a 3D editor's mesh-to-shaded seam).
2. **Design 4 Distinct Keyframes** with genuinely different shot scale, light/dark weight, and focal center:
   - **K1 — First Sight (`第一次看见它`)**: Immerse the viewer in the signature visual object (e.g., dark macro lateral travel through an audible silence) without giving away the full app chrome on Frame 1.
   - **K2 — Understand It (`理解它`)**: Pull back or reframe into the real, authentic workspace—**reserve the fixed full-workspace shot for the single beat where proving software authenticity matters most**.
   - **K3 — See It Change (`看见它发生变化`)**: Lock the critical boundary (`locked_closeup`, `0 px/s`) and let the single hero UI object complete the decisive edit cleanly.
   - **K4 — Remember the Brand (`记住产品名`)**: Transition naturally from the signature visual object into a clean brand lockup where product name and one-line promise dominate, with metrics kept secondary.
3. **Run the 390px Silhouette Gate**: Place K1–K4 side-by-side at `390px` phone width. **If they still look like four crop/zoom levels of the same screenshot, stop and redesign shot scale, contrast, and transitions** (export a low-cost dynamic animatic first) before committing to a full master.
4. **Derive Duration from Comprehension & Firsthand Proof**: Never clamp a film to an arbitrary template runtime. Let duration follow what the viewer must see clearly and experience firsthand (e.g., waiting through a full pause and hearing the full tightened sentence at `1:1` speed with tail decay).
5. **One Motion Hero per Beat & Explicit Attention Handoff**: Every beat designates **one clear hero** (`camera` revealing form/context, `cursor` leading input, `ui_object` performing the edit, `playhead` + audio proving the outcome, or `waveform_emblem` condensing into the brand). Reviewers must be able to point to the exact moment attention hands off and verify zero confusion.
6. **Speed-Graph Camera Contract (`motion_contract`)**: Every moving segment in `camera_plan.json` declares `follow_target`, `why_start_now`, `peak_speed_at_sec`, and `settle_before_read_sec`. Use optical/Apple physics profiles (`apple_keynote_settle`, `apple_smooth`, `apple_snappy`, `apple_spring`, `fluid_drift_chase_brake`, `fast_open_long_settle`) and staggered `pan_window`/`zoom_window` when needed—while keeping audio, playhead, data, and UI feedback strictly on the product's own `1:1` clock. Exact angles, timings, and transitions always come from the product and shot intent.

### Apple Motion Parameters & 2.5D Depth Craft (`software_camera.mjs`)
- **Optical Exponential Scale (`scale_mode: "exponential"`, default)**: Camera zooms interpolate geometrically (`s0 * (s1 / s0)^p` or in `log(scale)` spline space) instead of linear percentage interpolation so macro push-ins and pullbacks maintain constant perceived optical speed.
- **WWDC18/WWDC23 Physics Springs**: Use critically damped zero-overshoot springs (`apple_smooth`, `apple_keynote_settle` — torque ease-in + >82% deceleration tail equivalent to 80–90% Speed Graph Influence) for camera moves and precision docks; reserve gentle underdamped bounce (`apple_snappy` / `damping_ratio ~ 0.80–0.88`, `0.28–0.43s`) for tactile UI cards and badges.
- **Axis Staggering (`65–100 ms` or proportional `stagger_ratio`)**: Offset `zoom_window` to settle ~4–6 frames before `pan_window`, OR set `stagger_ratio` (e.g. `0.08` = 8% of segment duration, clamped `0–0.25`) so short and long moves scale stagger proportionally and axes never terminate mechanically on the same frame.
- **Opt-In 2.5D Parallax & Specular Glint (`evaluateCameraParallax`)**: Web capture scripts can inject per-frame `--apf-px`, `--apf-py`, and `--apf-sweep` (3%–8% subtle foreground/background layer shift + 3%–6% glassy sheen during motion, automatically decaying to `0 px` at rest). Precision reading/alignment holds (`locked_closeup`) MUST remain `0 px/s`; pure brand/showcase holds may opt into gentle `ambient_drift` (`0.8%–1.5%`).

---

## 2. Visual Identity & 4-Layer Independent Choreography

Break every software canvas scene into **four independently controllable motion layers** (inspired by Mass FX's Adobe Frame.io breakdown and Screen Studio's separate blur/zoom controls) instead of animating everything together on one curve:

1. **Camera Track (`camera_plan.json` -> `scripts/software_camera.mjs`)**: Frames macro context, pushes toward the action, locks steady during precision work, and pulls back to reveal macro outcome.
2. **Cursor / Gesture Layer**: Approaches cleanly, couples `1:1` to direct drags without rubber-band lag, and never yanks the camera away to a distant toolbar when the viewer's eyes belong on the canvas result.
3. **UI Object Layer (`ui_choreography.json`)**: Separate left/right waveforms, panels, cards, or thumbnails so **only one hero object carries the primary motion** at the decisive beat while an anchor landmark stays motionless.
4. **Status & Copy Callouts (`foreground_overlay` / `copy.json`)**: Confirm outcomes *after* the UI object lands; keep text layers decoupled from the clean plate for post-delivery Workbench / JianYing editing.

---

## 2. Eight Software Camera Modes & When to Use Each

Every software camera segment in `camera_plan.json` MUST declare one of these eight modes in `scripts/software_camera.mjs` and answer the **Three Continuous-Shot Questions** (`start_focus`, `motion_reveals`, `end_focus`). Full trajectory catalog & copy-paste snippets live in [`camera_trajectories.md`](./camera_trajectories.md).

| Mode | When to Use | Non-Negotiable Guardrail |
| --- | --- | --- |
| **`push_in_target`** *(推近目标)* | Transitioning from full workspace overview into an active operation area so the trigger and upcoming result share the same frame. | **Arrive and settle (`0 px/s`) BEFORE precision input finishes**; leave readable hold time at arrival. |
| **`follow_subject`** *(沿对象跟拍)* | A card, thumbnail, file, or waveform moves across distant containers/regions. | Keep **at least one fixed boundary or time ruler** visible so the viewer judges real travel distance. |
| **`control_to_result`** *(操作端移向结果端)* | Left sidebar/control changes a setting while right canvas renders the result, or pulling out after a local edit to show global change. | Pan/recompose inside the **same continuous canvas** so the previous focus hands off to the next—never jump-reset camera position. |
| **`locked_closeup`** *(固定近景看变化)* | Fine deletion, ripple splice, snapping, sorting, or layout reflow (e.g., WaveTrim's `7.30–11.78s` splice window). | **Lock critical boundary (`0 px/s`)** so the UI object itself owns 100% of the motion. *If a moving camera makes the target harder to track, always choose `locked_closeup`.* |
| **`light_perspective`** *(轻透视展示空间)* | Multi-window stacks, layered cards, or spatial hierarchy where front/back depth must read. | **Return strictly to `0°` orthographic clarity** before reading small text, dragging handles, or comparing numbers. |
| **`rack_focus_shift`** *(景深焦点转移)* | Shifting `focusPlane` blur depth smoothly between foreground overlay/dial and background timeline/waveform. | Static `from === to` camera racks stay hold-exempt; moving racks require `motion_contract`. |
| **`match_cut_hop`** *(匹配跳切接力)* | Bridging distant regions/panels in `< 0.55s` along matched entry/exit velocity vectors. | Pair with `whip_pan` + `whip_snap` and finish onto a crisp readable hold (`0 px/s`). |
| **`reveal_pullback`** *(全景揭晓回拉)* | Pulling or spiraling out from macro readout to reveal full workspace change or brand bar. | Use `scale_mode: "exponential"` + `spiral_pull` / `fast_open_long_settle` to avoid end-lag. |

- **Flat UI vs. 3D Hardware Rule**: For flat software UI, capture the real running app at high DPI (`capture_dpr: 2.0`, `3840×2160` internal Retina store) and reframe cleanly with `software_camera.mjs`. Only launch Blender Cycles (`cycles_scene`) when physical 3D parallax, chamfer specular sweeps, or real depth occlusion are required.

---

## 3. Solving "Keyframe Braking" and "Everything Moving at Once"

1. **Decouple Spatial Path from Speed Curve**:
   - Paths (8): `linear`, `arc`, `catmull_rom`, `s_curve`, `orbit_2d`, `l_dogleg`, `spiral_pull`, and `whip_pan` (see [`camera_trajectories.md`](./camera_trajectories.md)).
   - Speeds: `apple_smooth`, `apple_keynote_settle`, `apple_snappy`, `apple_spring`, `asym_cruise`, `precision_dock`, `whip_snap`, `cinematic_breath`, `fast_open_long_settle`, `fluid_drift_chase_brake`, `linear`, `hold`.
   - Run `node scripts/software_camera.mjs --plan <camera_plan.json> --audit` to verify **zero unintended brake-to-zero junctions** (`braking_junctions: []`) across chained waypoints—only brake to zero when the viewer needs to read or land.
2. **Object-Appropriate Physics**:
   - **Playhead**: Strict `1.0×` linear audio clock.
   - **Drag handle**: Direct `1:1` input tracking (no artificial spring lag).
   - **Precision splice / snap / numeric lock**: `precision_dock` with **zero bounce/overshoot**; reserve spring/overshoot strictly for playful feedback where rebound carries meaning.
3. **Staggered Temporal Choreography (Never Collide 3 Changes on 1 Frame)**:
   - Follow: **Target Recognition (fixed landmark visible) -> Input -> Solo Hero Object Motion -> Post-Dock Confirmation Badge**.
   - Never teleport a playhead, dismiss a label, and launch a waveform slide on the exact same frame. If real software resets the playhead on delete, anchor it cleanly before the transition or fade out the active playhead smoothly before entering the final lockup (avoiding exit-before-audio-end or backward jump teleports). Also ensure camera pullback begins comfortably *before* a playhead reaches the viewport border during live playback.
4. **Spatial Continuity Across Cuts**:
   - When cutting into a close-up mid-action, preserve the subject's screen neighborhood, travel direction, or recognizable adjacent landmark. Reserve clean hard cuts for transitions after an action is complete.
5. **Separate Motion Blur Budgets (`motion_blur` in `camera_plan.json`)**:
   - Tune `camera_max_px`, `cursor_max_px`, and `ui_object_max_px` independently with speed deadzones.
   - Keep `suppress_on_readable: true` and clamp `ui_object_blur` to `0.0 px` during the final ~28% of landing so small text, waveform teeth, and selection edges are razor-sharp when judged. **Never raise blur to mask frame jumps.**

---

## 4. Empirical A/B Lesson (WaveTrim 6.5s Controlled Test)

When deciding whether camera movement helps a software operation, render two controlled 6-second samples (`same size`, `same original audio`, `same 1.0× speed`):
- **A (`locked_closeup`)**: Isolates UI choreography alone.
- **B (`push_in_target` -> `locked_closeup` -> `control_to_result`)**: Isolates what camera framing adds.

Ask one silent first-watch question: **Can your eyes stay locked on the moving hero (e.g., the right waveform's first cluster) from departure -> travel -> final dock?**
- On WaveTrim, **A proved** that `0 px/s` camera stillness across the splice (`7.30–11.78s`) is what makes tracking effortless.
- **B won** because it preserved 100% of A's locked close-up across the entire cut and seam crossing, while adding macro context *before* (wide view of both phrases pushing in and settling before drag ends) and *after* (smooth pullback after the playhead crosses `1.55s` to reveal `4.75s -> 3.04s` shortening).
- **Rule**: Only ship directed camera movement when it preserves locked stillness during the fine edit; whenever camera motion competes with tracking clarity, pick `locked_closeup`.

---

## 5. Pure-Software Unified CLI Workflow (`scripts/film.py`, Zero Blender)

```powershell
$env:APF_DISABLE_BLENDER='1'
python scripts/film.py check --track software
node   scripts/software_camera.mjs --plan examples/wavetrim/camera_plan_24s_B_fluid.json --fps 60 --frames 1440 --audit
python scripts/film.py build         --project examples/wavetrim/film.json --out build/wavetrim
python scripts/film.py build-overlay --project examples/wavetrim/film.json --out build/wavetrim
python scripts/film.py build-edit    --project examples/wavetrim/film.json --out build/wavetrim
python scripts/film.py qa            --project examples/wavetrim/film.json --out build/wavetrim --label delivery
python scripts/film.py export-workbench --project examples/wavetrim/film.json --out build/wavetrim --export-out build/wavetrim/workbench_project
python scripts/film.py export-jianying  --project examples/wavetrim/film.json --out build/wavetrim --export-out build/wavetrim/jianying_draft --draft-name WaveTrim_24s_60fps
```

Confirm two intuitive acceptance questions directly on the finished 1080p60 MP4 (and at `390px` mobile width):
- **Muted**: Can a viewer immediately tell *what* moved, where it started, how it docked, and where it stopped?
- **With sound**: Can a viewer hear genuine improvement across the seam at exact `0.0 dB` matched gain?

---

## 6. Zero-Cut Phone-to-Software Transitions & Production Engineering Lessons (`v3.5.0`)

Validated during 60s hybrid flagship production (`landscape 1920×1080` 60fps BT.709):

1. **Continuous Luminous Perimeter Trace + Seamless Bridge Hops (`sampleRoundedRectPerimeter`, `evaluateOrbBridgePoint`)**:
   - Instead of popping sudden outlines around UI blocks inside a phone mockup, sample each card's exact clockwise arc-length perimeter (4 straight edges + 4 circular corner arcs) to draw a glowing comet head and energized rim trail sequentially across target cards, linked across vertical card gaps by smooth quadratic-Bezier bridge hops.
2. **One-Way Staggered Peel-Out Decoupled from `cam.layerExplode` (`evaluateStaggeredPeelOut`)**:
   - Never drive card peel-out interpolation (`onPhone -> floating`) directly from `cam.layerExplode`: if a downstream camera segment (`return_flat_hold`) resets `layer_explode` back to `0.0`, coupled cards will snap back inside the phone! Keep peel-out monotonic via `evaluateStaggeredPeelOut` while reserving `cam.layerExplode` strictly for Z-axis parallax and subtle tilt.
   - Maintain `>= 35px` vertical clearance between floating Z-layers even at peak `layerExplode = 1.0`, and align scrolled vs. full-screen UI sources (`dy` scroll-offset top strip composited cleanly with live bottom crop).
3. **Cross-Cut Ambient Specular Lock (`continuityAnchor`) + `cut_continuity_checks`**:
   - Even when phone geometry and camera state match across a cut boundary, resetting local `sweepProgress` / `lightSweepNorm` between `shot A` (near `1.0`) and `shot B` (near `0.0`) creates an obvious background spotlight jump (`MAD ~ 12.5`).
   - Pass `{ continuityAnchor: { target: 0.5, blend01 } }` to `evaluateCameraParallax` so both the stage radial glow and glass catchlight settle cleanly onto `0.5` across the cut (`MAD < 3.0`), and verify quantitatively with `qa_declarations.cut_continuity_checks` (`cut_continuity_audit`).
4. **Pipeline Hygiene & Fail-Fast Guards**:
   - Keep `portal_manifest.json` `source_frame_map` authoritative when computing which local frame corresponds to the final visible frame before an edit cut.
   - Never share a single `--out` build directory concurrently between prep sub-projects and the main `film.json` (`film.py` auto-guards mismatched `edit-plan.json`).
   - Fail fast on Headless Chrome `Runtime.evaluate` `exceptionDetails` during `web_capture` and check `copy.json` overlay keys at `plan` time (`copy_key_missing`).
