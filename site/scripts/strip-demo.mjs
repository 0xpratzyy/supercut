// The public build must never carry the local demo (third-party clips). Removes dist/demo from the generated output.
import fs from 'node:fs';
fs.rmSync(new URL('../dist/demo', import.meta.url), {recursive: true, force: true});
console.log('dist/demo stripped: the public build has no third-party footage');
