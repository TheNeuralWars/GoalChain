#!/usr/bin/env node
// Static checks for the /presskit preview-asset pipeline.
//
// Threat model: the press kit renders ~140 px preview cards but used to fetch
// the full-resolution originals (multi-MB PNG/MP4 from raw.githubusercontent)
// eagerly on load (~17 MB per visit; LCP became connection-bound and unstable
// at ~75 s on simulated throttling). These checks keep the fix honest:
//   1. every preview the page references exists in public/assets/presskit/;
//   2. previews stay small (per-file + total budget);
//   3. videos never load eagerly (poster + preload="none", viewport-gated play);
//   4. Download buttons still point at the full-resolution originals;
//   5. <img> tags keep width/height (CLS guard, lesson from the 2026-12-14 run).
import { readFileSync, statSync, readdirSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const webappRoot = join(dirname(fileURLToPath(import.meta.url)), '..');
const src = readFileSync(join(webappRoot, 'src/ui/PressKit.tsx'), 'utf8');
const thumbDir = join(webappRoot, 'public/assets/presskit');

const MAX_FILE_BYTES = 60 * 1024;
const MAX_TOTAL_BYTES = 400 * 1024;

let pass = 0;
let fail = 0;
function check(ok, label) {
  if (ok) { pass++; console.log(`  ok  ${label}`); }
  else { fail++; console.log(`FAIL  ${label}`); }
}

// 1 + 2: referenced previews exist and are small
const refs = [...src.matchAll(/thumb: `\$\{THUMB_DIR\}\/([^`]+)`/g)].map((m) => m[1]);
const posters = [...src.matchAll(/poster: `\$\{THUMB_DIR\}\/([^`]+)`/g)].map((m) => m[1]);
const files = [...new Set([...refs, ...posters])];
check(files.length === 15, `15 preview assets referenced (got ${files.length}: ${files.length} thumbs+posters)`);
let total = 0;
for (const f of files) {
  let size = -1;
  try { size = statSync(join(thumbDir, f)).size; } catch { /* missing */ }
  check(size > 0 && size <= MAX_FILE_BYTES, `preview ${f} exists and is <= ${MAX_FILE_BYTES / 1024} KB (got ${size} B)`);
  if (size > 0) total += size;
}
check(total <= MAX_TOTAL_BYTES, `total preview weight <= ${MAX_TOTAL_BYTES / 1024} KB (got ${(total / 1024).toFixed(0)} KB)`);
const onDisk = readdirSync(thumbDir);
check(onDisk.length === 15 && files.every((f) => onDisk.includes(f)), `no orphan preview files on disk (${onDisk.length} files)`);

// 3: videos are viewport-gated, never eager
check(!/autoPlay/.test(src), 'no autoPlay attribute on press-kit videos');
check(/preload="none"/.test(src), 'videos use preload="none"');
check((src.match(/poster=\{bg\.poster\}/g) || []).length === 1, 'LoopVideo receives a poster');
check(/IntersectionObserver/.test(src) && /el\.play\(\)/.test(src) && /el\.pause\(\)/.test(src), 'LoopVideo plays on intersect and pauses offscreen');
check(/poster:/.test(src) && posters.length === 6, `all 6 background loops have posters (got ${posters.length})`);

// 4: full-resolution originals stay on the Download buttons
const fullRes = [...src.matchAll(/path: '(https:\/\/raw\.githubusercontent\.com\/[^']+)'/g)].map((m) => m[1]);
check(fullRes.length === 15, `15 full-resolution download URLs preserved (got ${fullRes.length})`);
check(!/src=\{(?:player|logo)\.path\}/.test(src), 'gallery <img> never uses the full-resolution original');
check((src.match(/href=\{(?:player|logo|bg)\.path\}/g) || []).length === 3, 'Download links use the full-resolution original (all 3 card maps)');

// 5: CLS guard — sized images
const imgTags = [...src.matchAll(/<img [^>]+>/g)].map((m) => m[0]);
check(imgTags.length === 2 && imgTags.every((t) => /width=\{[^}]+\}/.test(t) && /height=\{[^}]+\}/.test(t)), 'all <img> tags carry width/height');

console.log(`\ncheck:presskit — ${pass} passed, ${fail} failed`);
process.exit(fail === 0 ? 0 : 1);
