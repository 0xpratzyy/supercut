#!/usr/bin/env node
// Renders the footage-free demo (title card, labels, end card over stand-in cards): node demo.mjs out.mp4
import os from 'node:os';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {bundle} from '@remotion/bundler';
import {renderMedia, selectComposition} from '@remotion/renderer';
const here = path.dirname(fileURLToPath(import.meta.url));
const out = process.argv[2] ?? 'demo.mp4';
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'supercut-demo-'));
const serveUrl = await bundle({entryPoint: path.join(here, 'src', 'index.ts'), publicDir: path.resolve(here, '..', 'fonts'), outDir: dir, enableCaching: false});
const composition = await selectComposition({serveUrl, id: 'Demo', logLevel: 'error'});
await renderMedia({composition, serveUrl, codec: 'h264', outputLocation: path.resolve(out), logLevel: 'error', crf: 20});
fs.rmSync(dir, {recursive: true, force: true});
console.log('wrote', out);
