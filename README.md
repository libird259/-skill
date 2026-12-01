# `apple-product-film` — 苹果发布会级 60fps 3D 产品宣传片技能包

简体中文 | [English](./README.en.md)

一套兼容 **Antigravity**、**OpenAI Codex** 与 **Claude Code** 的 Agent Skill，用于全流程自动化制作**苹果发布会（Apple Keynote）级别的 1080p 60fps 软硬件 3D 产品宣传大片**（输出 PowerPoint 完美兼容的 H.264 / BT.709 MP4）。

---

## 核心技术架构：离线物理光追 × 实时 WebGL2 混合制片

彻底告别纯 WebGL 的“塑料发光感”和纯 2D 剪辑的“PPT 廉价感”：

1. **真实硬件特写 → Blender Cycles GPU 光追棚拍（`scripts/cycles_studio_template.py`）**
   - 直接导入项目真实的 CAD / STL / GLB 外壳模型，自动完成顶点焊接、`BEVEL + WEIGHTED_NORMAL` 机械倒角、微米级陶瓷喷砂程序化粗糙度噪点与内六角螺丝等精密细节建模。
   - 在 `OptiX GPU` + `AgX - Medium High Contrast` 下输出 `2304×1296` 超采样棚拍底片、**16 位 RG 双通道打包深度图（65,536 级精度，零视差条纹）** 以及屏幕四角精确透视矩阵（`projection.json`）。
2. **2.5D 抗撕裂视差 + 实机屏幕透视贴合（`references/hybrid_webgl_shaders.md`）**
   - 5 采样前景轮廓保护（Silhouette Guard）杜绝镜头微距滑行时的边缘拉扯；通过 `Matrix3` 单应性投影把固件真实 OLED / LCD 像素画面叠加至实体玻璃凹槽，并保留真实环境玻璃反光。
3. **软件交互展示 → Headless Chrome 真机 Retina 录屏**
   - 用确定性状态接口驱动项目**真实的网页/应用源码**，在 Retina 分辨率下实录 CSS `backdrop-filter` 液态玻璃滚动、WAAPI 物理 FLIP 变身、灵动岛弹出和温度曲线触控拖拽。
4. **3D 钛金属手机酷炫旋转 → Three.js WebGL2 (`4× MSAA HalfFloat`)**
   - 搭建程序化柔光箱 `PMREM` 影棚环境，配备 SDF 精确圆角裁切（彻底消除边框暗角破面）、WWDC23 临界阻尼弹簧曲线、以及随角速度平滑变化的纯净方向性快门模糊。
   - 严格遵循**黑棚看金属、白棚读界面**的双影棚交替法则与克制短句文案（详见 `references/marcom_art_direction.md`）。
5. **原曲毫秒级卡点 + 广播级母带验收（`scripts/analyze_audio_beats.py` / `render_60fps_server.mjs` / `verify_master_mp4.py`）**
   - 多频段 STFT 瞬态分析自动对齐 `1/60s` 帧边界；
   - FFmpeg 显式封装 `bt709` + `yuv420p` + `alimiter=0.95` 防礼堂爆音限幅 + `-movflags +faststart`；
   - 自动验收 `moov` 原子顺序、严格 60fps CFR、原曲波形相关系数、高光过曝预警与尾帧 1.5s 静止定格，并生成 24 镜审片总览图强制自检。

---

## 目录说明（v2.0 融合版）

- `SKILL.md`：8 步完整制片规范、双技能路由分工（与 `video-shotcraft` 协同）与独立盲审终检门禁
- `references/marcom_art_direction.md`：苹果发布会 6 大去廉价感铁律、`R1–R4 / Q1–Q11` 节奏可读性判例清单与影棚布光参数
- `references/hybrid_webgl_shaders.md`：16 位抗撕裂 2.5D 视差着色器、单应性映射、SDF 圆角屏幕与物理弹簧库
- `scripts/detect_toolchain.py`：自动探测本机 Blender（即便不在 `PATH`）、Chrome、Node、Three.js 与 FFmpeg
- `scripts/extract_design_tokens.mjs`：从产品真实网页自动提取色板、圆角、字体与毛玻璃 Token
- `scripts/analyze_audio_beats.py`：原曲多频段鼓点与人声切片瞬态分析器
- `scripts/cycles_studio_template.py`：Blender Cycles OptiX + AgX + 16 位深度图棚拍模板
- `scripts/render_60fps_server.mjs`：支持 `preview / full / plate` 三模式 + 峰值对齐多轨音效 + `--dual-masters` 零重编码三版母带分流
- `scripts/export_jianying_win.py`：原生直出 Windows 剪映专业版可编辑多轨草稿（分镜底片 + 原生可改中文字幕轨 + BGM + 自动分道 SFX）
- `scripts/bridge_to_workbench.mjs`：一键桥接至 `video-shotcraft` 浏览器可视化时间轴工作台（`http://localhost:5198`）
- `scripts/verify_master_mp4.py`：MP4 技术规格 + `R1/Q11` 审美门禁 + 480px 手机小窗可读性总览图验收脚本

---

## 快速安装

直接克隆到你所用智能体的全局技能目录即可生效：

```bash
# Antigravity / 通用多智能体标准目录
git clone https://github.com/libird259/-skill.git ~/.agents/skills/apple-product-film

# OpenAI Codex
git clone https://github.com/libird259/-skill.git ~/.codex/skills/apple-product-film

# Antigravity 全局配置目录
git clone https://github.com/libird259/-skill.git ~/.gemini/config/skills/apple-product-film
```

Windows PowerShell 直接执行：

```powershell
git clone https://github.com/libird259/-skill.git "$HOME\.agents\skills\apple-product-film"
git clone https://github.com/libird259/-skill.git "$HOME\.codex\skills\apple-product-film"
```

---

## 使用方法

安装后，在 **Antigravity / Codex / Claude Code** 中直接提出类似需求，即可自动触发本技能：
- 「用我手头的真实外壳 GLB、网页源码和这首 MP3，生成一条 60 秒苹果发布会风格的 1080p60 宣传大片，用来嵌进答辩 PPT」

## 环境依赖

- Python 3.10+：`numpy`、`Pillow`、`imageio-ffmpeg`
- Node.js 20+、`three`、Google Chrome（支持 ANGLE D3D11 WebGL2）
- Blender 4.x+（强烈推荐配备支持 OptiX/CUDA/Metal 的 GPU 用于光追硬件棚拍）

## 开源协议

MIT License
