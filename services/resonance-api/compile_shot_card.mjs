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

const WORLD_TOKENS_PATH = resolveFirst([
  process.env.WORLD_TOKENS_PATH,
  resolve(REPO_ROOT, "docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json"),
  "/data/apps/GoalChain/docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json",
]);
const SHOT_SCHEMA_PATH = resolveFirst([
  process.env.SHOT_SCHEMA_PATH,
  resolve(REPO_ROOT, "docs/publishing/the_neural_wars_trilogy/FILM/schemas/shot_schema_v2.json"),
  "/data/apps/GoalChain/docs/publishing/the_neural_wars_trilogy/FILM/schemas/shot_schema_v2.json",
]);
const CANON_BUNDLE_PATH = resolveFirst([
  process.env.CANON_BUNDLE_PATH,
  resolve(__dirname, "canon-ens-v0.1.json"),
  "/data/shared-memory/fractured-code/resonance/canon-ens-v0.1.json",
]);

const LOCK_SHEETS = {
  mileo_chen: { id: "LOCK_SHEET_MILEO_CHEN", ref: "locks/refs/mileo_chen/anchor_01.png" },
  kora_vega: { id: "LOCK_SHEET_KORA_VEGA", ref: "locks/refs/kora_vega/anchor_01.png" },
  sierra_catalano: { id: "LOCK_SHEET_SIERRA_CATALANO", ref: "locks/refs/sierra_catalano/anchor_01.png" },
  martin_catalano: { id: "LOCK_SHEET_MARTIN_v7book", ref: "locks/refs/martin_catalano/anchor_v7_01.png" },
};

const CURRENT_PALETTE = {
  europa: ["#F8F8FF", "#708090", "#4682B4"],
  ubuntu: ["#B87333", "#FFD700", "#301934"],
  pacific: ["#0080FF", "#4B0082", "#B87333"],
  antarctic: ["#F8F8FF", "#4682B4", "#3F00FF"],
  harmony: ["#4B0082", "#3F00FF", "#FFD700"],
  nostalgics: ["#708090", "#C0C0C0", "#000000"],
};

export function loadCompilerContext() {
  const worldTokens = JSON.parse(readFileSync(WORLD_TOKENS_PATH, "utf8"));
  const shotSchema = JSON.parse(readFileSync(SHOT_SCHEMA_PATH, "utf8"));
  const canonRaw = JSON.parse(readFileSync(CANON_BUNDLE_PATH, "utf8"));
  const compiledCanon = compileCanon(canonRaw);
  return { worldTokens, shotSchema, canonRaw, compiledCanon };
}

export function compileShotCard(card, ctx = loadCompilerContext()) {
  const { worldTokens, shotSchema, compiledCanon } = ctx;

  if (!card || typeof card !== "object") {
    return { ok: false, stage: "input", error: "Shot card must be a JSON object" };
  }
  const {
    shot_id,
    order = 1,
    current = "pacific",
    location_id,
    character_ids = [],
    fourth_order_character = "",
    camera = "35mm anamorphic steady tracking",
    framing = "medium wide shot",
    duration_s = 5,
    action = "",
    caption = "",
  } = card;

  if (!shot_id || typeof shot_id !== "string") {
    return { ok: false, stage: "schema", error: "Missing required shot_id" };
  }
  if (!Number.isInteger(order) || order < 1) {
    return { ok: false, stage: "schema", error: "order must be an integer >= 1" };
  }
  if (!CURRENT_PALETTE[current]) {
    return { ok: false, stage: "schema", error: `Unknown current "${current}" (expected one of ${Object.keys(CURRENT_PALETTE).join(", ")})` };
  }

  // Validate location_id against WORLD_TOKENS.locations
  const validLocations = worldTokens.locations || {};
  if (!location_id || !Object.prototype.hasOwnProperty.call(validLocations, location_id)) {
    return {
      ok: false,
      stage: "world_tokens",
      error: `Invalid location_id "${location_id}". Must exist in WORLD_TOKENS.locations.`,
    };
  }

  // Validate character_ids against WORLD_TOKENS.characters
  const validChars = worldTokens.characters || {};
  if (!Array.isArray(character_ids) || character_ids.length === 0) {
    return { ok: false, stage: "world_tokens", error: "character_ids must be a non-empty array of WORLD_TOKENS character ids" };
  }
  for (const cid of character_ids) {
    if (!Object.prototype.hasOwnProperty.call(validChars, cid)) {
      return { ok: false, stage: "world_tokens", error: `Unknown character_id "${cid}" in WORLD_TOKENS.characters` };
    }
  }

  // Gate 01: Run deterministic canon-kit continuity check on action + caption + fourth_order_character
  const combinedText = [action, caption, fourth_order_character].filter(Boolean).join(". ");
  const canonReport = checkPrompt(combinedText, compiledCanon);
  if (canonReport.verdict !== "PASS") {
    return {
      ok: false,
      stage: "canon_kit",
      verdict: canonReport.verdict,
      report_hash: canonReport.report_hash,
      violations: canonReport.violations,
    };
  }

  // Bind official character lock sheets & reference anchors (duplicating single ref to >=2 per xAI endpoint rule)
  const lockIds = [];
  const refImages = [];
  const displayChars = [];
  for (const cid of character_ids) {
    const cMeta = validChars[cid];
    displayChars.push(cMeta?.name || cMeta?.display_name || cid);
    if (LOCK_SHEETS[cid]) {
      lockIds.push(LOCK_SHEETS[cid].id);
      refImages.push(LOCK_SHEETS[cid].ref, LOCK_SHEETS[cid].ref);
    }
  }

  const locMeta = validLocations[location_id];
  const locLabel = locMeta?.name || locMeta?.display_name || location_id;
  const hexes = CURRENT_PALETTE[current].join(", ");
  const cleanAction = action.replace(/[\r\n]+/g, " ").trim();
  const negClause = "Single anamorphic frame, zero readable text, zero clothing logos, zero HUD overlays, zero split-screen.";

  const shot = {
    id: shot_id,
    order,
    duration_s,
    camera,
    framing,
    character_ids,
    characters: displayChars,
    location_id,
    location: locLabel,
    action: cleanAction,
    image_prompt: `${framing}, ${camera}. Location: ${locLabel}. ${fourth_order_character ? `Foreground subject: ${fourth_order_character}. ` : ""}${cleanAction} Palette hex accents: ${hexes}. ${negClause}`,
    video_prompt: `${camera}, ${duration_s}s subtle natural motion. ${cleanAction} ${negClause}`,
    status: "pending",
    ...(lockIds.length ? { lock_sheet_id: lockIds[0], lock_sheet_ids: lockIds, reference_images: refImages } : {}),
    cues: caption ? [`subtitle_en: ${caption}`] : [],
    provenance: {
      game: "the-resonance",
      current,
      canon_report_hash: canonReport.report_hash,
      disclosure: "Made with AI · Directed by Nico Pez · No synthetic narration",
    },
  };

  // Verify required fields from shot_schema_v2.json
  for (const reqField of shotSchema.required || []) {
    if (shot[reqField] === undefined || shot[reqField] === null || shot[reqField] === "") {
      return { ok: false, stage: "shot_schema_v2", error: `Compiled shot missing required field "${reqField}"` };
    }
  }

  return { ok: true, shot, canon_report_hash: canonReport.report_hash };
}
