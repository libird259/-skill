#!/usr/bin/env python3
"""Unified Blender 4.5+ Cycles OptiX + AgX Studio Library & Template (v3.0).

Product-agnostic building blocks for Apple-Keynote-grade 1080p60 hardware & multi-device shots:
  - Fast, clean RTX OptiX + AgX profile (20-24 samples, adaptive 0.032, max_bounces 4, OPTIX denoiser, JPEG q=96)
  - Seamless obsidian infinity studio table (scale 900x900, low world bg_str=0.02 -> zero horizon band)
  - Generic glTF/GLB cleanup (vertex weld, sharp angle normals, BEVEL + WEIGHTED_NORMAL)
  - Sculpted 3D Brushed Titanium Smartphone rig (SDF rounded bezel + live 60fps image-sequence screen)
  - Sculpted 3D Machined Aluminum Desktop Display rig
  - Resumable frame-by-frame sequence renderer with mandatory `--test` 2-still inspection mode

Import from project render scripts:
  sys.path.insert(0, "<skill_dir>/scripts")
  import cycles_studio_template as cs
"""
from pathlib import Path
import math
import time
import bpy
from mathutils import Vector, Matrix


def smoothstep(e0: float, e1: float, x: float) -> float:
    t = max(0.0, min(1.0, (x - e0) / max(1e-9, e1 - e0)))
    return t * t * (3.0 - 2.0 * t)


def smootherstep(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * t * (t * (6.0 * t - 15.0) + 10.0)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def setup_cycles_scene(
    samples: int = 22,
    threshold: float = 0.032,
    exposure: float = -0.95,
    motion_blur: bool = True,
    shutter: float = 0.42,
    bg_val=(0.03, 0.035, 0.045),
    bg_str: float = 0.02,
    width: int = 1920,
    height: int = 1080,
    fps: int = 60,
):
    """Reset Blender to a clean Cycles GPU OptiX + AgX studio scene."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    prefs = bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
        try:
            prefs.compute_device_type = backend
            prefs.refresh_devices()
            devs = [d for d in prefs.devices if d.type == backend]
            if devs:
                for d in prefs.devices:
                    d.use = (d.type == backend)
                scene.cycles.device = "GPU"
                break
        except Exception:
            continue

    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    try:
        scene.cycles.denoiser = "OPTIX"
    except Exception:
        pass
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = threshold
    scene.cycles.max_bounces = 4
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 2
    scene.cycles.transmission_bounces = 1
    scene.cycles.volume_bounces = 0
    scene.cycles.transparent_max_bounces = 4
    scene.render.use_persistent_data = True

    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.fps = fps
    scene.render.image_settings.file_format = "JPEG"
    scene.render.image_settings.quality = 96
    scene.render.image_settings.color_mode = "RGB"

    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = exposure

    scene.render.use_motion_blur = motion_blur
    scene.render.motion_blur_shutter = shutter
    scene.render.motion_blur_position = "CENTER"

    world = bpy.data.worlds.new("StudioWorld")
    scene.world = world
    world.use_nodes = True
    wbg = world.node_tree.nodes.get("Background")
    wbg.inputs[0].default_value = (*bg_val, 1.0)
    wbg.inputs[1].default_value = bg_str
    return scene


def make_mat(name, color, metal, rough, grain=0.0, coat=0.0, aniso=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    n = m.node_tree.nodes
    link = m.node_tree.links.new
    p = n.get("Principled BSDF")
    p.inputs["Base Color"].default_value = (*color, 1.0)
    p.inputs["Metallic"].default_value = metal
    p.inputs["Roughness"].default_value = rough
    p.inputs["Coat Weight"].default_value = coat
    p.inputs["Coat Roughness"].default_value = 0.24
    if aniso > 0 and "Anisotropic" in p.inputs:
        p.inputs["Anisotropic"].default_value = aniso
    if grain > 0:
        coords = n.new("ShaderNodeTexCoord")
        noise = n.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 1450.0
        noise.inputs["Detail"].default_value = 2.0
        link(coords.outputs["Object"], noise.inputs["Vector"])
        bump = n.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.16
        bump.inputs["Distance"].default_value = grain
        link(noise.outputs["Fac"], bump.inputs["Height"])
        link(bump.outputs[0], p.inputs["Normal"])
        roughmap = n.new("ShaderNodeMapRange")
        roughmap.inputs["To Min"].default_value = max(0.05, rough - 0.05)
        roughmap.inputs["To Max"].default_value = min(0.95, rough + 0.055)
        link(noise.outputs["Fac"], roughmap.inputs["Value"])
        link(roughmap.outputs["Result"], p.inputs["Roughness"])
    return m


def make_studio_palette():
    """Generic industrial-design material library calibrated for AgX."""
    return {
        "silver_ceramic": make_mat("SilverCeramic", (0.56, 0.54, 0.53), 0.91, 0.325, 0.00038),
        "graphite": make_mat("AnodizedGraphite", (0.24, 0.25, 0.28), 0.89, 0.37, 0.00035),
        "satin_grey": make_mat("SatinGrey", (0.36, 0.36, 0.40), 0.88, 0.32, 0.00028),
        "steel": make_mat("MachinedSteel", (0.64, 0.66, 0.69), 0.98, 0.18, 0.00007),
        "black": make_mat("ShadowInterior", (0.010, 0.011, 0.015), 0.12, 0.64),
        "smoked_glass": make_mat("SmokedGlass", (0.004, 0.007, 0.011), 0.16, 0.18, 0.0, 0.40),
        "table_slate": make_mat("GraphiteStudioTable", (0.024, 0.027, 0.033), 0.04, 0.54, 0.00012, 0.06),
        "titanium": make_mat("NaturalTitanium", (0.58, 0.55, 0.52), 0.95, 0.23, 0.00014, 0.15, aniso=0.65),
        "aluminum": make_mat("MachinedAluminum", (0.66, 0.67, 0.69), 0.94, 0.24, 0.00012, 0.12, aniso=0.45),
        "matte_black": make_mat("MatteSilicone", (0.032, 0.034, 0.039), 0.02, 0.62, 0.00022, 0.04),
        "amber_accent": make_mat("AnodizedAmber", (0.58, 0.32, 0.12), 0.82, 0.28, 0.00016, 0.14),
    }


def bevel(obj, width: float, segments: int = 3):
    m = obj.modifiers.new("Bevel", "BEVEL")
    m.width = width
    m.segments = segments
    m.limit_method = "ANGLE"
    m.angle_limit = 0.34
    m.harden_normals = True
    wn = obj.modifiers.new("WNormal", "WEIGHTED_NORMAL")
    wn.keep_sharp = True


def add_box(name, loc, dims, mat, width=0.0, parent=None):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.object
    o.name = name
    o.dimensions = dims
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    o.data.materials.append(mat)
    if width:
        bevel(o, width)
    if parent:
        o.parent = parent
    return o


def add_cyl(name, loc, r, d, mat, verts=72, parent=None):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=d, location=loc)
    o = bpy.context.object
    o.name = name
    o.data.materials.append(mat)
    for face in o.data.polygons:
        face.use_smooth = abs(face.normal.z) < 0.5
    bevel(o, min(0.0015, d * 0.17), 3)
    if parent:
        o.parent = parent
    return o


def add_ring(name, loc, r, tube, mat, parent=None):
    bpy.ops.mesh.primitive_torus_add(
        major_radius=r, minor_radius=tube, major_segments=112, minor_segments=14, location=loc
    )
    o = bpy.context.object
    o.name = name
    o.data.materials.append(mat)
    for face in o.data.polygons:
        face.use_smooth = True
    if parent:
        o.parent = parent
    return o


def add_studio_table(mat, z: float = 0.0):
    bpy.ops.mesh.primitive_plane_add(size=2, location=(0, 0, z))
    floor = bpy.context.object
    floor.name = "SharedStudioTable"
    floor.scale = (900, 900, 1)
    floor.data.materials.append(mat)
    return floor


def add_area(scene, name, loc, target, w, h, watts, color=(1.0, 0.97, 0.94)):
    ld = bpy.data.lights.new(name, "AREA")
    ld.shape = "RECTANGLE"
    ld.size = w
    ld.size_y = h
    ld.energy = watts
    ld.color = color
    lo = bpy.data.objects.new(name, ld)
    scene.collection.objects.link(lo)
    lo.location = loc
    lo.rotation_euler = (Vector(target) - lo.location).to_track_quat("-Z", "Y").to_euler()
    return lo


def make_rounded_mask_nodes(nt, aspect: float, radius: float):
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["UV"], sep.inputs["Vector"])

    def mnode(op, a, b=None):
        nd = nt.nodes.new("ShaderNodeMath")
        nd.operation = op
        if isinstance(a, (int, float)):
            nd.inputs[0].default_value = a
        else:
            nt.links.new(a, nd.inputs[0])
        if b is not None:
            if isinstance(b, (int, float)):
                nd.inputs[1].default_value = b
            else:
                nt.links.new(b, nd.inputs[1])
        return nd.outputs["Value"]

    dx = mnode("SUBTRACT", mnode("MULTIPLY", mnode("ABSOLUTE", mnode("SUBTRACT", sep.outputs["X"], 0.5)), aspect), aspect * 0.5 - radius)
    dy = mnode("SUBTRACT", mnode("ABSOLUTE", mnode("SUBTRACT", sep.outputs["Y"], 0.5)), 0.5 - radius)
    qx = mnode("MAXIMUM", dx, 0.0)
    qy = mnode("MAXIMUM", dy, 0.0)
    dist = mnode("SQRT", mnode("ADD", mnode("MULTIPLY", qx, qx), mnode("MULTIPLY", qy, qy)))
    inside = mnode("LESS_THAN", dist, radius)
    return tc, inside


def build_phone_rig(scene, titanium_mat, screen_first_path, frame_count: int = 1, emission: float = 1.55, is_sequence: bool = True, scale: float = 1.0):
    """Generic sculpted 3D Brushed Titanium Smartphone rig (SDF rounded bezel + live screen)."""
    phone_root = bpy.data.objects.new("PhoneRoot", None)
    scene.collection.objects.link(phone_root)

    PW, PH, PD = 1.02 * scale, 2.21 * scale, 0.095 * scale
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 0))
    chassis = bpy.context.object
    chassis.name = "PhoneTitaniumFrame"
    chassis.dimensions = (PW, PD, PH)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    bpy.context.view_layer.objects.active = chassis
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="DESELECT")
    bpy.ops.mesh.select_mode(type="EDGE")
    bpy.ops.object.mode_set(mode="OBJECT")
    for e in chassis.data.edges:
        v0 = chassis.data.vertices[e.vertices[0]].co
        v1 = chassis.data.vertices[e.vertices[1]].co
        if abs(v0.x - v1.x) < 1e-4 and abs(v0.z - v1.z) < 1e-4:
            e.select = True
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.bevel(offset=0.148 * scale, segments=14, affect="EDGES")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.bevel(offset=0.014 * scale, segments=4, affect="EDGES", clamp_overlap=True)
    bpy.ops.object.mode_set(mode="OBJECT")
    for p in chassis.data.polygons:
        p.use_smooth = True
    chassis.data.set_sharp_from_angle(angle=math.radians(38))
    chassis.data.materials.append(titanium_mat)
    chassis.parent = phone_root

    for bx, bz, bh in [
        (-PW / 2 - 0.008 * scale, 0.58 * scale, 0.085 * scale),
        (-PW / 2 - 0.008 * scale, 0.36 * scale, 0.165 * scale),
        (-PW / 2 - 0.008 * scale, 0.14 * scale, 0.165 * scale),
        (PW / 2 + 0.008 * scale, 0.28 * scale, 0.24 * scale),
    ]:
        add_box("SideBtn", (bx, 0.0, bz), (0.018 * scale, 0.028 * scale, bh), titanium_mat, 0.003 * scale, parent=phone_root)

    SW = PW - 0.056 * scale
    SH = SW * (844.0 / 390.0)
    bpy.ops.mesh.primitive_plane_add(size=1, location=(0, -PD / 2 - 0.0015 * scale, 0))
    scr_obj = bpy.context.object
    scr_obj.name = "PhoneDisplay"
    scr_obj.rotation_euler = (math.radians(90), 0, 0)
    scr_obj.scale = (SW, SH, 1.0)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    scr_obj.parent = phone_root

    bpy.ops.mesh.primitive_plane_add(size=1, location=(0, -PD / 2 - 0.0006 * scale, 0))
    bez_obj = bpy.context.object
    bez_obj.name = "PhoneBezel"
    bez_obj.rotation_euler = (math.radians(90), 0, 0)
    bez_obj.scale = (PW - 0.026 * scale, PH - 0.026 * scale, 1.0)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    bez_obj.parent = phone_root

    bez_mat = bpy.data.materials.new("PhoneBezelMat")
    bez_mat.use_nodes = True
    bn, bl = bez_mat.node_tree.nodes, bez_mat.node_tree.links.new
    bn.clear()
    b_out = bn.new("ShaderNodeOutputMaterial")
    b_mix = bn.new("ShaderNodeMixShader")
    b_trans = bn.new("ShaderNodeBsdfTransparent")
    b_bsdf = bn.new("ShaderNodeBsdfPrincipled")
    b_bsdf.inputs["Base Color"].default_value = (0.005, 0.006, 0.009, 1.0)
    b_bsdf.inputs["Roughness"].default_value = 0.06
    b_bsdf.inputs["Coat Weight"].default_value = 1.0
    _, b_mask = make_rounded_mask_nodes(bez_mat.node_tree, (PW - 0.026 * scale) / (PH - 0.026 * scale), 0.062)
    bl(b_mask, b_mix.inputs["Fac"])
    bl(b_trans.outputs["BSDF"], b_mix.inputs[1])
    bl(b_bsdf.outputs["BSDF"], b_mix.inputs[2])
    bl(b_mix.outputs["Shader"], b_out.inputs["Surface"])
    bez_obj.data.materials.append(bez_mat)

    scr_mat = bpy.data.materials.new("PhoneScreenMat")
    scr_mat.use_nodes = True
    sn, sl = scr_mat.node_tree.nodes, scr_mat.node_tree.links.new
    sn.clear()
    s_out = sn.new("ShaderNodeOutputMaterial")
    s_mix_alpha = sn.new("ShaderNodeMixShader")
    s_trans = sn.new("ShaderNodeBsdfTransparent")
    s_em = sn.new("ShaderNodeEmission")
    s_em.inputs["Strength"].default_value = emission
    s_gloss = sn.new("ShaderNodeBsdfGlossy")
    s_gloss.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    s_gloss.inputs["Roughness"].default_value = 0.04
    s_fres = sn.new("ShaderNodeFresnel")
    s_fres.inputs["IOR"].default_value = 1.46
    s_mix_ref = sn.new("ShaderNodeMixShader")
    s_scale_ref = sn.new("ShaderNodeMath")
    s_scale_ref.operation = "MULTIPLY"
    s_scale_ref.inputs[1].default_value = 0.14
    s_tex = sn.new("ShaderNodeTexImage")
    img = bpy.data.images.load(str(screen_first_path))
    if is_sequence:
        img.source = "SEQUENCE"
        s_tex.image_user.frame_duration = frame_count
        s_tex.image_user.frame_start = 1
        s_tex.image_user.frame_offset = -1
        s_tex.image_user.use_auto_refresh = True
    s_tex.image = img

    s_tc, s_mask = make_rounded_mask_nodes(scr_mat.node_tree, SW / SH, 0.056)
    sl(s_tc.outputs["UV"], s_tex.inputs["Vector"])
    sl(s_tex.outputs["Color"], s_em.inputs["Color"])
    sl(s_fres.outputs["Fac"], s_scale_ref.inputs[0])
    sl(s_scale_ref.outputs["Value"], s_mix_ref.inputs["Fac"])
    sl(s_em.outputs["Emission"], s_mix_ref.inputs[1])
    sl(s_gloss.outputs["BSDF"], s_mix_ref.inputs[2])
    sl(s_mask, s_mix_alpha.inputs["Fac"])
    sl(s_trans.outputs["BSDF"], s_mix_alpha.inputs[1])
    sl(s_mix_ref.outputs["Shader"], s_mix_alpha.inputs[2])
    sl(s_mix_alpha.outputs["Shader"], s_out.inputs["Surface"])
    scr_obj.data.materials.append(scr_mat)

    return {"root": phone_root, "tex_node": s_tex, "PW": PW, "PH": PH, "PD": PD}


def build_studio_display_rig(scene, aluminum_mat, black_mat, screen_path, emission: float = 1.42):
    """Generic machined-aluminum desktop Studio Display rig resting cleanly at local z=0."""
    disp_root = bpy.data.objects.new("StudioDisplayRoot", None)
    scene.collection.objects.link(disp_root)

    DW = 2.75
    DH = DW * (1560.0 / 2240.0)
    DD = 0.068
    z_center = DH / 2.0 + 0.44

    add_box("DisplayChassis", (0, 0, z_center), (DW + 0.11, DD, DH + 0.11), aluminum_mat, 0.014, parent=disp_root)
    add_box("DisplayBezel", (0, -DD / 2.0 - 0.002, z_center), (DW + 0.06, 0.004, DH + 0.06), black_mat, 0.003, parent=disp_root)
    stem = add_box("DisplayStem", (0, 0.06, 0.36), (0.30, 0.026, 0.72), aluminum_mat, 0.004, parent=disp_root)
    stem.rotation_euler = (math.radians(-7.0), 0, 0)
    add_box("DisplayFoot", (0, -0.02, 0.012), (0.88, 0.48, 0.024), aluminum_mat, 0.005, parent=disp_root)

    bpy.ops.mesh.primitive_plane_add(size=1, location=(0, -DD / 2.0 - 0.006, z_center))
    scr = bpy.context.object
    scr.name = "DisplayScreen"
    scr.rotation_euler = (math.radians(90), 0, 0)
    scr.scale = (DW, DH, 1.0)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    scr.parent = disp_root

    smat = bpy.data.materials.new("DisplayScreenMat")
    smat.use_nodes = True
    sn, sl = smat.node_tree.nodes, smat.node_tree.links.new
    sn.clear()
    s_out = sn.new("ShaderNodeOutputMaterial")
    s_em = sn.new("ShaderNodeEmission")
    s_em.inputs["Strength"].default_value = emission
    s_gloss = sn.new("ShaderNodeBsdfGlossy")
    s_gloss.inputs["Roughness"].default_value = 0.05
    s_fres = sn.new("ShaderNodeFresnel")
    s_fres.inputs["IOR"].default_value = 1.46
    s_scale = sn.new("ShaderNodeMath")
    s_scale.operation = "MULTIPLY"
    s_scale.inputs[1].default_value = 0.12
    s_mix = sn.new("ShaderNodeMixShader")
    s_tex = sn.new("ShaderNodeTexImage")
    s_tex.image = bpy.data.images.load(str(screen_path))
    sl(s_tex.outputs["Color"], s_em.inputs["Color"])
    sl(s_fres.outputs["Fac"], s_scale.inputs[0])
    sl(s_scale.outputs["Value"], s_mix.inputs["Fac"])
    sl(s_em.outputs["Emission"], s_mix.inputs[1])
    sl(s_gloss.outputs["BSDF"], s_mix.inputs[2])
    sl(s_mix.outputs["Shader"], s_out.inputs["Surface"])
    scr.data.materials.append(smat)

    return {"root": disp_root, "tex_node": s_tex}


def make_emissive_screen_mat(name, first_img_path, frame_count=1, emission=2.4, pixel_nearest=True, is_sequence=True):
    """Emissive hardware OLED/LCD shader with dark smoked polarizer glass & clearcoat."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    n, link = m.node_tree.nodes, m.node_tree.links.new
    n.clear()
    out = n.new("ShaderNodeOutputMaterial")
    bsdf = n.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (0.004, 0.007, 0.011, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.08
    bsdf.inputs["Coat Weight"].default_value = 0.85
    tex = n.new("ShaderNodeTexImage")
    img = bpy.data.images.load(str(first_img_path))
    if is_sequence:
        img.source = "SEQUENCE"
        tex.image_user.frame_duration = frame_count
        tex.image_user.frame_start = 1
        tex.image_user.frame_offset = -1
        tex.image_user.use_auto_refresh = True
    tex.image = img
    if pixel_nearest:
        tex.interpolation = "Closest"
    link(tex.outputs["Color"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = emission
    link(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return m, tex


def make_camera(scene, lens: float = 45, fstop: float = 5.6, shift_y: float = 0.0):
    cd = bpy.data.cameras.new("CinemaLens")
    cam = bpy.data.objects.new("Camera", cd)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cd.lens = lens
    cd.sensor_width = 36
    cd.shift_y = shift_y
    cd.clip_start = 0.02
    cd.clip_end = 150
    cd.dof.use_dof = True
    cd.dof.aperture_fstop = fstop
    return cam, cd


def set_linear_fcurves(obj):
    if obj.animation_data and obj.animation_data.action:
        for fc in obj.animation_data.action.fcurves:
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"


def eval_linear_dolly(u: float, ramp: float = 0.22) -> float:
    """C2-smooth linear-cruise dolly progress s(u) in [0, 1].

    - [0, ramp]: smooth ease-in from zero velocity & zero acceleration.
    - [ramp, 1 - ramp]: exact constant-speed linear cruise.
    - [1 - ramp, 1]: smooth ease-out to zero velocity & zero acceleration.
    """
    u = max(0.0, min(1.0, float(u)))
    r = max(0.01, min(0.49, float(ramp)))
    norm = 1.0 - r
    if u < r:
        return (0.5 * (u - (r / math.pi) * math.sin(math.pi * u / r))) / norm
    if u <= 1.0 - r:
        return (0.5 * r + (u - r)) / norm
    v = 1.0 - u
    return 1.0 - (0.5 * (v - (r / math.pi) * math.sin(math.pi * v / r))) / norm


def apply_linear_dolly_track(
    cam,
    cd,
    p0,
    p1,
    fixed_look_dir,
    frame_start: int,
    frame_end: int,
    ramp: float = 0.22,
    focus_target_p0=None,
    focus_target_p1=None,
):
    """Animate a genuine fixed-focal-length, fixed-orientation straight-line camera slider.

    Supports:
      - Lateral / diagonal hardware appearance & craft reveals (real specular glide + parallax)
      - Vertical software screen tracking parallel to a fixed 3D device screen plane
      - Straight-line push-in toward a next-act interaction hotspot
    """
    v0 = Vector(p0)
    v1 = Vector(p1)
    look_vec = Vector(fixed_look_dir).normalized()
    fixed_rot = look_vec.to_track_quat("-Z", "Y").to_euler()
    span = max(1, frame_end - frame_start)

    for f in range(frame_start, frame_end + 1):
        u = (f - frame_start) / span
        s = eval_linear_dolly(u, ramp=ramp)
        pos = v0.lerp(v1, s)
        cam.location = pos
        cam.rotation_euler = fixed_rot
        cam.keyframe_insert("location", frame=f)
        cam.keyframe_insert("rotation_euler", frame=f)
        if focus_target_p0 is not None and focus_target_p1 is not None:
            ft = Vector(focus_target_p0).lerp(Vector(focus_target_p1), s)
            cd.dof.focus_distance = max(0.1, (pos - ft).length)
            cd.dof.keyframe_insert("focus_distance", frame=f)
    return fixed_rot


def eval_asym_cruise(u: float, r_in: float = 0.14, r_out: float = 0.34) -> float:
    """C2-smooth asymmetric cruise curve: brisk fluid entry -> constant mid-glide -> generous decel landing."""
    u = max(0.0, min(1.0, float(u)))
    ri = max(0.01, min(0.45, float(r_in)))
    ro = max(0.01, min(0.55, float(r_out)))
    if ri + ro > 0.96:
        scale = 0.96 / (ri + ro)
        ri *= scale
        ro *= scale
    norm = 1.0 - 0.5 * (ri + ro)
    if u < ri:
        return (0.5 * (u - (ri / math.pi) * math.sin(math.pi * u / ri))) / norm
    if u <= 1.0 - ro:
        return (0.5 * ri + (u - ri)) / norm
    v = 1.0 - u
    return 1.0 - (0.5 * (v - (ro / math.pi) * math.sin(math.pi * v / ro))) / norm


def apply_shallow_arc_track(
    cam,
    cd,
    pivot_start,
    pivot_end,
    az_start_deg: float,
    az_end_deg: float,
    el_start_deg: float,
    el_end_deg: float,
    dist_start: float,
    dist_end: float,
    frame_start: int,
    frame_end: int,
    r_in: float = 0.14,
    r_out: float = 0.36,
):
    """Animate a real Cycles camera along a shallow 3D orbital arc (e.g. 12-20 deg) around a product corner.

    Gradually changes visible side-wall width vs. top-surface area and sweeps overhead strip highlights
    across machined chamfers, with brisk mid-motion and a generous ease-out landing on the hero detail.
    Azimuth 0 deg = directly in front (-Y); negative = front-left (-X, -Y); positive = front-right (+X, -Y).
    """
    p0 = Vector(pivot_start)
    p1 = Vector(pivot_end)
    span = max(1, frame_end - frame_start)

    for f in range(frame_start, frame_end + 1):
        u = (f - frame_start) / span
        s = eval_asym_cruise(u, r_in=r_in, r_out=r_out)
        az = math.radians(lerp(az_start_deg, az_end_deg, s))
        el = math.radians(lerp(el_start_deg, el_end_deg, s))
        dist = lerp(dist_start, dist_end, s)
        tgt = p0.lerp(p1, s)

        # Spherical offset around target (az=0 -> -Y, az<0 -> -X/-Y front-left)
        horiz = dist * math.cos(el)
        cam_pos = tgt + Vector((horiz * math.sin(az), -horiz * math.cos(az), dist * math.sin(el)))
        cam.location = cam_pos
        cam.rotation_euler = (tgt - cam_pos).to_track_quat("-Z", "Y").to_euler()
        cam.keyframe_insert("location", frame=f)
        cam.keyframe_insert("rotation_euler", frame=f)
        cd.dof.focus_distance = max(0.1, (cam_pos - tgt).length)
        cd.dof.keyframe_insert("focus_distance", frame=f)


def render_sequence_loop(
    scene,
    shot_name: str,
    total_frames: int,
    test_frames: list,
    seq_root: Path,
    test_root: Path,
    is_test: bool = False,
    start_frame: int = 1,
    end_frame: int = 0,
    per_frame_cb=None,
):
    """Render either 2 test stills (`is_test=True`) or resumable full JPEG sequence."""
    t0 = time.time()
    if is_test:
        test_root.mkdir(parents=True, exist_ok=True)
        for f in test_frames:
            if per_frame_cb:
                per_frame_cb(f)
            scene.frame_set(f)
            scene.render.filepath = str(test_root / f"{shot_name}_f{f:04d}.jpg")
            bpy.ops.render.render(write_still=True)
        print(f"[TEST {shot_name}] {len(test_frames)} stills done in {time.time() - t0:.1f}s -> {test_root}")
        return

    out_dir = seq_root / shot_name
    out_dir.mkdir(parents=True, exist_ok=True)
    f_start = max(1, start_frame)
    f_end = total_frames if end_frame <= 0 else min(total_frames, end_frame)
    rendered = 0
    for f in range(f_start, f_end + 1):
        out_p = out_dir / f"f_{f:04d}.jpg"
        if out_p.exists() and out_p.stat().st_size > 6000:
            continue
        if per_frame_cb:
            per_frame_cb(f)
        scene.frame_set(f)
        scene.render.filepath = str(out_p)
        bpy.ops.render.render(write_still=True)
        rendered += 1
        if rendered % 25 == 0 or f == f_end:
            el = time.time() - t0
            print(f"  [{shot_name}] frame {f}/{f_end} (new={rendered}, {el:.1f}s, {el / max(1, rendered):.2f} s/f)")
    print(f"[DONE {shot_name}] total {total_frames} frames (new={rendered} in {time.time() - t0:.1f}s) -> {out_dir}")
