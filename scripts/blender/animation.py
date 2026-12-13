"""v3.4 Module 1: Sub-Frame Evaluable Camera (14 3D Trajectories), Roll/Portal/Overhead Rigs, Sweep Sync & Kinematics."""
from __future__ import annotations
import json
import math
from pathlib import Path

try:
    import bpy
    from mathutils import Vector
except ImportError:
    bpy = None

    class Vector:  # Lightweight pure-Python Vector fallback when evaluating trajectories outside Blender.
        def __init__(self, coords=(0.0, 0.0, 0.0)):
            if isinstance(coords, Vector):
                self.x, self.y, self.z = coords.x, coords.y, coords.z
            else:
                vals = tuple(float(c) for c in coords)
                self.x, self.y, self.z = vals[0], vals[1], vals[2]

        def lerp(self, other, t: float) -> "Vector":
            o = Vector(other)
            return Vector((
                self.x + (o.x - self.x) * t,
                self.y + (o.y - self.y) * t,
                self.z + (o.z - self.z) * t,
            ))

        def __add__(self, other) -> "Vector":
            o = Vector(other)
            return Vector((self.x + o.x, self.y + o.y, self.z + o.z))

        def __sub__(self, other) -> "Vector":
            o = Vector(other)
            return Vector((self.x - o.x, self.y - o.y, self.z - o.z))

        def __mul__(self, scalar: float) -> "Vector":
            return Vector((self.x * scalar, self.y * scalar, self.z * scalar))

        __rmul__ = __mul__

        def __neg__(self) -> "Vector":
            return Vector((-self.x, -self.y, -self.z))

        def __truediv__(self, scalar: float) -> "Vector":
            return Vector((self.x / scalar, self.y / scalar, self.z / scalar))

        def __iter__(self):
            return iter((self.x, self.y, self.z))


CAMERA_TRAJECTORIES_3D = (
    "spline",
    "shallow_arc",
    "linear_dolly",
    "turntable_orbit",
    "crane_pedestal",
    "macro_slider_parallax",
    "spiral_reveal",
    "rack_focus_static",
    "dolly_zoom_push",
    "horizon_roll_settle",
    "overhead_knolling_drop",
    "edge_skim_macro",
    "pendulum_swing",
    "portal_dive",
)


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


def eval_apple_smooth(u: float, bounce: float = 0.0, sharpness: float = 6.8) -> float:
    """Analytical damped harmonic spring inspired by Apple WWDC18/WWDC23 Fluid Interfaces."""
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    zeta = max(0.25, 1.0 - max(0.0, float(bounce)) * 0.75)
    w = max(2.0, float(sharpness))

    def _raw(t: float) -> float:
        if t <= 0.0:
            return 0.0
        if abs(zeta - 1.0) < 1e-4:
            return 1.0 - math.exp(-w * t) * (1.0 + w * t)
        if zeta < 1.0:
            wd = w * math.sqrt(1.0 - zeta * zeta)
            return 1.0 - math.exp(-zeta * w * t) * (math.cos(wd * t) + (zeta * w / wd) * math.sin(wd * t))
        root = w * math.sqrt(zeta * zeta - 1.0)
        r1, r2 = -zeta * w + root, -zeta * w - root
        c1, c2 = r2 / (r2 - r1), -r1 / (r2 - r1)
        return 1.0 - (c1 * math.exp(r1 * t) + c2 * math.exp(r2 * t))

    end_val = _raw(1.0)
    return u if abs(end_val) < 1e-6 else max(0.0, min(1.25, _raw(u) / end_val))


def eval_apple_keynote_settle(u: float) -> float:
    """Gentle Keynote ease-in + critically damped long deceleration tail (zero overshoot)."""
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    return max(0.0, min(1.0, eval_apple_smooth(math.pow(u, 1.08), bounce=0.0, sharpness=7.4)))


def eval_cinematic_breath(u: float) -> float:
    """Symmetric raised-cosine + quintic blend for ultra-gentle macro holds and rack focus."""
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    cos_ease = 0.5 - 0.5 * math.cos(math.pi * u)
    return max(0.0, min(1.0, 0.5 * cos_ease + 0.5 * _smootherstep(u)))


def eval_3d_speed(profile: str, u: float, cam_spec: dict | None = None) -> float:
    """Evaluate named speed curve inside [0, 1], extrapolating linearly outside [0, 1] for shutter padding."""
    if u < 0.0 or u > 1.0:
        return u
    spec = cam_spec or {}
    if profile == "linear":
        return u
    if profile == "linear_dolly":
        return eval_linear_dolly(u, spec.get("ramp", 0.22))
    if profile == "asym_cruise":
        return eval_asym_cruise(u, spec.get("ramp_in", 0.14), spec.get("ramp_out", 0.34))
    if profile == "apple_smooth":
        return eval_apple_smooth(u, spec.get("bounce", 0.0), spec.get("sharpness", 6.8))
    if profile == "apple_keynote_settle":
        return eval_apple_keynote_settle(u)
    if profile == "cinematic_breath":
        return eval_cinematic_breath(u)
    if profile == "pendulum":
        return eval_pendulum_ease(u)
    return _smootherstep(u)


def eval_pendulum_ease(u: float) -> float:
    """Harmonic pendulum curve: suspended hover at departure/return, peak velocity at nadir u=0.5."""
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    cos_val = 0.5 - 0.5 * math.cos(math.pi * u)
    return max(0.0, min(1.0, 0.72 * cos_val + 0.28 * _smootherstep(u)))


def resolve_initial_lens_mm(cam_spec: dict) -> float:
    """Resolve starting focal length cleanly whether a shot specifies lens_start, lens_mm, or neither."""
    default_lens = 115.0 if cam_spec.get("trajectory") == "edge_skim_macro" else 50.0
    return max(10.0, float(cam_spec.get("lens_start", cam_spec.get("lens_mm", default_lens))))


def eval_3d_camera_roll_deg(cam_spec: dict, u: float) -> float:
    """Evaluate camera roll/zenith-twist in degrees around local -Z axis."""
    traj = cam_spec.get("trajectory", "spline")
    default_r0 = -18.0 if traj == "horizon_roll_settle" else 0.0
    default_r1 = 5.0 if traj == "overhead_knolling_drop" else 0.0
    r0 = float(cam_spec.get("start_roll_deg", default_r0))
    r1 = float(cam_spec.get("end_roll_deg", default_r1))
    if abs(r1 - r0) < 1e-6:
        return r0
    prof = cam_spec.get("roll_speed_profile") or cam_spec.get("speed_profile") or (
        "apple_keynote_settle" if traj in ("horizon_roll_settle", "overhead_knolling_drop") else "apple_smooth"
    )
    s = eval_3d_speed(prof, u, cam_spec)
    return r0 + (r1 - r0) * s


def eval_3d_camera_pose(cam_spec: dict, u: float) -> tuple[tuple[float, float, float], tuple[float, float, float], float]:
    """Evaluate 3D camera `(pos_xyz, target_xyz, lens_mm)` at normalized progress `u` across all 14 trajectories."""
    traj = cam_spec.get("trajectory", "spline")
    p0 = cam_spec.get("start_location", (0.0, -1.0, 0.5))
    p1 = cam_spec.get("end_location", p0)
    t0 = cam_spec.get("start_target", (0.0, 0.0, 0.0))
    t1 = cam_spec.get("end_target", t0)
    mid_p = cam_spec.get("mid_location")
    mid_t = cam_spec.get("mid_target")
    arc_y = float(cam_spec.get("arc_offset_y", 0.0))
    base_lens = resolve_initial_lens_mm(cam_spec)
    lens_mm = base_lens
    prof = cam_spec.get("speed_profile")

    if traj == "shallow_arc":
        s = eval_3d_speed(prof or "asym_cruise", u, cam_spec)
        center = Vector(cam_spec.get("arc_center", [0.0, 0.0, 0.0]))
        ang = math.radians(float(cam_spec["start_deg"]) + (float(cam_spec["end_deg"]) - float(cam_spec["start_deg"])) * s)
        rad = float(cam_spec["radius_start"]) + (float(cam_spec["radius_end"]) - float(cam_spec["radius_start"])) * s
        z_val = float(cam_spec["z_start"]) + (float(cam_spec["z_end"]) - float(cam_spec["z_start"])) * s
        pos = Vector((center.x + rad * math.sin(ang), center.y - rad * math.cos(ang), z_val))
        tgt = _lerp_vec(t0, t1, s)
    elif traj == "turntable_orbit":
        s = eval_3d_speed(prof or "linear_dolly", u, {"ramp": cam_spec.get("ramp", 0.16), **cam_spec})
        center = Vector(cam_spec.get("arc_center", [0.0, 0.0, 0.0]))
        start_deg = float(cam_spec.get("start_deg", 0.0))
        end_deg = float(cam_spec.get("end_deg", 360.0))
        r0 = float(cam_spec.get("radius_start", cam_spec.get("radius", 1.8)))
        r1 = float(cam_spec.get("radius_end", r0))
        z0 = float(cam_spec.get("z_start", cam_spec.get("z", p0[2] if len(p0) > 2 else 0.5)))
        z1 = float(cam_spec.get("z_end", z0))
        ang = math.radians(start_deg + (end_deg - start_deg) * s)
        rad = r0 + (r1 - r0) * s
        z_val = z0 + (z1 - z0) * s
        pos = Vector((center.x + rad * math.sin(ang), center.y - rad * math.cos(ang), z_val))
        tgt = _lerp_vec(t0, t1, s)
    elif traj == "crane_pedestal":
        s = eval_3d_speed(prof or "asym_cruise", u, {"ramp_in": cam_spec.get("ramp_in", 0.16), "ramp_out": cam_spec.get("ramp_out", 0.36), **cam_spec})
        pos = _lerp_vec(p0, p1, s)
        crane_arc = cam_spec.get("crane_arc_offset", [0.0, 0.0, 0.0])
        arc_k = math.sin(max(0.0, min(1.0, s)) * math.pi)
        pos = Vector((
            pos.x + float(crane_arc[0]) * arc_k,
            pos.y + float(crane_arc[1]) * arc_k,
            pos.z + float(crane_arc[2]) * arc_k,
        ))
        tgt = _lerp_vec(t0, t1, s)
    elif traj == "macro_slider_parallax":
        s = eval_3d_speed(prof or "apple_keynote_settle", u, cam_spec)
        pos = _lerp_vec(p0, p1, s)
        bow = float(cam_spec.get("slider_bow_y", 0.0)) * math.sin(max(0.0, min(1.0, s)) * math.pi)
        pos = Vector((pos.x, pos.y + bow, pos.z))
        tgt = _lerp_vec(t0, t1, s)
    elif traj == "spiral_reveal":
        s = eval_3d_speed(prof or "asym_cruise", u, {"ramp_in": cam_spec.get("ramp_in", 0.14), "ramp_out": cam_spec.get("ramp_out", 0.38), **cam_spec})
        center = Vector(cam_spec.get("arc_center", [0.0, 0.0, 0.0]))
        start_deg = float(cam_spec.get("start_deg", -35.0))
        end_deg = float(cam_spec.get("end_deg", 120.0))
        r0 = max(0.05, float(cam_spec.get("radius_start", 0.65)))
        r1 = max(0.05, float(cam_spec.get("radius_end", 2.10)))
        z0 = float(cam_spec.get("z_start", 0.28))
        z1 = float(cam_spec.get("z_end", 0.85))
        ang = math.radians(start_deg + (end_deg - start_deg) * s)
        rad = max(0.02, r0 * math.pow(max(1e-4, r1 / r0), s))
        z_val = z0 + (z1 - z0) * s
        pos = Vector((center.x + rad * math.sin(ang), center.y - rad * math.cos(ang), z_val))
        tgt = _lerp_vec(t0, t1, s)
    elif traj == "rack_focus_static":
        s = eval_3d_speed(prof or "apple_smooth", u, cam_spec)
        pos = Vector(p0)
        tgt = _lerp_vec(t0, t1, s)
    elif traj == "dolly_zoom_push":
        s = eval_3d_speed(prof or "apple_keynote_settle", u, cam_spec)
        l0 = max(10.0, float(cam_spec.get("lens_start", base_lens)))
        l1 = max(10.0, float(cam_spec.get("lens_end", max(l0 * 1.5, 85.0))))
        lens_mm = max(10.0, l0 * math.pow(max(1e-4, l1 / l0), s))
        tgt = _lerp_vec(t0, t1, s)
        if "end_location" in cam_spec:
            pos = _lerp_vec(p0, p1, s)
        else:
            delta = Vector(p0) - Vector(t0)
            pos = tgt + delta * (lens_mm / l0)
    elif traj == "horizon_roll_settle":
        s = eval_3d_speed(prof or "apple_keynote_settle", u, cam_spec)
        pos = _lerp_vec(p0, p1, s)
        tgt = _lerp_vec(t0, t1, s)
    elif traj == "overhead_knolling_drop":
        s = eval_3d_speed(prof or "apple_keynote_settle", u, cam_spec)
        center = cam_spec.get("arc_center", [p0[0], p0[1], 0.0])
        cx = float(cam_spec.get("cx", center[0]))
        cy = float(cam_spec.get("cy", center[1]))
        z0 = float(cam_spec.get("z_start", p0[2] if len(p0) > 2 else 1.60))
        z1 = float(cam_spec.get("z_end", p1[2] if "end_location" in cam_spec and len(p1) > 2 else 0.72))
        tz = float(cam_spec.get("target_z", t0[2] if len(t0) > 2 else 0.0))
        pos = Vector((cx, cy, z0 + (z1 - z0) * s))
        tgt = Vector((cx, cy, tz))
    elif traj == "edge_skim_macro":
        s = eval_3d_speed(prof or "asym_cruise", u, cam_spec)
        arc_k = math.sin(max(0.0, min(1.0, s)) * math.pi)
        base_p = _lerp_vec(p0, p1, s)
        pos = Vector((
            base_p.x,
            base_p.y + float(cam_spec.get("skim_offset_y", 0.0)) * arc_k,
            base_p.z + float(cam_spec.get("skim_offset_z", 0.0)) * arc_k,
        ))
        tgt = _lerp_vec(t0, t1, s)
    elif traj == "pendulum_swing":
        s = eval_3d_speed(prof or "pendulum", u, cam_spec)
        center = Vector(cam_spec.get("arc_center", [0.0, 0.0, 0.0]))
        start_deg = float(cam_spec.get("start_deg", -42.0))
        end_deg = float(cam_spec.get("end_deg", 42.0))
        r0 = float(cam_spec.get("radius_start", cam_spec.get("radius", 1.35)))
        r1 = float(cam_spec.get("radius_end", r0))
        z_base = float(cam_spec.get("z_start", p0[2] if len(p0) > 2 else 0.42))
        z_dip = float(cam_spec.get("z_dip", -0.14))
        ang = math.radians(start_deg + (end_deg - start_deg) * s)
        rad = r0 + (r1 - r0) * s
        z_val = z_base + z_dip * math.sin(max(0.0, min(1.0, s)) * math.pi)
        pos = Vector((center.x + rad * math.sin(ang), center.y - rad * math.cos(ang), z_val))
        tgt = _lerp_vec(t0, t1, s)
    elif traj == "portal_dive":
        s = eval_3d_speed(prof or "apple_keynote_settle", u, cam_spec)
        sc_center = Vector(cam_spec.get("screen_center", t0))
        raw_nrm = Vector(cam_spec.get("screen_normal", [0.0, -1.0, 0.0]))
        n_len = max(1e-6, math.sqrt(raw_nrm.x ** 2 + raw_nrm.y ** 2 + raw_nrm.z ** 2))
        nrm = raw_nrm / n_len
        screen_w = float(cam_spec.get("screen_width_m", 0.30))
        sensor_w = float(cam_spec.get("sensor_width_mm", 36.0))
        d_fill = max(0.02, screen_w * (lens_mm / max(1.0, sensor_w)))
        d_start = max(0.05, float(cam_spec.get("start_distance_m", 1.15)))
        if cam_spec.get("reverse", False):
            d0, d1 = d_fill, d_start
        else:
            d0, d1 = d_start, d_fill
        dist = max(0.015, d0 * math.pow(max(1e-4, d1 / d0), s))
        pos = sc_center + nrm * dist
        tgt = _lerp_vec(t0, cam_spec.get("end_target", tuple(sc_center)), s)
    elif traj == "linear_dolly":
        s = eval_3d_speed(prof or "linear_dolly", u, cam_spec)
        pos = _lerp_vec(p0, p1, s)
        tgt = _lerp_vec(t0, t1, s)
    else:
        s = eval_3d_speed(prof or "smootherstep", u, cam_spec)
        if mid_p:
            w0, w1, w2 = (1 - s) ** 2, 2 * (1 - s) * s, s ** 2
            pos = Vector(p0) * w0 + Vector(mid_p) * w1 + Vector(p1) * w2
        else:
            pos = _lerp_vec(p0, p1, s)
            pos = Vector((pos.x, pos.y + math.sin(max(0.0, min(1.0, s)) * math.pi) * arc_y, pos.z))

        if mid_t:
            w0, w1, w2 = (1 - s) ** 2, 2 * (1 - s) * s, s ** 2
            tgt = Vector(t0) * w0 + Vector(mid_t) * w1 + Vector(t1) * w2
        else:
            tgt = _lerp_vec(t0, t1, s)

    if traj != "dolly_zoom_push" and "lens_end" in cam_spec:
        l0 = max(10.0, float(cam_spec.get("lens_start", base_lens)))
        l1 = max(10.0, float(cam_spec["lens_end"]))
        lens_s = eval_3d_speed(prof or "apple_smooth", u, cam_spec)
        lens_mm = max(10.0, l0 * math.pow(max(1e-4, l1 / l0), lens_s))

    return (float(pos.x), float(pos.y), float(pos.z)), (float(tgt.x), float(tgt.y), float(tgt.z)), float(lens_mm)


def eval_3d_camera_state(cam_spec: dict, u: float) -> dict:
    """Evaluate complete 3D state `{pos, target, lens_mm, roll_deg}` at normalized progress `u`."""
    pos, tgt, lens_mm = eval_3d_camera_pose(cam_spec, u)
    return {
        "pos": pos,
        "target": tgt,
        "lens_mm": lens_mm,
        "roll_deg": float(eval_3d_camera_roll_deg(cam_spec, u)),
    }


def _set_bezier_handles(fcurves):
    for fc in fcurves:
        for kp in fc.keyframe_points:
            kp.interpolation = "BEZIER"
            kp.handle_left_type = "AUTO_CLAMPED"
            kp.handle_right_type = "AUTO_CLAMPED"


def setup_camera_and_dof(scene, shot: dict) -> tuple[bpy.types.Object, bpy.types.Object]:
    """Create camera with 3D trajectory + animated DOF FocusTarget empty."""
    cam_spec = shot["camera"]
    cam_data = bpy.data.cameras.new("StudioCamera")
    cam_data.lens = resolve_initial_lens_mm(cam_spec)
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

    traj = cam_spec.get("trajectory", "spline")
    is_overhead = (traj == "overhead_knolling_drop")
    has_roll = (
        traj in ("horizon_roll_settle", "overhead_knolling_drop")
        or abs(float(cam_spec.get("start_roll_deg", 0.0))) > 1e-4
        or abs(float(cam_spec.get("end_roll_deg", 0.0))) > 1e-4
    )

    if is_overhead:
        motion_obj = cam
    elif has_roll:
        # Roll rotates cleanly around local -Z optical axis without breaking TRACK_TO aim!
        rig_empty = bpy.data.objects.new("Studio_CamRig", None)
        rig_empty.empty_display_type = "PLAIN_AXES"
        rig_empty.empty_display_size = 0.01
        scene.collection.objects.link(rig_empty)
        cam.parent = rig_empty
        cam.location = (0.0, 0.0, 0.0)
        motion_obj = rig_empty
    else:
        motion_obj = cam

    if not is_overhead:
        # Decouple camera aim from DOF focus sweep on rack_focus_static so framing stays locked!
        if traj == "rack_focus_static":
            aim_empty = bpy.data.objects.new("Studio_AimTarget", None)
            aim_empty.empty_display_type = "PLAIN_AXES"
            aim_empty.empty_display_size = 0.01
            aim_empty.location = Vector(cam_spec.get("aim_target", cam_spec["start_target"]))
            scene.collection.objects.link(aim_empty)
            track_target = aim_empty
        else:
            track_target = focus_empty

        # Track-to constraint keeps lens aimed smoothly at target even at sub-frames!
        track = motion_obj.constraints.new("TRACK_TO")
        track.target = track_target
        track.track_axis = "TRACK_NEGATIVE_Z"
        track.up_axis = "UP_Y"

    cam_data.dof.use_dof = True
    cam_data.dof.focus_object = focus_empty
    default_fstop = 2.0 if traj == "edge_skim_macro" else 4.5
    cam_data.dof.aperture_fstop = float(cam_spec.get("fstop", default_fstop))

    bf_start = shot["blender_frame_start"]
    bf_end = shot["blender_frame_end"]
    pad_pre = shot["motion_pad_before"]
    pad_post = shot["motion_pad_after"]
    dur = max(1, bf_end - bf_start)
    m_start_bf = bf_start + int(cam_spec.get("motion_start_local_frame", 0))
    m_end_bf = bf_start + int(cam_spec.get("motion_end_local_frame", dur))
    if m_end_bf <= m_start_bf:
        m_end_bf = m_start_bf

    # Sample densely (every frame + padding outside [1..N]) so sub-frame shutter evaluation is exact!
    dynamic_lens = (
        traj == "dolly_zoom_push"
        or "lens_end" in cam_spec
        or "lens_start" in cam_spec
    )
    for bf in range(bf_start - pad_pre, bf_end + pad_post + 1):
        if m_end_bf == m_start_bf:
            u = 0.0
        elif m_start_bf > bf_start and bf <= m_start_bf:
            u = 0.0
        elif m_end_bf < bf_end and bf >= m_end_bf:
            u = 1.0
        else:
            u = (bf - m_start_bf) / max(1, m_end_bf - m_start_bf)
        pos_xyz, tgt_xyz, lens_mm = eval_3d_camera_pose(cam_spec, u)
        motion_obj.location = Vector(pos_xyz)
        motion_obj.keyframe_insert(data_path="location", frame=bf)
        focus_empty.location = Vector(tgt_xyz)
        focus_empty.keyframe_insert(data_path="location", frame=bf)
        if has_roll:
            roll_deg = eval_3d_camera_roll_deg(cam_spec, u)
            cam.rotation_euler = (0.0, 0.0, math.radians(roll_deg))
            cam.keyframe_insert(data_path="rotation_euler", frame=bf)
        if dynamic_lens:
            cam_data.lens = lens_mm
            cam_data.keyframe_insert(data_path="lens", frame=bf)

    if motion_obj.animation_data and motion_obj.animation_data.action:
        _set_bezier_handles(motion_obj.animation_data.action.fcurves)
    if cam.animation_data and cam.animation_data.action:
        _set_bezier_handles(cam.animation_data.action.fcurves)
    if focus_empty.animation_data and focus_empty.animation_data.action:
        _set_bezier_handles(focus_empty.animation_data.action.fcurves)
    if dynamic_lens and cam_data.animation_data and cam_data.animation_data.action:
        _set_bezier_handles(cam_data.animation_data.action.fcurves)

    return cam, focus_empty


def eval_sweep_light_progress(shot: dict, bframe: int) -> float:
    """Evaluate normalized `[0, 1]` 3D sweep-light progress at Blender frame `bframe` for hybrid UI light sync."""
    sw = shot["studio"]["sweep_light"]
    bf_end = int(shot["blender_frame_end"])
    sw_bf_start = int(sw.get("start_local_frame", 0)) + 1
    sw_bf_end = int(sw.get("end_local_frame", bf_end - 1)) + 1
    sw_dur = max(1, sw_bf_end - sw_bf_start)
    phase_shift = float(sw.get("phase_shift", 0.0))
    u = ((int(bframe) - sw_bf_start) / sw_dur) + phase_shift
    return float(_smootherstep(max(0.0, min(1.0, u))))


def export_sweep_sync_track(shot: dict, out_path: Path | str) -> Path:
    """Export per-frame normalized 3D sweep_light progress (`sweep_sync_track.json`) to drive software `--apf-sweep`."""
    bf_start = int(shot["blender_frame_start"])
    bf_end = int(shot["blender_frame_end"])
    frames = [round(eval_sweep_light_progress(shot, bf), 6) for bf in range(bf_start, bf_end + 1)]
    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps({
        "shot_id": shot.get("id", "shot"),
        "frame_start": bf_start,
        "frame_end": bf_end,
        "frames": frames,
    }, indent=2), encoding="utf-8")
    return out_p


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
        telemetry[iid] = {
            "button_frames": {},
            "rotor_rad_per_sec": {},
            "button_depth_mm_by_bframe": {},
            "omega_by_bframe": {},
        }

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
                    if bf_start <= bf <= bf_end:
                        telemetry[iid]["button_depth_mm_by_bframe"][str(bf)] = round(travel * depth * 1000.0, 4)
                    btn_obj.location = base_loc + axis * (travel * depth)
                    btn_obj.keyframe_insert(data_path="location", frame=bf)

                if btn_obj.animation_data and btn_obj.animation_data.action:
                    _set_bezier_handles(btn_obj.animation_data.action.fcurves)

        # 2. Monotonic Non-Wrapping Rotor Angular Velocity Integration (true Cycles 180-deg shutter blur!)
        piv = inst.get("rotor_pivot")
        if piv:
            rotor_evs = sorted([e for e in inst_events if e["role"] == "rotor"], key=lambda x: x["blender_frame"])
            # Default speed profile (rad/s) — illustrative rotational motion unless tachometer-measured
            base_omega = float(
                inst.get(
                    "initial_rad_per_sec",
                    kin.get("initial_rad_per_sec", kin.get("rotor_base_rad_per_sec", 12.0)),
                )
            )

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
                omega_now = round(omega_at(bf), 2)
                if bf_start <= bf <= bf_end:
                    telemetry[iid]["omega_by_bframe"][str(bf)] = omega_now
                if bf in (bf_start, (bf_start + bf_end) // 2, bf_end):
                    telemetry[iid]["rotor_rad_per_sec"][f"local_{bf - 1}"] = omega_now
                for sub in range(substeps):
                    angle += omega_at(bf + sub / substeps) * (dt / substeps)

            if spin_empty.animation_data and spin_empty.animation_data.action:
                for fc in spin_empty.animation_data.action.fcurves:
                    for kp in fc.keyframe_points:
                        kp.interpolation = "LINEAR"

    return telemetry
