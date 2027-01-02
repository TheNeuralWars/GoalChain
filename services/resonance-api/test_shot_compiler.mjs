import assert from "node:assert/strict";
import { compileShotCard, loadCompilerContext } from "./compile_shot_card.mjs";

const ctx = loadCompilerContext();
const validLoc = Object.keys(ctx.worldTokens.locations)[0];

// 1. Valid Shot Card compiles cleanly & binds LOCK_SHEET_KORA_VEGA + >=2 reference images
const r1 = compileShotCard({
  shot_id: "ENS-EP05-SC01",
  order: 1,
  current: "pacific",
  location_id: validLoc,
  character_ids: ["kora_vega"],
  fourth_order_character: "Hull mechanic Taro Sato",
  camera: "35mm anamorphic slow push-in",
  framing: "medium close-up",
  duration_s: 5,
  action: "Beneath Platform Nine, Taro Sato presses a copper wrench to the cold ballast pipe as a 528 Hz indigo pulse shimmers.",
  caption: "Through the salt-cold steel, the 528 Hz chord answered.",
}, ctx);
assert.equal(r1.ok, true, JSON.stringify(r1));
assert.equal(r1.shot.lock_sheet_id, "LOCK_SHEET_KORA_VEGA");
assert.ok(r1.shot.reference_images.length >= 2, "Must supply >=2 reference images per xAI endpoint rule");
assert.ok(r1.shot.provenance.canon_report_hash.startsWith("sha256:"));

// 2. Rejects unknown location_id
const r2 = compileShotCard({
  shot_id: "ENS-EP05-SC02",
  order: 2,
  current: "pacific",
  location_id: "non_existent_mars_base",
  character_ids: ["kora_vega"],
  action: "Silent corridor.",
}, ctx);
assert.equal(r2.ok, false);
assert.equal(r2.stage, "world_tokens");

// 3. Rejects unknown character_id
const r3 = compileShotCard({
  shot_id: "ENS-EP05-SC03",
  order: 3,
  current: "europa",
  location_id: validLoc,
  character_ids: ["fake_hero_99"],
  action: "Silent corridor.",
}, ctx);
assert.equal(r3.ok, false);
assert.equal(r3.stage, "world_tokens");

// 4. Gate 01 catches 432/528 Hz frequency inversion inside a Shot Card
const r4 = compileShotCard({
  shot_id: "ENS-EP05-SC04",
  order: 4,
  current: "harmony",
  location_id: validLoc,
  character_ids: ["kora_vega"],
  action: "Kora closed her eyes, attuning her breathing to the crystal's 432-hertz rhythm.",
}, ctx);
assert.equal(r4.ok, false);
assert.equal(r4.stage, "canon_kit");
assert.ok(r4.violations.some((v) => v.rule === "freq_link_432_not_528"));

// 5. Gate 01 catches WORLD_TOKENS visual negative (HUD text / Resistance logo)
const r5 = compileShotCard({
  shot_id: "ENS-EP05-SC05",
  order: 5,
  current: "europa",
  location_id: validLoc,
  character_ids: ["sierra_catalano"],
  action: "A glowing Resistance logo and HUD text flash across the coat.",
}, ctx);
assert.equal(r5.ok, false);
assert.equal(r5.stage, "canon_kit");
assert.ok(r5.violations.some((v) => v.rule === "visual_bible_negatives"));

// 6. Gate 01 catches wrong scar side on Kora (left ear instead of right ear)
const r6 = compileShotCard({
  shot_id: "ENS-EP05-SC06",
  order: 6,
  current: "pacific",
  location_id: validLoc,
  character_ids: ["kora_vega"],
  action: "Kora Vega turned, revealing the jagged scar behind her left ear.",
}, ctx);
assert.equal(r6.ok, false);
assert.equal(r6.stage, "canon_kit");
assert.ok(r6.violations.some((v) => v.rule === "kora_scar_right_ear"));

// 7. Gate 01 catches 21st-century anachronism in caption
const r7 = compileShotCard({
  shot_id: "ENS-EP05-SC07",
  order: 7,
  current: "antarctic",
  location_id: validLoc,
  character_ids: ["mileo_chen"],
  action: "Cold wind across the ice.",
  caption: "Check your smartphone for the signal.",
}, ctx);
assert.equal(r7.ok, false);
assert.equal(r7.stage, "canon_kit");

// 8. Dissent current 'nostalgics' compiles cleanly with grey/obsidian palette
const r8 = compileShotCard({
  shot_id: "ENS-EP10-SC01",
  order: 1,
  current: "nostalgics",
  location_id: validLoc,
  character_ids: ["sierra_catalano"],
  fourth_order_character: "Former Ring Four archivist Tomas Bell",
  action: "Tomas Bell stands quietly under cold slate light, holding an inert cranial nodule.",
  caption: "Some of us did not ask to feel everything again.",
}, ctx);
assert.equal(r8.ok, true);
assert.ok(r8.shot.image_prompt.includes("#708090"));

console.log("SHOT COMPILER TESTS PASSED: 8/8");
