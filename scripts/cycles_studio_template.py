"""v3.0 Module 1: Blender Cycles Entrypoint — Reads edit-plan.json, Builds Scene, Renders EXR/Crypto32/AgX PNG & Relocatable .blend."""
from __future__ import annotations
from pathlib import Path
import argparse
import json
import sys
import bpy
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from blender import animation as anim_mod  # noqa: E402
from blender import studio as studio_mod  # noqa: E402


def project_bbox_corners(scene, cam, obj, width: int, height: int) -> list[list[float]]:
    pts = []
    for c in obj.bound_box:
        wpt = obj.matrix_world @ Vector(c)
        ndc = world_to_camera_view(scene, cam, wpt)
        pts.append([round(float(ndc.x * width), 2), round(float((1.0 - ndc.y) * height), 2), round(float(ndc.z), 5)])
    return pts


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", type=Path, required=True)
    ap.add_argument("--shot", type=str, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--cache-key", type=str, required=True)
    ap.add_argument("--variant", type=str, default="default", choices=["default", "fixed_light", "screen_off"])
    ap.add_argument("--samples", type=int, default=None, help="Cycles sample count (default: shot samples or 40; with --preview and no explicit --samples, scales to max(8, samples // 4))")
    ap.add_argument("--res-scale", type=float, default=1.0)
    ap.add_argument("--frame-start", type=int, required=True)
    ap.add_argument("--frame-end", type=int, required=True)
    ap.add_argument("--preview", action="store_true", help="Fast low-sample, low-bounce preview render (max(8, samples // 4), bounces=3, adaptive_threshold=0.05)")
    ap.add_argument("--allow-cpu-preview", action="store_true")
    ap.add_argument("--no-save-blend", action="store_true", help="Skip saving editable .blend file (for secondary parallel workers)")
    args = ap.parse_args(argv)

    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    plan_dir = args.plan.parent.resolve()
    project_root = Path(plan["project_root"]).resolve()
    shot = next(s for s in plan["shots"] if s["id"] == args.shot)

    out_dir = args.out.resolve()
    disp_dir = out_dir / "display"
    frames_dir = out_dir / "frames"
    disp_dir.mkdir(parents=True, exist_ok=True)
    frames_dir.mkdir(parents=True, exist_ok=True)

    # Start from clean factory scene
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()

    scene = bpy.context.scene
    width = max(64, int(round(plan["resolution"][0] * args.res_scale)))
    height = max(64, int(round(plan["resolution"][1] * args.res_scale)))
    cp = plan.get("color_pipeline", {})
    base_samples = args.samples if args.samples is not None else int(shot.get("samples", 40))
    preserve_samples = args.samples is not None
    device_info = studio_mod.configure_cycles_optix(
        scene=scene,
        width=width,
        height=height,
        samples=base_samples,
        shutter_frames=float(shot["shutter_frames"]),
        view_transform=cp.get("view_transform", "AgX"),
        look=cp.get("look", "AgX - Medium High Contrast"),
        exposure=float(shot["studio"].get("exposure", -0.35)),
        allow_cpu_preview=args.allow_cpu_preview,
        preview=args.preview,
        preserve_samples=preserve_samples,
        world_color=shot["studio"].get("world_color"),
        world_strength=shot["studio"].get("world_strength"),
    )
    cs = device_info["cycles_settings"]
    print(
        f"[studio] Shot={shot['id']} variant={args.variant} preview={args.preview} "
        f"backend={device_info['backend']} devices={device_info['devices']} "
        f"{width}x{height}@{cs['samples']}spp bounces={cs['max_bounces']} adaptive={cs['adaptive_threshold']}"
    )

    studio_objs = studio_mod.build_obsidian_studio(scene, shot["studio"])

    # Load all product instances into the exact same 3D studio scene
    ui_by_inst = {ub["instance_id"]: ub for ub in shot.get("ui_bindings", [])}
    instances = {}
    for inst_spec in shot["instances"]:
        iid = inst_spec["instance_id"]
        pid = inst_spec["product_id"]
        ub = ui_by_inst.get(iid)
        first_png = None
        ui_dur = 1
        ui_off = 0
        if ub:
            seq_dir = plan_dir / ub["sequence_rel_dir"]
            first_png = seq_dir / "frame_0001.png"
            ui_dur = int(ub["capture_frames"])
            ui_off = int(ub.get("blender_frame_offset", 0))
            if not first_png.exists():
                raise FileNotFoundError(f"Missing captured UI sequence frame: {first_png}")

        inst_obj = studio_mod.load_product_instance(
            instance_id=iid,
            product_entry=plan["products"][pid],
            project_root=project_root,
            ui_first_frame=first_png,
            ui_frame_duration=ui_dur,
            ui_frame_offset=ui_off,
            screen_off=(args.variant == "screen_off"),
            location_m=tuple(inst_spec.get("location_m", [0.0, 0.0, 0.0])),
            rotation_deg=tuple(inst_spec.get("rotation_deg", [0.0, 0.0, 0.0])),
        )
        if inst_spec.get("initial_rad_per_sec") is not None:
            inst_obj["initial_rad_per_sec"] = float(inst_spec["initial_rad_per_sec"])
        instances[iid] = inst_obj

    cam, focus_empty = anim_mod.setup_camera_and_dof(scene, shot)
    anim_mod.animate_sweep_light(studio_objs["sweep_light"], shot, fixed_light=(args.variant == "fixed_light"))
    kin_telemetry = anim_mod.animate_product_kinematics(instances, shot, fps=int(plan["fps"]))
    studio_mod.setup_compositor_outputs(scene, out_dir)

    scene.frame_start = shot["blender_frame_start"]
    scene.frame_end = shot["blender_frame_end"]
    scene.frame_set(args.frame_start)

    if not args.no_save_blend:
        # Save editable, relocatable .blend file (relative paths preserved!)
        blend_path = out_dir / f"{shot['id']}.blend"
        bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
        try:
            bpy.ops.file.make_paths_relative()
            bpy.ops.wm.save_mainfile()
        except Exception as exc:
            print(f"[studio] Warning: make_paths_relative note: {exc}")

    # Render requested Blender frame range cleanly frame-by-frame with explicit per-frame metadata!
    for bf in range(args.frame_start, args.frame_end + 1):
        scene.frame_set(bf)
        bpy.context.view_layer.update()
        scene.render.filepath = str((disp_dir / f"display_{bf:04d}.png").resolve())
        bpy.ops.render.render(write_still=True)

        # Record exact camera matrix, focus distance & projected display bounds per frame
        proj = {}
        observed_state = {}
        for iid, inst in instances.items():
            if inst.get("display"):
                proj[iid] = project_bbox_corners(scene, cam, inst["display"], width, height)
            it = kin_telemetry.get(iid, {})
            obs = {}
            bkey = str(bf)
            if bkey in it.get("button_depth_mm_by_bframe", {}):
                obs["button_depth_mm"] = it["button_depth_mm_by_bframe"][bkey]
            if bkey in it.get("omega_by_bframe", {}):
                obs["rotor_rad_per_sec"] = it["omega_by_bframe"][bkey]
            ub = ui_by_inst.get(iid)
            if ub:
                ui_idx = max(1, min(int(ub["capture_frames"]), int(bf + int(ub.get("blender_frame_offset", 0)))))
                obs["ui_frame_index"] = ui_idx
            if obs:
                observed_state[iid] = obs

        # Compact per-frame metadata (keep full curves out of redundant frame dicts? preserve backward compatibility)
        telemetry_summary = {
            iid: {
                "button_frames": v.get("button_frames", {}),
                "rotor_rad_per_sec": v.get("rotor_rad_per_sec", {}),
            }
            for iid, v in kin_telemetry.items()
        }

        meta = {
            "shot_id": shot["id"],
            "variant": args.variant,
            "cache_key": args.cache_key,
            "blender_frame": bf,
            "local_frame": bf - 1,
            "global_frame": shot["global_range"][0] + (bf - 1),
            "device_info": device_info,
            "camera_location": [round(float(v), 5) for v in cam.location],
            "focus_target": [round(float(v), 5) for v in focus_empty.location],
            "sweep_light_location": [round(float(v), 5) for v in studio_objs["sweep_light"].location],
            "display_projections_px": proj,
            "observed_state": observed_state,
            "kinematics": telemetry_summary,
        }
        (frames_dir / f"frame_{bf:04d}.meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    print(f"[cycles] Finished frames [{args.frame_start}..{args.frame_end}] -> {out_dir}")


if __name__ == "__main__":
    main()
