# Camera Trajectory & Motion Shot Book (`v3.3.0`)

One optical & physical vocabulary shared across **2D/2.5D Software (`scripts/software_camera.mjs`)** and **3D Cycles Hardware/Hybrid (`scripts/blender/animation.py`)**. Keep every spatial path cleanly decoupled from its temporal speed curve (`hold`, `asym_cruise`, `apple_keynote_settle`, `whip_snap`, etc.), and keep product/UI telemetry strictly on its real `1:1` clock.

---

## Part 1 — Software & 2.5D Canvas Library (`scripts/software_camera.mjs`)

### 1.1 Eight Spatial Path Geometries (`PATH_TYPES`)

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

> All scale transitions default to **optical exponential interpolation** (`scale_mode: "exponential"`: $s(p) = s_0 \cdot (s_1/s_0)^p$) so macro push-ins and wide pullbacks feel uniform to human vision.
> - **Proportional axis staggering (`stagger_ratio`)**: When neither `pan_window` nor `zoom_window` is hardcoded, setting `stagger_ratio: r` (clamped `[0, 0.25]`) finishes zoom first over normalized timeline `[0, 1 - r]` while starting pan slightly later over `[0.25r, 1]` so zoom and translation never brake mechanically on the same frame.
> - **Log-scale `catmull_rom` splines**: Multi-stop `via` splines interpolate `log(scale)` with centripetal Catmull-Rom; for sharply non-monotone `scale` values across intermediate `via` stops, set monotonic intermediate scales or override with an explicit `zoom_window` to prevent zoom overshoot.

---

### 1.2 Eight Software Director Modes (`DIRECTOR_MODES`)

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

### 2.1 Nine 3D Camera Trajectories (`CAMERA_TRAJECTORIES_3D`)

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

## Part 3 — Pairing Software + Hardware Moves (`track = hybrid`)

When cutting or transitioning between a 3D `cycles_scene` shot and a 2D `web_capture` / `native_capture` shot:
1. **Directional Vector Match (`Action Relay`)**: Match exit camera tangent vector on the 3D shot (`macro_slider_parallax` moving `+X` or `crane_pedestal` booming `+Z`) to the entry vector of the software shot (`whip_pan` / `s_curve` or `control_to_result`), landing both onto crisp `0 px/s` holds when specs or copy appear.
2. **Depth Handoff**: Use `rack_focus_static` in 3D or `rack_focus_shift` in 2.5D UI so blurred-glass foreground recedes smoothly just as detailed UI telemetry sharpens.
3. **Never Outrun Real Physics**: Camera springs (`apple_smooth` / `apple_keynote_settle`) shape framing and perspective—hardware audio, motor RPM, MIDI/pitch, and playheads stay strictly pinned to real `1:1` elapsed time.
