import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import assert from "node:assert/strict";

const CANON_KIT = "/data/work/canon-kit/dist";
const { validateCanon, hashCanonical } = await import(`${CANON_KIT}/schema/index.js`);
const { compileCanon, checkPrompt } = await import(`${CANON_KIT}/checker/index.js`);

const bundlePath = "/data/shared-memory/fractured-code/resonance/canon-ens-v0.1.json";
const raw = JSON.parse(readFileSync(bundlePath, "utf8"));
const val = validateCanon(raw);
if (!val.ok) {
  console.error("VALIDATION FAILED:", val.issues);
  process.exit(1);
}
const canonHash = hashCanonical(raw);
const compiled = compileCanon(raw);
console.log("BUNDLE VALID:", raw.id, "hash:", canonHash, "rules:", raw.rules.length);

// 1. Unit tests for every rule family in canon-ens-v0.1
const cases = [
  {
    name: "clean Book 2 Pacific seed passes",
    text: "Beneath Platform Nine of the Submerged Pacific, hull mechanic Taro Sato tuned a copper relay to 528 Hz.",
    expect: "PASS",
  },
  {
    name: "clean Mileo left wrist + green eyes passes",
    text: "Mileo Chen looked up with green eyes as the Serpent's Coil shimmered beneath his left wrist.",
    expect: "PASS",
  },
  {
    name: "Mileo right wrist fails side_lock",
    text: "Mileo Chen watched the Serpent's Coil glow beneath his right wrist.",
    expect: "REVISE",
    rule: "mileo_coil_left_wrist",
  },
  {
    name: "Kora left ear scar fails side_lock",
    text: "Kora Vega touched the scar behind her left ear.",
    expect: "REVISE",
    rule: "kora_scar_right_ear",
  },
  {
    name: "Mileo blue eyes fails attribute_lock",
    text: "Mileo Chen stared into the mirror with blue eyes.",
    expect: "REVISE",
    rule: "mileo_green_eyes",
  },
  {
    name: "Frequency inversion Link 528 Hz fails",
    text: "The Link broadcast a 528 Hz carrier wave across the plaza.",
    expect: "REVISE",
    rule: "freq_link_432_not_528",
  },
  {
    name: "Retired city Neo-Veridia fails",
    text: "Rain fell across the towers of Neo-Veridia at dawn.",
    expect: "REVISE",
    rule: "retired_pre_v7_canon_terms",
  },
  {
    name: "Kora sister fails",
    text: "Kora was Mileo's younger sister from the Core.",
    expect: "REVISE",
    rule: "kora_not_mileo_sister",
  },
  {
    name: "21st-century anachronism smartphone fails",
    text: "The diver pulled a smartphone from his pocket to check Instagram.",
    expect: "REVISE",
    rule: "anachronisms_21st_century",
  },
  {
    name: "Visual negative HUD text fails",
    text: "Bright HUD text and a Resistance logo flashed across the coat.",
    expect: "REVISE",
    rule: "visual_bible_negatives",
  },
  {
    name: "Clara Lockhart unframed action fails status_lock",
    text: "Clara Lockhart walked into the room and opened the terminal.",
    expect: "REVISE",
    rule: "clara_lockhart_deceased",
  },
  {
    name: "Clara Lockhart framed as memory passes",
    text: "Emma clung to the memory of Clara Lockhart laughing in the rain.",
    expect: "PASS",
  },
  {
    name: "Pre-v7.1 crystal 432-hertz awakening inversion fails",
    text: "Kora closed her eyes, attuning her breathing to the crystal's 432-hertz rhythm.",
    expect: "REVISE",
    rule: "freq_link_432_not_528",
  },
  {
    name: "Yggdrasil One 432 hertz chord inversion fails",
    text: "The engines of Yggdrasil One sang an open chord at 432 hertz.",
    expect: "REVISE",
    rule: "freq_link_432_not_528",
  },
];

let passedTests = 0;
for (const c of cases) {
  const rep = checkPrompt(c.text, compiled);
  assert.equal(rep.verdict, c.expect, `Case "${c.name}" expected ${c.expect}, got ${rep.verdict}: ${JSON.stringify(rep.violations)}`);
  if (c.rule) {
    assert.ok(rep.violations.some((v) => v.rule === c.rule), `Case "${c.name}" missing rule ${c.rule}: ${JSON.stringify(rep.violations)}`);
  }
  passedTests++;
}
console.log(`UNIT TESTS PASSED: ${passedTests}/${cases.length}`);

// 2. Audit all 18 files of BOOK_02_EARTHS_NEW_SONG/ENGLISH_EDITION_2026
const ensDir = "/data/apps/GoalChain/docs/publishing/the_neural_wars_trilogy/BOOK_02_EARTHS_NEW_SONG/ENGLISH_EDITION_2026";
const files = readdirSync(ensDir)
  .filter((f) => f.startsWith("ENS-") && f.endsWith(".md"))
  .sort();

const fileResults = [];
let totalWords = 0;
let totalViolations = 0;

for (const fn of files) {
  const content = readFileSync(join(ensDir, fn), "utf8");
  const words = content.split(/\s+/).filter(Boolean).length;
  totalWords += words;
  // Check paragraph by paragraph (canon-kit caps single input at 8,000 chars)
  const paras = content.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
  const hits = [];
  paras.forEach((p, idx) => {
    const rep = checkPrompt(p.slice(0, 7500), compiled);
    for (const v of rep.violations) {
      hits.push({
        para: idx + 1,
        rule: v.rule,
        severity: v.severity,
        span: v.evidence_span?.text || "",
        detail: v.detail,
      });
    }
  });
  totalViolations += hits.length;
  fileResults.push({ file: fn, words, verdict: hits.length ? "REVISE" : "PASS", hits });
}

// Extra structural check across Book 2 skeleton: pre-v7.1 drift terms that might not be in canon-kit rules yet
const extraTerms = ["Convergence Protocol", "Neo-Veridia", "2145", "2146", "2147", "432", "528", "Elena", "Witness", "Gardeners", "Precursor"];
const termCounts = {};
for (const term of extraTerms) {
  let count = 0;
  const rx = new RegExp(term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
  for (const fn of files) {
    const content = readFileSync(join(ensDir, fn), "utf8");
    const m = content.match(rx);
    if (m) count += m.length;
  }
  termCounts[term] = count;
}

const summary = {
  canon_id: raw.id,
  canon_hash: canonHash,
  unit_tests: `${passedTests}/${cases.length} PASS`,
  files_scanned: files.length,
  total_words: totalWords,
  total_violations: totalViolations,
  term_counts: termCounts,
  results: fileResults,
};

writeFileSync("/data/shared-memory/fractured-code/resonance/audit-ens-skeleton-v0.1.json", JSON.stringify(summary, null, 2));
console.log("SKELETON AUDIT COMPLETE:", JSON.stringify({
  files_scanned: files.length,
  total_words: totalWords,
  total_violations: totalViolations,
  term_counts: termCounts,
}));
