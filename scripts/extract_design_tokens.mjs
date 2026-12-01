#!/usr/bin/env node
/**
 * Extract real visual design tokens (colors, fonts, border-radii, backdrop-filters)
 * from a live HTML file or URL via headless Chrome CDP so the promo film grows
 * organically from the product's own design language (video-shotcraft Principle #2).
 *
 * Usage:
 *   node extract_design_tokens.mjs --input path/to/app.html --out design_tokens.json
 */
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';

function arg(flag, fallback = null) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}

const inputPath = arg('--input');
const urlArg = arg('--url');
const outPath = path.resolve(arg('--out', 'design_tokens.json'));
if (!inputPath && !urlArg) {
  console.error('Usage: node extract_design_tokens.mjs --input <file.html> | --url <http://...> --out <tokens.json>');
  process.exit(1);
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

const EXTRACT_EXPR = `(() => {
  const tally = (arr) => {
    const m = new Map();
    for (const v of arr) if (v) m.set(v, (m.get(v) || 0) + 1);
    return [...m.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8).map(([v, count]) => ({ value: v, count }));
  };
  const els = Array.from(document.querySelectorAll('body, header, main, section, button, h1, h2, h3, p, div, span')).slice(0, 400);
  const bgs = [], texts = [], borders = [], radii = [], fonts = [], blurs = [];
  const bodyStyle = getComputedStyle(document.body);
  for (const el of els) {
    const s = getComputedStyle(el);
    if (s.backgroundColor && s.backgroundColor !== 'rgba(0, 0, 0, 0)') bgs.push(s.backgroundColor);
    if (s.color) texts.push(s.color);
    if (s.borderColor && parseFloat(s.borderTopWidth) > 0) borders.push(s.borderColor);
    if (s.borderRadius && s.borderRadius !== '0px') radii.push(s.borderRadius);
    if (s.fontFamily) fonts.push(s.fontFamily);
    if (s.backdropFilter && s.backdropFilter !== 'none') blurs.push(s.backdropFilter);
  }
  const cssVars = {};
  for (const sheet of Array.from(document.styleSheets)) {
    try {
      for (const rule of Array.from(sheet.cssRules || [])) {
        if (rule.selectorText === ':root' && rule.style) {
          for (const prop of Array.from(rule.style)) {
            if (prop.startsWith('--')) cssVars[prop] = rule.style.getPropertyValue(prop).trim();
          }
        }
      }
    } catch {}
  }
  return {
    title: document.title,
    body_background: bodyStyle.backgroundColor,
    body_color: bodyStyle.color,
    body_font: bodyStyle.fontFamily,
    css_variables: cssVars,
    top_backgrounds: tally(bgs),
    top_text_colors: tally(texts),
    top_border_colors: tally(borders),
    top_radii: tally(radii),
    top_fonts: tally(fonts),
    glass_backdrop_filters: tally(blurs),
  };
})()`;

async function run() {
  let srv = null;
  let targetUrl = urlArg;
  if (inputPath) {
    const abs = path.resolve(inputPath);
    const dir = path.dirname(abs);
    const base = path.basename(abs);
    srv = http.createServer((req, res) => {
      const rel = decodeURIComponent(new URL(req.url, 'http://127.0.0.1').pathname).slice(1) || base;
      const fp = path.join(dir, rel);
      if (!fs.existsSync(fp) || !fs.statSync(fp).isFile()) { res.writeHead(404); res.end(); return; }
      const ext = path.extname(fp).toLowerCase();
      const types = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.webp': 'image/webp' };
      res.setHeader('Content-Type', types[ext] || 'application/octet-stream');
      fs.createReadStream(fp).pipe(res);
    });
    await new Promise(r => srv.listen(0, '127.0.0.1', r));
    targetUrl = `http://127.0.0.1:${srv.address().port}/${encodeURIComponent(base)}`;
  }

  const port = 9400 + Math.floor(Math.random() * 500);
  const prof = path.join(path.dirname(outPath), '.chrome_token_prof');
  fs.mkdirSync(prof, { recursive: true });
  const chrome = spawn(findChrome(), [
    '--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${prof}`,
    '--window-size=1280,900', '--disable-gpu', targetUrl,
  ], { stdio: 'ignore' });

  let ws;
  try {
    let page = null;
    for (let i = 0; i < 40; i++) {
      try {
        const list = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
        page = list.find(t => t.type === 'page' && t.webSocketDebuggerUrl);
        if (page) break;
      } catch {}
      await new Promise(r => setTimeout(r, 150));
    }
    if (!page) throw new Error('Chrome CDP failed to start');

    ws = new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
    let id = 0;
    const send = (method, params = {}) => new Promise((resolve, reject) => {
      const mid = ++id;
      const onMsg = (ev) => {
        const m = JSON.parse(ev.data);
        if (m.id === mid) {
          ws.removeEventListener('message', onMsg);
          if (m.error) reject(new Error(m.error.message)); else resolve(m.result);
        }
      };
      ws.addEventListener('message', onMsg);
      ws.send(JSON.stringify({ id: mid, method, params }));
    });
    await send('Runtime.enable');
    await new Promise(r => setTimeout(r, 600));
    const evalRes = await send('Runtime.evaluate', { expression: EXTRACT_EXPR, returnByValue: true });
    const tokens = evalRes.result.value;
    fs.writeFileSync(outPath, JSON.stringify(tokens, null, 2), 'utf-8');
    console.log(`[tokens] Extracted ${Object.keys(tokens.css_variables || {}).length} CSS vars -> ${outPath}`);
  } finally {
    ws?.close();
    chrome.kill();
    srv?.close();
    fs.rmSync(prof, { recursive: true, force: true });
  }
}

run().catch(e => { console.error(e); process.exit(1); });
