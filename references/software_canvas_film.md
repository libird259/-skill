# Pure-Software Product Film Guide (Zero-Blender Track)

Use this guide when `track = software` (desktop apps, audio/video editors, code/design tools, SaaS web apps) where there is **no physical 3D hardware**. Never launch Blender or force a hardware dark-studio / phone-bezel wrapper onto a native desktop or web software tool.

---

## 1. Visual Identity & Canvas-First Staging
- **Lead with the real software canvas**: Respect the app's own color system (daylight studio, paper light, IDE slate, etc.) and let real UI artifacts — waveforms, selections, playheads, timelines, cursors, status pills, dialogs — guide the viewer's eye.
- **No synthetic templates**: Do not wrap a desktop audio/design editor inside a dark obsidian studio, floating phone frame, or rigid 3-act hardware structure.
- **Keep reading moments rock-steady**: When buttons, shortcuts, toolbar labels, or small readouts must be read, **hold camera zoom and pan still** (`velocity = 0`) long enough to read cleanly (`>= 0.8–1.2s`).

## 2. Continuous Camera Moves Over a Real Software Canvas
Follow `R7` before choreographing any pan/zoom:
1. **Start gaze**: Establish the whole workspace or problem state clearly (e.g., waveform overview + playhead encountering an awkward dead pause).
2. **Mid-motion reveal**: Glide smoothly along the timeline (`evalLinearDolly`), push smoothly into the exact edit seam / active control so the manipulation (drag selection, delete/ripple cut, filter toggle) is unmistakable even with sound muted, then pull back cleanly to the overview.
3. **Landing readability**: Settle cleanly so the viewer verifies the result both visually (tightened waveform / updated duration / unbroken playhead sweep) and at `390px` mobile width (lift critical labels or before/after markers into crisp, unobtrusive corner HUD chips if tiny UI text shrinks below legibility at `390px`).

## 3. Authentic Real-App State & Same-Gain Audio Discipline
- **Real data, real edit**: Load a real redistributable media file into the real running application; capture the real waveform/UI at exact monotonic **60.000fps** via `capture_ui_60fps_template.mjs` (`mobile: false`, `staticRoot` pointing at the app directory, `deviceScaleFactor: 1` or `2` for crisp zoom-ins).
- **Same-gain Before/After audio**: When demonstrating an audio/media edit:
  - Keep Before and After takes at the **exact same gain (`0.0 dB` delta)** so loudness tricks never fake quality.
  - **Leave the critical edit seam 100% unmasked** (duck or completely mute any background bed before and across the splice point) so the viewer hears the raw original audio improve directly as the playhead crosses the cut.

## 4. Pure-Software 5-Step Pipeline (Zero Blender)
1. **Toolchain check (no Blender)**:
   ```bash
   python <skill>/scripts/apf_cli.py check --track software --root <project_dir>
   ```
2. **Real-App 60Hz Capture**:
   Capture the real app via `capture_ui_60fps_template.mjs` (`runCaptureSession({ htmlSource, staticRoot, windowSize: '1920,1080', ... })`) with `setViewport(1920, 1080, 2, false)` (or `1` when no deep zoom is needed) so zoomed-in regions remain sharp.
3. **Canvas2D 60fps Compositor**:
   Load captured 60Hz frames through a bounded LRU cache (`MAX_LRU = 24`), apply smooth `evalLinearDolly` camera pan/zoom onto the 1920×1080 `<canvas>`, and overlay clean native-styled status pills / before-after markers that never obscure active controls.
4. **Exact-Packet 4-Tag BT.709 Encode + Same-Gain Audio Mux**:
   ```bash
   python <skill>/scripts/apf_cli.py render full --root <project_dir> --duration <sec> --fps 60 --audio <mixed.wav> --out <output.mp4>
   ```
5. **Decoded MP4 QA (Playhead/Selection Motion + 390px Mobile Check)**:
   ```bash
   python <skill>/scripts/apf_cli.py verify --mp4 <output.mp4> --duration <sec> --fps 60 --motion-windows <motion_windows.json> --sheet <contact.jpg> --mobile-strip <390px.jpg>
   ```
   Confirm two intuitive acceptance questions directly on the finished MP4:
   - **Muted**: Can a viewer immediately tell *what* was edited/removed?
   - **With sound**: Can a viewer immediately *hear* the improvement across the cut?
