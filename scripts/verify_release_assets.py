#!/usr/bin/env python3
"""Hash-pinned Release Asset Guard for apple-product-film.

Verifies a release staging directory (or downloaded GitHub Release directory) against
`schemas/release_asset_allowlist.json`:
  1. Rejects any file whose SHA-256 appears in `forbidden_sha256` (e.g., full-mix fan MP4 with external BGM).
  2. Verifies every public sample MP4 matches its exact approved public SHA-256.
  3. Verifies every audio/video file inside `apple-product-film-*.zip` is explicitly allowlisted (zero external BGM, zero stray MP4s).
  4. Verifies `SHA256SUMS.txt` matches every listed artifact and no forbidden hash appears in `*_qa_summary.json` or `SHA256SUMS.txt`.

Usage:
  python scripts/verify_release_assets.py --dir <release_dir>
"""
from __future__ import annotations
from pathlib import Path
import argparse
import hashlib
import json
import sys
import zipfile

MEDIA_EXTS = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac", ".mp4", ".mov", ".mkv", ".webm", ".avi"}


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verify_release_dir(rel_dir: Path, allowlist_path: Path) -> tuple[bool, list[str]]:
    cfg = json.loads(allowlist_path.read_text(encoding="utf-8"))
    forbidden = cfg.get("forbidden_sha256") or {}
    approved = cfg.get("approved_public_samples") or {}
    allowed_zip_media = cfg.get("allowed_zip_media_sha256") or {}

    errors: list[str] = []
    digests = {}

    # 1. Check all files in release directory against forbidden hashes & approved MP4 pins
    for f in sorted(rel_dir.iterdir()):
        if not f.is_file():
            continue
        h = sha256_file(f)
        digests[f.name] = h
        if h in forbidden:
            errors.append(f"FORBIDDEN ASSET DETECTED: {f.name} ({h[:16]}...) — {forbidden[h]}")
        if f.suffix.lower() == ".mp4":
            if f.name not in approved:
                errors.append(f"UNAPPROVED PUBLIC MP4: {f.name} ({h[:16]}...) not listed in approved_public_samples!")
            else:
                entry = approved[f.name]
                ok_hashes = set(entry.get("allowed_sha256s") or [entry["sha256"]])
                if h not in ok_hashes:
                    errors.append(
                        f"PUBLIC MP4 HASH MISMATCH: {f.name} actual={h} not in approved {sorted(ok_hashes)}"
                    )

    # 2. Scan Skill ZIP for any unapproved audio/video files
    zips = sorted(rel_dir.glob("apple-product-film-*.zip"))
    if not zips:
        errors.append("Missing apple-product-film-*.zip in release directory")
    for zp in zips:
        with zipfile.ZipFile(zp) as zf:
            version = zp.stem.removeprefix("apple-product-film-")
            try:
                package = json.loads(zf.read("apple-product-film/package.json"))
                if f"v{package['version']}" != version:
                    errors.append(f"{zp.name}: package.json version mismatch")
                for name in ("SKILL.md", "README.md", "README.en.md"):
                    lines = zf.read(f"apple-product-film/{name}").decode("utf-8").splitlines()
                    heading = next((line for line in lines if line.startswith("# ")), "")
                    if version not in heading.split():
                        errors.append(f"{zp.name}: {name} heading missing {version}")
            except (KeyError, ValueError) as exc:
                errors.append(f"{zp.name}: invalid or missing release metadata: {exc}")
            for info in zf.infolist():
                entry_path = Path(info.filename)
                if "__pycache__" in entry_path.parts or entry_path.suffix.lower() in {".pyc", ".pyo"}:
                    errors.append(f"FORBIDDEN BYTECODE/CACHE IN ZIP ({zp.name}): {info.filename}")
                if entry_path.suffix.lower() in MEDIA_EXTS:
                    mh = hashlib.sha256(zf.read(info)).hexdigest()
                    if mh in forbidden:
                        errors.append(f"FORBIDDEN MEDIA IN ZIP ({zp.name}): {info.filename}")
                    exp_prefix = allowed_zip_media.get(info.filename)
                    if not exp_prefix or not mh.startswith(exp_prefix):
                        errors.append(
                            f"UNAPPROVED MEDIA IN ZIP ({zp.name}): {info.filename} (sha256={mh[:16]}, expected={exp_prefix})"
                        )

    # 3. Verify SHA256SUMS.txt & ensure no forbidden hash is referenced in summary JSON / SHA256SUMS
    sums_p = rel_dir / "SHA256SUMS.txt"
    if not sums_p.exists():
        errors.append("Missing SHA256SUMS.txt")
    else:
        listed = set()
        for number, line in enumerate(sums_p.read_text(encoding="utf-8-sig").splitlines(), 1):
            parts = line.split(maxsplit=1)
            if len(parts) != 2:
                errors.append(f"Malformed SHA256SUMS line {number}")
                continue
            exp_h, fname = parts
            if fname in listed:
                errors.append(f"Duplicate SHA256SUMS entry: {fname}")
            listed.add(fname)
            if fname not in digests:
                errors.append(f"SHA256SUMS references missing file: {fname}")
                continue
            act_h = digests[fname]
            if act_h != exp_h:
                errors.append(f"SHA256SUMS mismatch for {fname}: {act_h} != {exp_h}")
            if exp_h in forbidden:
                errors.append(f"SHA256SUMS contains forbidden hash: {exp_h}")
        for fname in sorted(set(digests) - listed - {sums_p.name}):
            if fname.endswith((".mp4", ".zip", "_qa_summary.json")):
                errors.append(f"Missing SHA256SUMS entry: {fname}")

    for txt_p in list(rel_dir.glob("*_qa_summary.json")) + ([sums_p] if sums_p.exists() else []):
        txt = txt_p.read_text(encoding="utf-8")
        for fh in forbidden:
            if fh in txt or fh[:16] in txt:
                errors.append(f"{txt_p.name} still references forbidden hash {fh[:16]}...")

    return (len(errors) == 0), errors


def main() -> None:
    ap = argparse.ArgumentParser(description="Verify hash-pinned public release assets (blocks full-mix BGM leaks)")
    ap.add_argument("--dir", type=Path, required=True)
    ap.add_argument("--allowlist", type=Path, default=Path(__file__).resolve().parents[1] / "schemas" / "release_asset_allowlist.json")
    args = ap.parse_args()

    ok, errs = verify_release_dir(args.dir.resolve(), args.allowlist.resolve())
    if ok:
        print(f"[RELEASE-GUARD] PASS: All public assets, ZIP media, and SHA256SUMS verified against {args.allowlist.name}.")
    else:
        print("[RELEASE-GUARD] FAIL:")
        for e in errs:
            print(f"  - {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
