"""v3.0 Module 1: Sub-Frame Evaluable Camera, Sweep Light, Button & Rotor Kinematics."""
from __future__ import annotations
import math
import bpy
from mathutils import Vector


def _smootherstep(x: float) -> float:
    t = max(0.0, min(1.0, x))
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def eval_linear_dolly(u: float, ramp: float = 0.22) -> float:
    """Straight linear dolly easing: gentle parabolic entry/exit, constant-speed cruise middle."""
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    r = min(0.42, max(0.04, float(ramp)))
    v = 1.0 / (1.0 - r)
    if u < r:
        return 0.5 * v * (u * u) / r
    if u > 1.0 - r:
        w = 1.0 - u
        return 1.0 - 0.5 * v * (w * w) / r
    return 0.5 * v * r + v * (u - r)


def eval_asym_cruise(u: float, ramp_in: float = 0.14, ramp_out: float = 0.34) -> float:
    """Asymmetric orbital-arc cruise: quick settle in, confident mid-sweep, long deceleration onto landing detail."""
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    ri = min(0.40, max(0.04, float(ramp_in)))
    ro = min(0.55, max(0.06, float(ramp_out)))
    v = 1.0 / max(1e-6, 1.0 - 0.5 * (ri + ro))
    if u < ri:
        return 0.5 * v * (u * u) / ri
    if u > 1.0 - ro:
        w = 1.0 - u
        return 1.0 - 0.5 * v * (w * w) / ro
    return 0.5 * v * ri + v * (u - ri)


def _lerp_vec(a, b, t: float) -> Vector:
    va, vb = Vector(a), Vector(b)
    return va.lerp(vb, t)


def _set_bezier_handles(fcurves):
    for fc in fcurves:
        for kp in fc.keyframe_points:
            kp.interpolation = "BEZIER"
            kp.handle_left_type = "AUTO_CLAMPED"
            kp.handle_right_type = "AUTO_CLAMPED"


def setup_camera_and_dof(scene, shot: dict) -> tuple[bpy.types.Object, bpy.types.Object]:
    """Create camera with cubic-spline trajectory + animated DOF FocusTarget empty."""
    cam_spec = shot["camera"]
    cam_data = bpy.data.cameras.new("StudioCamera")
    cam_data.lens = float(cam_spec["lens_mm"])
    cam_data.sensor_width = float(cam_spec.get("sensor_width_mm", 36.0))
    cam_data.clip_start = 0.005
    cam_data.clip_end = 50.0

    cam = bpy.data.objects.new("StudioCamera", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    focus_empty = bpy.data.objects.new("Studio_FocusTarget", None)
    focus_empty.empty_display_type = "SPHERE"
    focus_empty.empty_display_size = 0.006
    scene.collection.objects.link(focus_empty)

    # Track-to constraint keeps lens aimed smoothly at FocusTarget even at sub-frames!
    track = cam.constraints.new("TRACK_TO")
    track.target = focus_empty
    track.track_axis = "TRACK_NEGATIVE_Z"
    track.up_axis = "UP_Y"

    cam_data.dof.use_dof = True
    cam_data.dof.focus_object = focus_empty
    cam_data.dof.aperture_fstop = float(cam_spec.get("fstop", 4.5))

    bf_start = shot["blender_frame_start"]
    bf_end = shot["blender_frame_end"]
    pad_pre = shot["motion_pad_before"]
    pad_post = shot["motion_pad_after"]
    dur = max(1, bf_end - bf_start)

    p0, p1 = cam_spec.get("start_location"), cam_spec.get("end_location")
    t0, t1 = cam_spec["start_target"], cam_spec["end_target"]
    mid_p = cam_spec.get("mid_location")
    mid_t = cam_spec.get("mid_target")
    arc_y = float(cam_spec.get("arc_offset_y", 0.0))
    traj = cam_spec.get("trajectory", "spline")

    # Sample densely (every frame + padding outside [1..N]) so sub-frame shutter evaluation is exact!
    for bf in range(bf_start - pad_pre, bf_end + pad_post + 1):
        u = (bf - bf_start) / dur
        if traj == "shallow_arc":
            # Generalized orbital perspective-reveal arc (e.g. 12-20 deg sweep onto engraving/detail)
            s = eval_asym_cruise(u, cam_spec.get("ramp_in", 0.14), cam_spec.get("ramp_out", 0.34)) if 0.0 <= u <= 1.0 else u
            center = Vector(cam_spec.get("arc_center", [0.0, 0.0, 0.0]))
            ang = math.radians(float(cam_spec["start_deg"]) + (float(cam_spec["end_deg"]) - float(cam_spec["start_deg"])) * s)
            rad = float(cam_spec["radius_start"]) + (float(cam_spec["radius_end"]) - float(cam_spec["radius_start"])) * s
            z_val = float(cam_spec["z_start"]) + (float(cam_spec["z_end"]) - float(cam_spec["z_start"])) * s
            pos = Vector((center.x + rad * math.sin(ang), center.y - rad * math.cos(ang), z_val))
            tgt = _lerp_vec(t0, t1, s)
        elif traj == "linear_dolly":
            # Constant-speed straight rail dolly (soft parabolic ramps, no drift)
            s = eval_linear_dolly(u, cam_spec.get("ramp", 0.22)) if 0.0 <= u <= 1.0 else u
            pos = _lerp_vec(p0, p1, s)
            tgt = _lerp_vec(t0, t1, s)
        else:
            s = _smootherstep(u) if 0.0 <= u <= 1.0 else u
            if mid_p:
                # Quadratic Bezier spline through start -> mid -> end
                w0, w1, w2 = (1 - s) ** 2, 2 * (1 - s) * s, s ** 2
                pos = Vector(p0) * w0 + Vector(mid_p) * w1 + Vector(p1) * w2
            else:
                pos = _lerp_vec(p0, p1, s)
                pos.y += math.sin(max(0.0, min(1.0, s)) * math.pi) * arc_y

            if mid_t:
                w0, w1, w2 = (1 - s) ** 2, 2 * (1 - s) * s, s ** 2
                tgt = Vector(t0) * w0 + Vector(mid_t) * w1 + Vector(t1) * w2
            else:
                tgt = _lerp_vec(t0, t1, s)

        cam.location = pos
        cam.keyframe_insert(data_path="location", frame=bf)
        focus_empty.location = tgt
        focus_empty.keyframe_insert(data_path="location", frame=bf)

    if cam.animation_data and cam.animation_data.action:
        _set_bezier_handles(cam.animation_data.action.fcurves)
    if focus_empty.animation_data and focus_empty.animation_data.action:
        _set_bezier_handles(focus_empty.animation_data.action.fcurves)

    return cam, focus_empty


def animate_sweep_light(sweep_light: bpy.types.Object, shot: dict, fixed_light: bool = False) -> None:
    """Animate narrow Area Light sweeping across housing chamfer (or freeze at midpoint for A/B fixed_light).

    Supports optional `start_local_frame` / `end_local_frame` so the director can clear the highlight off
    the keycap before button bottom-out, plus optional `post_sweep_watts_factor` dimming after sweep end.
    """
    sw = shot["studio"]["sweep_light"]
    bf_start = shot["blender_frame_start"]
    bf_end = shot["blender_frame_end"]
    pad_pre = shot["motion_pad_before"]
    pad_post = shot["motion_pad_after"]

    sw_bf_start = int(sw.get("start_local_frame", 0)) + 1
    sw_bf_end = int(sw.get("end_local_frame", bf_end - 1)) + 1
    sw_dur = max(1, sw_bf_end - sw_bf_start)
    base_watts = float(sw["watts"])
    post_factor = float(sw.get("post_sweep_watts_factor", 1.0))
    fade_frames = max(1, int(sw.get("post_sweep_fade_frames", 10)))

    loc0 = Vector(sw["start_location"])
    loc1 = Vector(sw["end_location"])
    tgt0 = Vector(sw.get("start_target", sw["target"]))
    tgt1 = Vector(sw.get("end_target", sw["target"]))
    phase_shift = float(sw.get("phase_shift", 0.0))

    if fixed_light:
        # Hold strip frozen at exact midpoint of sweep so camera motion alone is tested in A/B!
        mid_loc = loc0.lerp(loc1, 0.5)
        mid_tgt = tgt0.lerp(tgt1, 0.5)
        sweep_light.location = mid_loc
        sweep_light.rotation_euler = (mid_tgt - mid_loc).to_track_quat("-Z", "Y").to_euler()
        sweep_light.keyframe_insert(data_path="location", frame=bf_start)
        sweep_light.keyframe_insert(data_path="rotation_euler", frame=bf_start)
        return

    for bf in range(bf_start - pad_pre, bf_end + pad_post + 1):
        u = ((bf - sw_bf_start) / sw_dur) + phase_shift
        s = _smootherstep(max(0.0, min(1.0, u)))
        pos = loc0.lerp(loc1, s)
        tgt = tgt0.lerp(tgt1, s)
        sweep_light.location = pos
        sweep_light.rotation_euler = (tgt - pos).to_track_quat("-Z", "Y").to_euler()
        sweep_light.keyframe_insert(data_path="location", frame=bf)
        sweep_light.keyframe_insert(data_path="rotation_euler", frame=bf)

        if post_factor < 0.999:
            if bf <= sw_bf_end:
                w = base_watts
            else:
                fu = min(1.0, (bf - sw_bf_end) / fade_frames)
                w = base_watts * (1.0 - (1.0 - post_factor) * _smootherstep(fu))
            sweep_light.data.energy = w
            sweep_light.data.keyframe_insert(data_path="energy", frame=bf)

    if sweep_light.animation_data and sweep_light.animation_data.action:
        _set_bezier_handles(sweep_light.animation_data.action.fcurves)


def animate_product_kinematics(instances_by_id: dict[str, dict], shot: dict, fps: int = 60) -> dict:
    """Animate real button press-bottom-rebound and monotonic non-wrapping rotor angular velocity integration."""
    bf_start = shot["blender_frame_start"]
    bf_end = shot["blender_frame_end"]
    pad_pre = shot["motion_pad_before"]
    pad_post = shot["motion_pad_after"]
    events = shot.get("events", [])
    telemetry = {}

    for iid, inst in instances_by_id.items():
        kin = inst["spec"].get("kinematics", {})
        inst_events = [e for e in events if e["instance_id"] == iid]
        telemetry[iid] = {"button_frames": {}, "rotor_rad_per_sec": {}}

        # 1. Tactile Button Press -> Bottom -> Rebound along physical axis
        btn_obj = inst.get("button")
        if btn_obj:
            base_loc = btn_obj.location.copy()
            axis = Vector(kin.get("button_axis_local", [0.0, 0.0, -1.0])).normalized()
            travel = float(kin.get("button_travel_m", 0.0012))

            press_evs = [e for e in inst_events if e["role"] == "button"]
            if press_evs:
                ev = press_evs[0]
                f_down_start = int(ev["blender_frame"])
                f_bottom = f_down_start + int(ev.get("press_frames", 12))
                f_hold_end = f_bottom + int(ev.get("hold_bottom_frames", 5))
                f_rebound_end = f_hold_end + int(ev.get("rebound_frames", 14))
                telemetry[iid]["button_frames"] = {
                    "press_start_local": f_down_start - 1,
                    "bottom_out_local": f_bottom - 1,
                    "hold_end_local": f_hold_end - 1,
                    "rebound_complete_local": f_rebound_end - 1,
                    "travel_mm": round(travel * 1000.0, 2),
                }

                for bf in range(bf_start - pad_pre, bf_end + pad_post + 1):
                    if bf <= f_down_start:
                        depth = 0.0
                    elif bf <= f_bottom:
                        depth = _smootherstep((bf - f_down_start) / max(1, f_bottom - f_down_start))
                    elif bf <= f_hold_end:
                        depth = 1.0
                    elif bf <= f_rebound_end:
                        depth = 1.0 - _smootherstep((bf - f_hold_end) / max(1, f_rebound_end - f_hold_end))
                    else:
                        depth = 0.0
                    btn_obj.location = base_loc + axis * (travel * depth)
                    btn_obj.keyframe_insert(data_path="location", frame=bf)

                if btn_obj.animation_data and btn_obj.animation_data.action:
                    _set_bezier_handles(btn_obj.animation_data.action.fcurves)

        # 2. Monotonic Non-Wrapping Rotor Angular Velocity Integration (true Cycles 180-deg shutter blur!)
        piv = inst.get("rotor_pivot")
        if piv:
            rotor_evs = sorted([e for e in inst_events if e["role"] == "rotor"], key=lambda x: x["blender_frame"])
            # Default speed profile (rad/s) — illustrative rotational motion unless tachometer-measured
            base_omega = float(kin.get("initial_rad_per_sec", 12.0))

            def omega_at(bf_val: float) -> float:
                w = base_omega
                for rev in rotor_evs:
                    f0 = float(rev["blender_frame"])
                    ramp = float(rev.get("ramp_frames", 18))
                    target_w = float(rev["target_rad_per_sec"])
                    if bf_val >= f0:
                        u = min(1.0, (bf_val - f0) / max(1.0, ramp))
                        w = w + (target_w - w) * _smootherstep(u)
                return w

            # Integrate angular displacement smoothly with sub-steps so angle never wraps modulo 2*pi!
            angle = 0.0
            dt = 1.0 / float(fps)
            substeps = 4
            piv.rotation_mode = "XYZ"
            # Preserve initial pivot orientation via parent/empty? Wait: rotor_pivot's world orientation
            # was aligned along MOTOR_AXIS in studio.py! So create a child spin empty OR rotate local Z using Euler?
            # IMPORTANT: Keep rotor_pivot aligned to MOTOR_AXIS and spin a child empty around local Z (0,0,angle)!
            spin_empty = bpy.data.objects.new(f"{iid}__RotorSpin", None)
            spin_empty.empty_display_type = "CIRCLE"
            spin_empty.empty_display_size = 0.012
            bpy.context.scene.collection.objects.link(spin_empty)
            spin_empty.parent = piv
            spin_empty.location = (0.0, 0.0, 0.0)
            spin_empty.rotation_mode = "XYZ"
            spin_empty.rotation_euler = (0.0, 0.0, 0.0)
            bpy.context.view_layer.update()

            rotor_obj = inst["rotor"]
            world_m = rotor_obj.matrix_world.copy()
            rotor_obj.parent = spin_empty
            rotor_obj.matrix_parent_inverse = spin_empty.matrix_world.inverted()
            rotor_obj.matrix_world = world_m

            for bf in range(bf_start - pad_pre, bf_end + pad_post + 1):
                spin_empty.rotation_euler = (0.0, 0.0, angle)
                spin_empty.keyframe_insert(data_path="rotation_euler", index=2, frame=bf)
                if bf in (bf_start, (bf_start + bf_end) // 2, bf_end):
                    telemetry[iid]["rotor_rad_per_sec"][f"local_{bf - 1}"] = round(omega_at(bf), 2)
                for sub in range(substeps):
                    angle += omega_at(bf + sub / substeps) * (dt / substeps)

            if spin_empty.animation_data and spin_empty.animation_data.action:
                for fc in spin_empty.animation_data.action.fcurves:
                    for kp in fc.keyframe_points:
                        kp.interpolation = "LINEAR"

    return telemetry
