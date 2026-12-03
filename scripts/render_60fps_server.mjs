#!/usr/bin/env node
/**
 * Deterministic Headless Chrome Compositor -> FFmpeg Exact-Packet 4-Tag BT.709 1080p60 Master Renderer (v3.0).
 *
 * Key v3.0 guarantees:
 *   - Exact packet-count muxing: computes `EXACT_DUR = (TOTAL_FRAMES / fps).toFixed(6)` and NEVER uses `-shortest`
 *     so trailing frames are never silently chopped by audio duration rounding.
 *   - Explicit 4-tag BT.709 chain (`color_range=tv`, `color_space=bt709`, `color_primaries=bt709`, `color_transfer=bt709`)
 *     plus `+faststart` (`moov` before `mdat`).
 *   - Automatic post-mux `ffprobe -count_packets` self-assertion before exit.
 *   - Supports `preview` (keyframe stills), `animatic` (15fps draft), `full` (60fps master), `plate` (clean plate),
 *     plus optional `--sfx-manifest timeline.json` & `--dual-masters` zero-reencode export.
 *   - Optional `--mount /prefix=abs_dir` flags (repeatable) so any external asset/Three.js folder can be mounted cleanly.
 */
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { spawn, spawnSync, execFileSync } from 'node:child_process';
import { once } from 'node:events';

function arg(flag, fallback = null) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}
function multiArg(flag) {
  const out = [];
  for (let i = 0; i < process.argv.length - 1; i++) {
    if (process.argv[i] === flag) out.push(process.argv[i + 1]);
  }
  return out;
}
const hasFlag = (flag) => process.argv.includes(flag);

const mode = ['full', 'plate', 'animatic', 'preview'].includes(process.argv[2]) ? process.argv[2] : 'preview';
const root = path.resolve(arg('--root', process.cwd()));
const htmlEntry = arg('--entry', 'index.html');
const fps = Number(arg('--fps', mode === 'animatic' ? '15' : '60'));
const t0 = Number(arg('--t0', '0'));
const durationSec = Number(arg('--duration', '60'));
const t1 = Number(arg('--t1', String(t0 + durationSec)));
const totalFrames = mode === 'preview' ? Number(arg('--frames', '24')) : Math.round((t1 - t0) * fps);
const exactDur = (totalFrames / fps).toFixed(6);
const audioPath = arg('--audio', '');
const sfxManifestPath = arg('--sfx-manifest', '');
const outMp4 = path.resolve(arg('--out', path.join(root, mode === 'plate' ? 'clean_plate_60fps.mp4' : mode === 'animatic' ? 'animatic_15fps.mp4' : 'master_60fps.mp4')));
const dualMasters = hasFlag('--dual-masters');
const audioPassthrough = hasFlag('--audio-passthrough');
const stillDir = path.resolve(arg('--stills-dir', path.join(root, 'keyframes')));
if (mode === 'preview') {
  fs.rmSync(stillDir, { recursive: true, force: true });
  fs.mkdirSync(stillDir, { recursive: true });
}

const mounts = multiArg('--mount').map(spec => {
  const eq = spec.indexOf('=');
  if (eq <= 0) throw new Error('Invalid --mount spec (expected /prefix=dir): ' + spec);
  let prefix = spec.slice(0, eq);
  if (!prefix.startsWith('/')) prefix = '/' + prefix;
  if (!prefix.endsWith('/')) prefix += '/';
  return { prefix, dir: path.resolve(spec.slice(eq + 1)) };
});

function findBinary(name, envKey) {
  if (process.env[envKey] && fs.existsSync(process.env[envKey])) return process.env[envKey];
  // Check WinGet Gyan.FFmpeg install path on Windows
  const wingetBase = path.join(process.env.LOCALAPPDATA || '', 'Microsoft', 'WinGet', 'Packages');
  if (fs.existsSync(wingetBase)) {
    for (const pkg of fs.readdirSync(wingetBase)) {
      if (pkg.startsWith('Gyan.FFmpeg')) {
        const pkgDir = path.join(wingetBase, pkg);
        for (const sub of fs.readdirSync(pkgDir)) {
          const cand = path.join(pkgDir, sub, 'bin', `${name}.exe`);
          if (fs.existsSync(cand)) return cand;
        }
      }
    }
  }
  return name;
}

function findChrome() {
  for (const p of [
    process.env.CHROME_BIN,
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  ]) {
    if (p && fs.existsSync(p)) return p;
  }
  return 'google-chrome';
}

const FFMPEG = findBinary('ffmpeg', 'FFMPEG_BIN');
const FFPROBE = findBinary('ffprobe', 'FFPROBE_BIN');

const VIDEO_TMP = path.join(root, `.tmp_video_${mode}_${Date.now()}.mp4`);
let enc = null;
let encDone = Promise.resolve();

if (mode !== 'preview') {
  enc = spawn(FFMPEG, [
    '-v', 'error', '-y',
    '-f', 'image2pipe', '-vcodec', 'mjpeg', '-framerate', String(fps), '-i', '-',
    '-vf', 'scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p,setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709',
    '-c:v', 'libx264',
    '-x264-params', 'colorprim=bt709:transfer=bt709:colormatrix=bt709',
    '-profile:v', 'high', '-level:v', '4.2',
    '-preset', mode === 'animatic' ? 'veryfast' : 'medium',
    '-crf', mode === 'animatic' ? '20' : '16',
    '-maxrate', '16000k', '-bufsize', '26000k',
    '-pix_fmt', 'yuv420p',
    '-color_range', 'tv', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
    '-movflags', '+faststart',
    VIDEO_TMP,
  ], { stdio: ['pipe', 'inherit', 'inherit'] });

  encDone = new Promise((resolve, reject) => {
    enc.on('exit', code => (code === 0 ? resolve() : reject(new Error(`FFmpeg video encode exited ${code}`))));
    enc.on('error', reject);
  });
}

function buildAudioArgs(includeBgm) {
  const inputs = [];
  const chains = [];
  const labels = [];
  let idx = 1;
  const fadeStart = Math.max(0, Number(exactDur) - 0.65).toFixed(3);

  if (includeBgm && audioPath && fs.existsSync(audioPath)) {
    inputs.push('-ss', t0.toFixed(6), '-t', exactDur, '-i', path.resolve(audioPath));
    if (audioPassthrough && !sfxManifestPath) {
      return {
        inputs,
        filterArgs: ['-filter_complex', `[${idx}:a]aresample=48000[aout]`],
        mapAudio: ['-map', '[aout]', '-c:a', 'aac', '-b:a', '256k', '-ar', '48000', '-ac', '2', '-t', exactDur],
      };
    }
    chains.push(`[${idx}:a]aresample=48000,volume=0.94,afade=t=out:st=${fadeStart}:d=0.65[bgm]`);
    labels.push('[bgm]');
    idx++;
  }
  if (sfxManifestPath && fs.existsSync(sfxManifestPath)) {
    const tl = JSON.parse(fs.readFileSync(sfxManifestPath, 'utf-8'));
    const tlFps = tl.fps || 60;
    for (let i = 0; i < (tl.sfx || []).length; i++) {
      const s = tl.sfx[i];
      if (!fs.existsSync(s.src)) continue;
      inputs.push('-i', path.resolve(s.src));
      const delayMs = Math.max(0, Math.round((((s.target_frame / tlFps) - t0) - (s.peak_sec || 0)) * 1000));
      chains.push(`[${idx}:a]aresample=48000,volume=${s.volume ?? 0.55},adelay=${delayMs}|${delayMs}[sfx${i}]`);
      labels.push(`[sfx${i}]`);
      idx++;
    }
  }
  if (!labels.length) return { inputs: [], filterArgs: [], mapAudio: ['-an'] };
  if (labels.length === 1) {
    chains.push(`${labels[0]}alimiter=limit=0.95:attack=5:release=50[aout]`);
  } else {
    chains.push(`${labels.join('')}amix=inputs=${labels.length}:normalize=0:duration=first,alimiter=limit=0.95:attack=5:release=50[aout]`);
  }
  return {
    inputs,
    filterArgs: ['-filter_complex', chains.join(';')],
    mapAudio: ['-map', '[aout]', '-c:a', 'aac', '-b:a', '256k', '-ar', '48000', '-ac', '2', '-t', exactDur],
  };
}

function probeAndAssert(filePath) {
  const res = spawnSync(FFPROBE, [
    '-v', 'error', '-count_packets',
    '-show_entries', 'stream=codec_type,width,height,nb_read_packets,duration,color_range,color_space,color_primaries,color_transfer',
    '-of', 'json', filePath,
  ], { encoding: 'utf-8' });
  if (res.status !== 0) throw new Error('ffprobe failed: ' + res.stderr);
  const info = JSON.parse(res.stdout);
  const vs = info.streams.find(s => s.codec_type === 'video');
  console.log(`[VERIFY] ${path.basename(filePath)} -> packets=${vs.nb_read_packets}/${totalFrames}, dur=${vs.duration}s, tags=${vs.color_range}/${vs.color_space}/${vs.color_primaries}/${vs.color_transfer}`);
  if (Number(vs.nb_read_packets) !== totalFrames) {
    throw new Error(`Packet mismatch: expected ${totalFrames}, got ${vs.nb_read_packets}`);
  }
  if (vs.color_range !== 'tv' || vs.color_space !== 'bt709' || vs.color_primaries !== 'bt709' || vs.color_transfer !== 'bt709') {
    throw new Error('Missing explicit 4-tag BT.709 metadata: ' + JSON.stringify(vs));
  }
}

const MIME = {
  '.html': 'text/html; charset=utf-8', '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8', '.json': 'application/json; charset=utf-8',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp', '.glb': 'model/gltf-binary',
};

let browser = null;
let count = 0;
let done = false;
const tStartWall = Date.now();

function resolveFile(urlPath) {
  const dec = decodeURIComponent(urlPath);
  if (dec.includes('..')) throw new Error('Path traversal blocked');
  for (const m of mounts) {
    if (dec.startsWith(m.prefix)) return path.join(m.dir, dec.slice(m.prefix.length));
  }
  return path.join(root, dec === '/' ? htmlEntry : dec.slice(1));
}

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
        if (count % 150 === 0 || count === totalFrames) {
          console.log(`[render:${mode}] ${count}/${totalFrames} (${((Date.now() - tStartWall) / 1000).toFixed(1)}s)`);
        }
      } else if (u.pathname === '/still' || u.pathname === '/preview_frame') {
        const name = (u.searchParams.get('name') || u.searchParams.get('tag') || `kf_${String(count).padStart(2, '0')}`).replace(/[^a-z0-9._-]/gi, '_');
        fs.writeFileSync(path.join(stillDir, `${name}.jpg`), buf);
        count++;
      } else if (u.pathname === '/log') {
        console.log('[page]', buf.toString('utf-8'));
      } else if (u.pathname === '/error') {
        throw new Error(buf.toString('utf-8'));
      } else if (u.pathname === '/done') {
        done = true;
        res.end('ok');
        browser?.kill();
        if (enc) {
          if (count !== totalFrames) throw new Error(`Expected ${totalFrames} frames, piped ${count}`);
          enc.stdin.end();
          await encDone;

          const audioSpec = mode === 'plate' ? { inputs: [], filterArgs: [], mapAudio: ['-an'] } : buildAudioArgs(true);
          fs.mkdirSync(path.dirname(outMp4), { recursive: true });
          const mux = spawnSync(FFMPEG, [
            '-v', 'error', '-y', '-i', VIDEO_TMP,
            ...audioSpec.inputs, ...audioSpec.filterArgs,
            '-map', '0:v:0', '-c:v', 'copy', ...audioSpec.mapAudio,
            '-movflags', '+faststart', outMp4,
          ], { stdio: 'inherit' });
          if (mux.status !== 0) throw new Error(`Mux failed with exit ${mux.status}`);
          try { fs.unlinkSync(VIDEO_TMP); } catch {}
          probeAndAssert(outMp4);

          if (mode === 'full' && dualMasters && sfxManifestPath) {
            const sfxSpec = buildAudioArgs(false);
            if (sfxSpec.inputs.length) {
              const noBgmOut = outMp4.replace(/\.mp4$/i, '_no_bgm_sfx.mp4');
              execFileSync(FFMPEG, [
                '-v', 'error', '-y', '-i', outMp4,
                ...sfxSpec.inputs, ...sfxSpec.filterArgs,
                '-map', '0:v:0', '-c:v', 'copy', ...sfxSpec.mapAudio,
                '-movflags', '+faststart', noBgmOut,
              ]);
              probeAndAssert(noBgmOut);
            }
          }
        }
        console.log(`[SUCCESS] mode=${mode}, frames=${count}, wall=${((Date.now() - tStartWall) / 1000).toFixed(1)}s -> ${mode === 'preview' ? stillDir : outMp4}`);
        server.closeAllConnections();
        server.close();
        return;
      }
      res.end('ok');
      return;
    }

    const file = resolveFile(u.pathname);
    if (!fs.existsSync(file) || !fs.statSync(file).isFile()) {
      console.warn('[404]', u.pathname, '->', file);
      res.writeHead(404); res.end(); return;
    }
    res.setHeader('Content-Type', MIME[path.extname(file).toLowerCase()] || 'application/octet-stream');
    fs.createReadStream(file).pipe(res);
  } catch (err) {
    console.error(err);
    try { res.end(); } catch {}
    browser?.kill();
    enc?.kill();
    process.exit(1);
  }
});

server.listen(0, '127.0.0.1', () => {
  const profile = path.join(root, `.chrome_render_${Date.now()}`);
  fs.mkdirSync(profile, { recursive: true });
  const qs = `mode=${mode}&fps=${fps}&t0=${t0}&t1=${t1}&total=${totalFrames}${mode === 'plate' ? '&plate=1' : ''}`;
  const url = `http://127.0.0.1:${server.address().port}/${htmlEntry}?${qs}`;
  console.log(`[render_60fps_server v3] ${url}`);
  browser = spawn(findChrome(), [
    '--headless=new', '--use-gl=angle', '--use-angle=d3d11', '--enable-webgl',
    '--ignore-gpu-blocklist', '--no-sandbox', '--disable-dev-shm-usage',
    '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
    '--window-size=1920,1080', `--user-data-dir=${profile}`, url,
  ], { stdio: ['ignore', 'ignore', 'pipe'] });
  let chromeErr = '';
  browser.stderr?.on('data', d => { chromeErr = (chromeErr + d.toString()).slice(-2000); });
  const watchdog = setInterval(() => {
    if (count > 0 || done) { clearInterval(watchdog); return; }
    if (Date.now() - tStartWall > 45000) {
      clearInterval(watchdog);
      console.error('[TIMEOUT] No frames received within 45s. Chrome stderr:\n', chromeErr);
      browser?.kill(); enc?.kill();
      process.exit(1);
    }
  }, 5000);
  browser.on('exit', (code) => {
    clearInterval(watchdog);
    try { fs.rmSync(profile, { recursive: true, force: true }); } catch {}
    if (!done) {
      console.error(`Chrome exited prematurely (${code}). Chrome stderr:\n`, chromeErr);
      enc?.kill();
      process.exit(1);
    }
  });
});
