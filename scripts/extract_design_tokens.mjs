#!/usr/bin/env node
/**
 * Extract real visual design tokens (CSS custom properties, colors, fonts, border-radii,
 * backdrop-filters, and surface palettes) directly from a product's HTML/CSS source.
 * Fast, deterministic, zero-network, sandbox-safe (completes in < 50 ms).
 *
 * Usage:
 *   node extract_design_tokens.mjs --input path/to/app.html --out design_tokens.json
 */
import fs from 'node:fs';
import path from 'node:path';

function arg(flag, fallback = null) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}

const inputPath = arg('--input');
const outPath = path.resolve(arg('--out', 'design_tokens.json'));
if (!inputPath) {
  console.error('Usage: node extract_design_tokens.mjs --input <file.html|file.css> --out <tokens.json>');
  process.exit(1);
}

const raw = fs.readFileSync(path.resolve(inputPath), 'utf-8');
const titleMatch = raw.match(/<title[^>]*>([^<]+)<\/title>/i);
const styleBlocks = [...raw.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/gi)].map(m => m[1]);
const css = styleBlocks.length ? styleBlocks.join('\n') : raw;

const tally = (arr, limit = 10) => {
  const m = new Map();
  for (const v of arr) {
    const k = v.trim();
    if (k) m.set(k, (m.get(k) || 0) + 1);
  }
  return [...m.entries()].sort((a, b) => b[1] - a[1]).slice(0, limit).map(([value, count]) => ({ value, count }));
};

const cssVars = {};
for (const m of css.matchAll(/(--[a-zA-Z0-9_-]+)\s*:\s*([^;}{]+);/g)) {
  if (!(m[1] in cssVars)) cssVars[m[1]] = m[2].trim();
}

const hexColors = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map(m => m[0].toLowerCase());
const rgbaColors = [...css.matchAll(/rgba?\([^)]+\)/g)].map(m => m[0]);
const radii = [...css.matchAll(/border-radius\s*:\s*([^;}{]+);/gi)].map(m => m[1]);
const fonts = [...css.matchAll(/font-family\s*:\s*([^;}{]+);/gi)].map(m => m[1]);
const blurs = [...css.matchAll(/backdrop-filter\s*:\s*([^;}{]+);/gi)].map(m => m[1]);
const easings = [...css.matchAll(/cubic-bezier\([^)]+\)/gi)].map(m => m[0]);

const tokens = {
  source: path.resolve(inputPath),
  title: titleMatch ? titleMatch[1].trim() : path.basename(inputPath),
  css_variables: cssVars,
  top_hex_colors: tally(hexColors, 12),
  top_rgba_colors: tally(rgbaColors, 10),
  top_border_radii: tally(radii, 8),
  top_font_families: tally(fonts, 6),
  glass_backdrop_filters: tally(blurs, 6),
  motion_easings: tally(easings, 6),
};

fs.mkdirSync(path.dirname(outPath), { recursive: true });
fs.writeFileSync(outPath, JSON.stringify(tokens, null, 2), 'utf-8');
console.log(`[tokens] Extracted ${Object.keys(cssVars).length} CSS vars, ${tokens.top_hex_colors.length} hex colors, ${tokens.glass_backdrop_filters.length} glass blurs -> ${outPath}`);
