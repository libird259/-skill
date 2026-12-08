# Camera Trajectory & Motion Shot Book (`v3.5.0`)

One optical & physical vocabulary shared across **2D/2.5D Software (`scripts/software_camera.mjs`)** and **3D Cycles Hardware/Hybrid (`scripts/blender/animation.py`)**, plus hybrid linkage utilities (`portal_bridge.py`, `transient_snap.py`, and `spatial_weave`) targeting **16:9 landscape (`1920×1080` 60fps BT.709)** product films. Keep every spatial path cleanly decoupled from its temporal speed curve (`hold`, `asym_cruise`, `apple_keynote_settle`, `whip_snap`, `pendulum`, etc.), and keep product/UI telemetry strictly on its real `1:1` clock.

---

## Part 1 — Software & 2.5D Canvas Library (`scripts/software_camera.mjs`)

### 1.1 Nine Spatial Path Geometries (`PATH_TYPES`)

| `path_type` | Geometry | Key Config Fields | Best Used When |
| --- | --- | --- | --- |
| **`linear`** | Straight chord lerp `(a.cx, a.cy) -> (b.cx, b.cy)` | `from`, `to` | Direct push-in (`push_in_target`), ruler-aligned slider follow |
| **`arc`** | Quadratic Bezier shallow arc through midpoint + offset | `arc_offset: [dx, dy]` | Gentle bypass around a center toolbar or bezel divider |
| **`catmull_rom`** | C1 centripetal spline across multiple control points | `via: [{ cx, cy, scale? }, ...]` (or `waypoints`) | Continuous multi-stop tours without mechanical keyframe braking |
| **`s_curve`** | Cubic Bezier S-inflection (`30% +off`, `70% -off`) | `s_curve_offset` *(number or `[ox, oy]`)* | Diagonal transitions connecting opposite-corner panels gracefully |
| **`orbit_2d`** | Elliptical/circular sweep around an explicit or chord pivot | `orbit_center`, `orbit_angle_deg`, `orbit_bulge` | Sweeping around a central dial, waveform cluster, or canvas badge |
| **`l_dogleg`** | C1-filleted orthogonal L-turn (`x -> y` or `y -> x`) | `corner_radius` *(0.05–0.45)*, `dogleg_order: "x_first"\|"y_first"` | Structured grid UIs: ride across a header rail, corner smoothly, drop down a column |
| **`spiral_pull`** | Logarithmic unwind + exponential zoom pullback/push | `spiral_deg`, `spiral_radius` | Macro-to-overview `reveal_pullback` shots with subtle rotational depth |
| **`whip_pan`** | High-velocity lateral throw with subtle mid-flight zoom breather | `whip_arc`, `whip_zoom_dip` *(default `0.08`)* | Fast `match_cut_hop` bridging distant regions in `< 0.55s` |
| **`magnetic_follow`** | Deadzone-clamped critically-damped cursor follow (`evaluateMagneticFollowTrack`) | `cursor_keyframes`, `deadzone_w`, `deadzone_h`, `follow_settle_sec` | Smooth UI tutorials: frame stays still while pointer moves inside safe box, follows gently outside |

> All scale transitions default to **optical exponential interpolation** (`scale_mode: "exponential"`: $s(p) = s_0 \cdot (s_1/s_0)^p$) so macro push-ins and wide pullbacks feel uniform to human vision.
> - **Proportional axis staggering (`stagger_ratio`)**: When neither `pan_window` nor `zoom_window` is hardcoded, setting `stagger_ratio: r` (clamped `[0, 0.25]`) finishes zoom first over normalized timeline `[0, 1 - r]` while starting pan slightly later over `[0.25r, 1]` so zoom and translation never brake mechanically on the same frame.
> - **Log-scale `catmull_rom` splines**: Multi-stop `via` splines interpolate `log(scale)` with centripetal Catmull-Rom; for sharply non-monotone `scale` values across intermediate `via` stops, set monotonic intermediate scales or override with an explicit `zoom_window` to prevent zoom overshoot.

---

### 1.2 Nine Software Director Modes (`DIRECTOR_MODES`)

| Mode | Visual Intent | Audit & Hold Guardrails |
| --- | --- | --- |
| **`push_in_target`** | Overview -> active control & result share one frame | Settle to `0 px/s` before precision interaction finishes; requires `motion_contract` |
| **`follow_subject`** | Track a moving card/playhead/needle across canvas | Keep at least one fixed ruler/landmark visible; requires `motion_contract` |
| **`control_to_result`** | Pan/recompose from sidebar trigger to canvas response | Travel inside the same canvas; never jump-reset origin; requires `motion_contract` |
| **`locked_closeup`** | Frame holds still (`0 px/s`) while hero UI animates | Hold-exempt; ideal during cuts, splices, typing, or precision numeric confirmation |
| **`light_perspective`** | Subtle 2.5D tilt (`tilt_x`, `tilt_y`) for layer separation | Must return to `0°` (`|tilt| <= 0.1`) before any `readable: true` or locked beat |
| **`rack_focus_shift`** | Pull `focusPlane` Z-depth (`0.0` foreground <-> `1.0` midground <-> `>1.0` background) | Static XY/scale (`from === to`) treated as hold-exempt; moving rack requires `motion_contract` |
| **`match_cut_hop`** | Kinetic cross-canvas hop bridging matching directional vectors | Pair with `whip_pan` + `whip_snap` and finish onto a crisp readable hold |
| **`reveal_pullback`** | Pull away from macro detail to full workspace or brand context | Pair with `spiral_pull` or `linear` + `fast_open_long_settle` |
| **`z_layer_explode`** | 2.5D staggered UI depth separation (`layerExplode` + `evaluateLayerStackTransforms`) | Static XY/scale stays hold-exempt; return `layer_explode -> 0` before flat readable holds |

> **Flagship 2.5D Overlays & Micro-Feels**:
> - **Tactile Micro-Recoil (`evaluateTactileRecoil`)**: Declare `recoil_impulses: [{ t_sec, duration_sec: 0.085, dx, dy, scale_delta: 0.004 }]` on `plan` or `seg` to inject a critically-damped 4–6 frame physical snap at button/audio lock frames (`0` outside the impulse window).
> - **Optical Split Wipe (`evaluateSplitWipe`)**: Declare `split_wipe: { t_start, t_end, direction: "left_to_right" | "right_to_left", speed_profile }` to expose synchronized `xPx` & `glowAlpha` for real-time Before/After comparisons.

---

### 1.3 Speed Profiles (`evalSpeedCurve`)

| Category | Profile Name | Motion Character |
| --- | --- | --- |
| **Apple WWDC Analytical Springs** | `apple_smooth` | Critically damped WWDC18/23 spring (`bounce: 0.0`, `sharpness: 6.8`), zero overshoot |
|  | `apple_keynote_settle` | Subtle launch torque + long critically-damped landing tail (~85% Influence, `0` overshoot) |
|  | `apple_snappy` | Tactile underdamped spring (`bounce: 0.14`, `sharpness: 7.2`) — reserve for interactive cards/chips |
|  | `apple_spring` | Custom damped harmonic oscillator parameterized by `spring: { bounce, sharpness, duration_sec }` |
| **Asymmetric & Motion-Blur Safe** | `asym_cruise` | Default C1 cruise: gentle entry, fluent middle, deliberate landing settle |
|  | `precision_dock` | Fast approach into extra-long zero-overshoot settle for fine alignment |
|  | `ease_in_to_cruise` | Soft ramp into steady glide (handing off cleanly into a `continuous_through` span) |
|  | `cruise_to_settle` | Already moving at `t_start`, glides cleanly to stop without overshoot |
|  | `fluid_drift_chase_brake` | Quintic Hermite chase-and-brake curve preserving readable anchor framing |
|  | `fast_open_long_settle` | Rapid initial framing open (~38%), long runway deceleration (~62%) for workspace reveals |
| **Expressive & Hold** | `whip_snap` | Steep midpoint whip impulse (`(2u)^4.2 / 2`) with feathered departure and landing |
|  | `cinematic_breath` | Ultra-soft raised-cosine + quintic blend (`0.5 * cos + 0.5 * quintic`) for rack focus & breathing holds |
|  | `smooth`, `linear`, `continuous_through`, `hold` | C2 quintic smootherstep, exact constant rate (`1:1` clocks), pass-through waypoint, or `0 px/s` lock |

---

### 1.4 Copy-Paste Software Segment Snippets (`camera_plan.json`)

```jsonc
// 1) Filleted L-dogleg along a multi-column inspector, landing onto a locked closeup
{
  "id": "inspect_corner_hop",
  "mode": "control_to_result",
  "path_type": "l_dogleg",
  "dogleg_order": "x_first",
  "corner_radius": 0.24,
  "speed_profile": "apple_keynote_settle",
  "stagger_ratio": 0.08,
  "t_start": 1.20,
  "t_end": 2.40,
  "readable": false,
  "from": { "cx": 420, "cy": 320, "scale": 2.2 },
  "to":   { "cx": 1480, "cy": 760, "scale": 1.85 },
  "three_questions": {
    "start_focus": "Left preset rail",
    "motion_reveals": "Column relationship to bottom export monitor",
    "end_focus": "Live rendered output meter"
  },
  "motion_contract": {
    "follow_target": "Inspector selection highlight -> live monitor",
    "why_start_now": "Preset toggles cleanly right before focus leaves rail",
    "peak_speed_at_sec": 1.72,
    "settle_before_read_sec": 2.25
  }
}

// 2) Static Rack Focus Z-depth pull (zero XY camera drift -> hold-exempt)
{
  "id": "rack_fg_to_bg",
  "mode": "rack_focus_shift",
  "speed_profile": "cinematic_breath",
  "t_start": 2.40,
  "t_end": 3.40,
  "readable": true,
  "from": { "cx": 960, "cy": 540, "scale": 2.1, "focus_plane": 0.0 },
  "to":   { "cx": 960, "cy": 540, "scale": 2.1, "focus_plane": 1.0 },
  "three_questions": {
    "start_focus": "Floating modal slider",
    "motion_reveals": "Live timeline behind frosted glass responds in place",
    "end_focus": "Crisp background waveform beneath dismissed/receded card"
  }
}

// 3) Spiraling optical pullback reveal to workspace overview
{
  "id": "spiral_workspace_reveal",
  "mode": "reveal_pullback",
  "path_type": "spiral_pull",
  "spiral_deg": 24,
  "spiral_radius": 65,
  "speed_profile": "fast_open_long_settle",
  "scale_mode": "exponential",
  "t_start": 3.40,
  "t_end": 4.90,
  "readable": true,
  "from": { "cx": 1240, "cy": 460, "scale": 3.2 },
  "to":   { "cx": 960,  "cy": 540, "scale": 1.0 },
  "three_questions": {
    "start_focus": "Macro meter readout",
    "motion_reveals": "Whole workspace coherently settles around the change",
    "end_focus": "Full workspace & brand bar"
  },
  "motion_contract": {
    "follow_target": "Active readout spiraling toward canvas center",
    "why_start_now": "Result value locked at 3.38s",
    "peak_speed_at_sec": 3.78,
    "settle_before_read_sec": 4.70
  }
}
```

---

## Part 2 — 3D Hardware & Hybrid Library (`scripts/blender/animation.py`)

Evaluated cleanly on sub-frames (`motion_pad_before` / `motion_pad_after`) via `eval_3d_camera_pose(cam_spec, u) -> (pos_xyz, target_xyz, lens_mm)` — testable directly in standalone Python even without Blender installed.

### 2.1 Fourteen 3D Camera Trajectories (`CAMERA_TRAJECTORIES_3D`)

| `trajectory` | Kinematic Motion | Key Parameters (`shot["camera"]`) | Editorial Sweet Spot |
| --- | --- | --- | --- |
| **`spline`** | C2 smootherstep (or Quadratic Bezier via `mid_location` / `mid_target`) | `start_location`, `end_location`, `mid_location`, `arc_offset_y` | Flowing multi-axis macro reveals and custom hero contours |
| **`shallow_arc`** | Orbital azimuth arc around anchor (`asym_cruise`) | `arc_center`, `start_deg`, `end_deg`, `radius_start`, `radius_end`, `z_start`, `z_end` | Subtle 12°–25° specular reveal across chamfered bevels & glass |
| **`linear_dolly`** | Straight motorized rail (`eval_linear_dolly` soft ramp) | `start_location`, `end_location`, `ramp` | Clean architectural parallel slide along chassis or screen row |
| **`turntable_orbit`** | Precision 360° or wide partial product turntable revolve | `arc_center`, `start_deg` (`0`), `end_deg` (`360`), `radius_start`, `radius_end`, `z_start`, `z_end` | Hero ID showcase, port tour, unibody aluminum finish sweep |
| **`crane_pedestal`** | Vertical booming pedestal + sinusoidal `crane_arc_offset` pull-over | `start_location`, `end_location`, `crane_arc_offset: [dx, dy, dz]` | Low desk-level macro rising dramatically to top-down Bento elevation |
| **`macro_slider_parallax`** | Tight short-stroke lateral rail (`apple_keynote_settle` + optional `slider_bow_y`) | `start_location`, `end_location`, `slider_bow_y` | Shallow-DOF (`f/2.8`) port/engraving/switch micro parallax |
| **`spiral_reveal`** | Simultaneous azimuth sweep + exponential radial unwind + vertical climb | `arc_center`, `start_deg`, `end_deg`, `radius_start`, `radius_end`, `z_start`, `z_end` | Tight button/screen detail unwinding smoothly into full industrial silhouette |
| **`rack_focus_static`** | Locked tripod (`start_location`) & fixed aim (`aim_target`, defaults to `start_target`), while `FocusTarget` sweeps `start_target -> end_target` | `start_location`, `start_target`, `end_target`, *(optional `aim_target`)*, `speed_profile` | Foreground bezel/glass reflection to sharp screen UI or companion device behind |
| **`dolly_zoom_push`** | Exponential focal zoom (`lens_start -> lens_end`) + inverse perspective dolly | `lens_start`, `lens_end`, `start_location`, *(optional `end_location`)* | Dramatic background compression (`35mm -> 85mm`) while keeping foreground scale locked |
| **`horizon_roll_settle`** | Canted macro roll settling smoothly to exact `0.0°` horizon via `Studio_CamRig` | `start_roll_deg` (`-18`), `end_roll_deg` (`0`), `roll_speed_profile` | Signature trailer reveal: dynamic tilted silhouette locking crisp level |
| **`overhead_knolling_drop`** | Zenith `-Z` crane drop with gentle yaw (`0° -> 5°`, zero gimbal flip) | `cx`, `cy`, `z_start`, `z_end`, `start_roll_deg`, `end_roll_deg` | Hardware+accessories knolling layout & Bento grid match cut |
| **`edge_skim_macro`** | 115mm `f/2.0` tele-macro graze with sinusoidal bokeh-wipe clearance | `start_location`, `end_location`, `skim_offset_y`, `skim_offset_z`, `lens_mm` (`115`), `fstop` (`2.0`) | Foreground shallow-DOF wipe across bezel chamfers, knobs, or lenses |
| **`pendulum_swing`** | Harmonic pendulum ease (`pendulum`) peaking speed at nadir `z_dip` | `arc_center`, `start_deg`, `end_deg`, `radius`, `z_start`, `z_dip` | Weightless orbital sweep for wearables, audio gear & thin laptops |
| **`portal_dive`** | Exponential approach/pullback hitting exact pinhole display fill `d_fill` | `screen_center`, `screen_normal`, `screen_width_m`, `start_distance_m`, `reverse` | One-take 3D device -> full-screen 60Hz `web_capture` transition (`portal-bridge`) |

### 2.2 Copy-Paste 3D Shot Specs (`film.json` / `shots[].camera`)

```jsonc
// Auto-matched Vertigo push-pull compressing background behind locked hero chassis
{
  "trajectory": "dolly_zoom_push",
  "speed_profile": "apple_keynote_settle",
  "lens_start": 38.0,
  "lens_end": 90.0,
  "start_location": [0.0, -0.78, 0.24],
  "start_target": [0.0, 0.0, 0.22],
  "end_target": [0.0, 0.0, 0.22]
}

// Logarithmic Spiral Reveal from macro cap to full studio silhouette
{
  "trajectory": "spiral_reveal",
  "arc_center": [0.0, 0.0, 0.10],
  "start_deg": -28.0,
  "end_deg": 95.0,
  "radius_start": 0.48,
  "radius_end": 1.65,
  "z_start": 0.16,
  "z_end": 0.72,
  "start_target": [0.08, 0.0, 0.12],
  "end_target": [0.0, 0.0, 0.16]
}
```

---

## Part 3 — Hybrid Hardware ↔ Software Showpiece Tools (`v3.4.0`)

1. **One-Take Portal Bridge (`portal_dive` + `film.py portal-bridge`)**: Aim a 3D `portal_dive` shot straight into the hardware screen until pinhole fill `d_fill = screen_width_m * (lens_mm / sensor_width_mm)`, then splice directly into a 60Hz `web_capture` sequence via `scripts/portal_bridge.py` (C1 feathered scale-matched handoff).
2. **Synchronized Studio Sweep Lighting (`export_sweep_sync_track` + `sweepSyncTrack`)**: Export 3D Cycles `sweep_light` normalized curves from `scripts/blender/animation.py` into `sweep_sync_track.json` and pass it to `evaluateCameraParallax(..., { sweepSyncTrack, frameIndex })` so glass sheen on software cards sweeps in lockstep with the physical studio luminaire.
3. **32-bit Cryptomatte Spatial Weave (`ov.kind = "spatial_weave"`)**: Combine `overlay_rel_dir` (behind matte) + `matte_rel_dir` + `front_overlay_rel_dir` (foreground over hardware) inside `scripts/assemble_edit.py` so telemetry ribbons and callouts weave around 3D device silhouettes.
4. **Acoustic Transient Snapper (`film.py snap-audio`)**: Analyze real 48 kHz Foley/plucks/clicks continuously via `scripts/transient_snap.py`; snaps `recoil_impulses[].t_sec` on any segment and aligns `motion_contract.peak_speed_at_sec` (`peak_time_sec`) within `±1` frame (`16.7ms`) on non-constant eased/spring curves (`apple_keynote_settle`, `whip_snap`, `asym_cruise`, `smooth`, etc.; constant-velocity `linear`/`continuous_through`/`hold` have no interior velocity peak and emit a skip warning).
5. **Directional Vector Match (`Action Relay`) & True Physics**: Match exit velocity vectors across hardware/software cuts and keep hardware sound, motors, MIDI/pitch, and playheads strictly pinned to real `1:1` elapsed time.
6. **Zero-Cut Perimeter Trace & Peel-Out (`v3.5.0`)**: Use `sampleRoundedRectPerimeter`, `evaluateOrbBridgePoint`, `evaluateStaggeredPeelOut`, and `evaluateCameraParallax(..., { continuityAnchor })` inside `scripts/software_camera.mjs` with `qa_declarations.cut_continuity_checks` for pixel-locked `16:9` transitions (`MAD < 3.0`).
