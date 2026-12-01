#!/usr/bin/env node
/**
 * Deterministic Headless Chrome WebGL2 (D3D11/ANGLE 4x MSAA) -> FFmpeg BT.709 1080p60 Master Renderer (v2.0).
 *
 * Upgraded Plan-A Fusion capabilities:
 * - Modes: `preview` (24 stills), `full` (60fps master), `plate` (60fps zero-caption clean plate for JianYing/Workbench!)
 * - `--sfx-manifest timeline.json`: peak-frame-aligned multi-SFX mixing + `alimiter=limit=0.95`
 * - `--dual-masters`: zero-reencode (`-c:v copy`) instant export of `*_no_bgm_sfx.mp4` alongside `*_with_bgm.mp4`
 */
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { spawn, execFileSync } from 'node:child_process';
import { once } from 'node:events';

function arg(flag, fallback = null) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}
const hasFlag = (flag) => process.argv.includes(flag);

const mode = ['full', 'plate'].includes(process.argv[2]) ? process.argv[2] : 'preview';
const root = path.resolve(arg('--root', process.cwd()));
const durationSec = Number(arg('--duration', '60'));
const expectedFrames = mode === 'preview' ? Number(arg('--frames', '24')) : Math.round(durationSec * 60);
const audioPath = arg('--audio', '');
const sfxManifestPath = arg('--sfx-manifest', '');
const outMp4 = path.resolve(arg('--out', path.join(root, mode === 'plate' ? 'clean_plate_60fps.mp4' : 'master_60fps.mp4')));
const dualMasters = hasFlag('--dual-masters');
const stillDir = path.join(root, 'keyframes');
fs.mkdirSync(stillDir, { recursive: true });

function findFfmpeg() {
  if (process.env.FFMPEG_BIN && fs.existsSync(process.env.FFMPEG_BIN)) return process.env.FFMPEG_BIN;
  try {
    return execFileSync('python', ['-c', 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())'], { encoding: 'utf8' }).trim();
  } catch {
    return 'ffmpeg';
  }
}

function findChrome() {
  for (const p of [
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  ]) {
    if (fs.existsSync(p)) return p;
  }
  return 'google-chrome';
}

const ff = findFfmpeg();

function buildAudioFilterArgs(includeBgm) {
  const inputs = [];
  const chains = [];
  const mixLabels = [];
  let inIdx = 1; // 0 is image2pipe video (or video file when remuxing)
  const fadeStart = Math.max(0, durationSec - 0.85).toFixed(2);

  if (includeBgm && audioPath && fs.existsSync(audioPath)) {
    inputs.push('-i', path.resolve(audioPath));
    chains.push(`[${inIdx}:a]aresample=48000,volume=0.92,afade=t=out:st=${fadeStart}:d=0.85[bgm]`);
    mixLabels.push('[bgm]');
    inIdx++;
  }
  if (sfxManifestPath && fs.existsSync(sfxManifestPath)) {
    const tl = JSON.parse(fs.readFileSync(sfxManifestPath, 'utf-8'));
    const fps = tl.fps || 60;
    for (let i = 0; i < (tl.sfx || []).length; i++) {
      const s = tl.sfx[i];
      if (!fs.existsSync(s.src)) continue;
      inputs.push('-i', path.resolve(s.src));
      const delayMs = Math.max(0, Math.round(((s.target_frame / fps) - (s.peak_sec || 0)) * 1000));
      const vol = s.volume ?? 0.55;
      chains.push(`[${inIdx}:a]aresample=48000,volume=${vol},adelay=${delayMs}|${delayMs}[sfx${i}]`);
      mixLabels.push(`[sfx${i}]`);
      inIdx++;
    }
  }
  if (!mixLabels.length) return { inputs: [], filterArgs: [], mapAudio: [] };
  if (mixLabels.length === 1) {
    chains.push(`${mixLabels[0]}alimiter=limit=0.95:attack=5:release=50[aout]`);
  } else {
    chains.push(`${mixLabels.join('')}amix=inputs=${mixLabels.length}:normalize=0:duration=first,alimiter=limit=0.95:attack=5:release=50[aout]`);
  }
  return {
    inputs,
    filterArgs: ['-filter_complex', chains.join(';')],
    mapAudio: ['-map', '[aout]', '-ar', '48000', '-ac', '2', '-c:a', 'aac', '-b:a', '256k'],
  };
}

let enc = null;
if (mode === 'full' || mode === 'plate') {
  const audioSpec = mode === 'full' ? buildAudioFilterArgs(true) : { inputs: [], filterArgs: [], mapAudio: ['-an'] };
  const args = [
    '-v', 'error', '-y', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-framerate', '60', '-i', '-',
    ...audioSpec.inputs,
    ...audioSpec.filterArgs,
    '-t', String(durationSec),
    '-map', '0:v',
    ...audioSpec.mapAudio,
    '-vf', 'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709',
    '-c:v', 'libx264', '-x264-params', 'colorprim=bt709:transfer=bt709:colormatrix=bt709',
    '-preset', 'fast', '-crf', '17', '-profile:v', 'high', '-level:v', '4.2',
    '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
    '-movflags', '+faststart', outMp4,
  ];
  enc = spawn(ff, args, { stdio: ['pipe', 'inherit', 'inherit'] });
}

const mime = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8', '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp', '.glb': 'model/gltf-binary',
};

let browser = null;
let count = 0;
let done = false;

const server = http.createServer(async (req, res) => {
  try {
    const u = new URL(req.url, 'http://127.0.0.1');
    if (req.method === 'POST') {
      const chunks = [];
      for await (const c of req) chunks.push(c);
      const buf = Buffer.concat(chunks);
      if (u.pathname === '/frame') {
        if (!enc.stdin.write(buf)) await once(enc.stdin, 'drain');
        count++;
        if (count % 300 === 0) console.log(`[render:${mode}] ${count}/${expectedFrames} frames`);
      } else if (u.pathname === '/still') {
        const name = (u.searchParams.get('name') || `kf_${count}`).replace(/[^a-z0-9._-]/gi, '_');
        fs.writeFileSync(path.join(stillDir, `${name}.jpg`), buf);
        count++;
      } else if (u.pathname === '/log') {
        console.log('[page]', buf.toString());
      } else if (u.pathname === '/error') {
        throw new Error(buf.toString());
      } else if (u.pathname === '/done') {
        if (count !== expectedFrames) throw new Error(`Expected ${expectedFrames} frames, got ${count}`);
        done = true;
        res.end('ok');
        browser.kill();
        if (enc) {
          const exited = once(enc, 'exit');
          enc.stdin.end();
          const [code] = await exited;
          if (code !== 0) throw new Error(`FFmpeg exited with ${code}`);
        }
        // Optional zero-reencode SFX-only master (video-shotcraft Principle #5)
        if (mode === 'full' && dualMasters && sfxManifestPath) {
          const sfxSpec = buildAudioFilterArgs(false);
          if (sfxSpec.inputs.length) {
            const noBgmOut = outMp4.replace(/\.mp4$/i, '_no_bgm_sfx.mp4');
            execFileSync(ff, [
              '-v', 'error', '-y', '-i', outMp4,
              ...sfxSpec.inputs, ...sfxSpec.filterArgs,
              '-t', String(durationSec), '-map', '0:v', ...sfxSpec.mapAudio,
              '-c:v', 'copy', '-movflags', '+faststart', noBgmOut,
            ]);
            console.log(`[dual-master] Instant zero-reencode SFX-only master -> ${noBgmOut}`);
          }
        }
        console.log(`[done] Verified ${count} frames -> ${mode === 'preview' ? stillDir : outMp4}`);
        server.closeAllConnections();
        server.close();
        return;
      }
      res.end('ok');
      return;
    }

    const rel = decodeURIComponent(u.pathname).slice(1);
    if (rel.includes('..')) throw new Error('Path traversal blocked');
    const file = path.join(root, rel || 'index.html');
    if (!fs.existsSync(file) || !fs.statSync(file).isFile()) { res.writeHead(404); res.end(); return; }
    res.setHeader('Content-Type', mime[path.extname(file).toLowerCase()] || 'application/octet-stream');
    fs.createReadStream(file).pipe(res);
  } catch (err) {
    console.error(err);
    res.end();
    browser?.kill();
    enc?.kill();
    process.exit(1);
  }
});

server.listen(0, '127.0.0.1', () => {
  const profile = path.join(root, '.chrome_render_profile');
  fs.mkdirSync(profile, { recursive: true });
  const url = `http://127.0.0.1:${server.address().port}/?mode=${mode}${mode === 'plate' ? '&plate=1' : ''}`;
  browser = spawn(findChrome(), [
    '--headless=new', '--use-gl=angle', '--use-angle=d3d11', '--enable-webgl',
    '--ignore-gpu-blocklist', '--no-sandbox', '--disable-dev-shm-usage', '--disable-background-timer-throttling',
    '--disable-renderer-backgrounding', `--user-data-dir=${profile}`, url,
  ], { stdio: ['ignore', 'ignore', 'pipe'] });
  browser.on('exit', (code) => {
    if (!done) {
      console.error(`Chrome exited prematurely (${code})`);
      enc?.kill();
      process.exit(1);
    }
  });
});
