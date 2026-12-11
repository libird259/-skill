#!/usr/bin/env node
/**
 * Bridge an `apple-product-film` v3.1 build (`edit-plan.json` + clean plate + audio) OR legacy `timeline.json`
 * into `video-shotcraft`'s browser Motion Workbench (`http://localhost:5198`).
 *
 * Delivers separately:
 *   1. Clean plate MP4 (`public/media/<plate>.mp4`) — title-free base plate
 *   2. Editable caption/card layer (`src/Units.tsx` + `src/workbench.ts`) with editable title, sub, x, y, color, cardBg
 *   3. Exact audio stems (`public/audio/*.wav`)
 *   4. `handoff_manifest.json` explicitly listing baked vs. editable elements
 *
 * Usage:
 *   node bridge_to_workbench.mjs --plan build/edit-plan.json --build build --out build/workbench_project
 *   node bridge_to_workbench.mjs --timeline timeline.json --out ./workbench_project
 */
import fs from 'node:fs';
import path from 'node:path';

function arg(flag, fallback = null) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}

const planPathArg = arg('--plan', null);
const buildDirArg = arg('--build', null);
const tlPathArg = arg('--timeline', null);
const outDir = path.resolve(arg('--out', 'workbench_project'));

let tl;
let bakedNote = [];
let editableNote = [];

if (planPathArg) {
  const planPath = path.resolve(planPathArg);
  const buildDir = path.resolve(buildDirArg || path.dirname(planPath));
  const plan = JSON.parse(fs.readFileSync(planPath, 'utf-8'));
  const ed = plan.edit;
  if (!ed) throw new Error('edit-plan.json has no edit block');
  const mid = ed.master_id;

  const cleanPlate = path.join(buildDir, 'edit', `${mid}_clean_plate.mp4`);
  const vidOnly = path.join(buildDir, 'edit', `${mid}_video_only.mp4`);
  const ovById = Object.fromEntries((plan.overlays || []).map(o => [o.id, o]));
  const needsClean = ed.clips.some(cl => cl.source_kind === 'overlay' && ovById[cl.source_id].plate_shot_id);
  const plateMp4 = needsClean ? cleanPlate : vidOnly;

  const audioMode = ed.audio?.mode || 'bgm_foley';
  const masterWav = path.join(buildDir, 'audio', 'master_mix.wav');
  const stemBgm = path.join(buildDir, 'audio', 'stem_bgm.wav');
  const stemFoley = path.join(buildDir, 'audio', 'stem_foley.wav');

  const required = audioMode === 'passthrough' ? [plateMp4, masterWav] : [plateMp4, stemBgm, stemFoley];
  for (const asset of required) {
    const stat = fs.statSync(asset, { throwIfNoEntry: false });
    if (!stat?.isFile() || !stat.size) throw new Error(`Missing or empty ${asset}. Run film.py build-edit before export.`);
  }

  // The plate is already composited. Assign each transition to the incoming shot.
  const shots = ed.clips.map((cl, i) => ({
    id: cl.clip_id,
    label: cl.clip_id,
    from: cl.edit_range[0],
    to: ed.clips[i + 1]?.edit_range[0] ?? ed.total_frames,
    source_kind: cl.source_kind,
  })).filter(sh => sh.to > sh.from);

  // Build editable captions from `edit.workbench_captions` OR from `foreground_overlay` / `behind_subject_title` copy
  let captions = (ed.workbench_captions || []).map(c => ({ ...c }));
  if (!captions.length && plan.overlays?.length) {
    const byClip = new Map(shots.map(sh => [sh.id, sh]));
    for (const cl of ed.clips) {
      if (cl.source_kind !== 'overlay') continue;
      const ov = ovById[cl.source_id];
      const shot = byClip.get(cl.clip_id);
      if (!ov?.plate_shot_id || !shot) continue;
      const cp = ov?.copy || {};
      const localStart = cp.start_frame ?? cp.enter_start_frame ?? 0;
      const from = shot.from + Math.max(0, localStart - cl.src_range[0]);
      if (localStart >= cl.src_range[1] || from >= shot.to) continue;
      if (cp.headline || cp.title) {
        captions.push({
          id: `${cl.clip_id}_title`,
          from,
          to: shot.to,
          kicker: cp.kicker || '',
          title: cp.headline || cp.title || '',
          sub: cp.sub || cp.subline || '',
          footer: cp.footer || '',
          x: cp.x ?? 1236,
          y: cp.y ?? 366,
          width: cp.width ?? 612,
          card_bg: cp.card_bg || (plan.qa_declarations?.theme === 'light' ? 'rgba(255,255,255,0.96)' : 'transparent'),
          accent: cp.accent || '#10b981',
          color: cp.color || (plan.qa_declarations?.theme === 'light' ? '#0f172a' : '#F5F5F7'),
          sub_color: cp.sub_color || (plan.qa_declarations?.theme === 'light' ? '#334155' : '#C1C6CE'),
          title_px: cp.title_px || 52,
          sub_px: cp.sub_px || 26,
          align: cp.align || 'left',
          light_bg: plan.qa_declarations?.theme === 'light',
        });
      }
    }
  }

  const audioTrackSrc = audioMode === 'passthrough' ? masterWav : stemBgm;
  const sfxList = audioMode !== 'passthrough'
    ? [{ src: stemFoley, target_frame: 0, peak_sec: 0, duration_sec: ed.total_duration_sec, volume: 1.0 }]
    : [];

  tl = {
    name: `${plan.project_id} · Editable Handoff`,
    fps: plan.fps,
    width: plan.resolution[0],
    height: plan.resolution[1],
    total_frames: ed.total_frames,
    background: plan.qa_declarations?.theme === 'light' ? '#f3f5f8' : '#060709',
    plate_mp4: plateMp4,
    shots,
    captions,
    bgm: { src: audioTrackSrc, volume: 1.0 },
    sfx: sfxList,
  };

  bakedNote = [
    'The plate includes the rendered camera motion, product imagery, transitions, standalone cards and tail holds used in this edit.',
  ];
  editableNote = [
    ...(captions.length ? ['Caption text, style, position and timing can be edited on the captions track.'] : []),
    'Shot segments (`shots` track) can be trimmed, reordered, scaled, or reframed.',
    'Audio tracks (`bgm` / `sfx` / passthrough master WAV) are separate sample-aligned 48 kHz WAV tracks.',
  ];
  const editableMotionPlans = [];
  for (const sh of plan.shots || []) {
    if (sh.camera_plan_rel) editableMotionPlans.push({ shot_id: sh.id, kind: 'camera_plan', src: path.join(plan.project_root, sh.camera_plan_rel), rel: sh.camera_plan_rel });
    if (sh.ui_choreography_rel) editableMotionPlans.push({ shot_id: sh.id, kind: 'ui_choreography', src: path.join(plan.project_root, sh.ui_choreography_rel), rel: sh.ui_choreography_rel });
  }
  if (editableMotionPlans.length) {
    editableNote.push('To change captured motion, edit the listed motion plans in the source project and rebuild the plate.');
  }
  tl.motion_plans = editableMotionPlans;
} else {
  const tlPath = path.resolve(tlPathArg || 'timeline.json');
  tl = JSON.parse(fs.readFileSync(tlPath, 'utf-8'));
  bakedNote = ['Base video plate MP4'];
  editableNote = ['Captions, shot timing/zoom, BGM and SFX tracks'];
}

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
    from: Math.max(0, (s.target_frame || 0) - peakF),
    duration: Math.round((s.duration_sec || 0.6) * (tl.fps || 60)),
    src: `audio/${bn}`,
    volume: s.volume ?? 1.0,
  });
}

// 0. Copy editable motion plans (if present) & write handoff_manifest.json documenting baked vs editable boundaries
const stagedMotionPlans = [];
if (tl.motion_plans?.length) {
  const mpDir = path.join(outDir, 'motion_plans');
  fs.mkdirSync(mpDir, { recursive: true });
  for (const mp of tl.motion_plans) {
    if (fs.existsSync(mp.src)) {
      const bn = path.basename(mp.src);
      fs.copyFileSync(mp.src, path.join(mpDir, bn));
      stagedMotionPlans.push({ shot_id: mp.shot_id, kind: mp.kind, file: `motion_plans/${bn}` });
    }
  }
}
fs.writeFileSync(path.join(outDir, 'handoff_manifest.json'), JSON.stringify({
  schema_version: '3.1',
  name: tl.name,
  fps: tl.fps,
  resolution: [tl.width, tl.height],
  total_frames: tl.total_frames,
  shots: tl.shots,
  clean_plate: `public/media/${plateName}`,
  audio_tracks: [
    ...(bgmName ? [`public/audio/${bgmName}`] : []),
    ...sfxList.map(s => `public/${s.src}`),
  ],
  editable_caption_count: (tl.captions || []).length,
  editable_motion_plans: stagedMotionPlans,
  baked_in_plate: bakedNote,
  editable_layers: editableNote,
}, null, 2), 'utf-8');

// 1. package.json
fs.writeFileSync(path.join(outDir, 'package.json'), JSON.stringify({
  name: (tl.name || 'apple-shotcraft-fusion').toLowerCase().replace(/[^a-z0-9-]+/g, '-').replace(/^-+|-+$/g, '') || 'apf-workbench',
  private: true,
  scripts: {
    render: 'remotion render src/index.ts HybridFilm out/hybrid_film.mp4',
  },
  dependencies: {
    react: '^19.0.0',
    'react-dom': '^19.0.0',
    remotion: '^4.0.0',
    '@remotion/cli': '^4.0.0',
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

// 3. src/Units.tsx (Editable Clean Plate Clip + Editable Title/Summary Card with live X/Y & Copy!)
fs.writeFileSync(path.join(srcDir, 'Units.tsx'), `import React from 'react';
import { AbsoluteFill, OffthreadVideo, interpolate, staticFile, useCurrentFrame } from 'remotion';

export const CleanPlateUnit: React.FC<{
  src: string;
  startFrom?: number;
  zoom?: number;
  offsetX?: number;
  offsetY?: number;
}> = ({ src, startFrom = 0, zoom = 1, offsetX = 0, offsetY = 0 }) => (
  <AbsoluteFill style={{ overflow: 'hidden', background: '#060709' }}>
    <OffthreadVideo
      src={staticFile(src)}
      muted
      startFrom={startFrom}
      style={{
        width: '100%',
        height: '100%',
        objectFit: 'cover',
        transform: \`translate(\${offsetX}px, \${offsetY}px) scale(\${zoom})\`,
      }}
    />
  </AbsoluteFill>
);

export const EDITABLE_CARD_DEFAULTS = {
  kicker: '',
  title: '标题文案',
  sub: '辅助说明',
  footer: '',
  color: '#0f172a',
  subColor: '#334155',
  cardBg: 'rgba(255, 255, 255, 0.96)',
  accent: '#10b981',
  titleSize: 52,
  subSize: 26,
  align: 'left' as 'left' | 'center' | 'right',
  posX: 1236,
  posY: 366,
  cardWidth: 612,
  duration: 150,
};

export const EditableCardUnit: React.FC<Partial<typeof EDITABLE_CARD_DEFAULTS>> = (raw) => {
  const p = { ...EDITABLE_CARD_DEFAULTS, ...raw };
  const f = useCurrentFrame();
  const fadeIn = interpolate(f, [0, 24], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const dy = interpolate(f, [0, 24], [14, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const hasCard = p.cardBg && p.cardBg !== 'transparent';

  return (
    <AbsoluteFill style={{ pointerEvents: 'none', opacity: fadeIn }}>
      <div
        style={{
          position: 'absolute',
          left: p.posX,
          top: p.posY,
          width: p.cardWidth,
          transform: \`translateY(\${dy}px)\`,
          borderRadius: hasCard ? 24 : 0,
          background: hasCard ? p.cardBg : 'transparent',
          boxShadow: hasCard ? '0 14px 36px rgba(15, 23, 42, 0.24)' : 'none',
          overflow: 'hidden',
          textAlign: p.align,
          fontFamily: '"PingFang SC", "Microsoft YaHei UI", -apple-system, sans-serif',
        }}
      >
        {hasCard && <div style={{ height: 8, width: '100%', background: p.accent }} />}
        <div style={{ padding: hasCard ? '28px 34px 30px' : '0' }}>
          {p.kicker ? (
            <div style={{
              display: 'inline-block', padding: '7px 18px', borderRadius: 999,
              background: '#ecfdf5', color: '#047857', fontSize: 19, fontWeight: 800, marginBottom: 16,
            }}>
              {p.kicker}
            </div>
          ) : null}
          <div style={{ fontSize: p.titleSize, fontWeight: 800, color: p.color, letterSpacing: '-0.02em', lineHeight: 1.15 }}>
            {p.title}
          </div>
          {p.sub ? (
            <div style={{ marginTop: 14, fontSize: p.subSize, fontWeight: 700, color: p.subColor, lineHeight: 1.45, whiteSpace: 'pre-line' }}>
              {p.sub}
            </div>
          ) : null}
          {p.footer ? (
            <div style={{
              marginTop: 22, padding: '14px 18px', borderRadius: 12,
              background: '#f1f5f9', color: '#0f766e', fontSize: 21, fontWeight: 800, fontFamily: 'Consolas, monospace',
            }}>
              {p.footer}
            </div>
          ) : null}
        </div>
      </div>
    </AbsoluteFill>
  );
};
`, 'utf-8');

// 4. src/Main.tsx
fs.writeFileSync(path.join(srcDir, 'Main.tsx'), `import React from 'react';
import { AbsoluteFill, Audio, Sequence, getInputProps, staticFile } from 'remotion';
import { CAPTIONS, FILM_META, SFX, SHOTS } from './timeline';
import { CleanPlateUnit, EditableCardUnit } from './Units';

export const HybridFilmMain: React.FC = () => {
  const { bgm = true, plate = false } = getInputProps() as { bgm?: boolean; plate?: boolean };
  return (
    <AbsoluteFill style={{ background: FILM_META.background }}>
      {SHOTS.map((sh) => (
        <Sequence key={sh.id} from={sh.from} durationInFrames={sh.to - sh.from}>
          <CleanPlateUnit src={FILM_META.plateSrc} startFrom={sh.from} />
        </Sequence>
      ))}
      {!plate && CAPTIONS.map((c: any, i: number) => (
        <Sequence key={c.id || i} from={c.from} durationInFrames={c.to - c.from}>
          <EditableCardUnit
            kicker={c.kicker || ''}
            title={c.title}
            sub={c.sub || ''}
            footer={c.footer || ''}
            color={c.color}
            subColor={c.sub_color}
            cardBg={c.card_bg}
            accent={c.accent}
            titleSize={c.title_px || 52}
            subSize={c.sub_px || 26}
            align={(c.align as 'left' | 'center' | 'right') || 'left'}
            posX={c.x ?? 1236}
            posY={c.y ?? 366}
            cardWidth={c.width ?? 612}
            duration={c.to - c.from}
          />
        </Sequence>
      ))}
      {bgm && !plate && FILM_META.bgmSrc ? <Audio src={staticFile(FILM_META.bgmSrc)} volume={1.0} /> : null}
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

const Root: React.FC = () => React.createElement(Composition, {
  id: 'HybridFilm',
  component: HybridFilmMain,
  durationInFrames: FILM_META.total,
  fps: FILM_META.fps,
  width: FILM_META.width,
  height: FILM_META.height,
});
registerRoot(Root);
`, 'utf-8');

// 6. src/workbench.ts (Exact video-shotcraft Motion Workbench manifest!)
fs.writeFileSync(path.join(srcDir, 'workbench.ts'), `import { CAPTIONS, FILM_META, SFX, SHOTS } from './timeline';
import { HybridFilmMain } from './Main';
import { CleanPlateUnit, EditableCardUnit } from './Units';

const CARD_SCHEMA = [
  { type: 'text', key: 'kicker', label: '角标', default: '' },
  { type: 'text', key: 'title', label: '主标题', default: '' },
  { type: 'textarea', key: 'sub', label: '说明正文', default: '' },
  { type: 'text', key: 'footer', label: '底部数值条', default: '' },
  { type: 'number', key: 'posX', label: '水平位置 X', min: 0, max: 1600, step: 4, default: 1236 },
  { type: 'number', key: 'posY', label: '垂直位置 Y', min: 0, max: 960, step: 4, default: 366 },
  { type: 'number', key: 'cardWidth', label: '卡片宽度', min: 280, max: 1200, step: 8, default: 612 },
  { type: 'color', key: 'color', label: '主标题颜色', default: '#0f172a' },
  { type: 'color', key: 'subColor', label: '正文颜色', default: '#334155' },
  { type: 'number', key: 'titleSize', label: '主标题字号', min: 28, max: 140, step: 2, default: 52 },
  { type: 'number', key: 'subSize', label: '正文字号', min: 18, max: 64, step: 2, default: 26 },
  { type: 'select', key: 'align', label: '对齐方式', options: ['left', 'center', 'right'], default: 'left' },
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
    component: CleanPlateUnit,
    props: { src: FILM_META.plateSrc, startFrom: sh.from, zoom: 1, offsetX: 0, offsetY: 0 },
    schema: [
      { type: 'slider', key: 'zoom', label: '镜头微缩放', min: 1, max: 1.25, step: 0.01, default: 1 },
      { type: 'number', key: 'offsetX', label: '水平偏移 X', min: -300, max: 300, step: 4, default: 0 },
      { type: 'number', key: 'offsetY', label: '垂直偏移 Y', min: -200, max: 200, step: 4, default: 0 },
    ],
    cardId: 'clean-plate-shot',
    cardName: '无字高清底片镜头',
  })),
  captions: CAPTIONS.map((c: any, idx: number) => ({
    id: c.id || \`cap_\${idx + 1}\`,
    label: c.title || \`标题层 \${idx + 1}\`,
    from: c.from,
    duration: c.to - c.from,
    component: EditableCardUnit,
    props: {
      kicker: c.kicker || '',
      title: c.title,
      sub: c.sub || '',
      footer: c.footer || '',
      color: c.color || (c.light_bg ? '#0f172a' : '#F5F5F7'),
      subColor: c.sub_color || (c.light_bg ? '#334155' : '#C1C6CE'),
      cardBg: c.card_bg || (c.light_bg ? 'rgba(255,255,255,0.96)' : 'transparent'),
      accent: c.accent || '#10b981',
      titleSize: c.title_px || 52,
      subSize: c.sub_px || 26,
      align: c.align || 'left',
      posX: c.x ?? 1236,
      posY: c.y ?? 366,
      cardWidth: c.width ?? 612,
    },
    schema: CARD_SCHEMA,
    durationProp: 'duration',
    cardId: 'editable-title-card',
    cardName: '可编辑标题卡片',
  })),
  transitions: [],
  overlays: [],
  sfx: SFX,
  bgm: FILM_META.bgmSrc ? [{ from: 0, duration: FILM_META.total, src: FILM_META.bgmSrc, volume: 1.0 }] : [],
  order: ['transitions', 'captions', 'overlays'],
  original: HybridFilmMain,
};
`, 'utf-8');

console.log(`[Workbench Bridge] Generated editable video-shotcraft project -> ${outDir}`);
console.log(`  Clean plate : public/media/${plateName}`);
console.log(`  Captions    : ${(tl.captions || []).length} editable layer(s)`);
console.log(`  Open        : node <video-shotcraft>/workbench/scripts/open.mjs "${outDir}"`);
