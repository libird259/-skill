# `apple-product-film` v3.0 — 苹果发布会级 60fps 硬件宣传片制作技能包

简体中文 | [English](./README.en.md)

一套兼容 **Antigravity**、**OpenAI Codex** 与 **Claude Code** 的 Agent Skill，通过四模块契约化管线制作 **1080p 60fps BT.709** 苹果发布会风格的软硬件产品宣传片：真实 **Blender Cycles OptiX + AgX** 动态硬件序列、**32 位 Cryptomatte** 主体后方字效、数据驱动透明 RGBA **Bento**、**48 kHz** 源帧锚定拟音/BGM 自动避让混音，以及三态（`PASS / REVIEW / FAIL`）自动化验收门禁。

---

## v3.0 四模块架构（告别 v2.0 伪 3D 妥协）

1. **模块① 动态硬件影棚与扫光模板**（`scripts/plan.py`, `scripts/capture_ui.mjs`, `scripts/cycles_studio_template.py`, `scripts/blender/{studio,animation}.py`）
   - 相机、窄条扫光、实体按键行程、转子单调积分角速度与 Headless Chrome 实采 OLED/手机屏幕共享 `60/1 fps` 统一帧时钟。
   - 真 Cycles `OptiX + AgX`、真实 `180°` 快门运动模糊、有厚度的物理透射玻璃（`IOR 1.5 / Coat 1.0`）、同棚双机接触影与互反射；每镜保留相对路径 `.blend`、16 位线性 `beauty_*.exr` 与 **32 位全浮点无损 `crypto_*.exr`**，支持分批断点续跑与输入变更精准缓存失效。
2. **模块② 主体后方字效与数据驱动 Bento**（`scripts/extract_crypto_matte.py`, `scripts/render_overlay.mjs`, `scripts/composite_overlay.py`）
   - 直接从 32 位 Cryptomatte 提取逐帧带运动模糊的主体遮罩，通过 `Over(Plate * Matte32f, Over(Title_RGBA, Plate))` 渲染主体后方升起标题。
   - Headless Chrome CDP 直出 32 位真透明 RGBA 序列（`min_alpha == 0`），文案与规格数据（`copy.json` / `product_specs.json`）与 3D 缓存完全解耦，改字只重算排版与合成，0 次 3D 重渲、0 次遮罩重提。
3. **模块③ 整片剪辑、48 kHz 拟音与 BGM 避让混音**（`scripts/mix_audio.py`, `scripts/assemble_edit.py`）
   - 严格 `1:1` 原速拼接（不靠加速卡片凑时长），输出完整逐帧映射表 `edit_frame_map.json`。
   - 所有 Foley 与 BGM 避让窗口按 `(clip_id, source_local_frame)` 自动映射至成片帧号与采样点（`sample = edit_frame * 800`）；输出**全混版 MP4**、**Foley-only 版 MP4**（视频轨 `-c:v copy` 逐比特一致）及 **3 条同零点 48 kHz WAV 分轨**（`stem_bgm.wav`、`stem_foley.wav`、`master_mix.wav`）。
4. **模块④ 三态自动化 QA 与人工试听门禁**（`scripts/verify_master_mp4.py`, `scripts/run_qa_suite.py`）
   - 9 项门禁覆盖封装 `+faststart` / 严格 `60/1` CFR / `BT.709`、解码时长与响度、原曲相关性、关键拟音存在与亚帧对齐、片尾闪帧、尾部截断、缓存新鲜度、必需证据完整度，以及通用的**片尾音乐淡出期气流压过音乐检测（标记 `REVIEW` 并自动导出同增益试听 WAV）**。
   - 任何必需证据缺失或存在 `REVIEW`/`FAIL` 时，绝不输出 `ALL GATES PASSED`。

---

## 干净目录快速复现（Windows PowerShell）

```powershell
# 0. 检查本机 Blender / OptiX / Chrome / Node / FFmpeg
python scripts/detect_toolchain.py

# 1. 编译统一帧表
python scripts/film.py plan --project examples/fan/film.json --out build/clean_run

# 2. 采集真实 UI 序列 + Cycles OptiX 渲染（先 --preview 看片，再全量分批渲染）
python scripts/film.py capture --project examples/fan/film.json --out build/clean_run
python scripts/film.py build --project examples/fan/film.json --out build/clean_run --shot macro_press --batch-size 40
python scripts/film.py build --project examples/fan/film.json --out build/clean_run --shot dual_studio --batch-size 40

# 3. 提取 32 位遮罩、渲染透明 RGBA 动效并合成模块②样片
python scripts/film.py build-overlay --project examples/fan/film.json --out build/clean_run

# 4. 整片混音与单代无损拼接（如本机无示例外置原曲，通过 --bgm 指定任意可用音乐）
python scripts/film.py build-edit --project examples/fan/film.json --out build/clean_run --bgm <path/to/music.mp3>

# 5. 运行三态 QA 验收（生成 qa_report_delivery.json / .md）
python scripts/film.py qa --project examples/fan/film.json --out build/clean_run --label delivery
```

> **素材边界提示**：示例工程的 3D 模型、UI 页面与透明动效模板均随仓库提供在 [`examples/fan/`](./examples/fan/ASSETS.md)；示例原曲（`3strikes_original.mp3`）属本机外置音频未入库。在干净机器上若缺少外置原曲，`film.py mix` 会输出 `[ASSET DIAGNOSTIC]` 并指引通过 `--bgm` 指定替代曲目。

---

## 目录导航

- [`SKILL.md`](./SKILL.md)：面向智能体的完整 v3.0 制片规范、命令手册、失败恢复与通用/示例边界说明
- [`references/render_contract.md`](./references/render_contract.md)：模块①–④统一帧时钟、EXR/Cryptomatte、RGBA 合成、48 kHz 音频与 QA 门禁契约
- [`references/marcom_art_direction.md`](./references/marcom_art_direction.md)：通用产品片美术原则与人工看片/试听核验清单
- [`examples/fan/ASSETS.md`](./examples/fan/ASSETS.md)：智能小风扇示例的真实/demo 素材 provenance、说明性转速披露与人工试听记录
- [`scripts/film.py`](./scripts/film.py)：统一公开 CLI（`plan / capture / render / encode / build / matte / overlay / composite / build-overlay / mix / assemble / build-edit / qa`）

---

## 环境要求

- Windows 11 / Linux / macOS，Python 3.10+（`numpy`, `Pillow`）
- Blender 4.5 LTS（支持 `OptiX` GPU 与 `AgX`）
- Node.js 20+（零外部依赖，使用内置 WebSocket 驱动 Headless Chrome CDP）& Google Chrome
- FFmpeg / ffprobe（含 `libx264`、`aac`、`ebur128`）

## 开源协议

MIT License
