#!/usr/bin/env node
// Renders the Supercut overlay layer: title card, source labels, end card. Transparent ProRes 4444; ffmpeg composites it.
// node template/render.mjs --timeline timeline.json --out overlay.mov [--still <frame> --png file.png]
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const fontsDir = path.resolve(here, '..', 'fonts');
const args = {};
const argv = process.argv.slice(2);
for (let i = 0; i < argv.length; i++) if (argv[i].startsWith('--')) args[argv[i].slice(2)] = argv[i + 1] && !argv[i + 1].startsWith('--') ? argv[++i] : 'true';
const die = (m) => { console.error(m); process.exit(1); };
if (!args.timeline || (!args.out && !args.png)) die('usage: node render.mjs --timeline timeline.json --out overlay.mov');

if (!fs.existsSync(path.join(here, 'node_modules', 'remotion'))) {
  console.error('template/node_modules is missing, running npm install (first run only)...');
  const r = spawnSync('npm', ['install', '--no-audit', '--no-fund'], {cwd: here, stdio: 'inherit'});
  if (r.status !== 0) die('npm install failed');
}
const {bundle} = await import('@remotion/bundler');
const {renderMedia, renderStill, selectComposition} = await import('@remotion/renderer');
const timeline = JSON.parse(fs.readFileSync(path.resolve(args.timeline), 'utf8'));
const inputProps = {timeline};
const bundleDir = fs.mkdtempSync(path.join(os.tmpdir(), 'supercut-bundle-'));
const cleanup = () => { try { fs.rmSync(bundleDir, {recursive: true, force: true}); } catch {} };
process.on('exit', cleanup);
const serveUrl = await bundle({entryPoint: path.join(here, 'src', 'index.ts'), publicDir: fontsDir, outDir: bundleDir, enableCaching: false});
const composition = await selectComposition({serveUrl, id: 'Overlay', inputProps, logLevel: 'error'});
const t0 = Date.now();
if (args.still != null) {
  await renderStill({composition, serveUrl, inputProps, frame: Number(args.still), imageFormat: 'png', output: path.resolve(args.png ?? args.out), logLevel: 'error'});
} else {
  fs.mkdirSync(path.dirname(path.resolve(args.out)), {recursive: true});
  await renderMedia({composition, serveUrl, inputProps, codec: 'prores', proResProfile: '4444', pixelFormat: 'yuva444p10le', imageFormat: 'png',
    muted: true, overwrite: true, outputLocation: path.resolve(args.out), logLevel: 'error'});
}
console.log(JSON.stringify({out: args.out ?? args.png, frames: composition.durationInFrames, seconds: +((Date.now() - t0) / 1000).toFixed(1)}));
