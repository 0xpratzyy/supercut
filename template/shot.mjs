#!/usr/bin/env node
// Dev tool: node shot.mjs <url> <out.png> [width=1440] [height=900]
import os from 'node:os';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {bundle} from '@remotion/bundler';
import {renderStill, selectComposition} from '@remotion/renderer';
const here = path.dirname(fileURLToPath(import.meta.url));
const [url, out, w = '1440', h = '900'] = process.argv.slice(2);
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'supercut-shot-'));
const serveUrl = await bundle({entryPoint: path.join(here, 'src', 'index.ts'), outDir: dir, enableCaching: false});
const comp = await selectComposition({serveUrl, id: 'Shot', inputProps: {url}, logLevel: 'error'});
await renderStill({composition: {...comp, width: Number(w), height: Number(h)}, serveUrl, inputProps: {url}, output: path.resolve(out), imageFormat: 'png', logLevel: 'error', timeoutInMS: 60000, chromiumOptions: {disableWebSecurity: true}});
fs.rmSync(dir, {recursive: true, force: true});
console.log('wrote', out);
