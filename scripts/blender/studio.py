"""v3.0 Module 1: True Real-World-Scale Obsidian Studio & Physically Grounded Materials (Blender 4.5 LTS)."""
from __future__ import annotations
from pathlib import Path
import math

try:
    import bpy
    from mathutils import Matrix, Vector
except ImportError:  # Pure-Python helper inspection outside Blender
    bpy = None
    Matrix = None
    Vector = None


def resolve_cycles_render_settings(
    samples: int = 40,
    preview: bool = False,
    *,
    preserve_samples: bool = False,
) -> dict:
    """Resolve Cycles sampling, bounce caps, and adaptive threshold for final vs fast preview renders."""
    if isinstance(samples, bool) or not isinstance(samples, int) or samples < 1:
        raise ValueError(f"samples must be an integer >= 1 (got {samples!r})")
    is_prev = bool(preview)
    if is_prev:
        eff_samples = int(samples) if preserve_samples else max(8, int(samples) // 4)
        return {
            "preview": True,
            "samples": eff_samples,
            "adaptive_threshold": 0.05,
            "max_bounces": 3,
            "diffuse_bounces": 1,
            "glossy_bounces": 2,
            "transmission_bounces": 3,
            "transparent_max_bounces": 3,
        }
    return {
        "preview": False,
        "samples": int(samples),
        "adaptive_threshold": 0.015,
        "max_bounces": 8,
        "diffuse_bounces": 4,
        "glossy_bounces": 4,
        "transmission_bounces": 8,
        "transparent_max_bounces": 8,
    }


def configure_cycles_optix(
    scene,
    width: int,
    height: int,
    samples: int = 40,
    shutter_frames: float = 0.5,
    view_transform: str = "AgX",
    look: str = "AgX - Medium High Contrast",
    exposure: float = -0.35,
    allow_cpu_preview: bool = False,
    preview: bool = False,
    preserve_samples: bool = False,
    world_color: tuple[float, float, float, float] | list[float] | None = None,
    world_strength: float | None = None,
) -> dict:
    if bpy is None:
        raise RuntimeError("configure_cycles_optix requires Blender (`bpy`)")
    cfg = resolve_cycles_render_settings(samples, preview=preview, preserve_samples=preserve_samples)
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "OPTIX"
    prefs.refresh_devices()
    optix_devs = [d for d in prefs.devices if d.type == "OPTIX"]

    if optix_devs:
        for d in prefs.devices:
            d.use = (d.type == "OPTIX")
        scene.cycles.device = "GPU"
        active_backend = "OPTIX"
        active_names = [d.name for d in optix_devs]
    elif allow_cpu_preview:
        scene.cycles.device = "CPU"
        active_backend = "CPU_PREVIEW_ONLY"
        active_names = ["CPU"]
    else:
        raise RuntimeError("No OPTIX GPU device available; aborting final render.")

    scene.render.engine = "CYCLES"
    scene.cycles.samples = cfg["samples"]
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = cfg["adaptive_threshold"]
    scene.cycles.use_denoising = True
    try:
        scene.cycles.denoiser = "OPTIX" if active_backend == "OPTIX" else "OPENIMAGEDENOISE"
    except Exception:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"

    scene.cycles.max_bounces = cfg["max_bounces"]
    scene.cycles.diffuse_bounces = cfg["diffuse_bounces"]
    scene.cycles.glossy_bounces = cfg["glossy_bounces"]
    scene.cycles.transmission_bounces = cfg["transmission_bounces"]
    scene.cycles.transparent_max_bounces = cfg["transparent_max_bounces"]
    scene.cycles.sample_clamp_indirect = 8.0
    scene.render.use_persistent_data = True

    # Real physical Cycles 180-degree shutter motion blur
    scene.render.use_motion_blur = True
    scene.render.motion_blur_shutter = shutter_frames
    scene.render.motion_blur_position = "CENTER"

    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.fps = 60
    scene.render.fps_base = 1.0

    # Display-referred AgX color management for direct PNG preview/encode
    scene.view_settings.view_transform = view_transform
    scene.view_settings.look = look
    scene.view_settings.exposure = exposure
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.compression = 0

    # Dark Obsidian World (very low ambient so key/rim/strip lights and screens sculpt form)
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    if bg:
        wc = tuple(world_color) if world_color is not None else (0.008, 0.010, 0.014, 1.0)
        if len(wc) == 3:
            wc = (wc[0], wc[1], wc[2], 1.0)
        bg.inputs[0].default_value = wc
        bg.inputs[1].default_value = float(world_strength) if world_strength is not None else 0.10

    return {
        "backend": active_backend,
        "devices": active_names,
        "samples": cfg["samples"],
        "effective_samples": cfg["samples"],
        "preview": cfg["preview"],
        "cycles_settings": cfg,
    }


def build_pbr_material(name: str, spec: dict):
    """Build physically faithful Principled BSDF without turning real plastics into fake metal."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = nodes.get("Principled BSDF")

    rgb = spec["base_color"]
    bsdf.inputs["Base Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
    bsdf.inputs["Metallic"].default_value = float(spec["metallic"])
    rough = float(spec["roughness"])
    bsdf.inputs["Roughness"].default_value = rough
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = float(spec.get("specular_ior_level", 0.52))
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = float(spec.get("coat_weight", 0.0))
    if "Coat Roughness" in bsdf.inputs:
        bsdf.inputs["Coat Roughness"].default_value = float(spec.get("coat_roughness", 0.22))

    grain_scale = float(spec.get("grain_scale", 0.0))
    grain_str = float(spec.get("grain_strength", 0.0))
    if grain_scale > 0 and grain_str > 0:
        tc = nodes.new("ShaderNodeTexCoord")
        ns = nodes.new("ShaderNodeTexNoise")
        ns.inputs["Scale"].default_value = grain_scale
        ns.inputs["Detail"].default_value = 3.0
        ns.inputs["Roughness"].default_value = 0.55
        links.new(tc.outputs["Object"], ns.inputs["Vector"])

        bmp = nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = grain_str
        bmp.inputs["Distance"].default_value = 0.00018
        links.new(ns.outputs["Fac"], bmp.inputs["Height"])
        links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])

        rng = nodes.new("ShaderNodeMapRange")
        rng.inputs["To Min"].default_value = max(0.06, rough - 0.04)
        rng.inputs["To Max"].default_value = min(0.92, rough + 0.04)
        links.new(ns.outputs["Fac"], rng.inputs["Value"])
        links.new(rng.outputs["Result"], bsdf.inputs["Roughness"])
    return mat


def build_cover_glass_material(name: str, glass_spec: dict):
    """Real physical transmissive cover glass (baseline IOR 1.5, Coat Weight 1.0) with shadow-ray pass-through.

    Preserves 100% genuine Fresnel reflection, clearcoat sweep highlights, and glass refraction while
    preventing dark shadow-ray occlusion/fireflies over the recessed emissive OLED display.
    """
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = nodes.get("Principled BSDF")
    out = nodes.get("Material Output")

    bsdf.inputs["Base Color"].default_value = (0.98, 0.99, 1.0, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.0
    bsdf.inputs["Roughness"].default_value = float(glass_spec.get("roughness", 0.012))
    bsdf.inputs["IOR"].default_value = float(glass_spec.get("ior", 1.5))
    bsdf.inputs["Transmission Weight"].default_value = float(glass_spec.get("transmission_weight", 0.98))
    bsdf.inputs["Coat Weight"].default_value = float(glass_spec.get("coat_weight", 1.0))
    bsdf.inputs["Coat Roughness"].default_value = float(glass_spec.get("coat_roughness", 0.015))
    bsdf.inputs["Coat IOR"].default_value = float(glass_spec.get("ior", 1.5))

    lp = nodes.new("ShaderNodeLightPath")
    transp = nodes.new("ShaderNodeBsdfTransparent")
    transp.inputs["Color"].default_value = (0.97, 0.985, 1.0, 1.0)
    mix = nodes.new("ShaderNodeMixShader")
    links.new(lp.outputs["Is Shadow Ray"], mix.inputs["Fac"])
    links.new(bsdf.outputs["BSDF"], mix.inputs[1])
    links.new(transp.outputs["BSDF"], mix.inputs[2])
    links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return mat


def build_emissive_display_material(
    name: str,
    first_frame_png: Path,
    frame_duration: int,
    frame_offset: int,
    emission_strength: float,
    screen_off: bool = False,
):
    """Build frame-indexed sRGB image sequence emissive material (Blender 4.x safe!)."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = nodes.get("Principled BSDF")

    # Dark OLED polarizer base when pixels are black or screen_off
    bsdf.inputs["Base Color"].default_value = (0.008, 0.010, 0.013, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.0
    bsdf.inputs["Roughness"].default_value = 0.14
    bsdf.inputs["Specular IOR Level"].default_value = 0.35

    if not screen_off and first_frame_png.exists():
        img = bpy.data.images.load(str(first_frame_png.resolve()), check_existing=False)
        img.source = "SEQUENCE"
        img.colorspace_settings.name = "sRGB"

        tex = nodes.new("ShaderNodeTexImage")
        tex.image = img
        tex.extension = "CLIP"
        tex.interpolation = "Cubic"
        tex.image_user.use_auto_refresh = True
        tex.image_user.frame_duration = frame_duration
        tex.image_user.frame_start = 1
        tex.image_user.frame_offset = frame_offset
        tex.image_user.use_cyclic = False

        links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = float(emission_strength)
    else:
        bsdf.inputs["Emission Color"].default_value = (0.0, 0.0, 0.0, 1.0)
        bsdf.inputs["Emission Strength"].default_value = 0.0
    return mat


def _prep_mesh_preserve_author_intent(obj, bevel_m: float = 0.00025):
    """Weld coincident GLB split vertices and clean shading without adding fake geometry."""
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=1e-6)
    bpy.ops.object.mode_set(mode="OBJECT")
    if obj.data.has_custom_normals:
        bpy.ops.mesh.customdata_custom_splitnormals_clear()
    for poly in obj.data.polygons:
        poly.use_smooth = True
    obj.data.set_sharp_from_angle(angle=math.radians(36.0))
    if bevel_m > 0:
        bev = obj.modifiers.new("MicroChamfer", "BEVEL")
        bev.width = bevel_m
        bev.segments = 3
        bev.limit_method = "ANGLE"
        bev.angle_limit = math.radians(28.0)
        bev.harden_normals = True
        wn = obj.modifiers.new("WeightedNormals", "WEIGHTED_NORMAL")
        wn.keep_sharp = True


def _make_uv_plane(name: str, bounds: dict, mat, parent):
    mesh = bpy.data.meshes.new(name)
    orient = bounds.get("orientation", "top_z")
    if orient == "front_y":
        x0, x1 = bounds["x_min"], bounds["x_max"]
        z0, z1 = bounds["z_min"], bounds["z_max"]
        y = bounds["y_surface"]
        # Facing -Y (toward studio camera)
        verts = [(x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1)]
    else:
        x0, x1 = bounds["x_min"], bounds["x_max"]
        y0, y1 = bounds["y_min"], bounds["y_max"]
        z = bounds["z_surface"]
        verts = [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]
    mesh.from_pydata(verts, [], [(0, 1, 2, 3)])
    uv_layer = mesh.uv_layers.new(name="UVMap")
    uvs = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    for loop_idx, uv in enumerate(uvs):
        uv_layer.data[loop_idx].uv = uv
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.data.materials.append(mat)
    obj.parent = parent
    return obj


def _make_glass_slab(name: str, bounds: dict, thickness: float, mat, parent):
    orient = bounds.get("orientation", "top_z")
    if orient == "front_y":
        x0, x1 = bounds["x_min"] - 0.0002, bounds["x_max"] + 0.0002
        z0, z1 = bounds["z_min"] - 0.0002, bounds["z_max"] + 0.0002
        y_outer = bounds["y_surface"] - 0.00015 - thickness * 0.5
        loc = ((x0 + x1) * 0.5, y_outer, (z0 + z1) * 0.5)
        dims = (x1 - x0, thickness, z1 - z0)
    else:
        x0, x1 = bounds["x_min"] - 0.0002, bounds["x_max"] + 0.0002
        y0, y1 = bounds["y_min"] - 0.0002, bounds["y_max"] + 0.0002
        z_mid = bounds["z_surface"] + 0.00015 + thickness * 0.5
        loc = ((x0 + x1) * 0.5, (y0 + y1) * 0.5, z_mid)
        dims = (x1 - x0, y1 - y0, thickness)
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    obj.dimensions = dims
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    bev = obj.modifiers.new("GlassEdge", "BEVEL")
    bev.width = min(0.00012, thickness * 0.25)
    bev.segments = 2
    for poly in obj.data.polygons:
        poly.use_smooth = True
    obj.data.set_sharp_from_angle(angle=math.radians(35.0))
    obj.data.materials.append(mat)
    obj.parent = parent
    return obj


def load_product_instance(
    instance_id: str,
    product_entry: dict,
    project_root: Path,
    ui_first_frame: Path | None,
    ui_frame_duration: int,
    ui_frame_offset: int,
    screen_off: bool,
    location_m: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> dict:
    """Import real GLB at true real-world meters, bind roles, attach real screen + glass."""
    spec = product_entry["spec"]
    model_path = (project_root / product_entry["model_rel"]).resolve()
    scale = float(spec["units_to_meters"])
    z_off = float(spec.get("ground_z_offset_m", 0.0))

    root = bpy.data.objects.new(f"{instance_id}_Root", None)
    root.empty_display_type = "PLAIN_AXES"
    root.empty_display_size = 0.03
    bpy.context.scene.collection.objects.link(root)

    bpy.ops.object.select_all(action="DESELECT")
    bpy.ops.import_scene.gltf(filepath=str(model_path))
    imported = [o for o in bpy.context.selected_objects if o.type == "MESH"]
    if not imported:
        raise RuntimeError(f"No meshes imported from {model_path}")

    # Separate single multi-material GLB mesh cleanly by material slot
    parts_by_mat: dict[str, bpy.types.Object] = {}
    for mesh_obj in imported:
        bpy.context.view_layer.objects.active = mesh_obj
        bpy.ops.object.select_all(action="DESELECT")
        mesh_obj.select_set(True)
        if len(mesh_obj.data.materials) > 1:
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.mesh.separate(type="MATERIAL")
            bpy.ops.object.mode_set(mode="OBJECT")
        for sub in list(bpy.context.selected_objects):
            if sub.type != "MESH" or not sub.data.materials:
                continue
            slot_name = sub.data.materials[0].name
            sub.name = f"{instance_id}__{slot_name}"
            # Convert GLB coordinates into exact real-world meters preserving per-part local offset
            sub.scale = (sub.scale.x * scale, sub.scale.y * scale, sub.scale.z * scale)
            sub.location = (
                sub.location.x * scale,
                sub.location.y * scale,
                sub.location.z * scale + z_off,
            )
            bpy.context.view_layer.objects.active = sub
            bpy.ops.object.select_all(action="DESELECT")
            sub.select_set(True)
            bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
            parts_by_mat[slot_name] = sub

    # Apply physically faithful materials (plastic stays plastic, metal stays metal!)
    mat_specs = spec.get("materials", {})
    roles = spec.get("roles", {})
    display_slot = roles.get("display")
    for slot_name, obj in parts_by_mat.items():
        if slot_name == display_slot:
            # Hide original un-UV'd display placeholder mesh; replaced by exact UV-mapped emissive surface
            obj.hide_render = True
            obj.hide_viewport = True
            obj.parent = root
            continue
        ms = mat_specs.get(slot_name)
        if ms:
            obj.data.materials[0] = build_pbr_material(f"{instance_id}_{slot_name}", ms)
        bevel_w = 0.00022 if slot_name in (roles.get("body"), roles.get("lid")) else 0.00012
        _prep_mesh_preserve_author_intent(obj, bevel_m=bevel_w)
        obj.parent = root

    # Internal opaque baffle inside hollow box cavity (prevents floor light leaking through lid vents)
    if spec.get("internal_light_trap_m"):
        lt = spec["internal_light_trap_m"]
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=tuple(lt["center"]))
        trap = bpy.context.active_object
        trap.name = f"{instance_id}__InternalLightTrap"
        trap.dimensions = tuple(lt["dimensions"])
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        trap.data.materials.append(build_pbr_material(
            f"{instance_id}_LightTrapMat",
            {"material_class": "plastic_pla", "base_color": [0.012, 0.013, 0.016], "metallic": 0.0, "roughness": 0.72},
        ))
        trap.parent = root

    # Create dedicated Rotor Pivot Empty at exact real-world shaft center for smooth sub-frame spin
    rotor_obj = parts_by_mat.get(roles.get("rotor", ""))
    rotor_pivot = None
    kin = spec.get("kinematics", {})
    if rotor_obj and kin.get("rotor_pivot_m"):
        pv = Vector(kin["rotor_pivot_m"])
        axis = Vector(kin["rotor_axis_local"]).normalized()
        rotor_pivot = bpy.data.objects.new(f"{instance_id}__RotorPivot", None)
        rotor_pivot.empty_display_type = "ARROWS"
        rotor_pivot.empty_display_size = 0.015
        bpy.context.scene.collection.objects.link(rotor_pivot)
        # Align pivot local +Z along the exact motor shaft axis so local Z rotation spins cleanly!
        rot_quat = Vector((0.0, 0.0, 1.0)).rotation_difference(axis)
        rotor_pivot.location = pv
        rotor_pivot.rotation_mode = "QUATERNION"
        rotor_pivot.rotation_quaternion = rot_quat
        rotor_pivot.parent = root
        bpy.context.view_layer.update()

        # Re-parent rotor_obj under rotor_pivot keeping exact world transform
        world_m = rotor_obj.matrix_world.copy()
        rotor_obj.parent = rotor_pivot
        rotor_obj.matrix_parent_inverse = rotor_pivot.matrix_world.inverted()
        rotor_obj.matrix_world = world_m
        rotor_pivot.rotation_mode = "XYZ"

    # Build real UV-mapped emissive Display + physical thickness IOR 1.5 / Coat 1.0 Cover Glass
    disp_obj = None
    glass_obj = None
    dspec = spec.get("display_spec")
    if dspec and dspec.get("bounds_m"):
        b = dspec["bounds_m"]
        disp_mat = build_emissive_display_material(
            f"{instance_id}_DisplayMat",
            first_frame_png=ui_first_frame if ui_first_frame else Path("__none__"),
            frame_duration=ui_frame_duration,
            frame_offset=ui_frame_offset,
            emission_strength=float(dspec.get("emission_strength", 4.0)),
            screen_off=screen_off,
        )
        disp_obj = _make_uv_plane(
            f"{instance_id}__DisplaySurface",
            b, disp_mat, root,
        )
        cg = dspec.get("cover_glass")
        if cg:
            glass_mat = build_cover_glass_material(f"{instance_id}_CoverGlassMat", cg)
            glass_obj = _make_glass_slab(
                f"{instance_id}__CoverGlass",
                b, float(cg["thickness_m"]), glass_mat, root,
            )

    # Position the entire assembly in the studio (keeping Z=0 exact floor contact)
    root.location = Vector(location_m)
    root.rotation_euler = tuple(math.radians(a) for a in rotation_deg)
    bpy.context.view_layer.update()

    return {
        "instance_id": instance_id,
        "root": root,
        "parts": parts_by_mat,
        "button": parts_by_mat.get(roles.get("button", "")),
        "rotor": rotor_obj,
        "rotor_pivot": rotor_pivot,
        "display": disp_obj,
        "glass": glass_obj,
        "spec": spec,
    }


def build_obsidian_studio(scene, studio_spec: dict) -> dict:
    """Create Obsidian Studio cyclorama floor + broad soft key + negative fill + dynamic narrow sweep Area light."""
    # 1. Matte dark obsidian studio floor at exact Z = 0.0 (shows genuine contact shadows & screen bounce!)
    bpy.ops.mesh.primitive_plane_add(size=3.0, location=(0.0, 0.0, 0.0))
    floor = bpy.context.active_object
    floor.name = "Studio_ObsidianFloor"
    floor.data.materials.append(build_pbr_material(
        "ObsidianFloorMat",
        {
            "material_class": "plastic_pla",
            "base_color": studio_spec.get("floor_color", [0.024, 0.027, 0.033]),
            "metallic": 0.0,
            "roughness": studio_spec.get("floor_roughness", 0.48),
            "specular_ior_level": studio_spec.get("floor_specular", 0.42),
            "coat_weight": studio_spec.get("floor_coat_weight", 0.05),
            "coat_roughness": 0.35,
            "grain_scale": 800.0,
            "grain_strength": 0.03,
        },
    ))

    def add_area(name: str, loc, target, size_x: float, size_y: float, watts: float, color=(1.0, 0.98, 0.96), spread_deg: float = 120.0):
        ld = bpy.data.lights.new(name, "AREA")
        ld.shape = "RECTANGLE"
        ld.size = size_x
        ld.size_y = size_y
        ld.energy = watts
        ld.color = color
        if hasattr(ld, "spread"):
            ld.spread = math.radians(spread_deg)
        lo = bpy.data.objects.new(name, ld)
        scene.collection.objects.link(lo)
        lo.location = Vector(loc)
        lo.rotation_euler = (Vector(target) - lo.location).to_track_quat("-Z", "Y").to_euler()
        return lo

    # Broad soft key defining overall housing volume & contact shadow
    ks = studio_spec["key_light"]
    key_light = add_area(
        "Studio_KeySoftbox", ks["location"], ks["target"],
        ks["size_x"], ks["size_y"], ks["watts"], tuple(ks.get("color", [1.0, 0.97, 0.94])), ks.get("spread_deg", 110.0)
    )

    # Subtle cool back/rim light separating silhouette from obsidian background
    rs = studio_spec["rim_light"]
    rim_light = add_area(
        "Studio_RimStrip", rs["location"], rs["target"],
        rs["size_x"], rs["size_y"], rs["watts"], tuple(rs.get("color", [0.85, 0.92, 1.0])), rs.get("spread_deg", 85.0)
    )

    # Gentle low front fill so engraved text/front face retains dark-tone shadow detail
    fs = studio_spec["fill_light"]
    fill_light = add_area(
        "Studio_FrontFill", fs["location"], fs["target"],
        fs["size_x"], fs["size_y"], fs["watts"], tuple(fs.get("color", [0.90, 0.94, 1.0])), fs.get("spread_deg", 130.0)
    )

    # Animated narrow strip Area Light dedicated to sweeping a crisp highlight along the lid chamfer!
    sw = studio_spec["sweep_light"]
    sweep_light = add_area(
        "Studio_SweepNarrowStrip", sw["start_location"], sw["target"],
        sw["size_x"], sw["size_y"], sw["watts"], tuple(sw.get("color", [1.0, 0.99, 0.97])), sw.get("spread_deg", 42.0)
    )

    # Negative fill flag on opposite side to preserve crisp dark contrast on chamfers
    nf_spec = studio_spec.get("negative_fill") or {}
    nf_loc = tuple(nf_spec.get("location", (-0.55, -0.35, 0.30)))
    nf_target = tuple(nf_spec.get("target", (0.0, 0.0, 0.08)))
    nf_size = float(nf_spec.get("size", 0.9))
    bpy.ops.mesh.primitive_plane_add(size=nf_size, location=nf_loc)
    neg = bpy.context.active_object
    neg.name = "Studio_NegativeFillFlag"
    neg.rotation_euler = (Vector(nf_target) - neg.location).to_track_quat("-Z", "Y").to_euler()
    neg.data.materials.append(build_pbr_material(
        "NegFillVelvet",
        {"material_class": "rubber", "base_color": [0.002, 0.002, 0.002], "metallic": 0.0, "roughness": 0.98},
    ))
    neg.visible_camera = False

    # Optional architectural matte cyclorama backdrop behind +Y (smooth curve, zero horizon seam)
    cyc_obj = None
    cyc_spec = studio_spec.get("backdrop_cyc")
    if isinstance(cyc_spec, dict):
        y_start = float(cyc_spec.get("y_start", 0.28))
        y_wall = float(cyc_spec.get("y_wall", 0.68))
        z_top = float(cyc_spec.get("z_top", 0.95))
        cyc_w = float(cyc_spec.get("width", 3.0))
        arc_r = max(0.05, min(y_wall - y_start, z_top - 0.02))
        y_arc0 = y_wall - arc_r
        profile_yz: list[tuple[float, float]] = [(y_start, 0.0005)] if y_arc0 > y_start + 1e-4 else []
        n_arc = 12
        for ai in range(n_arc + 1):
            ang = (0.5 * math.pi) * (ai / n_arc)
            py = y_arc0 + arc_r * math.sin(ang)
            pz = 0.0005 + arc_r * (1.0 - math.cos(ang))
            profile_yz.append((py, pz))
        if z_top > arc_r + 0.001:
            profile_yz.append((y_wall, z_top))
        hx = 0.5 * cyc_w
        verts = []
        faces = []
        for py, pz in profile_yz:
            verts.append((-hx, py, pz))
            verts.append((hx, py, pz))
        for ri in range(len(profile_yz) - 1):
            b0 = ri * 2
            faces.append((b0, b0 + 1, b0 + 3, b0 + 2))
        cmesh = bpy.data.meshes.new("Studio_BackdropCycMesh")
        cmesh.from_pydata(verts, [], faces)
        cmesh.update()
        for poly in cmesh.polygons:
            poly.use_smooth = True
        cyc_obj = bpy.data.objects.new("Studio_BackdropCyc", cmesh)
        scene.collection.objects.link(cyc_obj)
        cyc_obj.data.materials.append(build_pbr_material(
            "StudioBackdropCycMat",
            {
                "material_class": "plastic_pla",
                "base_color": cyc_spec.get("base_color", [0.016, 0.019, 0.028]),
                "metallic": 0.0,
                "roughness": float(cyc_spec.get("roughness", 0.78)),
                "specular_ior_level": float(cyc_spec.get("specular_ior_level", 0.15)),
                "coat_weight": float(cyc_spec.get("coat_weight", 0.0)),
                "grain_scale": float(cyc_spec.get("grain_scale", 500.0)),
                "grain_strength": float(cyc_spec.get("grain_strength", 0.015)),
            },
        ))

    extra_lights = []
    for idx_xl, xl in enumerate(studio_spec.get("extra_lights") or []):
        lname = str(xl.get("name") or f"Studio_ExtraLight_{idx_xl}")
        extra_lights.append(
            add_area(
                lname,
                xl["location"],
                xl["target"],
                float(xl.get("size_x", 0.25)),
                float(xl.get("size_y", 0.25)),
                float(xl.get("watts", 0.5)),
                tuple(xl.get("color", [1.0, 0.98, 0.96])),
                float(xl.get("spread_deg", 85.0)),
            )
        )

    return {
        "floor": floor,
        "key_light": key_light,
        "rim_light": rim_light,
        "fill_light": fill_light,
        "sweep_light": sweep_light,
        "negative_fill": neg,
        "backdrop_cyc": cyc_obj,
        "extra_lights": extra_lights,
    }


def setup_compositor_outputs(scene, out_dir: Path) -> None:
    """Configure scene-linear EXR beauty + 32-bit lossless Cryptomatte Object/Asset EXR."""
    vl = scene.view_layers[0]
    vl.use_pass_combined = True
    vl.use_pass_cryptomatte_object = True
    vl.use_pass_cryptomatte_asset = True
    vl.pass_cryptomatte_depth = 6
    vl.use_pass_cryptomatte_accurate = True

    beauty_dir = out_dir / "beauty"
    crypto_dir = out_dir / "crypto"
    beauty_dir.mkdir(parents=True, exist_ok=True)
    crypto_dir.mkdir(parents=True, exist_ok=True)

    scene.use_nodes = True
    nt = scene.node_tree
    nt.nodes.clear()

    rl = nt.nodes.new("CompositorNodeRLayers")
    comp = nt.nodes.new("CompositorNodeComposite")
    nt.links.new(rl.outputs["Image"], comp.inputs["Image"])

    # 1. Scene-linear EXR Beauty (16-bit Half Float, ZIP lossless)
    out_beauty = nt.nodes.new("CompositorNodeOutputFile")
    out_beauty.name = "EXR_Beauty_Output"
    out_beauty.base_path = str(beauty_dir.resolve())
    out_beauty.format.file_format = "OPEN_EXR"
    out_beauty.format.color_mode = "RGBA"
    out_beauty.format.color_depth = "16"
    out_beauty.format.exr_codec = "ZIPS"
    out_beauty.file_slots[0].path = "beauty_####"
    nt.links.new(rl.outputs["Image"], out_beauty.inputs[0])

    # 2. Cryptomatte EXR (STRICT 32-bit FULL FLOAT, ZIPS single-scanline lossless, Object + Asset!)
    out_crypto = nt.nodes.new("CompositorNodeOutputFile")
    out_crypto.name = "EXR_Crypto32_Output"
    out_crypto.base_path = str(crypto_dir.resolve())
    out_crypto.format.file_format = "OPEN_EXR_MULTILAYER"
    out_crypto.format.color_depth = "32"
    out_crypto.format.exr_codec = "ZIPS"
    out_crypto.file_slots.clear()

    crypto_passes = [
        "CryptoObject00", "CryptoObject01", "CryptoObject02",
        "CryptoAsset00", "CryptoAsset01", "CryptoAsset02",
    ]
    for pname in crypto_passes:
        if pname in rl.outputs:
            out_crypto.file_slots.new(pname)
            nt.links.new(rl.outputs[pname], out_crypto.inputs[pname])

    # Set filename prefix via base_path + layer slot names -> Blender outputs `crypto_####.exr` cleanly when
    # base_path ends with `crypto_` prefix in OPEN_EXR_MULTILAYER mode!
    out_crypto.base_path = str((crypto_dir / "crypto_").resolve())
