#!/usr/bin/env python3
"""Build Rev 1 vs Rev 2 same-size composition comparison boards & 40-frame preview MP4s."""
from __future__ import annotations
from pathlib import Path
import json
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))
from detect_toolchain import find_ffmpeg  # noqa: E402


def _font(size: int):
    for p in (
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ):
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _label_bar(im: Image.Image, title: str, sub: str = "", bg=(14, 16, 22)) -> Image.Image:
    w, h = im.size
    bar_h = 56 if sub else 40
    canvas = Image.new("RGB", (w, h + bar_h), bg)
    canvas.paste(im, (0, bar_h))
    draw = ImageDraw.Draw(canvas)
    draw.text((14, 8), title, fill=(242, 246, 252), font=_font(20))
    if sub:
        draw.text((14, 33), sub, fill=(165, 180, 202), font=_font(15))
    return canvas


def _draw_safe_margin(im: Image.Image, pct: float = 0.05) -> Image.Image:
    """Draw a subtle 5% action-safe & 10% title-safe dashed guide on a copy to verify phone margins."""
    out = im.copy()
    draw = ImageDraw.Draw(out)
    w, h = out.size
    for frac, color, lbl in ((0.05, (90, 190, 255), "5% Action Safe"), (0.10, (120, 235, 175), "10% Title Safe")):
        x0, y0 = int(w * frac), int(h * frac)
        x1, y1 = int(w * (1 - frac)), int(h * (1 - frac))
        step = 14
        for x in range(x0, x1, step * 2):
            draw.line([(x, y0), (min(x1, x + step), y0)], fill=color, width=1)
            draw.line([(x, y1), (min(x1, x + step), y1)], fill=color, width=1)
        for y in range(y0, y1, step * 2):
            draw.line([(x0, y), (x0, min(y1, y + step))], fill=color, width=1)
            draw.line([(x1, y), (x1, min(y1, y + step))], fill=color, width=1)
        draw.text((x0 + 6, y0 + 4), lbl, fill=color, font=_font(12))
    return out


def encode_preview_range(ffmpeg: str, disp_dir: Path, start_bf: int, count: int, out_mp4: Path) -> Path:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_mp4.with_suffix(".tmp.mp4")
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-framerate", "60",
        "-start_number", str(start_bf),
        "-i", str(disp_dir / "display_%04d.png"),
        "-frames:v", str(count),
        "-c:v", "libx264", "-preset", "medium", "-crf", "16",
        "-pix_fmt", "yuv420p", "-r", "60", "-fps_mode", "cfr",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
        "-movflags", "+faststart",
        str(tmp),
    ]
    subprocess.run(cmd, check=True)
    tmp.replace(out_mp4)
    return out_mp4


def build_macro_compare(v1_dir: Path, v2_dir: Path, out_dir: Path) -> Path:
    tw, th = 960, 540
    pairs = [
        (18, "扫光阶段 f18 (0.30s)", "v1: 中景含扇叶，按键占比小、高光偏宽", "v2: 76mm 低角微距，粉色键帽侧壁+行程孔+OLED为主角，狭长扫光斜掠"),
        (78, "触底瞬间 f78 (1.30s)", "v1: 扫光压在键帽区，粉色略泛白、下压行程较浅", "v2: 扫光已提前移开，粉白分离锐利，-1.2mm 触底侧壁消失+行程阴影深邃"),
        (84, "切档反馈 f84 (1.40s)", "v1: OLED 读数偏小", "v2: f/14 深景深下整块 OLED (24.1°C / 二档 40%) 与触底键帽同在锐焦内"),
    ]
    rows = []
    for lf, tag, s1, s2 in pairs:
        bf = lf + 1
        im1 = Image.open(v1_dir / f"display_{bf:04d}.png").convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
        im2 = Image.open(v2_dir / f"display_{bf:04d}.png").convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
        c1 = _label_bar(im1, f"V1 现有成片（保留） | {tag}", s1)
        c2 = _label_bar(im2, f"V2 导演修订（PREVIEW 24spp） | {tag}", s2)
        row = Image.new("RGB", (tw * 2 + 16, c1.height), (8, 9, 13))
        row.paste(c1, (0, 0))
        row.paste(c2, (tw + 16, 0))
        rows.append(row)

    header_h = 74
    board = Image.new("RGB", (tw * 2 + 32, header_h + sum(r.height + 14 for r in rows) + 12), (8, 9, 13))
    draw = ImageDraw.Draw(board)
    draw.text((20, 14), "构图 A/B 对照（同尺寸 960×540）— macro_press：V1 保留成片 vs V2 导演修订", fill=(255, 255, 255), font=_font(26))
    draw.text((20, 46), "V2 以粉色键帽 1.6mm 侧壁、按压行程阴影与完整 OLED 为主角（允许裁掉扇叶）；扫光在 f64 移离按键区，触底时粉白分离清晰。", fill=(170, 186, 210), font=_font(16))
    y = header_h
    for r in rows:
        board.paste(r, (8, y))
        y += r.height + 14
    out_path = out_dir / "rev2_compare_macro_press.png"
    board.save(out_path, optimize=True)
    return out_path


def build_dual_compare(v1_dir: Path, v2_dir: Path, out_dir: Path) -> Path:
    tw, th = 960, 540
    pairs = [
        (36, "切档前 f36 (0.60s) — 构图、安全边与控制区对照",
         "v1: 机位偏平，顶盖控制区压成细线；手机略近左下边界；静态二档",
         "v2: 略俯前侧 3/4 清晰露出 OLED+粉色按键；手机稳居 10% 安全边内；一档 15% 慢转", True),
        (75, "切档后 f75 (1.25s) — 双设备联动切档与扇叶反馈对照",
         "v1: 手机与风扇无切档联动事件（全程二档匀速）",
         "v2: 手机 f46 点切三档 80% -> 风扇 OLED f50 同步 80% + 扇叶提速 46 rad/s 真实快门模糊", False),
    ]
    rows = []
    for lf, tag, s1, s2, draw_safe in pairs:
        bf = lf + 1
        im1 = Image.open(v1_dir / f"display_{bf:04d}.png").convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
        im2 = Image.open(v2_dir / f"display_{bf:04d}.png").convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
        if draw_safe:
            im1 = _draw_safe_margin(im1)
            im2 = _draw_safe_margin(im2)
        c1 = _label_bar(im1, f"V1 现有成片（保留） | {tag}", s1)
        c2 = _label_bar(im2, f"V2 导演修订（PREVIEW 24spp） | {tag}", s2)
        row = Image.new("RGB", (tw * 2 + 16, c1.height), (8, 9, 13))
        row.paste(c1, (0, 0))
        row.paste(c2, (tw + 16, 0))
        rows.append(row)

    header_h = 74
    board = Image.new("RGB", (tw * 2 + 32, header_h + sum(r.height + 14 for r in rows) + 12), (8, 9, 13))
    draw = ImageDraw.Draw(board)
    draw.text((20, 14), "构图 A/B 对照（同尺寸 960×540）— dual_studio：V1 保留成片 vs V2 导演修订", fill=(255, 255, 255), font=_font(26))
    draw.text((20, 46), "V2 换略俯前侧 3/4 视角露出控制区、手机完整留在安全边内，并通过一档(15%)->三档(80%)联动与扇叶加速讲清双机关系。", fill=(170, 186, 210), font=_font(16))
    y = header_h
    for r in rows:
        board.paste(r, (8, y))
        y += r.height + 14
    out_path = out_dir / "rev2_compare_dual_studio.png"
    board.save(out_path, optimize=True)
    return out_path


def build_strip(v2_dir: Path, frames_meta: list[tuple[int, str, str]], title: str, subtitle: str, out_path: Path) -> Path:
    cw, ch = 600, 338
    cards = []
    for lf, t, s in frames_meta:
        im = Image.open(v2_dir / f"display_{lf + 1:04d}.png").convert("RGB").resize((cw, ch), Image.Resampling.LANCZOS)
        cards.append(_label_bar(im, t, s))
    # 2 rows x 3 cols
    header_h = 74
    w = cw * 3 + 40
    h = header_h + cards[0].height * 2 + 30
    board = Image.new("RGB", (w, h), (8, 9, 13))
    draw = ImageDraw.Draw(board)
    draw.text((20, 14), title, fill=(255, 255, 255), font=_font(24))
    draw.text((20, 46), subtitle, fill=(170, 186, 210), font=_font(15))
    for i, c in enumerate(cards):
        r, col = divmod(i, 3)
        board.paste(c, (10 + col * (cw + 10), header_h + r * (c.height + 14)))
    board.save(out_path, optimize=True)
    return out_path


def main():
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found")
    v1_root = REPO_ROOT / "build" / "m1_delivery" / "renders"
    v2_root = REPO_ROOT / "build" / "m1_rev2_preview"
    out_dir = v2_root / "compare"
    out_dir.mkdir(parents=True, exist_ok=True)

    mp4_macro = encode_preview_range(
        ffmpeg,
        v2_root / "renders" / "macro_press__default_preview" / "display",
        start_bf=61, count=42,
        out_mp4=v2_root / "mp4_preview" / "macro_press_rev2_preview_f60_f101.mp4",
    )
    mp4_dual = encode_preview_range(
        ffmpeg,
        v2_root / "renders" / "dual_studio__default_preview" / "display",
        start_bf=37, count=44,
        out_mp4=v2_root / "mp4_preview" / "dual_studio_rev2_preview_f36_f79.mp4",
    )

    cmp_macro = build_macro_compare(
        v1_root / "macro_press__default" / "display",
        v2_root / "renders" / "macro_press__default_preview" / "display",
        out_dir,
    )
    cmp_dual = build_dual_compare(
        v1_root / "dual_studio__default" / "display",
        v2_root / "renders" / "dual_studio__default_preview" / "display",
        out_dir,
    )

    strip_macro = build_strip(
        v2_root / "renders" / "macro_press__default_preview" / "display",
        [
            (60, "f60 — 扫光移离收尾", "高光已离开按键区，粉白分离确立"),
            (66, "f66 — 按压起点", "键帽侧壁完整 +1.6mm，OLED: 一档 15%"),
            (72, "f72 — 下行半程", "键帽侧壁收窄，行程阴影加深"),
            (78, "f78 — 触底 (-1.2mm)", "侧壁缩入键孔，+2f 消抖期仍 15%"),
            (80, "f80 — OLED 切档", "OLED 瞬间切至 二档 40%，保持清晰"),
            (97, "f97 — 完全回弹", "键帽侧壁完整复原，粉色饱和纯粹"),
        ],
        "V2 连续 42 帧小样抽帧（macro_press | f60–f101 | PREVIEW）",
        "展示扫光提前离场后，粉色键帽起压 -> 半程 -> 触底 -> OLED 切档 -> 回弹的全程侧壁与行程阴影变化。",
        out_dir / "rev2_strip_macro_42f.png",
    )

    strip_dual = build_strip(
        v2_root / "renders" / "dual_studio__default_preview" / "display",
        [
            (36, "f36 — 一档 15% 慢转", "手机亮「一档 15%」，扇叶轻柔慢转"),
            (46, "f46 — 手机点击「三档」", "「三档 80%」卡片出现触控涟漪反馈"),
            (50, "f50 — 风扇联动切档", "+4f(67ms) 后风扇 OLED 同步切 80%"),
            (58, "f58 — 扇叶加速起势", "三片蓝扇叶开始明显拉出快门动态模糊"),
            (68, "f68 — 高速疾风", "手机 80% / 风扇 OLED 80% / 扇叶强模糊"),
            (78, "f78 — 稳定高速运转", "双机关系在无声无字幕下一目了然"),
        ],
        "V2 连续 44 帧小样抽帧（dual_studio | f36–f79 | PREVIEW）",
        "展示略俯 3/4 视角下「手机触控切档 -> 风扇 OLED 同步 -> 扇叶加速反馈」的完整双设备联动闭环。",
        out_dir / "rev2_strip_dual_44f.png",
    )

    print(json.dumps({
        "mp4_macro_preview": str(mp4_macro),
        "mp4_dual_preview": str(mp4_dual),
        "compare_macro": str(cmp_macro),
        "compare_dual": str(cmp_dual),
        "strip_macro": str(strip_macro),
        "strip_dual": str(strip_dual),
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
