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

    # Compile Module 2 overlays (strictly decoupled from 3D shot_cache_key so copy edits NEVER re-render 3D!)
    copy_data = {}
    copy_rel = None
    if film.get("copy_path"):
        copy_file = (project_root / film["copy_path"]).resolve()
        copy_data = json.loads(copy_file.read_text(encoding="utf-8"))
        copy_rel = rel_posix(copy_file, project_root)

    specs_data = {}
    specs_rel = None
    if film.get("product_specs_path"):
        specs_file = (project_root / film["product_specs_path"]).resolve()
        specs_data = json.loads(specs_file.read_text(encoding="utf-8"))
        specs_rel = rel_posix(specs_file, project_root)

    shot_by_id = {s["id"]: s for s in compiled_shots}
    compiled_overlays = []
    for ov in film.get("overlays", []):
        oid = ov["id"]
        ov_html = (project_root / ov["html_path"]).resolve()
        if not ov_html.exists():
            raise FileNotFoundError(f"Overlay '{oid}' HTML not found: {ov_html}")
        ov_html_sha = sha256_file(ov_html)
        ov_copy = copy_data.get("overlays", {}).get(oid, {})
        plate_sid = ov.get("plate_shot_id")
        if plate_sid and plate_sid not in shot_by_id:
            raise KeyError(f"Overlay '{oid}' references unknown plate_shot_id '{plate_sid}'")
        dur = int(ov.get("duration_frames") or (shot_by_id[plate_sid]["duration_frames"] if plate_sid else 120))
        matte_objects = ov.get("matte_objects", [])

        # Matte cache key depends ONLY on 3D plate shot_cache_key + matte_objects (copy edits -> 100% Cache HIT!)
        matte_cache_key = None
        if plate_sid and matte_objects:
            matte_cache_key = sha256_obj({
                "plate_shot_id": plate_sid,
                "plate_shot_cache_key": shot_by_id[plate_sid]["cache_key"],
                "matte_objects": matte_objects,
                "duration_frames": dur,
            })[:16]

        # Overlay cache key depends ONLY on HTML + copy + product specs + resolution/fps
        overlay_cache_key = sha256_obj({
            "id": oid,
            "kind": ov["kind"],
            "html_sha256": ov_html_sha,
            "copy": ov_copy,
            "product_specs": specs_data,
            "duration_frames": dur,
            "resolution": film["resolution"],
            "fps": fps,
        })[:16]

        compiled_overlays.append({
            "id": oid,
            "kind": ov["kind"],
            "description": ov.get("description", ""),
            "html_rel": rel_posix(ov_html, project_root),
            "html_sha256": ov_html_sha,
            "plate_shot_id": plate_sid,
            "duration_frames": dur,
            "duration_sec": round(dur / fps, 4),
            "matte_objects": matte_objects,
            "matte_rel_dir": f"mattes/{oid}" if matte_cache_key else None,
            "matte_cache_key": matte_cache_key,
            "overlay_rel_dir": f"overlays/{oid}",
            "overlay_cache_key": overlay_cache_key,
            "background_color": ov.get("background_color", "#07090E"),
            "copy": ov_copy,
            "product_specs": specs_data,
        })

    # Module 3: Compile edit timeline, source-frame -> edit-frame mapping, and audio cue anchors
    ov_by_id = {o["id"]: o for o in compiled_overlays}
    compiled_edit = None
    if film.get("edit"):
        ed = film["edit"]
        edit_cursor = 0
        compiled_clips = []
        clip_by_id = {}
        for c in ed.get("clips", []):
            cid = c["clip_id"]
            skind = c["source_kind"]
            sid = c["source_id"]
            if skind == "shot":
                if sid not in shot_by_id:
                    raise KeyError(f"Edit clip '{cid}' references unknown shot '{sid}'")
                src_dur = int(shot_by_id[sid]["duration_frames"])
                src_cache = shot_by_id[sid]["cache_key"]
            elif skind == "overlay":
                if sid not in ov_by_id:
                    raise KeyError(f"Edit clip '{cid}' references unknown overlay '{sid}'")
                src_dur = int(ov_by_id[sid]["duration_frames"])
                src_cache = ov_by_id[sid]["overlay_cache_key"]
            else:
                raise ValueError(f"Edit clip '{cid}' has unsupported source_kind '{skind}'")

            s0 = int(c.get("src_start_frame", 0))
            s1 = int(c.get("src_end_frame", src_dur))
            if not (0 <= s0 < s1 <= src_dur):
                raise ValueError(f"Edit clip '{cid}' invalid src range [{s0}, {s1}) for source duration {src_dur}")
            cdur = s1 - s0
            e_in = edit_cursor
            e_out = edit_cursor + cdur
            edit_cursor = e_out

            clip_obj = {
                "clip_id": cid,
                "source_kind": skind,
                "source_id": sid,
                "source_cache_key": src_cache,
                "src_range": [s0, s1],
                "edit_range": [e_in, e_out],
                "duration_frames": cdur,
                "duration_sec": round(cdur / fps, 4),
                "speed_ratio": 1.0,
                "note": c.get("note", ""),
            }
            compiled_clips.append(clip_obj)
            clip_by_id[cid] = clip_obj

        def map_source_to_edit(cid: str, src_local_f: int, allow_end: bool = False) -> tuple[int, float, int]:
            if cid not in clip_by_id:
                raise KeyError(f"Audio anchor references unknown clip_id '{cid}'")
            cl = clip_by_id[cid]
            s0, s1 = cl["src_range"]
            hi_ok = (src_local_f <= s1) if allow_end else (src_local_f < s1)
            if not (s0 <= src_local_f and hi_ok):
                raise ValueError(
                    f"Source frame {src_local_f} out of clip '{cid}' range [{s0}, {s1}{']' if allow_end else ')'}"
                )
            ef = cl["edit_range"][0] + (src_local_f - s0)
            return ef, round(ef / fps, 6), ef * samples_per_frame

        ed_audio = ed.get("audio", {})
        bgm_cfg = ed_audio.get("bgm", {})
        bgm_resolved = None
        bgm_sha = None
        if bgm_cfg.get("source_path"):
            bp = (project_root / bgm_cfg["source_path"]).resolve()
            if bp.exists():
                bgm_resolved = str(bp)
                bgm_sha = sha256_file(bp)[:16]
            else:
                bgm_resolved = str(bp)

        mapped_ducks = []
        for dw in bgm_cfg.get("duck_windows", []):
            ef, t_sec, samp = map_source_to_edit(dw["anchor_clip_id"], int(dw["anchor_source_local_frame"]))
            mapped_ducks.append({
                **dw,
                "anchor_edit_frame": ef,
                "anchor_time_sec": t_sec,
                "anchor_sample": samp,
            })

        mapped_cues = []
        for cue in ed_audio.get("foley_cues", []):
            ef, t_sec, samp = map_source_to_edit(cue["clip_id"], int(cue["source_local_frame"]))
            item = {
                **cue,
                "edit_frame": ef,
                "time_sec": t_sec,
                "sample_index": samp,
            }
            if "end_source_local_frame" in cue and cue["end_source_local_frame"] is not None:
                ef_end, t_end, samp_end = map_source_to_edit(cue["clip_id"], int(cue["end_source_local_frame"]), allow_end=True)
                item["end_edit_frame"] = ef_end
                item["end_time_sec"] = t_end
                item["end_sample_index"] = samp_end
            mapped_cues.append(item)

        edit_cache_key = sha256_obj({
            "master_id": ed.get("master_id", "master"),
            "clips": compiled_clips,
            "bgm": {k: v for k, v in bgm_cfg.items() if k != "duck_windows"},
            "bgm_sha": bgm_sha,
            "duck_windows": mapped_ducks,
            "foley_cues": mapped_cues,
            "fps": fps,
            "sr": sr,
            "resolution": film["resolution"],
        })[:16]

        compiled_edit = {
            "master_id": ed.get("master_id", "master"),
            "description": ed.get("description", ""),
            "total_frames": edit_cursor,
            "total_duration_sec": round(edit_cursor / fps, 4),
            "total_audio_samples": edit_cursor * samples_per_frame,
            "edit_cache_key": edit_cache_key,
            "clips": compiled_clips,
            "audio": {
                "bgm": {
                    **{k: v for k, v in bgm_cfg.items() if k != "duck_windows"},
                    "resolved_path": bgm_resolved,
                    "source_sha256_16": bgm_sha,
                    "duck_windows": mapped_ducks,
                },
                "foley_cues": mapped_cues,
            },
        }

    plan = {
        "schema_version": "3.0",
        "project_id": film["project_id"],
        "project_root": str(project_root),
        "film_rel": rel_posix(film_path, project_root),
        "film_sha256": sha256_file(film_path),
        "copy_rel": copy_rel,
        "product_specs_rel": specs_rel,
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
            "edit_frame_formula": "edit_frame = clip.edit_range[0] + (source_local_frame - clip.src_range[0])",
        },
        "color_pipeline": film.get("color_pipeline", {
            "view_transform": "AgX",
            "look": "AgX - Medium High Contrast",
            "delivery_color_space": "bt709",
        }),
        "products": products_compiled,
        "ui_sources": ui_compiled,
        "shots": compiled_shots,
        "overlays": compiled_overlays,
        "edit": compiled_edit,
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
