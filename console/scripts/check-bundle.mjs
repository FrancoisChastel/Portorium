// Fails when a JavaScript chunk of the build is over the budget of the 0.2 plan: 300 kB gzipped.
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { gzipSync } from 'node:zlib';

const BUDGET = 300 * 1000;
const assets = new URL('../dist/assets/', import.meta.url).pathname;
const chunks = readdirSync(assets)
  .filter((name) => name.endsWith('.js') || name.endsWith('.css'))
  .map((name) => {
    const content = readFileSync(join(assets, name));
    return { name, raw: content.length, gzip: gzipSync(content, { level: 9 }).length };
  });

const kB = (bytes) => `${(bytes / 1000).toFixed(1)} kB`;
let over = false;
for (const chunk of chunks) {
  const tooBig = chunk.name.endsWith('.js') && chunk.gzip > BUDGET;
  over ||= tooBig;
  console.log(`${tooBig ? 'OVER ' : '     '}${chunk.name.padEnd(32)} ${kB(chunk.raw).padStart(10)} raw  ${kB(chunk.gzip).padStart(10)} gzip`);
}
if (chunks.length === 0) {
  console.error('No chunks found: run `npm run build` first.');
  process.exit(1);
}
if (over) {
  console.error(`A JavaScript chunk is over the budget of ${kB(BUDGET)} gzipped.`);
  process.exit(1);
}
console.log(`Every JavaScript chunk is within ${kB(BUDGET)} gzipped.`);
