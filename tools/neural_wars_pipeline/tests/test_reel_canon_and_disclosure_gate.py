#!/usr/bin/env python3
"""Canon v7.1, 'Made with AI' Disclosure, Zero-AI-Voice & Lineage Integrity Gate Tests.

Comprehensive deterministic gate test suite over the Film Pipeline `director-pack`
output (JSON + Markdown shot cards) and `REEL_RECIPES_Q1_2027.json` manifest:
  1. 'Made with AI' disclosure on all 12 reels (FC-R01..FC-R12) across JSON & Markdown.
  2. Zero AI Voice enforcement (muted / procedural bed only; zero TTS / ElevenLabs /
     voiceover / narration track flags).
  3. Strict brand separation (zero GoalChain / Solana / crypto / token / wallet / web3)
     and zero retail store / marketplace names across JSON & Markdown shot cards.
  4. Canon v7.1 compliance (zero exact launch dates, '2027' only, Kora Vega strictly
     partner and never sister/hermana, 15 chapters + epilogue, zero legacy names).
  5. Deterministic lineage integrity: valid 64-char hex SHA-256 digests (pack + every
     shot card) and unique reel/shot IDs (FC-R01..FC-R12), byte-stable across repeated
     `director-pack` invocations with zero binary artifacts created.
  6. Fail-closed negative probes verifying the gate validator rejects synthetic payloads
     missing 'Made with AI', enabling AI voice/TTS/ElevenLabs/narration flags, leaking
     crypto/brand/store/date/Kora-sister violations, or duplicating shot/reel IDs.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools.neural_wars_pipeline import __main__ as pipeline_cli
from tools.neural_wars_pipeline import canon_lint
from tools.neural_wars_pipeline import visual_drift_preqc as preqc

REPO_ROOT = Path(__file__).resolve().parents[3]
REAL_FILM_DIR = REPO_ROOT / "docs/publishing/the_neural_wars_trilogy/FILM"
REAL_WORLD_TOKENS = REAL_FILM_DIR / "WORLD_TOKENS.json"
REAL_RECIPES_PATH = REAL_FILM_DIR / "plans/REEL_RECIPES_Q1_2027.json"

SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
REEL_PREFIX_RE = re.compile(r"^(FC-R(?:0[1-9]|1[0-2]))(?:-|$)")
SHOT_ID_RE = re.compile(r"^FC-S\d{2}[A-Z]?-\d{2}[A-Z]?$")
CHAPTER_ID_RE = re.compile(r"^(?:CH(?:0[1-9]|1[0-5])|EPILOGUE)$")

# Explicit standalone wallet regex (supplements canon_lint brand-separation regexes)
WALLET_TERM_RE = re.compile(r"\bwallets?\b", re.IGNORECASE)

# Forbidden AI-voice / TTS / ElevenLabs / voiceover / narration track flags & values
FORBIDDEN_VOICE_FLAG_KEYS: frozenset[str] = frozenset({
    "ai_voice",
    "ai_narration",
    "tts",
    "tts_voice",
    "tts_engine",
    "tts_model",
    "tts_provider",
    "elevenlabs",
    "elevenlabs_voice",
    "elevenlabs_voice_id",
    "voiceover",
    "voiceover_track",
    "voiceover_enabled",
    "narration",
    "narration_track",
    "narration_voice",
    "narration_enabled",
    "voice_track",
    "voice_clone",
    "synthetic_voice",
    "speech_track",
})

FORBIDDEN_VOICE_VALUE_RE = re.compile(
    r"(?:^|[^a-z0-9])("
    r"ai[\s_-]*voices?"
    r"|tts"
    r"|text[\s_-]*to[\s_-]*speech"
    r"|synth(?:etic|esized)?[\s_-]*voices?"
    r"|neural[\s_-]*voices?"
    r"|voices?[\s_-]*clon(?:e|ed|ing)"
    r"|clon(?:e|ed)[\s_-]*voices?"
    r"|speech[\s_-]*synthesis"
    r"|eleven[\s_-]*labs"
    r"|playht"
    r"|murf"
    r"|coqui"
    r"|bark[\s_-]*tts"
    r"|openai[\s_-]*tts"
    r"|voice[\s_-]*overs?"
    r"|narrat(?:ion|or)(?:[\s_-]*tracks?)?"
    r")(?=$|[^a-z0-9])",
    re.IGNORECASE,
)

# Text file extensions permitted when invoking director-pack into an output dir
ALLOWED_TEXT_OUTPUT_EXTENSIONS: frozenset[str] = frozenset({".json", ".md"})


@dataclasses.dataclass(frozen=True)
class GateViolation:
    code: str
    location: str
    message: str


def compute_shot_card_sha256(shot_card: Mapping[str, Any]) -> str:
    """Compute a deterministic canonical 64-char hex SHA-256 digest for one shot card."""
    canonical = {
        k: v for k, v in shot_card.items() if k not in ("card_sha256", "shot_sha256")
    }
    encoded = json.dumps(
        canonical,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _iter_strings(obj: Any, path: str = "$") -> list[tuple[str, str]]:
    """Collect (json_path, string_value) pairs recursively from any JSON-like value."""
    out: list[tuple[str, str]] = []
    if isinstance(obj, str):
        out.append((path, obj))
    elif isinstance(obj, Mapping):
        for k, v in obj.items():
            out.extend(_iter_strings(v, f"{path}.{k}"))
    elif isinstance(obj, Sequence) and not isinstance(obj, (str, bytes, bytearray)):
        for idx, item in enumerate(obj):
            out.extend(_iter_strings(item, f"{path}[{idx}]"))
    return out


def _iter_keys_and_values(obj: Any, path: str = "$") -> list[tuple[str, str, Any]]:
    """Collect (json_path, key_name, value) tuples recursively from nested mappings."""
    out: list[tuple[str, str, Any]] = []
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            key_str = str(k)
            child_path = f"{path}.{key_str}"
            out.append((child_path, key_str, v))
            out.extend(_iter_keys_and_values(v, child_path))
    elif isinstance(obj, Sequence) and not isinstance(obj, (str, bytes, bytearray)):
        for idx, item in enumerate(obj):
            out.extend(_iter_keys_and_values(item, f"{path}[{idx}]"))
    return out


def _extract_shot_card_public_copy(card: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Extract all public-facing / editorial copy strings from a shot card."""
    fields: list[tuple[str, str]] = []
    for key in (
        "reel_id",
        "recipe_title",
        "hook_title",
        "hook_subtitle",
        "end_card_title",
        "end_card_url",
    ):
        val = card.get(key)
        if isinstance(val, str) and val.strip():
            fields.append((key, val))

    beats = card.get("beats")
    if isinstance(beats, Sequence) and not isinstance(beats, (str, bytes)):
        for idx, beat in enumerate(beats):
            if isinstance(beat, Mapping):
                txt = beat.get("text")
                if isinstance(txt, str) and txt.strip():
                    fields.append((f"beats[{idx}].text", txt))

    lineage = card.get("lineage")
    if isinstance(lineage, Mapping):
        for key in (
            "chapter_title",
            "scene_title",
            "location_text",
            "shot_action",
            "shot_notes",
        ):
            val = lineage.get(key)
            if isinstance(val, str) and val.strip():
                fields.append((f"lineage.{key}", val))
        char_locks = lineage.get("character_locks")
        if isinstance(char_locks, Sequence) and not isinstance(char_locks, (str, bytes)):
            for idx, lock in enumerate(char_locks):
                if isinstance(lock, Mapping):
                    for ckey in ("display_name", "canon_relation"):
                        cval = lock.get(ckey)
                        if isinstance(cval, str) and cval.strip():
                            fields.append((f"lineage.character_locks[{idx}].{ckey}", cval))
    return fields


def _extract_markdown_shot_cards_section(markdown_text: str) -> str:
    """Slice Markdown from Section 3 (Verified Reel Shot-Cards) up to Production Checklist."""
    start = markdown_text.find("## 3. Verified Reel Shot-Cards")
    if start < 0:
        return markdown_text
    end = markdown_text.find("## Director Neural / Obra Production Checklist", start)
    return markdown_text[start:end] if end > start else markdown_text[start:]


def _strip_passing_zero_ai_voice_labels(text: str) -> str:
    """Strip exact passing 'Zero AI Voice' craft-gate badges so real AI-voice leaks still match."""
    cleaned = re.sub(r"\(\s*zero\s+ai\s+voice\s*\)", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"Zero\s+AI\s+Voice(?:\s*:\s*|\s*=\s*)`PASS`", "", cleaned)
    return cleaned


def _check_brand_and_store_text(
    text: str,
    location: str,
    violations: list[GateViolation],
) -> None:
    """Check a text string for GoalChain/Solana/crypto/token/wallet or store-name leaks."""
    norm = preqc.normalize_canon_text(text)
    for finding in canon_lint.lint_text(norm, profile="book-public", require_ai_disclosure=False):
        if finding.rule_id == "CANON-BRAND-SEPARATION":
            violations.append(
                GateViolation(
                    code="BRAND_SEPARATION_LEAK",
                    location=location,
                    message=finding.message,
                )
            )
        elif finding.rule_id == "CANON-NO-STORE-NAMES":
            violations.append(
                GateViolation(
                    code="STORE_NAME_LEAK",
                    location=location,
                    message=finding.message,
                )
            )
    wallet_match = WALLET_TERM_RE.search(norm)
    if wallet_match:
        violations.append(
            GateViolation(
                code="BRAND_SEPARATION_LEAK",
                location=location,
                message=f"Forbidden wallet term {wallet_match.group(0)!r} in film/book payload.",
            )
        )


def _check_canon_copy_text(
    text: str,
    location: str,
    violations: list[GateViolation],
) -> None:
    """Check public copy for Canon v7.1 date, Kora relation, legacy name, and pricing rules."""
    norm = preqc.normalize_canon_text(text)
    rule_to_code = {
        "CANON-NO-EXACT-DATE": "EXACT_LAUNCH_DATE",
        "CANON-KORA-RELATION": "KORA_SISTER_DRIFT",
        "CANON-LEGACY-NAMES": "LEGACY_CANON_NAME",
        "CANON-PRICING": "CANON_PRICING_DRIFT",
        "CANON-CHAPTER-COUNT": "CANON_CHAPTER_COUNT_DRIFT",
    }
    for finding in canon_lint.lint_text(norm, profile="book-public", require_ai_disclosure=False):
        mapped = rule_to_code.get(finding.rule_id)
        if mapped:
            violations.append(
                GateViolation(
                    code=mapped,
                    location=location,
                    message=finding.message,
                )
            )


def validate_director_pack_gate(
    pack_data: Mapping[str, Any],
    markdown_text: str | None = None,
    *,
    expected_reel_count: int | None = 12,
    raw_recipes: Sequence[Mapping[str, Any]] | None = None,
) -> list[GateViolation]:
    """Fail-closed gate validator for director-pack JSON + Markdown outputs.

    Returns a list of `GateViolation` records (empty list == 100% PASS).
    """
    violations: list[GateViolation] = []

    if not isinstance(pack_data, Mapping):
        return [GateViolation("INVALID_PAYLOAD", "$", "pack_data must be a JSON object.")]

    # 1. Canon baseline & Pack SHA-256 lineage integrity
    if pack_data.get("canon_version") != "v7.1":
        violations.append(
            GateViolation(
                "CANON_VERSION_MISMATCH",
                "$.canon_version",
                f"Expected canon_version='v7.1', got {pack_data.get('canon_version')!r}.",
            )
        )

    if pack_data.get("digest_algorithm") != "sha256":
        violations.append(
            GateViolation(
                "INVALID_DIGEST_ALGORITHM",
                "$.digest_algorithm",
                f"Expected digest_algorithm='sha256', got {pack_data.get('digest_algorithm')!r}.",
            )
        )

    pack_sha = pack_data.get("pack_sha256")
    if not isinstance(pack_sha, str) or not SHA256_HEX_RE.match(pack_sha):
        violations.append(
            GateViolation(
                "INVALID_PACK_SHA256",
                "$.pack_sha256",
                f"pack_sha256 must be a 64-char lowercase hex SHA-256 digest (got {pack_sha!r}).",
            )
        )
    else:
        recomputed = preqc.compute_director_pack_sha256(pack_data)
        if pack_sha != recomputed:
            violations.append(
                GateViolation(
                    "PACK_SHA256_MISMATCH",
                    "$.pack_sha256",
                    f"Stored pack_sha256 {pack_sha} != recomputed {recomputed}.",
                )
            )

    # 2. Shot cards presence & count
    raw_cards = pack_data.get("shot_cards")
    if not isinstance(raw_cards, Sequence) or isinstance(raw_cards, (str, bytes)) or len(raw_cards) == 0:
        violations.append(
            GateViolation("MISSING_SHOT_CARDS", "$.shot_cards", "shot_cards must be a non-empty list.")
        )
        return violations

    if expected_reel_count is not None and len(raw_cards) != expected_reel_count:
        violations.append(
            GateViolation(
                "UNEXPECTED_REEL_COUNT",
                "$.shot_cards",
                f"Expected {expected_reel_count} reels, found {len(raw_cards)}.",
            )
        )

    # 3. Top-level craft gates ('Made with AI', 'Zero AI Voice', Canon v7.1)
    craft_gates = pack_data.get("craft_gates")
    if not isinstance(craft_gates, Mapping):
        violations.append(
            GateViolation("MISSING_CRAFT_GATES", "$.craft_gates", "Missing top-level craft_gates object.")
        )
        craft_gates = {}

    made_ai = craft_gates.get("made_with_ai") if isinstance(craft_gates.get("made_with_ai"), Mapping) else {}
    disclosure_text = str(made_ai.get("disclosure_text") or "")
    if made_ai.get("passed") is not True or made_ai.get("status") != "PASS":
        violations.append(
            GateViolation(
                "MISSING_MADE_WITH_AI",
                "$.craft_gates.made_with_ai",
                f"Top-level Made with AI gate failed (passed={made_ai.get('passed')!r}, status={made_ai.get('status')!r}).",
            )
        )
    if "made with ai" not in preqc.normalize_canon_text(disclosure_text).lower():
        violations.append(
            GateViolation(
                "MISSING_MADE_WITH_AI",
                "$.craft_gates.made_with_ai.disclosure_text",
                f"Top-level disclosure_text omits 'Made with AI' (got {disclosure_text!r}).",
            )
        )
    if int(made_ai.get("verified_recipes") or 0) != len(raw_cards):
        violations.append(
            GateViolation(
                "MISSING_MADE_WITH_AI",
                "$.craft_gates.made_with_ai.verified_recipes",
                f"Expected verified_recipes={len(raw_cards)}, got {made_ai.get('verified_recipes')!r}.",
            )
        )

    zero_voice = (
        craft_gates.get("zero_ai_voice") if isinstance(craft_gates.get("zero_ai_voice"), Mapping) else {}
    )
    if zero_voice.get("passed") is not True or zero_voice.get("status") != "PASS":
        violations.append(
            GateViolation(
                "AI_VOICE_VIOLATION",
                "$.craft_gates.zero_ai_voice",
                f"Top-level Zero AI Voice gate failed (passed={zero_voice.get('passed')!r}, status={zero_voice.get('status')!r}).",
            )
        )
    if int(zero_voice.get("verified_recipes") or 0) != len(raw_cards):
        violations.append(
            GateViolation(
                "AI_VOICE_VIOLATION",
                "$.craft_gates.zero_ai_voice.verified_recipes",
                f"Expected verified_recipes={len(raw_cards)}, got {zero_voice.get('verified_recipes')!r}.",
            )
        )

    canon_gate = (
        craft_gates.get("canon_v7_1_verified")
        if isinstance(craft_gates.get("canon_v7_1_verified"), Mapping)
        else {}
    )
    if canon_gate.get("passed") is not True or canon_gate.get("kora_vega_partner") is not True:
        violations.append(
            GateViolation(
                "CANON_GATE_FAILED",
                "$.craft_gates.canon_v7_1_verified",
                "Canon v7.1 / Kora Vega partner gate did not pass.",
            )
        )
    if canon_gate.get("chapter_count_15_plus_epilogue") is not True:
        violations.append(
            GateViolation(
                "CANON_CHAPTER_COUNT_DRIFT",
                "$.craft_gates.canon_v7_1_verified.chapter_count_15_plus_epilogue",
                "Book 1 chapter count (15 chapters + epilogue) gate did not pass.",
            )
        )

    # 4. Per-card validation: disclosure, zero AI voice, lineage uniqueness, SHA-256, brand/canon
    seen_reel_ids: set[str] = set()
    seen_reel_prefixes: set[str] = set()
    seen_shot_ids: set[str] = set()
    seen_card_digests: set[str] = set()
    any_2027_found = False

    for idx, card in enumerate(raw_cards):
        loc = f"$.shot_cards[{idx}]"
        if not isinstance(card, Mapping):
            violations.append(GateViolation("INVALID_SHOT_CARD", loc, "Shot card must be a JSON object."))
            continue

        # 4a. 'Made with AI' fail-closed per card
        card_gates = card.get("craft_gates") if isinstance(card.get("craft_gates"), Mapping) else {}
        if card.get("ai_disclosure_badge") is not True:
            violations.append(
                GateViolation(
                    "MISSING_MADE_WITH_AI",
                    f"{loc}.ai_disclosure_badge",
                    f"Reel {card.get('reel_id')!r} missing boolean ai_disclosure_badge=true.",
                )
            )
        if card_gates.get("made_with_ai") is not True:
            violations.append(
                GateViolation(
                    "MISSING_MADE_WITH_AI",
                    f"{loc}.craft_gates.made_with_ai",
                    f"Reel {card.get('reel_id')!r} failed per-card Made with AI craft gate.",
                )
            )

        # 4b. Zero AI Voice fail-closed per card (audio_mode + forbidden flag keys + value scan)
        audio_mode = card.get("audio_mode")
        if not isinstance(audio_mode, str) or audio_mode.strip().lower() not in preqc.ALLOWED_ZERO_AI_VOICE_MODES:
            violations.append(
                GateViolation(
                    "AI_VOICE_VIOLATION",
                    f"{loc}.audio_mode",
                    f"Reel {card.get('reel_id')!r} has disallowed audio_mode={audio_mode!r}.",
                )
            )
        if card_gates.get("zero_ai_voice") is not True:
            violations.append(
                GateViolation(
                    "AI_VOICE_VIOLATION",
                    f"{loc}.craft_gates.zero_ai_voice",
                    f"Reel {card.get('reel_id')!r} failed per-card Zero AI Voice craft gate.",
                )
            )
        for kv_path, key_name, val in _iter_keys_and_values(card, loc):
            key_norm = key_name.strip().lower()
            if key_norm in FORBIDDEN_VOICE_FLAG_KEYS and preqc._is_truthy_forbidden_flag(val):
                violations.append(
                    GateViolation(
                        "AI_VOICE_VIOLATION",
                        kv_path,
                        f"Forbidden AI/TTS/voiceover/narration flag enabled: {key_name}={val!r}.",
                    )
                )
        for str_path, str_val in _iter_strings(card, loc):
            # Allow canonical positive policy phrase like "(zero AI voice)" in craft_gates detail
            cleaned = _strip_passing_zero_ai_voice_labels(str_val)
            m_voice = FORBIDDEN_VOICE_VALUE_RE.search(preqc.normalize_canon_text(cleaned))
            if m_voice:
                violations.append(
                    GateViolation(
                        "AI_VOICE_VIOLATION",
                        str_path,
                        f"Forbidden AI voice / TTS / voiceover / narration term {m_voice.group(1)!r} in {str_val!r}.",
                    )
                )

        # 4c. Deterministic SHA-256 digest per shot card
        card_digest = compute_shot_card_sha256(card)
        if not SHA256_HEX_RE.match(card_digest):
            violations.append(
                GateViolation("INVALID_CARD_SHA256", loc, f"Invalid shot card SHA-256 digest: {card_digest!r}.")
            )
        for explicit_key in ("card_sha256", "shot_sha256"):
            if explicit_key in card:
                stored_card_sha = card.get(explicit_key)
                if not isinstance(stored_card_sha, str) or not SHA256_HEX_RE.match(stored_card_sha):
                    violations.append(
                        GateViolation(
                            "INVALID_CARD_SHA256",
                            f"{loc}.{explicit_key}",
                            f"{explicit_key} must be a 64-char hex SHA-256 digest.",
                        )
                    )
                elif stored_card_sha != card_digest:
                    violations.append(
                        GateViolation(
                            "CARD_SHA256_MISMATCH",
                            f"{loc}.{explicit_key}",
                            f"Stored {explicit_key} {stored_card_sha} != recomputed {card_digest}.",
                        )
                    )
        if card_digest in seen_card_digests:
            violations.append(
                GateViolation(
                    "DUPLICATE_CARD_SHA256",
                    loc,
                    f"Duplicate shot card SHA-256 digest detected: {card_digest}.",
                )
            )
        seen_card_digests.add(card_digest)

        # 4d. Unique reel ID (FC-R01..FC-R12) & unique shot ID & unbroken lineage
        reel_id = card.get("reel_id")
        if not isinstance(reel_id, str) or not reel_id.strip():
            violations.append(GateViolation("INVALID_REEL_ID", f"{loc}.reel_id", "Missing/empty reel_id."))
        else:
            if reel_id in seen_reel_ids:
                violations.append(
                    GateViolation("DUPLICATE_REEL_ID", f"{loc}.reel_id", f"Duplicate reel_id: {reel_id!r}.")
                )
            seen_reel_ids.add(reel_id)
            m_prefix = REEL_PREFIX_RE.match(reel_id)
            if not m_prefix:
                violations.append(
                    GateViolation(
                        "INVALID_REEL_ID",
                        f"{loc}.reel_id",
                        f"reel_id {reel_id!r} does not match FC-R01..FC-R12 prefix.",
                    )
                )
            else:
                prefix = m_prefix.group(1)
                if prefix in seen_reel_prefixes:
                    violations.append(
                        GateViolation(
                            "DUPLICATE_REEL_ID",
                            f"{loc}.reel_id",
                            f"Duplicate reel sequence prefix {prefix!r} on {reel_id!r}.",
                        )
                    )
                seen_reel_prefixes.add(prefix)

        lineage = card.get("lineage") if isinstance(card.get("lineage"), Mapping) else {}
        shot_id = lineage.get("shot_id")
        scene_id = lineage.get("scene_id")
        chapter_id = lineage.get("chapter_id")
        if not isinstance(shot_id, str) or not SHOT_ID_RE.match(shot_id):
            violations.append(
                GateViolation("INVALID_SHOT_ID", f"{loc}.lineage.shot_id", f"Invalid shot_id: {shot_id!r}.")
            )
        else:
            if shot_id in seen_shot_ids:
                violations.append(
                    GateViolation("DUPLICATE_SHOT_ID", f"{loc}.lineage.shot_id", f"Duplicate shot_id: {shot_id!r}.")
                )
            seen_shot_ids.add(shot_id)

        if not isinstance(chapter_id, str) or not CHAPTER_ID_RE.match(chapter_id):
            violations.append(
                GateViolation(
                    "INVALID_LINEAGE_CHAIN",
                    f"{loc}.lineage.chapter_id",
                    f"Chapter ID {chapter_id!r} outside Canon v7.1 (CH01..CH15/EPILOGUE).",
                )
            )
        expected_chain = f"{chapter_id} -> {scene_id} -> {shot_id}"
        if lineage.get("chain") != expected_chain:
            violations.append(
                GateViolation(
                    "INVALID_LINEAGE_CHAIN",
                    f"{loc}.lineage.chain",
                    f"Expected lineage chain {expected_chain!r}, got {lineage.get('chain')!r}.",
                )
            )
        if lineage.get("orphan") is True or lineage.get("shot_missing") is True:
            violations.append(
                GateViolation(
                    "ORPHAN_OR_MISSING_SHOT",
                    f"{loc}.lineage",
                    f"Shot {shot_id!r} flagged orphan={lineage.get('orphan')!r}, shot_missing={lineage.get('shot_missing')!r}.",
                )
            )
        if lineage.get("target_render_exists") is not True:
            violations.append(
                GateViolation(
                    "MISSING_TARGET_RENDER",
                    f"{loc}.lineage.target_render_exists",
                    f"Target render missing for shot {shot_id!r}.",
                )
            )

        # Kora Vega character lock relation must always be 'partner'
        for c_idx, ch_lock in enumerate(lineage.get("character_locks") or []):
            if isinstance(ch_lock, Mapping) and ch_lock.get("id") == "kora_vega":
                if ch_lock.get("canon_relation") != "partner":
                    violations.append(
                        GateViolation(
                            "KORA_SISTER_DRIFT",
                            f"{loc}.lineage.character_locks[{c_idx}].canon_relation",
                            f"Kora Vega canon_relation must be 'partner', got {ch_lock.get('canon_relation')!r}.",
                        )
                    )

        # 4e. Brand separation, store names, and Canon v7.1 copy compliance per shot card
        for str_path, str_val in _iter_strings(card, loc):
            _check_brand_and_store_text(str_val, str_path, violations)

        for field_name, field_val in _extract_shot_card_public_copy(card):
            if "2027" in field_val:
                any_2027_found = True
            _check_canon_copy_text(field_val, f"{loc}.{field_name}", violations)

    # Verify full FC-R01..FC-R12 sequence when 12 reels expected
    if expected_reel_count == 12:
        expected_prefixes = {f"FC-R{i:02d}" for i in range(1, 13)}
        missing_prefixes = sorted(expected_prefixes - seen_reel_prefixes)
        if missing_prefixes:
            violations.append(
                GateViolation(
                    "MISSING_REEL_SEQUENCE",
                    "$.shot_cards",
                    f"Missing required reel IDs from FC-R01..FC-R12: {missing_prefixes}.",
                )
            )

    if not any_2027_found:
        violations.append(
            GateViolation(
                "MISSING_2027_RELEASE_YEAR",
                "$.shot_cards",
                "No '2027' release year reference found across shot cards.",
            )
        )

    # 5. Raw recipe manifest checks (if supplied) for forbidden voice/narration flags
    if raw_recipes is not None:
        for r_idx, recipe in enumerate(raw_recipes):
            rloc = f"$.recipes[{r_idx}]"
            if recipe.get("ai_disclosure_badge") is not True:
                violations.append(
                    GateViolation(
                        "MISSING_MADE_WITH_AI",
                        f"{rloc}.ai_disclosure_badge",
                        f"Raw recipe {recipe.get('reel_id')!r} missing ai_disclosure_badge=true.",
                    )
                )
            ok_voice, voice_detail = preqc._check_recipe_zero_ai_voice(recipe, recipe.get("audio_mode"))
            if not ok_voice:
                violations.append(
                    GateViolation("AI_VOICE_VIOLATION", rloc, f"Raw recipe voice check failed: {voice_detail}")
                )
            for kv_path, key_name, val in _iter_keys_and_values(recipe, rloc):
                if key_name.strip().lower() in FORBIDDEN_VOICE_FLAG_KEYS and preqc._is_truthy_forbidden_flag(val):
                    violations.append(
                        GateViolation(
                            "AI_VOICE_VIOLATION",
                            kv_path,
                            f"Raw recipe enables forbidden voice/narration flag {key_name}={val!r}.",
                        )
                    )

    # 6. Top-level lineage summary & global pack text brand/store checks
    lin_s = pack_data.get("lineage_summary") if isinstance(pack_data.get("lineage_summary"), Mapping) else {}
    if int(lin_s.get("orphan_recipe_shots") or 0) != 0:
        violations.append(
            GateViolation(
                "ORPHAN_OR_MISSING_SHOT",
                "$.lineage_summary.orphan_recipe_shots",
                f"Non-zero orphan_recipe_shots: {lin_s.get('orphan_recipe_shots')!r}.",
            )
        )
    if int(lin_s.get("duplicate_recipe_shots") or 0) != 0:
        violations.append(
            GateViolation(
                "DUPLICATE_SHOT_ID",
                "$.lineage_summary.duplicate_recipe_shots",
                f"Non-zero duplicate_recipe_shots: {lin_s.get('duplicate_recipe_shots')!r}.",
            )
        )
    for str_path, str_val in _iter_strings(pack_data, "$"):
        if str_path.startswith("$.shot_cards["):
            continue  # Already scanned per-card above
        _check_brand_and_store_text(str_val, str_path, violations)

    # 7. Markdown shot-card pack checks (when supplied)
    if markdown_text is not None:
        norm_md = preqc.normalize_canon_text(markdown_text)
        if "made with ai" not in norm_md.lower():
            violations.append(
                GateViolation("MISSING_MADE_WITH_AI", "$.markdown", "Markdown pack omits 'Made with AI' disclosure.")
            )
        if re.search(r"Made with AI(?:\*\*|\s*\|)?\s*[:=|]\s*`?FAIL`?", norm_md, re.IGNORECASE):
            violations.append(
                GateViolation("MISSING_MADE_WITH_AI", "$.markdown", "Markdown pack reports Made with AI=FAIL.")
            )
        if "zero ai voice" not in norm_md.lower():
            violations.append(
                GateViolation("AI_VOICE_VIOLATION", "$.markdown", "Markdown pack omits 'Zero AI Voice' gate.")
            )
        if re.search(r"Zero AI Voice(?:\*\*|\s*\|)?\s*[:=|]\s*`?FAIL`?", norm_md, re.IGNORECASE):
            violations.append(
                GateViolation("AI_VOICE_VIOLATION", "$.markdown", "Markdown pack reports Zero AI Voice=FAIL.")
            )
        if isinstance(pack_sha, str) and SHA256_HEX_RE.match(pack_sha) and pack_sha not in norm_md:
            violations.append(
                GateViolation(
                    "PACK_SHA256_MISSING_IN_MD",
                    "$.markdown",
                    f"Markdown pack does not embed pack_sha256 {pack_sha}.",
                )
            )
        md_cards_section = _strip_passing_zero_ai_voice_labels(
            _extract_markdown_shot_cards_section(norm_md)
        )
        m_md_voice = FORBIDDEN_VOICE_VALUE_RE.search(md_cards_section)
        if m_md_voice:
            violations.append(
                GateViolation(
                    "AI_VOICE_VIOLATION",
                    "$.markdown.shot_cards",
                    f"Forbidden AI voice/TTS/voiceover/narration term {m_md_voice.group(1)!r} in Markdown shot cards.",
                )
            )
        _check_brand_and_store_text(norm_md, "$.markdown", violations)
        _check_canon_copy_text(norm_md, "$.markdown", violations)

    return violations


class TestReelCanonAndDisclosureGate(unittest.TestCase):
    """8 focused gates for Canon v7.1, 'Made with AI', Zero AI Voice & Lineage Integrity."""

    pack_data: dict[str, Any]
    markdown_text: str
    recipes_doc: dict[str, Any]

    @classmethod
    def setUpClass(cls) -> None:
        cls.recipes_doc = json.loads(REAL_RECIPES_PATH.read_text(encoding="utf-8"))
        cls.pack_data = preqc.build_director_pack_data(
            REAL_FILM_DIR,
            world_tokens_path=REAL_WORLD_TOKENS,
            recipes_path=REAL_RECIPES_PATH,
        )
        cls.markdown_text = preqc.render_director_pack_markdown(cls.pack_data)

    def test_01_all_12_reels_carry_explicit_made_with_ai_disclosure(self) -> None:
        """All 12 reels emitted by director-pack carry explicit 'Made with AI' disclosure."""
        cards = self.pack_data["shot_cards"]
        self.assertEqual(len(cards), 12)

        made_ai_gate = self.pack_data["craft_gates"]["made_with_ai"]
        self.assertTrue(made_ai_gate["passed"])
        self.assertEqual(made_ai_gate["status"], "PASS")
        self.assertEqual(made_ai_gate["verified_recipes"], 12)
        self.assertEqual(made_ai_gate["total_recipes"], 12)
        self.assertEqual(made_ai_gate["failures"], [])
        self.assertIn("made with ai", made_ai_gate["disclosure_text"].lower())
        self.assertIn("made with ai", str(self.recipes_doc.get("ai_disclosure", "")).lower())

        for idx, card in enumerate(cards, start=1):
            reel_id = card["reel_id"]
            with self.subTest(reel_id=reel_id):
                self.assertTrue(reel_id.startswith(f"FC-R{idx:02d}-"))
                self.assertIs(card["ai_disclosure_badge"], True)
                self.assertIs(card["craft_gates"]["made_with_ai"], True)
                self.assertEqual(card["craft_gates"]["made_with_ai_detail"], "ai_disclosure_badge=true")

        for recipe in self.recipes_doc["recipes"]:
            self.assertIs(recipe.get("ai_disclosure_badge"), True)

        # Markdown pack must surface 'Made with AI' on summary table and every shot card
        self.assertIn("Made with AI", self.markdown_text)
        self.assertIn("| **Made with AI** | `PASS` |", self.markdown_text)
        self.assertEqual(self.markdown_text.count("Made with AI: `PASS`"), 12)
        self.assertEqual(self.markdown_text.count("Made with AI=`PASS`"), 12)
        self.assertNotIn("Made with AI: `FAIL`", self.markdown_text)
        self.assertNotIn("Made with AI=`FAIL`", self.markdown_text)

    def test_02_all_12_reels_enforce_zero_ai_voice_and_no_tts_narration_flags(self) -> None:
        """All 12 reels enforce ZERO AI voice (no TTS, ElevenLabs, voiceover, or narration flags)."""
        cards = self.pack_data["shot_cards"]
        self.assertEqual(len(cards), 12)

        zero_voice_gate = self.pack_data["craft_gates"]["zero_ai_voice"]
        self.assertTrue(zero_voice_gate["passed"])
        self.assertEqual(zero_voice_gate["status"], "PASS")
        self.assertEqual(zero_voice_gate["verified_recipes"], 12)
        self.assertEqual(zero_voice_gate["total_recipes"], 12)
        self.assertEqual(zero_voice_gate["failures"], [])

        for card in cards:
            reel_id = card["reel_id"]
            with self.subTest(reel_id=reel_id):
                self.assertIn(card["audio_mode"], {"muted", "bed"})
                self.assertIn(card["audio_mode"], preqc.ALLOWED_ZERO_AI_VOICE_MODES)
                self.assertIs(card["craft_gates"]["zero_ai_voice"], True)
                # Ensure zero forbidden voice/TTS/ElevenLabs/voiceover/narration keys or values
                for kv_path, key_name, val in _iter_keys_and_values(card, reel_id):
                    self.assertNotIn(
                        key_name.strip().lower(),
                        FORBIDDEN_VOICE_FLAG_KEYS,
                        f"Unexpected voice/narration key at {kv_path}={val!r}",
                    )
                for str_path, str_val in _iter_strings(card, reel_id):
                    cleaned = re.sub(r"\(\s*zero\s+ai\s+voice\s*\)", "", str_val, flags=re.IGNORECASE)
                    self.assertIsNone(
                        FORBIDDEN_VOICE_VALUE_RE.search(cleaned),
                        f"Forbidden voice/TTS/narration string at {str_path}: {str_val!r}",
                    )

        for recipe in self.recipes_doc["recipes"]:
            rid = recipe["reel_id"]
            with self.subTest(raw_recipe=rid):
                ok_voice, detail = preqc._check_recipe_zero_ai_voice(recipe, recipe.get("audio_mode"))
                self.assertTrue(ok_voice, detail)
                for key_name in recipe:
                    self.assertNotIn(key_name.strip().lower(), FORBIDDEN_VOICE_FLAG_KEYS)

        # Markdown shot cards must pass Zero AI Voice with zero TTS/ElevenLabs/voiceover/narration terms
        self.assertIn("| **Zero AI Voice** | `PASS` |", self.markdown_text)
        self.assertEqual(self.markdown_text.count("Zero AI Voice: `PASS`"), 12)
        self.assertEqual(self.markdown_text.count("Zero AI Voice=`PASS`"), 12)
        md_cards_section = _strip_passing_zero_ai_voice_labels(
            _extract_markdown_shot_cards_section(self.markdown_text)
        )
        self.assertIsNone(FORBIDDEN_VOICE_VALUE_RE.search(md_cards_section))

    def test_03_brand_separation_and_zero_store_names_across_json_and_markdown(self) -> None:
        """Zero GoalChain/Solana/crypto/token/wallet or store names in JSON and Markdown shot cards."""
        violations: list[GateViolation] = []
        for str_path, str_val in _iter_strings(self.pack_data, "$"):
            _check_brand_and_store_text(str_val, str_path, violations)
        _check_brand_and_store_text(self.markdown_text, "$.markdown", violations)
        self.assertEqual(violations, [], f"Brand/store separation violations: {violations}")

        # Belt-and-suspenders: explicit canon_lint scan over serialized shot cards & Markdown
        shot_cards_json = json.dumps(self.pack_data["shot_cards"], ensure_ascii=False)
        for label, payload in (("shot_cards_json", shot_cards_json), ("markdown", self.markdown_text)):
            findings = canon_lint.lint_text(payload, profile="book-public", require_ai_disclosure=False)
            brand_or_store = [
                f for f in findings if f.rule_id in ("CANON-BRAND-SEPARATION", "CANON-NO-STORE-NAMES")
            ]
            self.assertEqual(brand_or_store, [], f"{label} had brand/store findings: {brand_or_store}")
            self.assertIsNone(WALLET_TERM_RE.search(payload), f"{label} leaked wallet term")

    def test_04_canon_v7_1_dates_2027_only_and_kora_vega_partner_compliance(self) -> None:
        """Canon v7.1 compliance: zero exact launch dates ('2027' only), Kora Vega never sister/hermana."""
        self.assertEqual(self.pack_data["canon_version"], "v7.1")
        canon_gate = self.pack_data["craft_gates"]["canon_v7_1_verified"]
        self.assertTrue(canon_gate["passed"])
        self.assertTrue(canon_gate["kora_vega_partner"])
        self.assertTrue(canon_gate["chapter_count_15_plus_epilogue"])

        kora_cards_found = 0
        reels_referencing_2027 = 0
        violations: list[GateViolation] = []

        for idx, card in enumerate(self.pack_data["shot_cards"]):
            loc = f"$.shot_cards[{idx}]({card['reel_id']})"
            card_has_2027 = False
            for field_name, text in _extract_shot_card_public_copy(card):
                if "2027" in text:
                    card_has_2027 = True
                _check_canon_copy_text(text, f"{loc}.{field_name}", violations)
            if card_has_2027:
                reels_referencing_2027 += 1

            for ch_lock in card["lineage"]["character_locks"]:
                if ch_lock["id"] == "kora_vega":
                    kora_cards_found += 1
                    self.assertEqual(ch_lock["canon_relation"], "partner")
                    self.assertEqual(ch_lock["lock_sheet_id"], "LOCK_SHEET_KORA_VEGA")

        self.assertGreaterEqual(kora_cards_found, 3, "Expected Kora Vega partner lock in >=3 reels.")
        self.assertEqual(reels_referencing_2027, 12, "Every reel should reference '2027' release year.")

        # Full Markdown must have ZERO canon_lint errors (including exact dates & Kora sister checks)
        md_findings = canon_lint.lint_text(
            self.markdown_text, profile="book-public", require_ai_disclosure=True
        )
        self.assertEqual(md_findings, [], f"Markdown failed canon_lint: {md_findings}")
        _check_canon_copy_text(self.markdown_text, "$.markdown", violations)
        self.assertEqual(violations, [], f"Canon v7.1 violations: {violations}")
        self.assertIn("Kora Vega (partner)", self.markdown_text)

    def test_05_deterministic_lineage_sha256_digests_and_unique_ids_across_runs(self) -> None:
        """Every shot card & pack has valid 64-char hex SHA-256 and unique FC-R01..FC-R12 IDs, stable across runs."""
        # Validate primary pack through full gate validator (0 violations)
        gate_violations = validate_director_pack_gate(
            self.pack_data,
            self.markdown_text,
            expected_reel_count=12,
            raw_recipes=self.recipes_doc["recipes"],
        )
        self.assertEqual(gate_violations, [], f"Unexpected gate violations: {gate_violations}")

        # Verify pack-level and per-card SHA-256 digests + unique IDs
        pack_sha_1 = self.pack_data["pack_sha256"]
        self.assertRegex(pack_sha_1, SHA256_HEX_RE)
        self.assertEqual(pack_sha_1, preqc.compute_director_pack_sha256(self.pack_data))
        self.assertIn(pack_sha_1, self.markdown_text)

        card_digests_1 = [compute_shot_card_sha256(c) for c in self.pack_data["shot_cards"]]
        self.assertEqual(len(card_digests_1), 12)
        self.assertEqual(len(set(card_digests_1)), 12)
        for digest in card_digests_1:
            self.assertRegex(digest, SHA256_HEX_RE)

        reel_ids = [c["reel_id"] for c in self.pack_data["shot_cards"]]
        shot_ids = [c["lineage"]["shot_id"] for c in self.pack_data["shot_cards"]]
        self.assertEqual(len(set(reel_ids)), 12)
        self.assertEqual(len(set(shot_ids)), 12)
        self.assertEqual(
            [REEL_PREFIX_RE.match(rid).group(1) for rid in reel_ids],  # type: ignore[union-attr]
            [f"FC-R{i:02d}" for i in range(1, 13)],
        )

        # Repeated CLI director-pack --strict invocations into isolated temp dirs must be byte-identical
        # and emit ONLY UTF-8 text (.json/.md) with ZERO binary artifacts
        with tempfile.TemporaryDirectory(prefix="nw_gate_det_") as tmp:
            root = Path(tmp)
            out_j1, out_m1 = root / "run1.json", root / "run1.md"
            out_j2, out_m2 = root / "run2.json", root / "run2.md"

            for out_j, out_m in ((out_j1, out_m1), (out_j2, out_m2)):
                rc = pipeline_cli.main([
                    "preqc",
                    "director-pack",
                    "--film-dir", str(REAL_FILM_DIR),
                    "--world-tokens", str(REAL_WORLD_TOKENS),
                    "--recipes", str(REAL_RECIPES_PATH),
                    "--out-json", str(out_j),
                    "--out-md", str(out_m),
                    "--strict",
                ])
                self.assertEqual(rc, 0)

            emitted = sorted(p for p in root.rglob("*") if p.is_file())
            self.assertEqual(len(emitted), 4)
            for path in emitted:
                self.assertIn(path.suffix.lower(), ALLOWED_TEXT_OUTPUT_EXTENSIONS)
                self.assertNotIn(b"\x00", path.read_bytes(), f"Binary byte detected in {path}")

            json_1 = out_j1.read_text(encoding="utf-8")
            json_2 = out_j2.read_text(encoding="utf-8")
            md_1 = out_m1.read_text(encoding="utf-8")
            md_2 = out_m2.read_text(encoding="utf-8")
            self.assertEqual(json_1, json_2)
            self.assertEqual(md_1, md_2)

            parsed_2 = json.loads(json_2)
            self.assertEqual(parsed_2["pack_sha256"], pack_sha_1)
            self.assertEqual(
                [compute_shot_card_sha256(c) for c in parsed_2["shot_cards"]],
                card_digests_1,
            )

    def test_06_fail_closed_rejects_missing_made_with_ai_disclosure(self) -> None:
        """Fail-closed probe: validator rejects synthetic payloads missing or disabling 'Made with AI'."""
        # Case A: per-card ai_disclosure_badge omitted
        missing_badge = copy.deepcopy(self.pack_data)
        del missing_badge["shot_cards"][0]["ai_disclosure_badge"]
        missing_badge["pack_sha256"] = preqc.compute_director_pack_sha256(missing_badge)
        codes_a = {v.code for v in validate_director_pack_gate(missing_badge)}
        self.assertIn("MISSING_MADE_WITH_AI", codes_a)

        # Case B: per-card ai_disclosure_badge explicitly False
        false_badge = copy.deepcopy(self.pack_data)
        false_badge["shot_cards"][3]["ai_disclosure_badge"] = False
        false_badge["pack_sha256"] = preqc.compute_director_pack_sha256(false_badge)
        codes_b = {v.code for v in validate_director_pack_gate(false_badge)}
        self.assertIn("MISSING_MADE_WITH_AI", codes_b)

        # Case C: top-level disclosure_text stripped of 'Made with AI'
        stripped_plan = copy.deepcopy(self.pack_data)
        stripped_plan["craft_gates"]["made_with_ai"]["disclosure_text"] = "Visual drafts directed by Nico Pez."
        stripped_plan["pack_sha256"] = preqc.compute_director_pack_sha256(stripped_plan)
        codes_c = {v.code for v in validate_director_pack_gate(stripped_plan)}
        self.assertIn("MISSING_MADE_WITH_AI", codes_c)

        # Case D: Markdown stripped of 'Made with AI'
        stripped_md = re.sub(r"made with ai", "studio draft", self.markdown_text, flags=re.IGNORECASE)
        codes_d = {v.code for v in validate_director_pack_gate(self.pack_data, stripped_md)}
        self.assertIn("MISSING_MADE_WITH_AI", codes_d)

        # Direct preqc craft-gate helper also fails closed on missing/false badge
        ok_missing, _ = preqc._check_recipe_made_with_ai({"reel_id": "FC-R01-x"}, "Made with AI")
        ok_false, _ = preqc._check_recipe_made_with_ai(
            {"reel_id": "FC-R01-x", "ai_disclosure_badge": False}, "Made with AI"
        )
        self.assertFalse(ok_missing)
        self.assertFalse(ok_false)

    def test_07_fail_closed_rejects_ai_voice_tts_elevenlabs_and_narration_flags(self) -> None:
        """Fail-closed probe: validator rejects AI voice, TTS, ElevenLabs, voiceover & narration flags."""
        # Case A: Forbidden audio_mode values on a shot card
        for bad_mode in ("tts", "elevenlabs", "ai_voice", "voiceover", "narration", ""):
            with self.subTest(bad_audio_mode=bad_mode):
                mutated = copy.deepcopy(self.pack_data)
                mutated["shot_cards"][1]["audio_mode"] = bad_mode
                mutated["pack_sha256"] = preqc.compute_director_pack_sha256(mutated)
                codes = {v.code for v in validate_director_pack_gate(mutated)}
                self.assertIn("AI_VOICE_VIOLATION", codes)
                ok_preqc, _ = preqc._check_recipe_zero_ai_voice({"reel_id": "FC-R02-x"}, bad_mode)
                self.assertFalse(ok_preqc)

        # Case B: Forbidden track/provider flags injected onto a shot card or raw recipe
        flag_probes: list[dict[str, Any]] = [
            {"ai_voice": True},
            {"tts": True},
            {"tts_engine": "elevenlabs"},
            {"elevenlabs_voice_id": "EXAVITQu4vr4xnSDxMaL"},
            {"voiceover_track": "audio/vo_fc_r01.wav"},
            {"narration_track": True},
            {"narration_voice": "ElevenLabs Adam"},
        ]
        for probe in flag_probes:
            with self.subTest(flag_probe=probe):
                mutated = copy.deepcopy(self.pack_data)
                mutated["shot_cards"][0].update(probe)
                mutated["pack_sha256"] = preqc.compute_director_pack_sha256(mutated)
                codes = {v.code for v in validate_director_pack_gate(mutated)}
                self.assertIn("AI_VOICE_VIOLATION", codes)

                raw_copy = copy.deepcopy(self.recipes_doc["recipes"])
                raw_copy[0].update(probe)
                raw_codes = {
                    v.code
                    for v in validate_director_pack_gate(self.pack_data, raw_recipes=raw_copy)
                }
                self.assertIn("AI_VOICE_VIOLATION", raw_codes)

        # Case C: Markdown shot card leaking ElevenLabs / TTS
        bad_md = self.markdown_text.replace("audio=`muted`", "audio=`elevenlabs_tts`", 1)
        codes_md = {v.code for v in validate_director_pack_gate(self.pack_data, bad_md)}
        self.assertIn("AI_VOICE_VIOLATION", codes_md)

    def test_08_fail_closed_rejects_brand_canon_leaks_and_duplicate_shot_or_reel_ids(self) -> None:
        """Fail-closed probe: validator rejects brand/store/date/Kora-sister leaks, bad SHA & duplicate IDs."""
        # Case A: Brand separation leaks (GoalChain, Solana, crypto, token, wallet)
        brand_leaks = [
            "Mint on GoalChain tonight",
            "Built on Solana devnet",
            "Claim your crypto reward",
            "Unlock reader token access",
            "Connect your wallet to read",
        ]
        for leak in brand_leaks:
            with self.subTest(brand_leak=leak):
                mutated = copy.deepcopy(self.pack_data)
                mutated["shot_cards"][0]["beats"][0]["text"] = leak
                mutated["pack_sha256"] = preqc.compute_director_pack_sha256(mutated)
                codes = {v.code for v in validate_director_pack_gate(mutated)}
                self.assertIn("BRAND_SEPARATION_LEAK", codes)

        # Case B: Retail store name leak
        store_leak = copy.deepcopy(self.pack_data)
        store_leak["shot_cards"][2]["end_card_title"] = "PRE-ORDER ON AMAZON KINDLE KDP"
        store_leak["pack_sha256"] = preqc.compute_director_pack_sha256(store_leak)
        self.assertIn("STORE_NAME_LEAK", {v.code for v in validate_director_pack_gate(store_leak)})

        # Case C: Exact launch date leak (must be '2027' only)
        date_leak = copy.deepcopy(self.pack_data)
        date_leak["shot_cards"][4]["end_card_title"] = "LAUNCHING FEB 8, 2027"
        date_leak["pack_sha256"] = preqc.compute_director_pack_sha256(date_leak)
        self.assertIn("EXACT_LAUNCH_DATE", {v.code for v in validate_director_pack_gate(date_leak)})

        # Case D: Kora Vega sister/hermana drift
        for bad_kora in (
            "Kora Vega is Mileo Chen's sister inside the grid.",
            "Kora Vega es la hermana de Mileo.",
        ):
            with self.subTest(bad_kora=bad_kora):
                kora_drift = copy.deepcopy(self.pack_data)
                kora_drift["shot_cards"][2]["beats"][0]["text"] = bad_kora
                kora_drift["pack_sha256"] = preqc.compute_director_pack_sha256(kora_drift)
                self.assertIn("KORA_SISTER_DRIFT", {v.code for v in validate_director_pack_gate(kora_drift)})

        # Case E: Duplicate shot_id across two reel cards
        dup_shot = copy.deepcopy(self.pack_data)
        dup_shot["shot_cards"][5]["lineage"]["shot_id"] = dup_shot["shot_cards"][0]["lineage"]["shot_id"]
        dup_shot["shot_cards"][5]["lineage"]["chain"] = (
            f"{dup_shot['shot_cards'][5]['lineage']['chapter_id']} -> "
            f"{dup_shot['shot_cards'][5]['lineage']['scene_id']} -> "
            f"{dup_shot['shot_cards'][0]['lineage']['shot_id']}"
        )
        dup_shot["pack_sha256"] = preqc.compute_director_pack_sha256(dup_shot)
        self.assertIn("DUPLICATE_SHOT_ID", {v.code for v in validate_director_pack_gate(dup_shot)})

        # Case F: Duplicate reel_id across two reel cards
        dup_reel = copy.deepcopy(self.pack_data)
        dup_reel["shot_cards"][1]["reel_id"] = dup_reel["shot_cards"][0]["reel_id"]
        dup_reel["pack_sha256"] = preqc.compute_director_pack_sha256(dup_reel)
        self.assertIn("DUPLICATE_REEL_ID", {v.code for v in validate_director_pack_gate(dup_reel)})

        # Case G: Tampered / invalid SHA-256 digest
        tampered_sha = copy.deepcopy(self.pack_data)
        tampered_sha["shot_cards"][0]["hook_title"] = "TAMPERED TITLE"
        self.assertIn("PACK_SHA256_MISMATCH", {v.code for v in validate_director_pack_gate(tampered_sha)})

        bad_card_sha = copy.deepcopy(self.pack_data)
        bad_card_sha["shot_cards"][0]["card_sha256"] = "not-a-valid-sha256"
        bad_card_sha["pack_sha256"] = preqc.compute_director_pack_sha256(bad_card_sha)
        self.assertIn("INVALID_CARD_SHA256", {v.code for v in validate_director_pack_gate(bad_card_sha)})




class TestPeerReviewHardeningEdgeCases(unittest.TestCase):
    """Cross-account peer-review regression tests (tnw reviewing goalworld da351103)."""

    def test_01_fold_canon_confusables_and_genuine_disclosure(self) -> None:
        # Cyrillic homoglyphs + zero-width joiners fold to canonical ASCII for detection
        folded = preqc.fold_canon_confusables("M​аde wіth АI")
        self.assertIn("Made with AI", folded)
        self.assertTrue(preqc.has_genuine_made_with_ai_disclosure("Made with AI — Fractured Code"))
        self.assertFalse(preqc.has_genuine_made_with_ai_disclosure("No AI used here"))
        self.assertFalse(preqc.has_genuine_made_with_ai_disclosure(""))

    def test_02_strict_json_rejects_non_finite_numbers(self) -> None:
        for bad_json in ('{"score": NaN}', '{"score": Infinity}', '{"score": -Infinity}'):
            with self.subTest(bad_json=bad_json):
                with self.assertRaises(ValueError):
                    canon_lint._loads_strict_json(bad_json)
                with self.assertRaises(ValueError):
                    preqc._parse_json_strict(bad_json, "probe.json")

    def test_03_find_non_finite_paths_detects_nested_nan_and_inf(self) -> None:
        payload = {"ok": 1.0, "nested": [{"x": float("nan")}, {"y": float("inf")}]}
        paths = preqc._find_non_finite_paths(payload)
        self.assertEqual(len(paths), 2)
        self.assertTrue(any("nested[0].x" in p for p in paths))
        self.assertTrue(any("nested[1].y" in p for p in paths))
        self.assertEqual([], preqc._find_non_finite_paths({"ok": 42, "items": [1.5, 2.0]}))

    def test_04_canonical_id_key_collapses_zwsp_and_case_evasion(self) -> None:
        k1 = preqc._canonical_id_key("FC-S01-SH01")
        k2 = preqc._canonical_id_key(" fc-s01​-sh01 ")
        self.assertEqual(k1, k2)

    def test_05_validate_relative_asset_ref_blocks_traversal_and_symlinks(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory(prefix="preqc_rel_ref_") as tmp:
            root = Path(tmp)
            safe_dir = root / "renders"
            safe_dir.mkdir()
            good_file = safe_dir / "shot.mp4"
            good_file.write_bytes(b"ok")
            outside = Path(tmp).parent / "outside_probe_nonexistent.mp4"
            sym = safe_dir / "evil_link.mp4"
            sym.symlink_to(outside)

            ok, resolved, reason = preqc._validate_relative_asset_ref(root, "renders/shot.mp4", label="asset")
            self.assertTrue(ok)
            self.assertEqual(resolved, good_file.resolve())
            self.assertIsNone(reason)

            for bad_ref in ("../etc/passwd", "/etc/passwd", "file:///etc/passwd", "renders/evil_link.mp4", ""):
                with self.subTest(bad_ref=bad_ref):
                    ok_b, _, reason_b = preqc._validate_relative_asset_ref(root, bad_ref, label="asset")
                    self.assertFalse(ok_b)
                    self.assertIsNotNone(reason_b)


if __name__ == "__main__":
    unittest.main()
