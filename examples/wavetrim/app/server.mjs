#!/usr/bin/env node
/**
 * WaveTrim — Real locally-runnable desktop WAV audio editor server.
 * Run: node app/server.mjs   -> opens at http://127.0.0.1:4173
 */
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const APP_DIR = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(APP_DIR, '..');
const PORT = Number(process.env.PORT || 4173);

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.wav': 'audio/wav',
  '.json': 'application/json; charset=utf-8',
};

const server = http.createServer((req, res) => {
  const u = new URL(req.url, `http://127.0.0.1:${PORT}`);
  let target = null;
  if (u.pathname === '/' || u.pathname === '/index.html') target = path.join(APP_DIR, 'index.html');
  else if (u.pathname.startsWith('/sources/')) target = path.join(ROOT, u.pathname.slice(1));
  else target = path.join(APP_DIR, u.pathname.slice(1));

  if (target && fs.existsSync(target) && fs.statSync(target).isFile()) {
    const ext = path.extname(target).toLowerCase();
    res.writeHead(200, { 'Content-Type': MIME[ext] || 'application/octet-stream' });
    fs.createReadStream(target).pipe(res);
    return;
  }
  res.writeHead(404);
  res.end('Not found');
});

server.listen(PORT, '127.0.0.1', () => {
  console.log(`WaveTrim Desktop Audio Editor running at http://127.0.0.1:${PORT}`);
});
