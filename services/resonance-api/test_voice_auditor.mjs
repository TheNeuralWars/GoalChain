import assert from "node:assert/strict";
import { auditSubmission, ERAS, loadAuditorCanon } from "./master_voice_auditor.mjs";

const canon = loadAuditorCanon();

// 1. Supports all 3 trilogy eras (Fractured Code v8.0+ open lane, Earth's New Song, Evolution Matrix)
assert.deepEqual(Object.keys(ERAS), ["book1_2148", "book2_2149", "book3_2150"]);

// 2. Clean tactile Era I (Fractured Code expanded-edition lane) passes Gate 01 & Gate 02 (>=6/8)
const r1 = await auditSubmission({
  era: "book1_2148",
  ai_assisted: true,
  text: "In the flooded drainage culvert under Sector 14, courier Mara Solis pressed her cold knuckles to the rusted valve. When the NeuroSec patrol swept above, she cut her emergency beacon and hid the copper relay against her ribs.",
}, { canon, allowLlm: false });
assert.equal(r1.ok, true);
assert.equal(r1.gate1_canon_kit.verdict, "PASS");
assert.equal(r1.final_gate_status, "READY_FOR_BLIND_AB_AND_SHOWRUNNER");
assert.ok(r1.gate2_voice_auditor.rubric.total >= 6, `Expected >=6, got ${r1.gate2_voice_auditor.rubric.total}`);
assert.ok(r1.disclosure.includes("Made with AI"));

// 3. Clean tactile Era II (Earth's New Song) passes Gate 01 & Gate 02
const r2 = await auditSubmission({
  era: "book2_2149",
  ai_assisted: false,
  text: "Beneath Platform Nine, hull mechanic Taro Sato pressed a copper wrench to the salt-cold ballast pipe. Through the steel, a 528 Hz pulse trembled in his left wrist, and he opened the deep trench relay.",
}, { canon, allowLlm: false });
assert.equal(r2.final_gate_status, "READY_FOR_BLIND_AB_AND_SHOWRUNNER");

// 4. Gate 01 deterministically blocks 432/528 Hz inversion BEFORE Gate 02 can pass it
const r3 = await auditSubmission({
  era: "book2_2149",
  ai_assisted: true,
  text: "The Link broadcast a 528 Hz carrier wave to sedate the plaza in cold rain.",
}, { canon, allowLlm: false });
assert.equal(r3.final_gate_status, "REJECTED_AT_GATE_01");
assert.equal(r3.gate1_canon_kit.verdict, "REVISE");

// 5. Generic cliché-ridden flat prose passes Gate 01 continuity (no lore break) but is caught by Gate 02 (<6/8)
const r4 = await auditSubmission({
  era: "book3_2150",
  ai_assisted: true,
  text: "Suddenly he couldn't help but feel a shiver ran down his spine, little did he know.",
}, { canon, allowLlm: false });
assert.equal(r4.gate1_canon_kit.verdict, "PASS");
assert.equal(r4.final_gate_status, "NEEDS_VOICE_POLISH");
assert.ok(r4.gate2_voice_auditor.cliches.length >= 2);

// 6. Rejects unknown trilogy era
const r5 = await auditSubmission({ era: "book99", text: "Hello" }, { canon, allowLlm: false });
assert.equal(r5.ok, false);
assert.equal(r5.stage, "era");

console.log("MASTER VOICE AUDITOR TESTS PASSED: 6/6");
