#!/usr/bin/env python3
"""v3.0 Unified Frame-Clock Compiler: film.json + product.json -> read-only edit-plan.json.

Guarantees:
- 60/1 fps constant frame clock, 48 kHz audio (exact 800 samples/frame)
- Half-open global frame ranges [in, out) starting at 0
- Explicit coordinate mapping: local_frame in [0, duration), blender_frame = local_frame + 1
  (plus motion_pad_before / motion_pad_after for true 180-deg Cycles shutter blur at shot edges)
- SHA-256 content digests on all source files & relative path resolution (relocation-safe!)
- Fails loudly if any shot event references an unbound product role.
"""
from __future__ import annotations
from pathlib import Path
import argparse
import hashlib
import json
import sys


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_obj(obj: object) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def rel_posix(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def compile_plan(film_path: Path, out_dir: Path) -> dict:
    film_path = film_path.resolve()
    project_root = film_path.parent
    film = json.loads(film_path.read_text(encoding="utf-8"))

    if film.get("schema_version") != "3.0":
        raise ValueError(f"Unsupported film schema_version: {film.get('schema_version')!r} (expected '3.0')")
    fps = int(film["fps"])
    sr = int(film["audio_sample_rate"])
    if fps != 60 or sr != 48000:
        raise ValueError(f"v3.0 Module 1 contract requires 60 fps and 48000 Hz audio (got {fps} fps, {sr} Hz)")
    samples_per_frame = sr // fps  # exact 800

    # Load and digest all referenced product definitions
    products_compiled = {}
    for pid, rel_p in film["products"].items():
        p_file = (project_root / rel_p).resolve()
        if not p_file.exists():
            raise FileNotFoundError(f"Product spec '{pid}' not found: {p_file}")
        p_data = json.loads(p_file.read_text(encoding="utf-8"))
        if p_data.get("schema_version") != "3.0":
            raise ValueError(f"Product '{pid}' schema_version must be '3.0'")
        model_file = (p_file.parent / p_data["model_path"]).resolve()
        if not model_file.exists():
            raise FileNotFoundError(f"Product '{pid}' model_path missing: {model_file}")
        products_compiled[pid] = {
            "product_id": pid,
            "spec_rel": rel_posix(p_file, project_root),
            "spec_sha256": sha256_file(p_file),
            "model_rel": rel_posix(model_file, project_root),
            "model_sha256": sha256_file(model_file),
            "spec": p_data,
        }

    # Digest all declared UI HTML sources
    ui_compiled = {}
    for uid, uspec in film.get("ui_sources", {}).items():
        html_file = (project_root / uspec["html_path"]).resolve()
        if not html_file.exists():
            raise FileNotFoundError(f"UI source '{uid}' HTML missing: {html_file}")
        ui_compiled[uid] = {
            **uspec,
            "html_rel": rel_posix(html_file, project_root),
            "html_sha256": sha256_file(html_file),
        }

    # Compile shots onto unified half-open global timeline [in, out)
    cursor = 0
    compiled_shots = []
    for shot in film["shots"]:
        sid = shot["id"]
        dur = int(shot["duration_frames"])
        pad_pre = int(shot.get("motion_pad_before", 2))
        pad_post = int(shot.get("motion_pad_after", 2))

        # Validate every instance & role binding referenced by events/ui_bindings
        inst_map = {}
        for inst in shot["instances"]:
            iid = inst["instance_id"]
            pid = inst["product_id"]
            if pid not in products_compiled:
                raise KeyError(f"Shot '{sid}' instance '{iid}' references unknown product '{pid}'")
            inst_map[iid] = pid

        compiled_events = []
        for ev in shot.get("events", []):
            iid = ev["instance_id"]
            role = ev["role"]
            if iid not in inst_map:
                raise KeyError(f"Shot '{sid}' event '{ev['event_id']}' references unknown instance '{iid}'")
            prod = products_compiled[inst_map[iid]]["spec"]
            if not prod["roles"].get(role):
                raise ValueError(
                    f"Preflight FAIL: Shot '{sid}' event '{ev['event_id']}' requires role '{role}' on product '{prod['product_id']}', but it is unbound!"
                )
            lf = int(ev["local_frame"])
            if not (0 <= lf < dur):
                raise ValueError(f"Event '{ev['event_id']}' local_frame {lf} out of range [0, {dur})")
            compiled_events.append({
                **ev,
                "global_frame": cursor + lf,
                "blender_frame": lf + 1,
                "audio_sample": (cursor + lf) * samples_per_frame,
            })

        compiled_ui = []
        for ub in shot.get("ui_bindings", []):
            iid = ub["instance_id"]
            uid = ub["ui_source_id"]
            if iid not in inst_map:
                raise KeyError(f"Shot '{sid}' ui_binding references unknown instance '{iid}'")
            if uid not in ui_compiled:
                raise KeyError(f"Shot '{sid}' ui_binding references unknown ui_source '{uid}'")
            prod = products_compiled[inst_map[iid]]["spec"]
            if not prod["roles"].get("display") or not prod.get("display_spec"):
                raise ValueError(f"Preflight FAIL: Shot '{sid}' binds UI to '{iid}', which has no 'display' role/display_spec!")
            compiled_ui.append({
                **ub,
                "sequence_rel_dir": f"ui_captures/{sid}_{iid}",
                "capture_frames": dur + pad_pre + pad_post,
                "blender_frame_offset": pad_pre,
            })

        # Per-shot content-addressed cache key (invalidates immediately if ANY input changes!)
        cache_inputs = {
            "shot": shot,
            "products": {
                pid: {
                    "spec_sha256": products_compiled[pid]["spec_sha256"],
                    "model_sha256": products_compiled[pid]["model_sha256"],
                }
                for pid in sorted(set(inst_map.values()))
            },
            "ui_sources": {
                ub["ui_source_id"]: {
                    "html_sha256": ui_compiled[ub["ui_source_id"]]["html_sha256"],
                    "width": ui_compiled[ub["ui_source_id"]]["width"],
                    "height": ui_compiled[ub["ui_source_id"]]["height"],
                    "dpr": ui_compiled[ub["ui_source_id"]]["dpr"],
                }
                for ub in compiled_ui
            },
            "resolution": film["resolution"],
            "fps": fps,
        }
        shot_cache_key = sha256_obj(cache_inputs)[:16]

        compiled_shots.append({
            "id": sid,
            "kind": shot["kind"],
            "description": shot.get("description", ""),
            "global_range": [cursor, cursor + dur],
            "local_range": [0, dur],
            "duration_frames": dur,
            "duration_sec": round(dur / fps, 4),
            "motion_pad_before": pad_pre,
            "motion_pad_after": pad_post,
            "blender_frame_start": 1,
            "blender_frame_end": dur,
            "blender_eval_range": [1 - pad_pre, dur + pad_post],
            "samples": int(shot["samples"]),
            "shutter_angle_deg": float(shot["shutter_angle_deg"]),
            "shutter_frames": round(float(shot["shutter_angle_deg"]) / 360.0, 4),
            "instances": shot["instances"],
            "camera": shot["camera"],
            "studio": shot["studio"],
            "events": compiled_events,
            "ui_bindings": compiled_ui,
            "cache_key": shot_cache_key,
        })
        cursor += dur

    plan = {
        "schema_version": "3.0",
        "project_id": film["project_id"],
        "project_root": str(project_root),
        "film_rel": rel_posix(film_path, project_root),
        "film_sha256": sha256_file(film_path),
        "fps": fps,
        "resolution": film["resolution"],
        "audio_sample_rate": sr,
        "audio_samples_per_frame": samples_per_frame,
        "total_frames": cursor,
        "total_duration_sec": round(cursor / fps, 4),
        "total_audio_samples": cursor * samples_per_frame,
        "frame_clock_contract": {
            "global_indexing": "0-based half-open [in, out)",
            "local_indexing": "0-based half-open [0, duration_frames)",
            "blender_frame_formula": "blender_frame = local_frame + 1",
            "audio_sample_formula": "sample = global_frame * 800",
        },
        "color_pipeline": film.get("color_pipeline", {
            "view_transform": "AgX",
            "look": "AgX - Medium High Contrast",
            "delivery_color_space": "bt709",
        }),
        "products": products_compiled,
        "ui_sources": ui_compiled,
        "shots": compiled_shots,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    plan_file = out_dir / "edit-plan.json"
    plan_file.write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")
    return plan


def main() -> None:
    ap = argparse.ArgumentParser(description="Compile film.json + product.json -> edit-plan.json")
    ap.add_argument("--project", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    plan = compile_plan(args.project, args.out)
    print(f"[plan] Compiled '{plan['project_id']}' | {len(plan['shots'])} shots | {plan['total_frames']} frames ({plan['total_duration_sec']}s @ {plan['fps']} fps)")
    for s in plan["shots"]:
        print(f"  - {s['id']}: global={s['global_range']} local={s['local_range']} blender=[{s['blender_frame_start']}..{s['blender_frame_end']}] cache={s['cache_key']}")


if __name__ == "__main__":
    main()
