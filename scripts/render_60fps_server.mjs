#!/usr/bin/env node
/**
 * Deterministic Headless Chrome WebGL2 (D3D11/ANGLE 4x MSAA) -> FFmpeg BT.709 1080p60 Master Renderer.
 *
 * Usage:
 *   node render_60fps_server.mjs preview --root ./my_film --frames 24
 *   node render_60fps_server.mjs full --root ./my_film --duration 60 --audio ./track.mp3 --out ./final_60fps.mp4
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

const mode = process.argv[2] === 'full' ? 'full' : 'preview';
const root = path.resolve(arg('--root', process.cwd()));
const durationSec = Number(arg('--duration', '60'));
const expectedFrames = mode === 'full' ? Math.round(durationSec * 60) : Number(arg('--frames', '24'));
const audioPath = arg('--audio', '');
const outMp4 = path.resolve(arg('--out', path.join(root, 'master_60fps.mp4')));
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
let enc = null;
if (mode === 'full') {
  const fadeStart = Math.max(0, durationSec - 0.85).toFixed(2);
  const args = ['-v', 'error', '-y', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-framerate', '60', '-i', '-'];
  if (audioPath) {
    args.push(
      '-i', path.resolve(audioPath),
      '-filter_complex', `[1:a]aresample=48000,afade=t=out:st=${fadeStart}:d=0.85,alimiter=limit=0.95:attack=5:release=50[aout]`,
      '-map', '0:v', '-map', '[aout]',
      '-ar', '48000', '-ac', '2', '-c:a', 'aac', '-b:a', '256k'
    );
  }
  args.push(
    '-t', String(durationSec),
    '-vf', 'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709',
    '-c:v', 'libx264', '-x264-params', 'colorprim=bt709:transfer=bt709:colormatrix=bt709',
    '-preset', 'fast', '-crf', '17', '-profile:v', 'high', '-level:v', '4.2',
    '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
    '-movflags', '+faststart', outMp4
  );
  enc = spawn(ff, args, { stdio: ['pipe', 'inherit', 'inherit'] });
}

const mime = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.webp': 'image/webp',
  '.glb': 'model/gltf-binary',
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
        if (count % 300 === 0) console.log(`[render] ${count}/${expectedFrames} frames`);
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
        console.log(`[done] Verified ${count} frames -> ${mode === 'full' ? outMp4 : stillDir}`);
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
    if (!fs.existsSync(file) || !fs.statSync(file).isFile()) {
      res.writeHead(404);
      res.end();
      return;
    }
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
  const url = `http://127.0.0.1:${server.address().port}/?mode=${mode}`;
  browser = spawn(findChrome(), [
    '--headless=new',
    '--use-gl=angle',
    '--use-angle=d3d11',
    '--enable-webgl',
    '--ignore-gpu-blocklist',
    '--disable-background-timer-throttling',
    '--disable-renderer-backgrounding',
    `--user-data-dir=${profile}`,
    url,
  ], { stdio: ['ignore', 'ignore', 'pipe'] });
  browser.on('exit', (code) => {
    if (!done) {
      console.error(`Chrome exited prematurely (${code})`);
      enc?.kill();
      process.exit(1);
    }
  });
});
