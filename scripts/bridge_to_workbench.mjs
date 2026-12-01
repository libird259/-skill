#!/usr/bin/env node
/**
 * Bridge an apple-product-film 60fps clean plate + timeline.json into video-shotcraft's
 * browser Motion Workbench (`http://localhost:5198`) so every Cycles 3D hardware shot,
 * Titanium phone spin, caption, and SFX is visually editable on a multi-track timeline
 * AND mixable with all 124+ video-shotcraft Remotion shot cards!
 *
 * Usage:
 *   node bridge_to_workbench.mjs --timeline timeline.json --out ./workbench_project
 * Then launch:
 *   node <video-shotcraft>/workbench/scripts/open.mjs ./workbench_project
 */
import fs from 'node:fs';
import path from 'node:path';

function arg(flag, fallback = null) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}

const tlPath = path.resolve(arg('--timeline', 'timeline.json'));
const outDir = path.resolve(arg('--out', 'workbench_project'));
const tl = JSON.parse(fs.readFileSync(tlPath, 'utf-8'));

const srcDir = path.join(outDir, 'src');
const pubDir = path.join(outDir, 'public');
const pubAudio = path.join(pubDir, 'audio');
const pubMedia = path.join(pubDir, 'media');
fs.mkdirSync(srcDir, { recursive: true });
fs.mkdirSync(pubAudio, { recursive: true });
fs.mkdirSync(pubMedia, { recursive: true });

// Stage plate + audio into public/
const plateName = path.basename(tl.plate_mp4);
if (fs.existsSync(tl.plate_mp4)) {
  fs.copyFileSync(tl.plate_mp4, path.join(pubMedia, plateName));
}
let bgmName = '';
if (tl.bgm?.src && fs.existsSync(tl.bgm.src)) {
  bgmName = path.basename(tl.bgm.src);
  fs.copyFileSync(tl.bgm.src, path.join(pubAudio, bgmName));
}
const sfxList = [];
for (const s of tl.sfx || []) {
  if (!fs.existsSync(s.src)) continue;
  const bn = path.basename(s.src);
  fs.copyFileSync(s.src, path.join(pubAudio, bn));
  const peakF = Math.round((s.peak_sec || 0) * (tl.fps || 60));
  sfxList.push({
    from: Math.max(0, s.target_frame - peakF),
    duration: Math.round((s.duration_sec || 0.6) * (tl.fps || 60)),
    src: `audio/${bn}`,
    volume: s.volume ?? 0.55,
  });
}

// 1. package.json
fs.writeFileSync(path.join(outDir, 'package.json'), JSON.stringify({
  name: (tl.name || 'apple-shotcraft-fusion').toLowerCase().replace(/[^a-z0-9-]+/g, '-'),
  private: true,
  scripts: {
    render: 'npx remotion render src/index.ts HybridFilm out/hybrid_film.mp4',
  },
  dependencies: {
    react: '^19.0.0',
    'react-dom': '^19.0.0',
    remotion: '^4.0.0',
  },
}, null, 2), 'utf-8');

// 2. src/timeline.ts (Single Source of Truth shared by Main.tsx and workbench.ts)
fs.writeFileSync(path.join(srcDir, 'timeline.ts'), `// Auto-generated Single Source of Truth for Remotion & video-shotcraft Motion Workbench
export const FILM_META = ${JSON.stringify({
  name: tl.name || 'Apple × Shotcraft Fusion',
  fps: tl.fps || 60,
  width: tl.width || 1920,
  height: tl.height || 1080,
  total: tl.total_frames,
  background: tl.background || '#060709',
  plateSrc: `media/${plateName}`,
  bgmSrc: bgmName ? `audio/${bgmName}` : '',
}, null, 2)} as const;

export const SHOTS = ${JSON.stringify(tl.shots, null, 2)} as const;
export const CAPTIONS = ${JSON.stringify(tl.captions || [], null, 2)} as const;
export const SFX = ${JSON.stringify(sfxList, null, 2)} as const;
`, 'utf-8');

// 3. src/Units.tsx (Editable Workbench Components: Cycles/WebGL Shot Clip + Editable Apple Caption)
fs.writeFileSync(path.join(srcDir, 'Units.tsx'), `import React from 'react';
import { AbsoluteFill, OffthreadVideo, interpolate, staticFile, useCurrentFrame } from 'remotion';

export const CyclesClipUnit: React.FC<{
  src: string;
  startFrom?: number;
  zoom?: number;
}> = ({ src, startFrom = 0, zoom = 1 }) => (
  <AbsoluteFill style={{ overflow: 'hidden', background: '#060709' }}>
    <OffthreadVideo
      src={staticFile(src)}
      muted
      startFrom={startFrom}
      style={{
        width: '100%',
        height: '100%',
        objectFit: 'cover',
        transform: \`scale(\${zoom})\`,
      }}
    />
  </AbsoluteFill>
);

export const APPLE_CAPTION_DEFAULTS = {
  title: '标题文案',
  sub: '辅助说明',
  color: '#F5F5F7',
  subColor: '#C1C6CE',
  titleSize: 64,
  subSize: 32,
  align: 'left' as 'left' | 'center' | 'right',
  posY: 885,
  duration: 120,
};

export const AppleCaptionUnit: React.FC<Partial<typeof APPLE_CAPTION_DEFAULTS>> = (raw) => {
  const p = { ...APPLE_CAPTION_DEFAULTS, ...raw };
  const f = useCurrentFrame();
  const op = Math.min(
    interpolate(f, [0, 12], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }),
    interpolate(f, [Math.max(13, p.duration - 12), p.duration], [1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }),
  );
  const dy = interpolate(f, [0, 16], [14, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const padX = 88;
  return (
    <AbsoluteFill style={{ pointerEvents: 'none', opacity: op }}>
      <div
        style={{
          position: 'absolute',
          left: padX,
          right: padX,
          top: p.posY - p.titleSize,
          textAlign: p.align,
          transform: \`translateY(\${dy}px)\`,
          fontFamily: '-apple-system, "SF Pro Display", "PingFang SC", "Microsoft YaHei UI", sans-serif',
        }}
      >
        <div style={{ fontSize: p.titleSize, fontWeight: 700, color: p.color, letterSpacing: '-0.025em', lineHeight: 1.12 }}>
          {p.title}
        </div>
        {p.sub ? (
          <div style={{ marginTop: 10, fontSize: p.subSize, fontWeight: 450, color: p.subColor, letterSpacing: '-0.01em' }}>
            {p.sub}
          </div>
        ) : null}
      </div>
    </AbsoluteFill>
  );
};
`, 'utf-8');

// 4. src/Main.tsx
fs.writeFileSync(path.join(srcDir, 'Main.tsx'), `import React from 'react';
import { AbsoluteFill, Audio, Sequence, getInputProps, staticFile } from 'remotion';
import { CAPTIONS, FILM_META, SFX, SHOTS } from './timeline';
import { AppleCaptionUnit, CyclesClipUnit } from './Units';

export const HybridFilmMain: React.FC = () => {
  const { bgm = true, plate = false } = getInputProps() as { bgm?: boolean; plate?: boolean };
  return (
    <AbsoluteFill style={{ background: FILM_META.background }}>
      {SHOTS.map((sh) => (
        <Sequence key={sh.id} from={sh.from} durationInFrames={sh.to - sh.from}>
          <CyclesClipUnit src={FILM_META.plateSrc} startFrom={sh.from} />
        </Sequence>
      ))}
      {!plate && CAPTIONS.map((c, i) => (
        <Sequence key={i} from={c.from} durationInFrames={c.to - c.from}>
          <AppleCaptionUnit
            title={c.title}
            sub={c.sub}
            color={c.color}
            subColor={c.sub_color}
            titleSize={c.title_px || 64}
            subSize={c.sub_px || 32}
            align={(c.align as 'left' | 'center' | 'right') || 'left'}
            posY={c.y_px || 890}
            duration={c.to - c.from}
          />
        </Sequence>
      ))}
      {bgm && !plate && FILM_META.bgmSrc ? <Audio src={staticFile(FILM_META.bgmSrc)} volume={0.92} /> : null}
      {!plate && SFX.map((s, i) => (
        <Sequence key={i} from={s.from} durationInFrames={s.duration}>
          <Audio src={staticFile(s.src)} volume={s.volume} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};
`, 'utf-8');

// 5. src/index.ts
fs.writeFileSync(path.join(srcDir, 'index.ts'), `import React from 'react';
import { Composition, registerRoot } from 'remotion';
import { HybridFilmMain } from './Main';
import { FILM_META } from './timeline';

const Root: React.FC = () => (
  <Composition
    id="HybridFilm"
    component={HybridFilmMain}
    durationInFrames={FILM_META.total}
    fps={FILM_META.fps}
    width={FILM_META.width}
    height={FILM_META.height}
  />
);
registerRoot(Root);
`, 'utf-8');

// 6. src/workbench.ts (Exact video-shotcraft Motion Workbench manifest!)
fs.writeFileSync(path.join(srcDir, 'workbench.ts'), `import { CAPTIONS, FILM_META, SFX, SHOTS } from './timeline';
import { HybridFilmMain } from './Main';
import { AppleCaptionUnit, CyclesClipUnit } from './Units';

const CAPTION_SCHEMA = [
  { type: 'text', key: 'title', label: '主标题', default: '' },
  { type: 'text', key: 'sub', label: '副标题', default: '' },
  { type: 'color', key: 'color', label: '主标题颜色', default: '#F5F5F7' },
  { type: 'color', key: 'subColor', label: '副标题颜色', default: '#C1C6CE' },
  { type: 'number', key: 'titleSize', label: '主标题字号', min: 48, max: 180, step: 2, default: 64 },
  { type: 'number', key: 'subSize', label: '副标题字号', min: 28, max: 72, step: 2, default: 32 },
  { type: 'select', key: 'align', label: '对齐方式', options: ['left', 'center', 'right'], default: 'left' },
  { type: 'number', key: 'posY', label: '垂直位置 Y', min: 60, max: 980, step: 10, default: 890 },
];

export const WORKBENCH = {
  name: FILM_META.name,
  fps: FILM_META.fps,
  width: FILM_META.width,
  height: FILM_META.height,
  total: FILM_META.total,
  background: FILM_META.background,
  shots: SHOTS.map((sh) => ({
    id: sh.id,
    label: sh.label || sh.id,
    from: sh.from,
    duration: sh.to - sh.from,
    component: CyclesClipUnit,
    props: { src: FILM_META.plateSrc, startFrom: sh.from, zoom: 1 },
    schema: [{ type: 'slider', key: 'zoom', label: '镜头微缩放', min: 1, max: 1.25, step: 0.01, default: 1 }],
    cardId: 'cycles-3d-shot',
    cardName: 'Cycles 3D 光追镜头',
  })),
  captions: CAPTIONS.map((c, idx) => ({
    id: \`cap_\${idx + 1}\`,
    label: c.title || \`字幕 \${idx + 1}\`,
    from: c.from,
    duration: c.to - c.from,
    component: AppleCaptionUnit,
    props: {
      title: c.title,
      sub: c.sub || '',
      color: c.color || (c.light_bg ? '#1A1D24' : '#F5F5F7'),
      subColor: c.sub_color || (c.light_bg ? '#4A525C' : '#C1C6CE'),
      titleSize: c.title_px || 64,
      subSize: c.sub_px || 32,
      align: c.align || 'left',
      posY: c.y_px || 890,
    },
    schema: CAPTION_SCHEMA,
    durationProp: 'duration',
    cardId: 'apple-caption',
    cardName: 'Apple 字幕层',
  })),
  transitions: [],
  overlays: [],
  sfx: SFX,
  bgm: FILM_META.bgmSrc ? [{ from: 0, duration: FILM_META.total, src: FILM_META.bgmSrc, volume: ${tl.bgm?.volume ?? 0.90} }] : [],
  order: ['transitions', 'captions', 'overlays'],
  original: HybridFilmMain,
};
`, 'utf-8');

console.log(`[Workbench Bridge] Generated editable video-shotcraft project -> ${outDir}`);
console.log(`  Open in browser workbench: node <video-shotcraft>/workbench/scripts/open.mjs "${outDir}"`);
