import { existsSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = resolve(__dirname, "../..");

function resolveFirst(candidates) {
  for (const p of candidates) {
    if (p && existsSync(p)) return p;
  }
  return candidates[0];
}

const CANON_KIT = resolveFirst([
  process.env.CANON_KIT_DIST,
  resolve(REPO_ROOT, "../canon-kit/dist"),
  "/home/nicopez/Projects/canon-kit/dist",
  "/data/work/canon-kit/dist",
]);
const { compileCanon, checkPrompt } = await import(pathToFileURL(`${CANON_KIT}/checker/index.js`).href);

const DEFAULT_CANON_PATH = resolveFirst([
  process.env.CANON_BUNDLE_PATH,
  resolve(__dirname, "canon-ens-v0.1.json"),
  "/data/shared-memory/fractured-code/resonance/canon-ens-v0.1.json",
]);

export const ERAS = {
  book1_2148: {
    book: "Fractured Code",
    year: "2148",
    edition_policy: "Official v7.1 launch locked (6 April 2027); open lane for v8.0+ Resonance Expanded Editions & Neo-Citania side cuts.",
  },
  book2_2149: {
    book: "Earth's New Song",
    year: "2149",
    edition_policy: "Active co-creation across 6 global currents + 16 AI cinema episodes.",
  },
  book3_2150: {
    book: "Evolution Matrix",
    year: "2150+",
    edition_policy: "Horizon trilogy culmination seeded by Era I & Era II canon.",
  },
};

const CLICHE_PATTERNS = [
  /\bsuddenly\b/gi,
  /\bcouldn['’]t help but\b/gi,
  /\ba testament to\b/gi,
  /\blittle did (?:he|she|they) know\b/gi,
  /\bshiver ran down\b/gi,
  /\bde repente\b/gi,
  /\bno pudo evitar\b/gi,
  /\buna prueba viviente de\b/gi,
  /\bsin saber que\b/gi,
];

const SENSORY_TOKENS = [
  "copper", "salt", "cold", "rain", "steel", "indigo", "pulse", "wrist", "rust", "ice",
  "hum", "trembled", "ash", "glass", "wind", "concrete", "ozone", "bone", "quartz", "wool",
  "cobre", "sal", "frío", "lluvia", "acero", "índigo", "pulso", "muñeca", "óxido", "hielo",
  "zumbido", "ceniza", "vidrio", "viento", "hormigón", "ozono", "hueso", "cuarzo",
];

const DRAMATIC_SHIFT_TOKENS = [
  "refused", "severed", "chose", "cut", "locked", "burned", "opened", "broke", "answered", "transmitted", "hid",
  "rechazó", "cortó", "eligió", "cerró", "quemó", "abrió", "rompió", "respondió", "transmitió", "escondió",
];

export function loadAuditorCanon(path = DEFAULT_CANON_PATH) {
  const raw = JSON.parse(readFileSync(path, "utf8"));
  return { raw, compiled: compileCanon(raw) };
}

export function lintVoiceAndRubric(text) {
  const clean = String(text || "").trim();
  const words = clean.split(/\s+/).filter(Boolean);
  const sentences = clean.split(/[.!?]+/).map((s) => s.trim()).filter(Boolean);

  const clichesFound = [];
  for (const rx of CLICHE_PATTERNS) {
    const matches = clean.match(rx);
    if (matches) clichesFound.push(...matches.map((m) => m.toLowerCase()));
  }

  const lower = clean.toLowerCase();
  const sensoryHits = SENSORY_TOKENS.filter((t) => lower.includes(t));
  const dramaticHits = DRAMATIC_SHIFT_TOKENS.filter((t) => lower.includes(t));

  // Sentence length variance check (monotone AI cadence detector)
  const lengths = sentences.map((s) => s.split(/\s+/).filter(Boolean).length);
  const avgLen = lengths.length ? lengths.reduce((a, b) => a + b, 0) / lengths.length : 0;
  const variance = lengths.length > 1
    ? lengths.reduce((acc, l) => acc + Math.pow(l - avgLen, 2), 0) / lengths.length
    : 0;

  // 4-criteria rubric (0-2 each, max 8; passing threshold >= 6)
  const c1_canon = /\b(?:528\s*Hz|432\s*Hz|Sector\s+1[47]|Neo-Citania|Neo-Kyoto|Platform\s+Nine|Pavilion\s+9|Ring\s+Four|Ubuntu|Geneva|Ross\s+Station|Yggdrasil|Link)\b/i.test(clean)
    ? 2
    : (words.length >= 15 ? 1 : 0);
  const c2_sensory = sensoryHits.length >= 2 ? 2 : (sensoryHits.length === 1 ? 1 : 0);
  const c3_function = dramaticHits.length >= 1 ? 2 : (words.length >= 25 ? 1 : 0);
  const c4_voice = (clichesFound.length === 0 && (variance >= 8 || sentences.length === 1) && words.length >= 14)
    ? 2
    : (clichesFound.length <= 1 && words.length >= 10 ? 1 : 0);

  const total = c1_canon + c2_sensory + c3_function + c4_voice;
  return {
    word_count: words.length,
    sentence_count: sentences.length,
    rhythm_variance: Number(variance.toFixed(2)),
    cliches: clichesFound,
    sensory_anchors: sensoryHits.slice(0, 6),
    dramatic_verbs: dramaticHits.slice(0, 6),
    rubric: { c1_canon, c2_sensory, c3_function, c4_voice, total, max: 8, passes_cut: total >= 6 },
  };
}

export async function auditSubmission(submission, opts = {}) {
  const {
    era = "book2_2149",
    text = "",
    ai_assisted = false,
    allowLlm = process.env.RESONANCE_ALLOW_LLM === "1",
    omnirouteUrl = process.env.OMNIROUTE_BASE_URL || "http://127.0.0.1:20128/v1",
    omnirouteKey = process.env.OMNIROUTE_API_KEY || "",
    model = opts.model || "free-smart",
    canon = opts.canon || loadAuditorCanon(),
  } = { ...submission, ...opts };

  if (!ERAS[era]) {
    return { ok: false, stage: "era", error: `Unknown trilogy era "${era}". Expected one of ${Object.keys(ERAS).join(", ")}` };
  }
  const cleanText = String(text || "").trim();
  if (!cleanText) {
    return { ok: false, stage: "input", error: "Submission text cannot be empty" };
  }

  // Gate 01: Deterministic canon-kit check (NEVER overridden by LLM!)
  const gate1 = checkPrompt(cleanText, canon.compiled);
  const gate2Deterministic = lintVoiceAndRubric(cleanText);

  if (gate1.verdict !== "PASS") {
    return {
      ok: true,
      era: ERAS[era],
      final_gate_status: "REJECTED_AT_GATE_01",
      gate1_canon_kit: {
        verdict: gate1.verdict,
        report_hash: gate1.report_hash,
        violations: gate1.violations,
      },
      gate2_voice_auditor: gate2Deterministic,
      llm_harmonizer: null,
      disclosure: ai_assisted ? "Made with AI (contributor declared)" : "Human draft (contributor declared)",
    };
  }

  let llmHarmonizer = null;
  if (allowLlm && omnirouteKey) {
    const sysPrompt = [
      "You are the Master Editorial & Voice Harmonizer for Nico Pez's biopunk techno-thriller trilogy The Neural Wars.",
      "Rules: Never alter canonical facts (432 Hz = Link sedation, 528 Hz = Serpent's Coil awakening, Neo-Citania 2148, Earth's New Song 2149).",
      "Return strict JSON with keys: editorial_note (max 2 sentences) and harmonized_excerpt (taut, tactile literary prose preserving the contributor's exact event).",
    ].join(" ");
    const resp = await fetch(`${omnirouteUrl}/chat/completions`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${omnirouteKey}`,
      },
      body: JSON.stringify({
        model,
        temperature: 0.3,
        messages: [
          { role: "system", content: sysPrompt },
          { role: "user", content: `Era: ${ERAS[era].book} (${ERAS[era].year})\nDraft:\n${cleanText}` },
        ],
      }),
    });
    if (resp.ok) {
      const data = await resp.json();
      const rawContent = data?.choices?.[0]?.message?.content || "";
      llmHarmonizer = { model_used: data?.model || model, raw_feedback: rawContent.trim() };
    } else {
      llmHarmonizer = { error: `HTTP ${resp.status}` };
    }
  }

  return {
    ok: true,
    era: ERAS[era],
    final_gate_status: gate2Deterministic.rubric.passes_cut ? "READY_FOR_BLIND_AB_AND_SHOWRUNNER" : "NEEDS_VOICE_POLISH",
    gate1_canon_kit: {
      verdict: gate1.verdict,
      report_hash: gate1.report_hash,
      violations: [],
    },
    gate2_voice_auditor: gate2Deterministic,
    llm_harmonizer: llmHarmonizer,
    disclosure: (ai_assisted || Boolean(llmHarmonizer))
      ? "Made with AI · Directed by Nico Pez"
      : "Human draft · Audited by canon-kit",
  };
}
