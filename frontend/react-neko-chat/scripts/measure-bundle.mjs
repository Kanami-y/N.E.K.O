import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import zlib from 'node:zlib';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '../../..');
const outDir = path.join(root, 'static/react/neko-chat');
const baselinePath = process.argv[2];

const files = [
  'neko-chat-window.iife.js',
  'neko-chat-window.es.js',
  'neko-chat-window.css',
];

function measure(file) {
  const absolute = path.join(outDir, file);
  const body = fs.readFileSync(absolute);
  return {
    bytes: body.length,
    gzipBytes: zlib.gzipSync(body, { level: 9 }).length,
  };
}

const current = Object.fromEntries(files.map((file) => [file, measure(file)]));
const baseline = baselinePath ? JSON.parse(fs.readFileSync(baselinePath, 'utf8')) : null;
const maxDelta = Number(process.env.BUNDLE_MAX_GZIP_DELTA_BYTES || 0);
let overBudget = false;

for (const file of files) {
  const row = current[file];
  const previous = baseline?.[file];
  const delta = previous ? row.gzipBytes - previous.gzipBytes : null;
  const ratio = previous ? row.gzipBytes / previous.gzipBytes : null;
  if (delta !== null && maxDelta > 0 && delta > maxDelta) overBudget = true;
  console.log(
    `${file}: ${row.bytes} B raw, ${row.gzipBytes} B gzip` +
      (delta === null ? '' : ` (${delta >= 0 ? '+' : ''}${delta} B, ${ratio.toFixed(3)}x)`),
  );
}

if (process.env.BUNDLE_BASELINE_OUT) {
  fs.writeFileSync(process.env.BUNDLE_BASELINE_OUT, `${JSON.stringify(current, null, 2)}\n`);
}

if (overBudget) {
  console.error(`Bundle gzip delta exceeds ${maxDelta} B budget.`);
  process.exitCode = 1;
}
