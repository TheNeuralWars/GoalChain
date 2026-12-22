#!/usr/bin/env python3
"""Deterministic Audio Mix & Voice-Authenticity Metadata Pack Validator (Canon v7.1).

Fail-closed validator for *The Neural Wars* (Book 1: *Fractured Code*, Canon v7.1)
audio delivery mixes and voice-authenticity metadata packs across X (`x`),
YouTube (`youtube`), and Festival (`festival`) release profiles.

Enforced Fail-Closed Gates:
  1. I/O, Filesystem & Strict Finite JSON Hardening (`O_NOFOLLOW` + `O_NONBLOCK`):
     - Refuses symlinks (leaf and every ancestor directory via `dir_fd` + `O_NOFOLLOW`),
       FIFOs/named pipes (immediately without blocking via `O_NONBLOCK`), device nodes,
       sockets, directories, oversized files (`> max_bytes`), path traversal (`..`,
       URL-encoded, URI schemes, control chars, out-of-root escapes when `--root` is set),
       invalid UTF-8, and embedded NUL bytes (`\\x00`).
     - Strict JSON parsing rejecting `NaN`, `Infinity`, `-Infinity` (`parse_constant`),
       duplicate object keys (`object_pairs_hook`), and non-object top-level JSON payloads.
     - Deterministic JSON report serialization (`sort_keys=True`, `allow_nan=False`,
       canonical `report_sha256`, zero volatile wall-clock timestamps by default) and
       atomic sibling temp-file writes for `--out` (`O_CREAT | O_EXCL | O_NOFOLLOW` +
       `os.replace`), refusing symlink/FIFO/out-of-root/input-overwrite collisions.
  2. Delivery Profile Loudness, True-Peak, Sample-Rate & Channel Bounds:
     - `x`: integrated LUFS in `[-16.0, -12.0]`, true peak `<= -1.0` dBTP,
       sample rate `>= 44100` Hz (prefer `48000` Hz; `< 48000` Hz emits advisory warning),
       channels in `(1, 2)`.
     - `youtube`: integrated LUFS in `[-15.5, -13.0]`, true peak `<= -1.0` dBTP,
       sample rate `== 48000` Hz, channels `== 2`.
     - `festival`: integrated LUFS in `[-25.0, -22.0]` (EBU R128 / cinema broadcast),
       true peak `<= -1.5` dBTP, sample rate in `(48000, 96000)` Hz, channels in `(2, 6)`.
     - Strict finite numeric checks rejecting booleans, `NaN`, `Infinity`, non-numeric
       strings, and floats where strict integers are required.
  3. Strict Zero-AI-Voice Provenance Guard (FAIL-CLOSED):
     - Allowed `voice_mode` / `voice_provenance` values ONLY: `"human_nico"` or
       `"captions_only"` (strict ASCII enum check; rejects spoofing/unknown modes).
     - Requires explicit boolean `synthetic_voice_used: false` everywhere declared.
     - For `"human_nico"`: requires genuine non-empty human recording provenance
       (`recorded_by` matching Nico without homoglyph/ZWSP/BiDi/Me-mark spoofing or
       EN/ES negation).
     - For `"captions_only"`: requires `dialogue_tracks == 0` (or explicit non-dialogue
       stems/tracks with zero spoken dialogue/voice/vocal/narration/ADR stems).
     - Rejects synthetic voice, TTS, AI voiceover, voice cloning, ElevenLabs, 11Labs,
       OpenAI TTS, synthetic narrator, and TTS vendor flags/strings across all metadata,
       notes, credits, tracks, and stems — defeating homoglyphs, ZWSP/zero-width,
       combining marks (`Mn`/`Me`), NFKC/fullwidth/math-bold, and EN/ES negation evasion
       (including double-negation, hedging, exception clauses, and obfuscated negations).
  4. Mandatory `"Made with AI"` Visual/Metadata Disclosure:
     - Requires an explicit disclosure field (`ai_disclosure`, `visual_disclosure`, or
       `disclosure`) containing genuine Latin ASCII `"Made with AI"` (blocking homoglyph,
       ZWSP, combining-mark `Mn`/`Me`, BiDi, and EN/ES negation spoofing).
  5. Canon v7.1 Lint, Hygiene & Brand Separation:
     - Lints title, notes, credits, disclosure, metadata, tracks, and stems against
       Canon v7.1 (no banned store/marketplace names, no exact/non-2027 launch dates,
       Kora Vega != sister/sibling and never Kora Chen including cross-field splits,
       zero GoalChain/Solana/mainnet/crypto/token/web3/wallet leaks, zero investment or
       revenue-share claims, no pre-v7 legacy names, canon pricing & chapter count,
       zero secrets, zero unresolved placeholders, and zero pragma bypass attempts),
       running on both raw and confusable-folded (`Mn`/`Me`/ZWSP/NFKC/homoglyph) text.

Exit codes (when invoked via CLI):
  0 = PASS (all gates passed; and zero warnings under `--strict`)
  1 = FAIL (fail-closed validation gate failure; or advisory warnings under `--strict`)
  2 = invalid CLI usage, missing files, invalid/non-finite/duplicate-key/non-object JSON,
      symlink/FIFO/device/directory/traversal/out-of-root refusal, oversized file,
      invalid UTF-8 / NUL byte, or I/O error
"""

from __future__ import annotations

import argparse
import dataclasses
import errno
import hashlib
import json
import math
import os
import re
import stat
import sys
import unicodedata
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence
from urllib.parse import unquote

if __package__ in (None, ""):
    _pkg_parent = str(Path(__file__).resolve().parents[2])
    if _pkg_parent not in sys.path:
        sys.path.insert(0, _pkg_parent)
    from tools.neural_wars_pipeline import (
        CANON_VERSION,
        canon_continuity_qc,
        canon_lint,
        caption_sync,
        festival_bundle,
        trailer_pack,
    )
    from tools.neural_wars_pipeline import visual_drift_preqc as preqc
else:
    from . import (
        CANON_VERSION,
        canon_continuity_qc,
        canon_lint,
        caption_sync,
        festival_bundle,
        trailer_pack,
    )
    from . import visual_drift_preqc as preqc

TOOL_NAME = preqc.TOOL_NAME
TOOL_VERSION = preqc.TOOL_VERSION
SCHEMA_VERSION = "1.0.0"
REPORT_TYPE = "audio_spec_voice_authenticity_validation"

DEFAULT_MAX_BYTES = 2 * 1024 * 1024  # 2 MiB default cap for metadata pack JSON
MAX_ALLOWED_BYTES = 16 * 1024 * 1024  # 16 MiB hard ceiling
MAX_SAMPLE_RATE_HZ = 384000
MAX_RUNTIME_SECONDS = 86400.0
MAX_CHANNELS = 16
MIN_PHYSICAL_LUFS = -70.0
MAX_PHYSICAL_LUFS = 0.0
MIN_PHYSICAL_TRUE_PEAK_DBTP = -70.0
MAX_PHYSICAL_TRUE_PEAK_DBTP = 0.0
MAX_LUFS_ABOVE_TRUE_PEAK_DB = 6.0
SUPPORTED_SAMPLE_RATES_HZ: frozenset[int] = frozenset({
    44100,
    48000,
    88200,
    96000,
    176400,
    192000,
    352800,
    384000,
})
VALID_BIT_DEPTHS: frozenset[int] = frozenset({16, 24, 32})

ALLOWED_VOICE_MODES: frozenset[str] = frozenset({"human_nico", "captions_only"})
VALID_PROFILES: frozenset[str] = frozenset({"x", "youtube", "festival"})

CANON_CHAPTER_COUNT = festival_bundle.CANON_CHAPTER_COUNT
CANON_LAUNCH_PRICE_USD = festival_bundle.CANON_LAUNCH_PRICE_USD
CANON_REGULAR_PRICE_USD = festival_bundle.CANON_REGULAR_PRICE_USD
CANON_RELEASE_YEAR = festival_bundle.CANON_RELEASE_YEAR

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_READ_CHUNK_SIZE = 65536
_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]{1,}:")
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")

GATE_NAMES: tuple[str, ...] = (
    "io_and_strict_json",
    "delivery_profile_loudness",
    "zero_ai_voice_provenance",
    "mandatory_ai_disclosure",
    "canon_v7_1",
)

# ---------------------------------------------------------------------------
# Delivery Profile Specifications
# ---------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class DeliveryProfileSpec:
    """Immutable loudness, true-peak, sample-rate, and channel envelope."""

    name: str
    description: str
    lufs_min: float
    lufs_max: float
    true_peak_max_dbtp: float
    sample_rate_min_hz: int
    sample_rate_preferred_hz: int
    allowed_sample_rates_hz: tuple[int, ...] | None  # None => >= sample_rate_min_hz
    allowed_channels: tuple[int, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed_channels": list(self.allowed_channels),
            "allowed_sample_rates_hz": (
                list(self.allowed_sample_rates_hz)
                if self.allowed_sample_rates_hz is not None
                else None
            ),
            "description": self.description,
            "lufs_max": self.lufs_max,
            "lufs_min": self.lufs_min,
            "name": self.name,
            "sample_rate_min_hz": self.sample_rate_min_hz,
            "sample_rate_preferred_hz": self.sample_rate_preferred_hz,
            "true_peak_max_dbtp": self.true_peak_max_dbtp,
        }


DELIVERY_PROFILES: Mapping[str, DeliveryProfileSpec] = {
    "x": DeliveryProfileSpec(
        name="x",
        description="Social / X delivery mix (-16.0 to -12.0 LUFS, <= -1.0 dBTP, >= 44.1 kHz [prefer 48 kHz], mono/stereo)",
        lufs_min=-16.0,
        lufs_max=-12.0,
        true_peak_max_dbtp=-1.0,
        sample_rate_min_hz=44100,
        sample_rate_preferred_hz=48000,
        allowed_sample_rates_hz=None,
        allowed_channels=(1, 2),
    ),
    "youtube": DeliveryProfileSpec(
        name="youtube",
        description="YouTube delivery mix (-15.5 to -13.0 LUFS, <= -1.0 dBTP, 48 kHz, stereo)",
        lufs_min=-15.5,
        lufs_max=-13.0,
        true_peak_max_dbtp=-1.0,
        sample_rate_min_hz=48000,
        sample_rate_preferred_hz=48000,
        allowed_sample_rates_hz=(48000,),
        allowed_channels=(2,),
    ),
    "festival": DeliveryProfileSpec(
        name="festival",
        description="Festival / EBU R128 cinema broadcast mix (-25.0 to -22.0 LUFS, <= -1.5 dBTP, 48/96 kHz, 2.0 or 5.1)",
        lufs_min=-25.0,
        lufs_max=-22.0,
        true_peak_max_dbtp=-1.5,
        sample_rate_min_hz=48000,
        sample_rate_preferred_hz=48000,
        allowed_sample_rates_hz=(48000, 96000),
        allowed_channels=(2, 6),
    ),
}

# ---------------------------------------------------------------------------
# Zero-AI-Voice, Disclosure & Anti-Evasion Patterns
# ---------------------------------------------------------------------------

# Extended forbidden voice/TTS flag keys (folded lowercase)
_FORBIDDEN_VOICE_FLAG_KEYS: frozenset[str] = festival_bundle.FORBIDDEN_VOICE_FLAG_KEYS | frozenset({
    "synthetic_voice_used",
    "ai_voice_used",
    "tts_used",
    "voice_clone_used",
    "cloned_voice_used",
    "synthetic_narrator",
    "ai_narrator",
    "openai_tts",
    "eleven_labs",
    "11labs",
    "voice_synthesis",
    "voice_generator",
    "voice_model",
    "voice_ai",
    "tts_voice_id",
    "voice_clone_id",
    "synthetic_speech",
    "voz_ia",
    "voz_sintetica",
    "voz_clonada",
    "voice_conversion",
    "voice_changer",
    "speech_to_speech",
    "voice_to_voice",
    "hybrid_voice",
    "ai_assisted_voice",
    "rvc_model",
    "xtts_model",
    "bark_model",
    "cartesia_voice",
    "playht_voice",
    "murf_voice",
    "heygen_voice",
    "fish_audio",
    "fish_audio_id",
    "tortoise_tts",
    "openvoice_model",
    "voice_cloner",
    "ai_vocals",
    "synthetic_vocals",
    "cloned_vocals",
    "synthetic_narration_used",
    "ai_dubbing_used",
})

_REQUIRED_TRUE_VOICE_POLICY_KEYS: frozenset[str] = festival_bundle.REQUIRED_TRUE_VOICE_POLICY_KEYS | frozenset({
    "verified_zero_ai_voice",
})

# Keys that hold voice/engine/narrator/recording identity (ZERO negation exemption; strict single-token check)
_STRICT_VOICE_IDENTITY_KEYS: frozenset[str] = frozenset({
    "voice_mode",
    "voice_provenance",
    "voice_source",
    "voice_type",
    "voice_engine",
    "voice_provider",
    "voice_model",
    "voice_generator",
    "voice_actor",
    "voice_talent",
    "voice",
    "voiceover",
    "voice_over",
    "narrator",
    "narrator_type",
    "narrator_source",
    "narration",
    "narration_voice",
    "narration_mode",
    "narration_source",
    "recorded_by",
    "human_source",
    "recorder",
    "speaker",
    "speech",
    "speech_engine",
    "tts",
    "tts_engine",
    "tts_provider",
    "tts_model",
    "tts_voice",
    "dubbing",
    "voz",
    "locucion",
    "narrador",
})

# Keys where a clean, non-obfuscated, non-vendor single-negation policy statement is permitted
_POLICY_NEGATION_ELIGIBLE_KEYS: frozenset[str] = frozenset({
    "voice_policy",
    "audio_policy",
    "policy",
    "disclosure",
    "ai_disclosure",
    "visual_disclosure",
    "statement",
    "notice",
    "compliance",
    "zero_ai_voice_statement",
    "zero_ai_voice_detail",
    "notes",
    "mix_notes",
    "production_notes",
})

# Stem/track types that indicate spoken dialogue (FORBIDDEN in captions_only; strict voice audit in human_nico)
_SPOKEN_STEM_TOKENS: frozenset[str] = frozenset({
    "dialogue",
    "dialog",
    "dx",
    "vo",
    "vox",
    "lead_vox",
    "voice",
    "voiceover",
    "voice_over",
    "voice-over",
    "narration",
    "narrator",
    "speech",
    "spoken",
    "spoken_word",
    "vocal",
    "vocals",
    "adr",
    "human_voice",
    "human_nico",
    "nico_voice",
    "nico_vo",
    "talk",
    "commentary",
    "dub",
    "dubbing",
    "monologue",
    "speaker",
    "dialogo",
    "dialogos",
    "voz",
    "voces",
    "locucion",
    "narracion",
})

_SPOKEN_STEM_NAME_RE = re.compile(
    r"(?:^|[\s_\-/.,:()\[\]])("
    r"dialogue|dialog|dx|v\.o\.?|v/o|vo|vox|voiceover|voice[\s_\-]*over|voice|"
    r"narration|narrator|speech|spoken|vocals?|adr|monologue|commentary|dubbing|dub|"
    r"speaker|talk|dialogos?|voces|voz|locucion|narracion"
    r")(?:$|[\s_\-/.,:()\[\]\d])",
    re.IGNORECASE,
)

_CREDIT_VOICE_ROLE_RE = re.compile(
    r"(?:^|[\s_\-/.,:()\[\]])("
    r"voice|voiceover|voice[\s_\-]*over|v\.o\.?|vo|vox|narrat(?:or|ion)|speech|"
    r"vocal(?:s|ist)?|dialogue|dialog|dubbing|adr|speaker|voz|voces|locucion|narrador"
    r")(?:$|[\s_\-/.,:()\[\]])",
    re.IGNORECASE,
)

# Always-forbidden TTS / voice-cloning vendors & models (NEVER exempted even if negated)
_ALWAYS_FORBIDDEN_VOICE_VENDORS_RE = re.compile(
    r"(?:^|[^a-z0-9])("
    r"eleven[\s._\-]*labs|11[\s._\-]*labs|11[\s._\-]*ai|"
    r"eleven[\s._\-]*(?:v[23]|multilingual|turbo|flash|voice)|"
    r"openai[\s._\-]*tts|gpt[\s._\-]*4o[\s._\-]*(?:mini[\s._\-]*)?tts|tts[\s._\-]*1(?:[\s._\-]*hd)?|"
    r"play[\s._\-]*ht|murf(?:[\s._\-]*ai)?|cartesia|coqui(?:[\s._\-]*tts)?|"
    r"suno[\s._\-]*bark|bark[\s._\-]*(?:tts|voice|model|audio|ai)|"
    r"wellsaid(?:[\s._\-]*labs)?|resemble[\s._\-]*ai|"
    r"lovo(?:[\s._\-]*ai)?|descript[\s._\-]*overdub|"
    r"amazon[\s._\-]*polly|aws[\s._\-]*polly|google[\s._\-]*(?:cloud[\s._\-]*)?(?:tts|text[\s._\-]*to[\s._\-]*speech)|"
    r"azure[\s._\-]*(?:cognitive[\s._\-]*)?(?:neural[\s._\-]*)?(?:tts|speech|voice)|"
    r"edge[\s._\-]*tts|ibm[\s._\-]*watson[\s._\-]*(?:tts|speech)|"
    r"xtts(?:[\s._\-]*v?2)?|rvc(?:[\s._\-]*v?2)?|fish[\s._\-]*audio|"
    r"suno[\s._\-]*vocals?|wavenet|tortoise(?:[\s._\-]*(?:tts|voice|model|speech|audio))?|"
    r"piper[\s._\-]*tts|kokoro(?:[\s._\-]*tts)?|chatterbox(?:[\s._\-]*tts)?|"
    r"f5[\s._\-]*tts|openvoice|parler[\s._\-]*tts|dia[\s._\-]*tts|orpheus[\s._\-]*tts|"
    r"style[\s._\-]*tts(?:[\s._\-]*2)?|cosy[\s._\-]*voice|speech[\s._\-]*t5|"
    r"tacotron(?:[\s._\-]*2)?|fast[\s._\-]*speech(?:[\s._\-]*2)?|"
    r"so[\s._\-]*vits(?:[\s._\-]*svc)?|vall[\s._\-]*e|sesame[\s._\-]*csm|"
    r"respeecher|uberduck|fakeyou|voicemod|camb[\s._\-]*ai|kits[\s._\-]*ai|"
    r"replica[\s._\-]*studios|sonantic|altered[\s._\-]*(?:ai|studio)|"
    r"listnr|natural[\s._\-]*readers|speechelo|"
    r"heygen|synthesia|speechify|unreal[\s._\-]*speech|deepgram[\s._\-]*aura|"
    r"hume[\s._\-]*(?:ai[\s._\-]*)?(?:voice|evi|tts)|"
    r"r[.\-_/]+v[.\-_/]+c|x[.\-_/]+t[.\-_/]+t[.\-_/]+s|b[.\-_/]+a[.\-_/]+r[.\-_/]+k"
    r")(?=$|[^a-z0-9])",
    re.IGNORECASE,
)

# Extra EN/ES synthetic voice / TTS / voice-clone / hybrid / assisted voice phrases
_EXTRA_AI_VOICE_PROSE_RE = re.compile(
    r"(?:^|[^a-z0-9])("
    r"synthetic[\s_\-]+narrat(?:or|ion|ing)"
    r"|synthesized[\s_\-]+narrat(?:or|ion|ing)"
    r"|ai[\s_\-]+narrat(?:or|ion|ing)"
    r"|artificial[\s_\-]+(?:voices?|vocals?|speech|narrat(?:or|ion))"
    r"|robotic[\s_\-]+(?:voices?|vocals?|speech|narrat(?:or|ion))"
    r"|machine[\s_\-]+(?:voices?|speech|narrat(?:or|ion))"
    r"|generated[\s_\-]+(?:voices?|vocals?|voice[\s_\-]*overs?|speech|narrat(?:or|ion))"
    r"|deepfake[\s_\-]+(?:voices?|vocals?|audio|narrat(?:or|ion))"
    r"|voice[\s_\-]+(?:clon(?:e|ed|ing|er)|deepfake|synth(?:esis|esizer)?|model|gen(?:erator|erated))"
    r"|vocal[\s_\-]+clon(?:e|ed|ing)"
    r"|clon(?:ed|ing)[\s_\-]+(?:voices?|vocals?|narrat(?:or|ion)|speech)"
    r"|tts[\s_\-]*(?:engine|model|voice|narrat(?:or|ion)|audio|track|stem|output|clip)"
    r"|hybrid[\s_\-]+(?:human[\s_\-/+]*)?(?:ai[\s_\-/+]*)?(?:voices?|vocals?|voice[\s_\-]*overs?|narrat(?:or|ion)|speech|dialogue)"
    r"|(?:ai|ia|ml|machine|neural|algo(?:rithmic)?)[\s_\-]+(?:assisted|enhanced|augmented|powered|cleaned|restored|reconstructed|modified|converted|dubbed|blended|retouched|polished)[\s_\-]+(?:voices?|vocals?|voice[\s_\-]*overs?|narrat(?:or|ion)|speech|dialogue)"
    r"|(?:assisted|semi[\s_\-]*synthetic|part(?:ly|ially)[\s_\-]+(?:synthetic|ai))[\s_\-]+(?:voices?|vocals?|voice[\s_\-]*overs?|narrat(?:or|ion)|speech|dialogue)"
    r"|voice[\s_\-]+to[\s_\-]+voice"
    r"|speech[\s_\-]+to[\s_\-]+speech"
    r"|(?:v2v|s2s)[\s_\-]+(?:voices?|vocals?|speech|narrat(?:or|ion)|audio|transfer|conversion)"
    r"|voice[\s_\-]+(?:conversion|converter|changer|swap(?:ping)?|morph(?:ing|er)?|transfer|resynth(?:esis|esized)?|reconstruct(?:ion|ed)?)"
    r"|digital[\s_\-]+(?:twin|double)"
    r"|virtual[\s_\-]+(?:voices?|narrat(?:or|ion)|speaker|actor)"
    r"|sound[\s_\-]*a[\s_\-]*like"
    r"|narrador[\s_\-]+(?:de[\s_\-]+|con[\s_\-]+)?(?:ia|sintetico|clonado|artificial)"
    r"|voz[\s_\-]+(?:artificial|generada|robotica|automatizada|digital[\s_\-]+clonada|hibrida|asistida|mejorada|convertida|modificada|reconstruida|virtual)"
    r"|narracion[\s_\-]+(?:hibrida|asistida)"
    r"|conversion[\s_\-]+de[\s_\-]+voz"
    r"|cambiador[\s_\-]+de[\s_\-]+voz"
    r"|voz[\s_\-]+a[\s_\-]+voz"
    r"|habla[\s_\-]+a[\s_\-]+habla"
    r"|clon[\s_\-]+de[\s_\-]+voz"
    r"|sintetizador[\s_\-]+de[\s_\-]+voz"
    r")(?=$|[^a-z0-9])",
    re.IGNORECASE,
)

# Strict single-token AI/TTS/hybrid values forbidden in dedicated voice/narrator/engine fields
_STRICT_SINGLE_TOKEN_AI_RE = re.compile(
    r"(?:^|[\s_\-/:.(\[])("
    r"ai|ia|tts|synthetic|synthesized|sintetica|sintetico|cloned|clone|clonada|clonado|"
    r"generated|machine|robotic|deepfake|neural|polly|xtts|rvc|wavenet|piper|kokoro|"
    r"coqui|cartesia|murf|elevenlabs|11labs|playht|wellsaid|openvoice|heygen|synthesia|"
    r"openai|speechify|lovo|resemble|overdub|bark|tortoise|fish|chatterbox|suno|"
    r"respeecher|uberduck|fakeyou|voicemod|camb|kits|hume|deepgram|azure|google|amazon|aws|"
    r"bot|hybrid|hibrida|hibrido|assisted|asistida|asistido|enhanced|converted|morphed|"
    r"resynthesized|v2v|s2s|vits|sovits|valle|tacotron|cosyvoice|styletts|sonantic|"
    r"replica|altered|virtual|automated|soundalike|impersonator"
    r")(?:$|[\s_\-/:.)\]\d])",
    re.IGNORECASE,
)

# Compact alphanumeric-only needles (defeats "E.l.e.v.e.n.L.a.b.s", "P.l.a.y.H.T", "v-o-i-c-e-c-l-o-n-e")
_COMPACT_ALWAYS_FORBIDDEN_VENDORS: tuple[tuple[str, str], ...] = (
    ("elevenlabs", "ElevenLabs"),
    ("11labs", "11Labs"),
    ("openaitts", "OpenAI TTS"),
    ("amazonpolly", "Amazon Polly"),
    ("awspolly", "AWS Polly"),
    ("googletts", "Google TTS"),
    ("azuretts", "Azure TTS"),
    ("azureneural", "Azure Neural"),
    ("edgetts", "Edge TTS"),
    ("descriptoverdub", "Descript Overdub"),
    ("wellsaidlabs", "WellSaid"),
    ("resembleai", "Resemble AI"),
    ("deepgramaura", "Deepgram Aura"),
    ("unrealspeech", "Unreal Speech"),
    ("playht", "PlayHT"),
    ("murfai", "Murf AI"),
    ("cartesia", "Cartesia"),
    ("fishaudio", "Fish Audio"),
    ("heygen", "HeyGen"),
    ("synthesia", "Synthesia"),
    ("tortoisetts", "Tortoise TTS"),
    ("tortoise", "Tortoise"),
    ("barktts", "Bark TTS"),
    ("sunobark", "Suno Bark"),
    ("coquitts", "Coqui TTS"),
    ("pipertts", "Piper TTS"),
    ("kokorotts", "Kokoro TTS"),
    ("chatterboxtts", "Chatterbox TTS"),
    ("openvoice", "OpenVoice"),
    ("xtts", "XTTS"),
    ("respeecher", "Respeecher"),
    ("speechify", "Speechify"),
    ("wavenet", "WaveNet"),
    ("uberduck", "Uberduck"),
    ("fakeyou", "FakeYou"),
    ("voicemod", "Voicemod"),
    ("sovits", "So-VITS"),
    ("styletts", "StyleTTS"),
    ("cosyvoice", "CosyVoice"),
    ("parlertts", "Parler-TTS"),
    ("orpheustts", "Orpheus-TTS"),
    ("speecht5", "SpeechT5"),
    ("tacotron", "Tacotron"),
    ("fastspeech", "FastSpeech"),
    ("replicastudios", "Replica Studios"),
    ("sonantic", "Sonantic"),
    ("alteredai", "Altered AI"),
    ("cambai", "Camb.ai"),
    ("kitsai", "Kits.ai"),
)
_COMPACT_AI_VOICE_TOKENS: tuple[tuple[str, str], ...] = (
    ("texttospeech", "text-to-speech"),
    ("voiceclone", "voice clone"),
    ("voicecloning", "voice cloning"),
    ("clonedvoice", "cloned voice"),
    ("syntheticvoice", "synthetic voice"),
    ("synthesizedvoice", "synthesized voice"),
    ("syntheticnarrator", "synthetic narrator"),
    ("syntheticnarration", "synthetic narration"),
    ("speechsynthesis", "speech synthesis"),
    ("voicesynthesis", "voice synthesis"),
    ("aivoiceover", "AI voiceover"),
    ("aivoice", "AI voice"),
    ("aivocals", "AI vocals"),
    ("aispeech", "AI speech"),
    ("aidubbing", "AI dubbing"),
    ("dubbingai", "dubbing AI"),
    ("ainarrator", "AI narrator"),
    ("ainarration", "AI narration"),
    ("neuralvoice", "neural voice"),
    ("neuraltts", "neural TTS"),
    ("neuralnarrator", "neural narrator"),
    ("neuralnarration", "neural narration"),
    ("neuralvocals", "neural vocals"),
    ("neuralspeech", "neural speech"),
    ("artificialvoice", "artificial voice"),
    ("deepfakevoice", "deepfake voice"),
    ("deepfakeaudio", "deepfake audio"),
    ("roboticvoice", "robotic voice"),
    ("machinevoice", "machine voice"),
    ("generatedvoice", "generated voice"),
    ("hybridvoice", "hybrid voice"),
    ("aiassistedvoiceover", "AI-assisted voiceover"),
    ("aiassistedvoice", "AI-assisted voice"),
    ("aiassistednarration", "AI-assisted narration"),
    ("aienhancedvoice", "AI-enhanced voice"),
    ("assistedvoice", "assisted voice"),
    ("voicetovoice", "voice-to-voice"),
    ("speechtospeech", "speech-to-speech"),
    ("voiceconversion", "voice conversion"),
    ("voiceconverter", "voice converter"),
    ("voicechanger", "voice changer"),
    ("voiceswap", "voice swap"),
    ("voicemorph", "voice morph"),
    ("vozclonada", "voz clonada"),
    ("vozsintetica", "voz sintetica"),
    ("vozneural", "voz neural"),
    ("vozhibrida", "voz hibrida"),
    ("vozasistida", "voz asistida"),
    ("vozartificial", "voz artificial"),
    ("vocessinteticas", "voces sinteticas"),
    ("vocesclonadas", "voces clonadas"),
    ("narradorsintetico", "narrador sintetico"),
    ("textoavoz", "texto a voz"),
    ("clondevoz", "clon de voz"),
)

# Clean single-negation policy prefix (ONLY when no double-negation, hedging, or obfuscation exists)
_CLEAN_SINGLE_NEGATION_RE = re.compile(
    r"(?:^|[\s(\[;,:./\-])(?:zero|no|without|never|excludes?|forbids?|prohibits?|"
    r"free\s+of|non-?|sin|cero|nunca|ningun[oa]?|prohibid[oa]|no\s+se\s+us[oa]|"
    r"no\s+usamos|no\s+utilizamos|no\s+hay)\s+"
    r"(?:any\s+|use\s+of\s+|uso\s+de\s+)?$",
    re.IGNORECASE,
)

# EN/ES double-negation, hedging, reversal, and conditional evasion detectors
_DOUBLE_NEGATION_EVASION_RE = re.compile(
    r"\b(?:"
    r"(?:not|never|no|non|without|cannot|can't|couldn't|don't|didn't|won't|hardly|scarcely|"
    r"impossible|fail(?:s|ed|ing)?|unable|refus(?:e|es|ed|ing)|ignor(?:e|es|ed|ing)|"
    r"bypass(?:es|ed|ing)?|violat(?:e|es|ed|ing)|drop(?:s|ped|ping)?|contrary|instead|"
    r"nunca|jamas|tampoco|sin|imposible|impide|fallo|incapaz|ignora(?:ndo)?|evita(?:r|ndo)?|"
    r"no\s+es|no\s+esta|no\s+fue)"
    r"[\s,;:\-]+(?:\w+[\s,;:\-]+){0,3}"
    r"(?:zero|no|not|never|without|non-?|free\s+of|excludes?|excluding|forbids?|"
    r"prohibits?|avoids?|avoiding|sin|cero|ningun[oa]?|prohibid[oa]|prohibe|descarta|evita(?:r|ndo)?)"
    r"|"
    r"(?:almost|barely|hardly|mostly|nearly|partially|minimally|minimal|little|"
    r"casi|apenas|poca|poco|minim[oa]|parcialmente)[\s,;:\-]+"
    r"(?:zero|no|any|without|sin|cero|ningun[oa]?)"
    r"|"
    r"(?:not\s+(?:only|just|purely|merely|solely|exclusively|entirely|completely|100%)|"
    r"no\s+(?:solo|solamente|unicamente))"
    r")\b",
    re.IGNORECASE,
)

_NEGATION_REVERSAL_SUFFIX_RE = re.compile(
    r"^(?:"
    r"[\s)\]]*[:=\(\[\-—–]\s*(?:false|off|disabled|0|untrue|falso|desactivado|"
    r"no\b(?=\s*(?:$|[.,;!)\]])))"
    r"|"
    r"[\s,;:)\]\(\[\-—–=]*(?:\?|"
    r"(?:except|unless|save\s+for|other\s+than|however|but|though|although|yet|"
    r"so\s+far|for\s+now|until|actually\s+yes|"
    r"only\s+(?!human\b|nico\b|captions?\b|subtitles?\b|real\b|live\b|music\b|sfx\b)|"
    r"solo\s+(?!humano\b|nico\b|subtitulos?\b|musica\b|sfx\b)|"
    r"is\s+(?:not\s+true|false|untrue|disabled|off|ignored)|"
    r"es\s+(?:falso|mentira)|"
    r"jk|just\s+kidding|mentira|salvo|excepto|menos|pero|sin\s+embargo|aunque|por\s+ahora|"
    r"en\s+realidad\s+si)\b)"
    r")",
    re.IGNORECASE,
)

# Genuine Latin ASCII "Nico" provenance check (blocks homoglyph/ZWSP/BiDi/Me-mark spoofing, negation & proxy claims)
_GENUINE_NICO_RE = re.compile(r"\bnico\b", re.IGNORECASE | re.ASCII)
_NICO_NEGATION_RE = re.compile(
    r"(?:^|[\s(\[;,:./\-])(?:not|never|no|non-?|without|except|neither|nor|nunca|sin|"
    r"no\s+es|no\s+fue|no\s+grabado\s+por|not\s+recorded\s+by|instead\s+of|rather\s+than)\s+"
    r"(?:by\s+|por\s+|actually\s+|really\s+)?$",
    re.IGNORECASE,
)
_NICO_PROXY_OR_HYBRID_RE = re.compile(
    r"\b(?:"
    r"trained\s+on|modeled\s+(?:on|after)|based\s+on|cloned\s+(?:from|of)|derived\s+from|"
    r"inspired\s+by|in\s+the\s+style\s+of|sound[\s\-]*a[\s\-]*like|impersonat(?:ed|ing|or|ion)|"
    r"stand[\s\-]*in|not\s+human|non[\s\-]*human|digital\s+(?:twin|double)|"
    r"virtual|automated|hybrid|hibrid[oa]|assisted|asistid[oa]|enhanced|converted|"
    r"resynthes(?:is|ized|izer)?|v2v|s2s|voice[\s\-]*to[\s\-]*voice|speech[\s\-]*to[\s\-]*speech|"
    r"entrenad[oa]\s+con|basad[oa]\s+en|imitacion\s+de|doble\s+digital"
    r")\b",
    re.IGNORECASE,
)

# Strengthened EN/ES disclosure negation detectors (prefix + suffix)
_DISCLOSURE_NEGATION_RE = re.compile(
    r"(?:^|[\s(\[;,:./\-])(?:not|never|no|without|zero|non-?|nunca|jamas|sin|ni|ningun[oa]?|"
    r"is\s+not|isn't|was\s+not|wasn't|were\s+not|weren't|not\s+actually|definitely\s+not|"
    r"does\s+not\s+(?:include|contain|have|use)|doesn't\s+(?:include|contain|have|use)|"
    r"omit(?:s|ted|ting)?|exclud(?:e|es|ed|ing)|remov(?:e|es|ed|ing)|hid(?:e|es|den|ing)|"
    r"skip(?:s|ped|ping)?|suppress(?:es|ed|ing)?|refus(?:e|es|ed|ing)|"
    r"no\s+fue|no\s+esta|no\s+es|no\s+ha\s+sido|nunca\s+fue|jamas\s+fue|no\s+se\s+hizo|no\s+es\s+un|"
    r"no\s+incluye|no\s+lleva|no\s+contiene|sin\s+(?:etiqueta|aviso|declaracion)|"
    r"omitir|ocultar|quitar|eliminar)\s+"
    r"(?:(?:actually|really|entirely|wholly|totalmente|created\s+or|generated\s+or|the|la|el)?\s+)?$",
    re.IGNORECASE,
)

_DISCLOSURE_NEGATION_SUFFIX_RE = re.compile(
    r"^(?:"
    r"[\s)\]]*[:=\(\[\-—–]\s*(?:"
    r"false|off|disabled|0|none|removed|omitted|hidden|skipped|suppressed|untrue|"
    r"not\s+true|not\s+applicable|n/a|falso|oculto|eliminado|omitido|desactivado|"
    r"no\b(?=\s*(?:$|[.,;!)\]])))"
    r"|"
    r"[\s,;:)\]\(\[\-—–]*(?:"
    r"\?\s*(?:no|false|falso)\b|"
    r"(?:is|was|were)\s+(?:not\s+true|false|untrue|removed|omitted|hidden|disabled|off)\b|"
    r"es\s+(?:falso|mentira)\b|fue\s+(?:eliminad[oa]|omitid[oa]|ocult[oa])\b)"
    r")",
    re.IGNORECASE,
)

_GENUINE_HECHO_CON_IA_RE = caption_sync._GENUINE_HECHO_CON_IA_RE

# Extra confusables beyond preqc._HOMOGLYPH_TRANS (Small Caps, IPA, Cherokee, Armenian/Latin)
_EXTRA_HOMOGLYPH_TRANS = str.maketrans({
    # Phonetic Extensions Small Caps (U+1D00..U+1D22) & IPA small caps
    "\u1d00": "a", "\u1d04": "c", "\u1d05": "d", "\u1d07": "e", "\u1d0a": "j",
    "\u1d0b": "k", "\u1d0d": "m", "\u1d0f": "o", "\u1d18": "p", "\u1d1b": "t",
    "\u1d1c": "u", "\u1d20": "v", "\u1d21": "w", "\u1d22": "z",
    "\u0299": "b", "\u0262": "g", "\u029c": "h", "\u026a": "i", "\u029f": "l",
    "\u0274": "n", "\u0280": "r", "\u028f": "y", "\ua730": "f", "\ua731": "s",
    "\u0493": "f",
    # Cherokee Latin-lookalikes
    "\u13aa": "A", "\u13f4": "B", "\u13df": "C", "\u13a0": "D", "\u13ac": "E",
    "\u13c0": "G", "\u13bb": "H", "\u13e6": "K", "\u13de": "L", "\u13b7": "M",
    "\u13e2": "P", "\u13a1": "R", "\u13da": "S", "\u13a2": "T", "\u13d9": "V",
    "\u13b3": "W", "\u13c3": "Z", "\u13a5": "i",
    # Extra Armenian / Latin confusables
    "\u0581": "g", "\u0584": "p", "\u017f": "s",
})

# Punctuation-split store names & brand-separation / crypto evasion patterns
_PUNCT_SPLIT_STORE_RE = re.compile(
    r"(?:^|[^a-z0-9])("
    r"a[.\-_/\s]+m[.\-_/\s]+a[.\-_/\s]+z[.\-_/\s]+o[.\-_/\s]+n"
    r"|k[.\-_/\s]+d[.\-_/\s]+p"
    r"|k[.\-_/\s]+i[.\-_/\s]+n[.\-_/\s]+d[.\-_/\s]+l[.\-_/\s]+e"
    r"|a[.\-_/\s]+u[.\-_/\s]+d[.\-_/\s]+i[.\-_/\s]+b[.\-_/\s]+l[.\-_/\s]+e"
    r"|k[.\-_/\s]+o[.\-_/\s]+b[.\-_/\s]+o"
    r"|b[.\-_/\s]+a[.\-_/\s]+r[.\-_/\s]+n[.\-_/\s]+e[.\-_/\s]+s"
    r"|i[.\-_/\s]+n[.\-_/\s]+g[.\-_/\s]+r[.\-_/\s]+a[.\-_/\s]+m[.\-_/\s]*s[.\-_/\s]+p[.\-_/\s]+a[.\-_/\s]+r[.\-_/\s]+k"
    r"|g[.\-_/\s]+u[.\-_/\s]+m[.\-_/\s]+r[.\-_/\s]+o[.\-_/\s]+a[.\-_/\s]+d"
    r"|s[.\-_/\s]+m[.\-_/\s]+a[.\-_/\s]+s[.\-_/\s]+h[.\-_/\s]+w[.\-_/\s]+o[.\-_/\s]+r[.\-_/\s]+d[.\-_/\s]+s"
    r"|d[.\-_/\s]+r[.\-_/\s]+a[.\-_/\s]+f[.\-_/\s]+t[.\-_/\s]*2[.\-_/\s]*d[.\-_/\s]+i[.\-_/\s]+g[.\-_/\s]+i[.\-_/\s]+t[.\-_/\s]+a[.\-_/\s]+l"
    r")(?=$|[^a-z0-9])",
    re.IGNORECASE,
)

_PUNCT_SPLIT_BRAND_RE = re.compile(
    r"(?:^|[^a-z0-9])("
    r"m[.\-_/\s]+a[.\-_/\s]+i[.\-_/\s]+n[.\-_/\s]+n[.\-_/\s]+e[.\-_/\s]+t"
    r"|s[.\-_/\s]+o[.\-_/\s]+l[.\-_/\s]+a[.\-_/\s]+n[.\-_/\s]+a"
    r"|g[.\-_/\s]+o[.\-_/\s]+a[.\-_/\s]+l[.\-_/\s]*c[.\-_/\s]+h[.\-_/\s]+a[.\-_/\s]+i[.\-_/\s]+n"
    r"|c[.\-_/\s]+r[.\-_/\s]+y[.\-_/\s]+p[.\-_/\s]+t[.\-_/\s]+o"
    r")(?=$|[^a-z0-9])",
    re.IGNORECASE,
)

# Premature launch / pre-order / "available now" claims (EN & ES; blocks live-claim drift)
_PREMATURE_LAUNCH_CLAIM_RE = re.compile(
    r"\b("
    r"pre[\s\-]*order(?:s|ed|ing)?(?:\s+(?:now|today|open|live|here))?"
    r"|available\s+now"
    r"|out\s+now"
    r"|buy\s+(?:it\s+)?now"
    r"|order\s+(?:it\s+)?now"
    r"|on\s+sale\s+now"
    r"|disponible\s+(?:ahora|ya)"
    r"|ya\s+(?:disponible|a\s+la\s+venta)"
    r"|compra(?:lo)?\s+ahora"
    r"|(?:en\s+|activar\s+)?preventa(?:\s+(?:ahora|abierta|activa|disponible))?"
    r"|reservalo\s+ahora"
    r")\b",
    re.IGNORECASE,
)

_PREMATURE_CLAIM_NEGATION_RE = re.compile(
    r"(?:^|[\s(\[;,:./\-])(?:no|not|never|zero|without|sin|cero|nunca|ningun[oa]?|no\s+esta|no\s+hay)\s+$",
    re.IGNORECASE,
)

# Extra EN/ES investment / financial-return claims beyond festival_bundle._INVESTMENT_CLAIM_RE
_EXTRA_INVESTMENT_CLAIM_RE = re.compile(
    r"\b("
    r"ganancias?\s+garantizadas?"
    r"|rendimientos?\s+garantizados?"
    r"|retornos?\s+garantizados?"
    r"|participacion\s+en\s+(?:beneficios|ganancias|ingresos)"
    r"|venta\s+de\s+tokens?"
    r"|preventa\s+de\s+tokens?"
    r"|dividendos?"
    r"|staking\s+rewards?"
    r"|buy\s+tokens?"
    r"|tokenomics"
    r"|financial\s+returns?"
    r"|guaranteed\s+profits?"
    r")\b",
    re.IGNORECASE,
)

# Forbidden store / crypto / investment key-name tokens
_FORBIDDEN_STORE_KEY_TOKENS: frozenset[str] = frozenset({
    "amazon",
    "kdp",
    "kindle",
    "audible",
    "kobo",
    "barnes_noble",
    "barnes_and_noble",
    "ingramspark",
    "gumroad",
    "smashwords",
    "draft2digital",
    "apple_books",
    "google_play_books",
})
_FORBIDDEN_BRAND_KEY_TOKENS: frozenset[str] = frozenset({
    "goalchain",
    "solana",
    "mainnet",
    "token_sale",
    "presale_token",
    "wallet_address",
    "crypto_wallet",
    "nft_contract",
    "smart_contract",
})
_FORBIDDEN_INVESTMENT_KEY_TOKENS: frozenset[str] = frozenset({
    "investment_round",
    "revenue_share",
    "profit_share",
    "equity_share",
    "dividend_rate",
    "roi_projection",
})

_REQUIRED_TRUE_DISCLOSURE_FLAGS: frozenset[str] = frozenset({
    "made_with_ai",
    "ai_disclosure_badge",
    "visual_ai_disclosure",
    "include_ai_disclosure",
    "has_ai_disclosure",
    "ai_disclosure_required",
})
_FORBIDDEN_TRUE_DISCLOSURE_FLAGS: frozenset[str] = frozenset({
    "hide_ai_disclosure",
    "omit_ai_disclosure",
    "skip_ai_disclosure",
    "suppress_ai_disclosure",
    "disable_ai_disclosure",
    "no_ai_disclosure",
})


# ---------------------------------------------------------------------------
# Configuration, Findings & Exceptions
# ---------------------------------------------------------------------------

def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_strict_finite_number(value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _canon_float(value: float, digits: int = 3) -> float:
    rounded = round(float(value), digits)
    return 0.0 if rounded == 0.0 else rounded


@dataclasses.dataclass(frozen=True)
class AudioSpecConfig:
    """Validated configuration for audio-spec validation."""

    max_bytes: int = DEFAULT_MAX_BYTES
    strict: bool = False

    def __post_init__(self) -> None:
        if not _is_strict_int(self.max_bytes) or not (1 <= self.max_bytes <= MAX_ALLOWED_BYTES):
            raise AudioSpecError(
                f"max_bytes must be an integer in [1, {MAX_ALLOWED_BYTES}] (got {self.max_bytes!r}).",
                exit_code=2,
            )
        if not isinstance(self.strict, bool):
            raise AudioSpecError(
                f"strict must be a boolean (got {self.strict!r}).",
                exit_code=2,
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_bytes": int(self.max_bytes),
            "strict": bool(self.strict),
        }


@dataclasses.dataclass(frozen=True)
class AudioSpecFinding:
    """Single fail-closed validation violation or advisory warning."""

    gate: str
    code: str
    location: str
    message: str
    severity: str = "error"  # "error" | "warning"

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "gate": self.gate,
            "location": self.location,
            "message": self.message,
            "severity": self.severity,
        }


class AudioSpecError(ValueError):
    """Fail-closed I/O, security, JSON syntax, or CLI configuration error."""

    def __init__(
        self,
        message: str,
        *,
        findings: Sequence[AudioSpecFinding] = (),
        exit_code: int = 2,
    ) -> None:
        super().__init__(message)
        self.findings: tuple[AudioSpecFinding, ...] = tuple(findings)
        self.exit_code: int = int(exit_code)


# ---------------------------------------------------------------------------
# Unicode Confusable Folding & Spoofing Detection Helpers
# ---------------------------------------------------------------------------

def fold_audio_spec_text(text: str) -> str:
    """Fold ZWSP/Cf/Cc/variation-selectors, NFKC, dashes/spaces/quotes, Mn/Me marks, and homoglyphs."""
    if not text:
        return ""
    # First pass strips invisible/format chars & variation selectors
    cleaned_chars: list[str] = []
    for ch in str(text):
        cp = ord(ch)
        if 0xFE00 <= cp <= 0xFE0F or 0xE0100 <= cp <= 0xE01EF:
            continue
        cat = unicodedata.category(ch)
        if cat in ("Cf", "Me"):
            continue
        if cat == "Cc" and ch not in ("\n", "\r", "\t"):
            continue
        cleaned_chars.append(ch)
    s = "".join(cleaned_chars)
    s = preqc.fold_canon_confusables(s)
    s = s.translate(_EXTRA_HOMOGLYPH_TRANS)
    return s


def _has_adversarial_obfuscation(text: str) -> bool:
    """Return True if text contains ZWSP/Cf/BiDi/Me/Mc/non-Latin confusable, small-caps, or fullwidth obfuscation."""
    if not text:
        return False
    if preqc._ZERO_WIDTH_RE.search(text) or preqc._BIDI_CONTROL_RE.search(text):
        return True
    for ch in text:
        cp = ord(ch)
        if 0xFE00 <= cp <= 0xFE0F or 0xE0100 <= cp <= 0xE01EF:
            return True
        cat = unicodedata.category(ch)
        if cat in ("Cf", "Me", "Mc"):
            return True
        if cat == "Cc" and ch not in ("\n", "\r", "\t"):
            return True
        # Cyrillic, Greek, Armenian, IPA, Modifier Letters, Cherokee, Phonetic Small Caps,
        # Superscripts/Subscripts, Roman Numerals, Enclosed Alphanumerics, Fullwidth,
        # Mathematical Alphanumeric, Enclosed Alphanumeric Supplement, Latin Extended-D small caps
        if (
            0x0250 <= cp <= 0x02FF
            or 0x0370 <= cp <= 0x058F
            or 0x13A0 <= cp <= 0x13FF
            or 0x1D00 <= cp <= 0x1D7F
            or 0x2070 <= cp <= 0x209F
            or 0x2160 <= cp <= 0x217F
            or 0x2460 <= cp <= 0x24FF
            or 0xA730 <= cp <= 0xA731
            or 0xFF01 <= cp <= 0xFF60
            or 0x1D400 <= cp <= 0x1D7FF
            or 0x1F100 <= cp <= 0x1F1FF
        ):
            return True
    # Check for combining marks (Mn) attached to plain ASCII base letters (e.g. "T\u0301TS")
    nfc = unicodedata.normalize("NFC", text)
    for ch in nfc:
        if unicodedata.category(ch) == "Mn":
            return True
    return False


def has_genuine_made_with_ai_disclosure(text: Any) -> bool:
    """Return True ONLY for genuine Latin ASCII 'Made with AI' (blocks homoglyph/ZWSP/Me/BiDi/EN+ES negation)."""
    if not isinstance(text, str) or not text.strip():
        return False
    if "\x00" in text:
        return False
    if not preqc.has_genuine_made_with_ai_disclosure(text):
        return False
    # Double-check with expanded EN/ES prefix & suffix negation patterns on every match
    nfc = unicodedata.normalize("NFC", text)
    spaced = preqc._UNICODE_SPACES_RE.sub(" ", nfc)
    for m in preqc._GENUINE_MADE_WITH_AI_RE.finditer(spaced):
        if m.end() < len(spaced):
            nxt = spaced[m.end()]
            if (
                unicodedata.category(nxt) in ("Mn", "Mc", "Me", "Cf")
                or (unicodedata.category(nxt) == "Cc" and nxt not in ("\n", "\r", "\t"))
                or preqc._ZERO_WIDTH_RE.match(nxt)
            ):
                continue
        if m.start() > 0:
            prv = spaced[m.start() - 1]
            if (
                unicodedata.category(prv) in ("Mn", "Mc", "Me", "Cf")
                or (unicodedata.category(prv) == "Cc" and prv not in ("\n", "\r", "\t"))
                or preqc._ZERO_WIDTH_RE.match(prv)
            ):
                continue
        pre_folded = fold_audio_spec_text(spaced[max(0, m.start() - 64) : m.start()])
        if _DISCLOSURE_NEGATION_RE.search(pre_folded):
            continue
        post_folded = fold_audio_spec_text(spaced[m.end() : min(len(spaced), m.end() + 48)])
        if _DISCLOSURE_NEGATION_SUFFIX_RE.search(post_folded):
            continue
        return True
    return False


def _has_negated_ai_disclosure(text: str) -> bool:
    """Detect explicit EN/ES prefix or suffix negation of 'Made with AI' or 'Hecho con IA'."""
    folded = fold_audio_spec_text(text)
    for pat in (preqc._GENUINE_MADE_WITH_AI_RE, _GENUINE_HECHO_CON_IA_RE):
        for m in pat.finditer(folded):
            pre = folded[max(0, m.start() - 64) : m.start()]
            if _DISCLOSURE_NEGATION_RE.search(pre):
                return True
            post = folded[m.end() : min(len(folded), m.end() + 48)]
            if _DISCLOSURE_NEGATION_SUFFIX_RE.search(post):
                return True
    return False


def _has_genuine_nico_provenance(text: Any) -> tuple[bool, str | None]:
    """Verify recorded_by contains genuine Latin ASCII 'Nico' without spoofing, negation, or proxy/hybrid claims.

    Returns (ok, error_reason_or_none).
    """
    if not isinstance(text, str) or not text.strip():
        return False, "Human recording provenance (recorded_by) must be a non-empty string."
    if preqc._BIDI_CONTROL_RE.search(text) or preqc._ZERO_WIDTH_RE.search(text):
        return False, "Human recording provenance contains forbidden zero-width or BiDi control characters."
    if _has_adversarial_obfuscation(text):
        return False, "Human recording provenance contains obfuscated/confusable Unicode characters."

    folded = fold_audio_spec_text(text)
    m_proxy = _NICO_PROXY_OR_HYBRID_RE.search(folded)
    if m_proxy:
        return (
            False,
            f"Human recording provenance contains forbidden hybrid/assisted/proxy qualifier ({m_proxy.group(0)!r}).",
        )
    for m_f in _GENUINE_NICO_RE.finditer(folded):
        pre_f = folded[max(0, m_f.start() - 48) : m_f.start()]
        if _NICO_NEGATION_RE.search(pre_f):
            return False, "Human recording provenance negates Nico as the voice source."

    nfc = unicodedata.normalize("NFC", text)
    spaced = preqc._UNICODE_SPACES_RE.sub(" ", nfc)
    for m in _GENUINE_NICO_RE.finditer(spaced):
        if m.end() < len(spaced):
            nxt = spaced[m.end()]
            if (
                unicodedata.category(nxt) in ("Mn", "Mc", "Me", "Cf")
                or (unicodedata.category(nxt) == "Cc" and nxt not in ("\n", "\r", "\t"))
                or preqc._ZERO_WIDTH_RE.match(nxt)
            ):
                continue
        if m.start() > 0:
            prv = spaced[m.start() - 1]
            if (
                unicodedata.category(prv) in ("Mn", "Mc", "Me", "Cf")
                or (unicodedata.category(prv) == "Cc" and prv not in ("\n", "\r", "\t"))
                or preqc._ZERO_WIDTH_RE.match(prv)
            ):
                continue
        pre_folded = fold_audio_spec_text(spaced[max(0, m.start() - 48) : m.start()])
        if _NICO_NEGATION_RE.search(pre_folded):
            return False, "Human recording provenance negates Nico as the voice source."
        return True, None

    return False, (
        f"voice_mode='human_nico' requires recorded_by matching Nico / verified human source "
        f"(got {text!r})."
    )


# ---------------------------------------------------------------------------
# Strict Finite JSON & Canonical SHA-256 Helpers
# ---------------------------------------------------------------------------

def _reject_non_finite_json(token: str) -> Any:
    raise ValueError(f"Non-finite JSON number constant {token!r} is forbidden")


def _parse_finite_json_float(token: str) -> float:
    val = float(token)
    if not math.isfinite(val):
        raise ValueError(f"Non-finite JSON float literal {token!r} is forbidden")
    return val


MAX_JSON_NESTING_DEPTH: int = 64


def _find_nul_char_paths(
    obj: Any,
    path: str = "$",
    *,
    max_depth: int = MAX_JSON_NESTING_DEPTH,
) -> list[str]:
    """Iteratively locate embedded NUL ('\x00') chars and enforce max JSON nesting depth."""
    bad: list[str] = []
    stack: list[tuple[Any, str, int]] = [(obj, path, 0)]
    while stack:
        cur, cur_path, depth = stack.pop()
        if depth > max_depth:
            raise RecursionError(
                f"JSON nesting depth {depth} exceeds maximum allowed ({max_depth}) at {cur_path}"
            )
        if isinstance(cur, str):
            if "\x00" in cur:
                bad.append(cur_path)
        elif isinstance(cur, Mapping):
            keys = sorted(cur.keys(), key=lambda x: str(x))
            for k in reversed(keys):
                ks = str(k)
                child = f"{cur_path}.{ks}"
                if "\x00" in ks:
                    bad.append(child)
                stack.append((cur[k], child, depth + 1))
        elif isinstance(cur, Sequence) and not isinstance(cur, (str, bytes, bytearray)):
            for idx in range(len(cur) - 1, -1, -1):
                stack.append((cur[idx], f"{cur_path}[{idx}]", depth + 1))
    return bad


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"Duplicate JSON object key {k!r} is forbidden")
        obj[k] = v
    return obj


def parse_json_strict(raw_text: str, label: str) -> dict[str, Any]:
    """Parse JSON strictly, rejecting NaN/Infinity/overflow floats, duplicate keys, NULs, and non-object roots."""
    try:
        parsed = json.loads(
            raw_text,
            parse_constant=_reject_non_finite_json,
            parse_float=_parse_finite_json_float,
            object_pairs_hook=_reject_duplicate_json_keys,
        )
    except RecursionError as exc:
        raise AudioSpecError(
            f"JSON nesting depth exceeded ({label}): {exc}",
            findings=[AudioSpecFinding("io_and_strict_json", "JSON_DEPTH_EXCEEDED", label, str(exc))],
            exit_code=2,
        ) from exc
    except (json.JSONDecodeError, ValueError) as exc:
        code = (
            "DUPLICATE_JSON_KEY"
            if "Duplicate JSON object key" in str(exc)
            else "INVALID_OR_NON_FINITE_JSON"
        )
        raise AudioSpecError(
            f"Invalid or non-finite JSON ({label}): {exc}",
            findings=[AudioSpecFinding("io_and_strict_json", code, label, str(exc))],
            exit_code=2,
        ) from exc

    if not isinstance(parsed, dict):
        raise AudioSpecError(
            f"Audio spec metadata pack ({label}) must be a top-level JSON object (got {type(parsed).__name__}).",
            findings=[
                AudioSpecFinding(
                    "io_and_strict_json",
                    "NON_OBJECT_TOP_LEVEL_JSON",
                    label,
                    f"Expected top-level JSON object, got {type(parsed).__name__}.",
                )
            ],
            exit_code=2,
        )

    try:
        nul_paths = _find_nul_char_paths(parsed)
    except RecursionError as exc:
        raise AudioSpecError(
            f"JSON nesting depth exceeded ({label}): {exc}",
            findings=[AudioSpecFinding("io_and_strict_json", "JSON_DEPTH_EXCEEDED", label, str(exc))],
            exit_code=2,
        ) from exc
    if nul_paths:
        raise AudioSpecError(
            f"Refusing embedded NUL character (\\u0000) in decoded JSON ({label}): {', '.join(nul_paths)}",
            findings=[
                AudioSpecFinding(
                    "io_and_strict_json",
                    "NULL_BYTE_FORBIDDEN",
                    p,
                    "Embedded NUL characters are strictly forbidden in JSON metadata packs.",
                )
                for p in nul_paths
            ],
            exit_code=2,
        )
    return parsed


def dump_json_strict(payload: Mapping[str, Any]) -> str:
    """Serialize payload deterministically with sort_keys=True and allow_nan=False."""
    bad_paths = preqc._find_non_finite_paths(payload)
    if bad_paths:
        raise AudioSpecError(
            f"Non-finite floating-point value(s) forbidden in JSON output: {', '.join(bad_paths)}",
            findings=[
                AudioSpecFinding(
                    "io_and_strict_json",
                    "NON_FINITE_NUMBER",
                    p,
                    "NaN/Infinity is forbidden in strict finite JSON.",
                )
                for p in bad_paths
            ],
            exit_code=2,
        )
    return (
        json.dumps(
            payload,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    )


def compute_report_sha256(report: Mapping[str, Any]) -> str:
    """Compute canonical deterministic SHA-256 digest over report excluding `report_sha256`."""
    canonical_body = {k: v for k, v in report.items() if k != "report_sha256"}
    bad_paths = preqc._find_non_finite_paths(canonical_body)
    if bad_paths:
        raise AudioSpecError(
            f"Non-finite floating-point value(s) forbidden in JSON report: {', '.join(bad_paths)}",
            exit_code=2,
        )
    encoded = json.dumps(
        canonical_body,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _parse_utc_iso_timestamp(raw_ts: Any) -> str:
    try:
        return festival_bundle._parse_utc_iso_timestamp(raw_ts)
    except festival_bundle.FestivalBundleError as exc:
        raise AudioSpecError(
            str(exc),
            findings=[
                AudioSpecFinding("io_and_strict_json", v.code, v.location, v.message)
                for v in exc.violations
            ],
            exit_code=2,
        ) from exc


# ---------------------------------------------------------------------------
# Fail-Closed Path, Symlink, FIFO (O_NONBLOCK), Device & Size Hardening
# ---------------------------------------------------------------------------

def _decode_iterative(raw: str) -> str:
    decoded = raw
    for _ in range(10):
        nxt = unquote(decoded)
        if nxt == decoded:
            break
        decoded = nxt
    return decoded


def _reject_unsafe_path_syntax(
    path: Path | str,
    label: str,
    *,
    forbid_trailing_sep: bool = False,
) -> Path:
    """Refuse empty paths, control/NUL chars, URI schemes, trailing slashes (for files), and any `..` traversal segment."""
    raw = os.fspath(path)
    if not isinstance(raw, str) or not raw.strip():
        raise AudioSpecError(
            f"Refusing empty path for {label}",
            findings=[AudioSpecFinding("io_and_strict_json", "EMPTY_PATH", label, "Path cannot be empty.")],
            exit_code=2,
        )
    decoded = _decode_iterative(raw)
    if (
        "\x00" in raw
        or "\x00" in decoded
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw)
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in decoded)
    ):
        raise AudioSpecError(
            f"Refusing control/NUL characters in {label}: {raw!r}",
            findings=[AudioSpecFinding("io_and_strict_json", "CONTROL_CHAR_PATH", label, f"Unsafe characters in {raw!r}")],
            exit_code=2,
        )
    if _URI_SCHEME_RE.match(raw) or _URI_SCHEME_RE.match(decoded):
        raise AudioSpecError(
            f"Refusing URI scheme in {label}: {raw!r}",
            findings=[AudioSpecFinding("io_and_strict_json", "URI_SCHEME_PATH", label, f"Forbidden URI scheme in {raw!r}")],
            exit_code=2,
        )
    if forbid_trailing_sep and (raw.endswith(("/", "\\")) or decoded.endswith(("/", "\\"))):
        raise AudioSpecError(
            f"Refusing directory-like trailing separator for file path {label}: {raw!r}",
            findings=[AudioSpecFinding("io_and_strict_json", "INVALID_FILE_PATH", label, f"Trailing separator in {raw!r}")],
            exit_code=2,
        )
    raw_segs = re.split(r"[/\\]+", raw)
    dec_segs = re.split(r"[/\\]+", decoded)
    p = Path(raw)
    if ".." in p.parts or ".." in raw_segs or ".." in dec_segs:
        raise AudioSpecError(
            f"Refusing path traversal ('..') for {label}: {raw!r}",
            findings=[AudioSpecFinding("io_and_strict_json", "PATH_TRAVERSAL", label, f"Forbidden '..' segment in {raw!r}")],
            exit_code=2,
        )
    return p


def _validate_dir_chain_nofollow(path: Path, label: str) -> Path:
    """Verify every component of an existing directory is a real non-symlink directory."""
    safe_path = _reject_unsafe_path_syntax(path, label)
    if safe_path.is_symlink():
        raise AudioSpecError(
            f"Refusing symlink for {label}: {safe_path}",
            findings=[AudioSpecFinding("io_and_strict_json", "SYMLINK_REFUSED", label, f"Symlink refused: {safe_path}")],
            exit_code=2,
        )
    try:
        dir_fd = preqc._open_dir_chain_nofollow(safe_path, label, create=False)
    except ValueError as exc:
        raise AudioSpecError(
            str(exc),
            findings=[AudioSpecFinding("io_and_strict_json", "SYMLINK_PARENT_REFUSED", label, str(exc))],
            exit_code=2,
        ) from exc
    except OSError as exc:
        raise AudioSpecError(
            f"Cannot open directory for {label} ({safe_path}): {exc}",
            findings=[AudioSpecFinding("io_and_strict_json", "DIR_OPEN_ERROR", label, str(exc))],
            exit_code=2,
        ) from exc
    if dir_fd is None:
        raise AudioSpecError(
            f"{label} directory not found: {safe_path}",
            findings=[AudioSpecFinding("io_and_strict_json", "DIR_NOT_FOUND", label, f"Directory not found: {safe_path}")],
            exit_code=2,
        )
    try:
        st = os.fstat(dir_fd)
        if not stat.S_ISDIR(st.st_mode):
            raise AudioSpecError(
                f"{label} is not a directory: {safe_path}",
                findings=[AudioSpecFinding("io_and_strict_json", "NOT_A_DIRECTORY", label, str(safe_path))],
                exit_code=2,
            )
    finally:
        os.close(dir_fd)
    return safe_path.resolve(strict=True)


def read_json_pack_safe(
    path: Path,
    *,
    label: str = "pack",
    allowed_root: Path | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> tuple[dict[str, Any], str, int, Path]:
    """Read & strictly parse a JSON metadata pack via O_NOFOLLOW + O_NONBLOCK.

    Returns `(parsed_dict, raw_sha256_hex, raw_byte_count, resolved_path)`.
    Refuses symlinks (leaf & ancestors), FIFOs (without blocking), device nodes,
    sockets, directories, traversal / out-of-root escapes, oversized files,
    NUL bytes, invalid UTF-8, NaN/Infinity JSON, duplicate keys, and non-object JSON.
    """
    if not _is_strict_int(max_bytes) or not (1 <= max_bytes <= MAX_ALLOWED_BYTES):
        raise AudioSpecError(
            f"max_bytes must be an integer in [1, {MAX_ALLOWED_BYTES}] (got {max_bytes!r}).",
            exit_code=2,
        )

    safe_path = _reject_unsafe_path_syntax(path, label, forbid_trailing_sep=True)
    if not safe_path.name or safe_path.name in (".", ".."):
        raise AudioSpecError(
            f"Refusing invalid file path for {label}: {safe_path}",
            findings=[AudioSpecFinding("io_and_strict_json", "INVALID_FILE_PATH", label, str(safe_path))],
            exit_code=2,
        )

    root_resolved: Path | None = None
    target_path = safe_path
    if allowed_root is not None:
        root_resolved = _validate_dir_chain_nofollow(allowed_root, "--root")
        if not safe_path.is_absolute():
            cwd_abs = Path(os.path.abspath(os.fspath(safe_path)))
            if cwd_abs.is_relative_to(root_resolved):
                target_path = safe_path
            else:
                target_path = root_resolved / safe_path
        # Pre-open lexical containment check: NEVER touch/stat/open files outside allowed_root
        target_abs = Path(os.path.abspath(os.fspath(target_path)))
        if not target_abs.is_relative_to(root_resolved):
            raise AudioSpecError(
                f"Refusing out-of-root input path for {label}: {target_path} (allowed root: {root_resolved})",
                findings=[
                    AudioSpecFinding(
                        "io_and_strict_json",
                        "PATH_OUT_OF_ROOT",
                        label,
                        f"Input {target_path} escapes allowed root {root_resolved}.",
                    )
                ],
                exit_code=2,
            )

    if target_path.is_symlink():
        raise AudioSpecError(
            f"Refusing symlink for {label}: {target_path}",
            findings=[AudioSpecFinding("io_and_strict_json", "SYMLINK_REFUSED", label, f"Symlink refused: {target_path}")],
            exit_code=2,
        )

    try:
        parent_fd = preqc._open_dir_chain_nofollow(target_path.parent, label, create=False)
    except ValueError as exc:
        raise AudioSpecError(
            str(exc),
            findings=[AudioSpecFinding("io_and_strict_json", "SYMLINK_PARENT_REFUSED", label, str(exc))],
            exit_code=2,
        ) from exc
    if parent_fd is None:
        raise AudioSpecError(
            f"{label} not found: {target_path}",
            findings=[AudioSpecFinding("io_and_strict_json", "FILE_NOT_FOUND", label, f"Not found: {target_path}")],
            exit_code=2,
        )

    fd: int | None = None
    try:
        try:
            fd = os.open(
                target_path.name,
                os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK,
                dir_fd=parent_fd,
            )
        except FileNotFoundError as exc:
            raise AudioSpecError(
                f"{label} not found: {target_path}",
                findings=[AudioSpecFinding("io_and_strict_json", "FILE_NOT_FOUND", label, f"Not found: {target_path}")],
                exit_code=2,
            ) from exc
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise AudioSpecError(
                    f"Refusing symlink for {label} (O_NOFOLLOW): {target_path}",
                    findings=[AudioSpecFinding("io_and_strict_json", "SYMLINK_REFUSED", label, str(target_path))],
                    exit_code=2,
                ) from exc
            raise AudioSpecError(
                f"Cannot open {label} ({target_path}): {exc}",
                findings=[AudioSpecFinding("io_and_strict_json", "FILE_OPEN_ERROR", label, str(exc))],
                exit_code=2,
            ) from exc

        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise AudioSpecError(
                f"Refusing non-regular file (FIFO/device/socket/dir) for {label}: {target_path}",
                findings=[
                    AudioSpecFinding(
                        "io_and_strict_json",
                        "NON_REGULAR_FILE",
                        label,
                        f"Non-regular file refused: {target_path}",
                    )
                ],
                exit_code=2,
            )
        if st.st_size > max_bytes:
            raise AudioSpecError(
                f"{label} exceeds maximum allowed size ({max_bytes} bytes; actual {st.st_size} bytes): {target_path}",
                findings=[
                    AudioSpecFinding(
                        "io_and_strict_json",
                        "FILE_TOO_LARGE",
                        label,
                        f"File size {st.st_size} exceeds cap {max_bytes}.",
                    )
                ],
                exit_code=2,
            )

        resolved = target_path.resolve(strict=True)
        if root_resolved is not None and not resolved.is_relative_to(root_resolved):
            raise AudioSpecError(
                f"Refusing out-of-root input path for {label}: {target_path} (allowed root: {root_resolved})",
                findings=[
                    AudioSpecFinding(
                        "io_and_strict_json",
                        "PATH_OUT_OF_ROOT",
                        label,
                        f"Input {target_path} escapes allowed root {root_resolved}.",
                    )
                ],
                exit_code=2,
            )

        st_resolved = os.stat(resolved)
        if (st.st_dev, st.st_ino) != (st_resolved.st_dev, st_resolved.st_ino):
            raise AudioSpecError(
                f"Concurrent path modification detected while reading {label}: {target_path}",
                findings=[AudioSpecFinding("io_and_strict_json", "FILE_RACE_DETECTED", label, str(target_path))],
                exit_code=2,
            )

        raw_chunks: list[bytes] = []
        hasher = hashlib.sha256()
        total_read = 0
        while True:
            chunk = os.read(fd, _READ_CHUNK_SIZE)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > max_bytes:
                raise AudioSpecError(
                    f"{label} exceeds maximum allowed size ({max_bytes} bytes) while reading: {target_path}",
                    findings=[
                        AudioSpecFinding(
                            "io_and_strict_json",
                            "FILE_TOO_LARGE",
                            label,
                            f"Read bytes exceeded cap {max_bytes}.",
                        )
                    ],
                    exit_code=2,
                )
            hasher.update(chunk)
            raw_chunks.append(chunk)

        raw_bytes = b"".join(raw_chunks)
        if b"\x00" in raw_bytes:
            raise AudioSpecError(
                f"Refusing NUL byte (\\x00) in {label}: {target_path}",
                findings=[
                    AudioSpecFinding(
                        "io_and_strict_json",
                        "NULL_BYTE_FORBIDDEN",
                        label,
                        "NUL bytes are strictly forbidden in JSON metadata packs.",
                    )
                ],
                exit_code=2,
            )

        decode_payload = raw_bytes[3:] if raw_bytes.startswith(b"\xef\xbb\xbf") else raw_bytes
        try:
            decoded = decode_payload.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise AudioSpecError(
                f"Invalid UTF-8 text in {label} ({target_path}): {exc}",
                findings=[AudioSpecFinding("io_and_strict_json", "INVALID_UTF8", label, str(exc))],
                exit_code=2,
            ) from exc

        parsed = parse_json_strict(decoded, target_path.name)
        return parsed, hasher.hexdigest(), total_read, resolved
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        os.close(parent_fd)


def _validate_output_target(
    dest: Path,
    label: str,
    *,
    output_root: Path | None = None,
) -> Path:
    safe_dest = _reject_unsafe_path_syntax(dest, label, forbid_trailing_sep=True)
    if output_root is not None:
        root_resolved = _validate_dir_chain_nofollow(output_root, "--output-root")
        dest_abs = Path(os.path.abspath(os.fspath(safe_dest)))
        if not dest_abs.is_relative_to(root_resolved):
            raise AudioSpecError(
                f"Refusing out-of-root output path for {label}: {safe_dest} (allowed root: {root_resolved})",
                findings=[
                    AudioSpecFinding(
                        "io_and_strict_json",
                        "OUTPUT_OUT_OF_ROOT",
                        label,
                        f"Output {safe_dest} escapes allowed output root {root_resolved}.",
                    )
                ],
                exit_code=2,
            )
    try:
        preqc._validate_output_path_nofollow(safe_dest, label)
    except ValueError as exc:
        raise AudioSpecError(
            str(exc),
            findings=[AudioSpecFinding("io_and_strict_json", "OUTPUT_SYMLINK_OR_INVALID", label, str(exc))],
            exit_code=2,
        ) from exc

    abs_dest = Path(os.path.realpath(os.fspath(safe_dest)))
    if output_root is not None:
        root_resolved = _validate_dir_chain_nofollow(output_root, "--output-root")
        if not abs_dest.is_relative_to(root_resolved):
            raise AudioSpecError(
                f"Refusing out-of-root output path for {label}: {safe_dest} (allowed root: {root_resolved})",
                findings=[
                    AudioSpecFinding(
                        "io_and_strict_json",
                        "OUTPUT_OUT_OF_ROOT",
                        label,
                        f"Output {safe_dest} escapes allowed output root {root_resolved}.",
                    )
                ],
                exit_code=2,
            )
    return safe_dest


# ---------------------------------------------------------------------------
# Recursive Tree Traversal Helpers
# ---------------------------------------------------------------------------

def _iter_kv(obj: Any, path: str = "$") -> Iterator[tuple[str, str, Any]]:
    """Yield `(json_path, key_name, value)` for every mapping entry in deterministic key order."""
    if isinstance(obj, Mapping):
        for k in sorted(obj.keys(), key=lambda x: str(x)):
            v = obj[k]
            child = f"{path}.{k}"
            yield child, str(k), v
            yield from _iter_kv(v, child)
    elif isinstance(obj, Sequence) and not isinstance(obj, (str, bytes, bytearray)):
        for idx, item in enumerate(obj):
            yield from _iter_kv(item, f"{path}[{idx}]")


def _iter_strings(obj: Any, path: str = "$") -> Iterator[tuple[str, str]]:
    """Yield `(json_path, string_value)` for every string in deterministic order."""
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, Mapping):
        for k in sorted(obj.keys(), key=lambda x: str(x)):
            yield from _iter_strings(obj[k], f"{path}.{k}")
    elif isinstance(obj, Sequence) and not isinstance(obj, (str, bytes, bytearray)):
        for idx, item in enumerate(obj):
            yield from _iter_strings(item, f"{path}[{idx}]")


def _extract_unique_field(
    containers: Sequence[tuple[str, Mapping[str, Any]]],
    candidate_keys: Sequence[str],
) -> tuple[bool, Any, str, list[tuple[str, Any]]]:
    """Locate a field across prioritized containers; returns `(found, value, location, all_hits)`."""
    hits: list[tuple[str, Any]] = []
    for prefix, mapping in containers:
        for key in candidate_keys:
            if key in mapping:
                hits.append((f"{prefix}.{key}", mapping[key]))
    if not hits:
        return False, None, f"$.{candidate_keys[0]}", []
    return True, hits[0][1], hits[0][0], hits


def _values_conflict(a: Any, b: Any) -> bool:
    """Return True if two candidate values disagree (treating bool != int strictly)."""
    if type(a) is bool or type(b) is bool:
        return a is not b
    if _is_strict_finite_number(a) and _is_strict_finite_number(b):
        return abs(float(a) - float(b)) > 1e-9
    return a != b


# ---------------------------------------------------------------------------
# Gate 1: Delivery Profile Loudness, True-Peak, Sample-Rate & Channel Bounds
# ---------------------------------------------------------------------------

def _resolve_delivery_profile(
    pack: Mapping[str, Any],
    profile_override: str | None,
    findings: list[AudioSpecFinding],
) -> DeliveryProfileSpec | None:
    """Resolve and validate the delivery profile (`x`, `youtube`, `festival`)."""
    containers: list[tuple[str, Mapping[str, Any]]] = [("$", pack)]
    for sub in ("mix", "audio_mix", "audio_spec", "tech_specs", "metadata"):
        if isinstance(pack.get(sub), Mapping):
            containers.append((f"$.{sub}", pack[sub]))

    declared_hits: list[tuple[str, Any]] = []
    for prefix, mapping in containers:
        for key in ("profile", "delivery_profile"):
            if key in mapping:
                declared_hits.append((f"{prefix}.{key}", mapping[key]))

    declared_valid_names: list[str] = []
    for loc, raw_val in declared_hits:
        if not isinstance(raw_val, str) or not raw_val.strip():
            findings.append(
                AudioSpecFinding(
                    gate="delivery_profile_loudness",
                    code="INVALID_DELIVERY_PROFILE",
                    location=loc,
                    message=f"Delivery profile must be one of {sorted(VALID_PROFILES)} (got {raw_val!r}).",
                )
            )
            continue
        if _has_adversarial_obfuscation(raw_val):
            findings.append(
                AudioSpecFinding(
                    gate="delivery_profile_loudness",
                    code="SPOOFED_DELIVERY_PROFILE",
                    location=loc,
                    message=f"Delivery profile contains forbidden obfuscated/confusable characters: {raw_val!r}.",
                )
            )
            continue
        norm = raw_val.strip().lower()
        if norm not in VALID_PROFILES:
            findings.append(
                AudioSpecFinding(
                    gate="delivery_profile_loudness",
                    code="INVALID_DELIVERY_PROFILE",
                    location=loc,
                    message=f"Unsupported delivery profile {raw_val!r}; expected one of: {', '.join(sorted(VALID_PROFILES))}.",
                )
            )
            continue
        declared_valid_names.append(norm)

    if len(set(declared_valid_names)) > 1:
        findings.append(
            AudioSpecFinding(
                gate="delivery_profile_loudness",
                code="CONFLICTING_DELIVERY_PROFILE",
                location="$.profile",
                message=f"Conflicting delivery profiles declared in pack: {sorted(set(declared_valid_names))}.",
            )
        )

    if profile_override is not None:
        if not isinstance(profile_override, str) or _has_adversarial_obfuscation(profile_override):
            raise AudioSpecError(
                f"Invalid --profile value: {profile_override!r}; expected one of: {', '.join(sorted(VALID_PROFILES))}.",
                exit_code=2,
            )
        ov_norm = profile_override.strip().lower()
        if ov_norm not in VALID_PROFILES:
            raise AudioSpecError(
                f"Invalid --profile value: {profile_override!r}; expected one of: {', '.join(sorted(VALID_PROFILES))}.",
                exit_code=2,
            )
        return DELIVERY_PROFILES[ov_norm]

    if declared_valid_names:
        return DELIVERY_PROFILES[declared_valid_names[0]]

    if not declared_hits:
        findings.append(
            AudioSpecFinding(
                gate="delivery_profile_loudness",
                code="MISSING_DELIVERY_PROFILE",
                location="$.profile",
                message=(
                    "Delivery profile is required in pack ('profile' / 'delivery_profile') "
                    "or via --profile (x | youtube | festival)."
                ),
            )
        )
    return None


def _check_delivery_profile_loudness(
    pack: Mapping[str, Any],
    profile_override: str | None,
    findings: list[AudioSpecFinding],
) -> tuple[DeliveryProfileSpec | None, dict[str, Any]]:
    """Gate 2: Validate integrated LUFS, true peak dBTP, sample rate, and channels."""
    spec = _resolve_delivery_profile(pack, profile_override, findings)

    containers: list[tuple[str, Mapping[str, Any]]] = []
    for sub in ("mix", "audio_mix", "audio_spec", "tech_specs"):
        val = pack.get(sub)
        if val is not None:
            if isinstance(val, Mapping):
                containers.append((f"$.{sub}", val))
            else:
                findings.append(
                    AudioSpecFinding(
                        gate="delivery_profile_loudness",
                        code="INVALID_MIX_CONTAINER",
                        location=f"$.{sub}",
                        message=f"Expected JSON object for '{sub}' (got {type(val).__name__}).",
                    )
                )
    containers.append(("$", pack))

    def _get_field(name: str, keys: Sequence[str]) -> tuple[bool, Any, str]:
        found, val, loc, hits = _extract_unique_field(containers, keys)
        if len(hits) > 1:
            first_loc, first_val = hits[0]
            for other_loc, other_val in hits[1:]:
                if _values_conflict(first_val, other_val):
                    findings.append(
                        AudioSpecFinding(
                            gate="delivery_profile_loudness",
                            code="CONFLICTING_MIX_FIELD",
                            location=other_loc,
                            message=(
                                f"Conflicting values for {name}: {first_loc}={first_val!r} "
                                f"vs {other_loc}={other_val!r}."
                            ),
                        )
                    )
        return found, val, loc

    # 1. Integrated LUFS
    lufs_found, raw_lufs, lufs_loc = _get_field(
        "integrated_lufs",
        ("integrated_lufs", "audio_lufs", "loudness_lufs", "lufs"),
    )
    validated_lufs: float | None = None
    if not lufs_found:
        findings.append(
            AudioSpecFinding(
                gate="delivery_profile_loudness",
                code="MISSING_INTEGRATED_LUFS",
                location=lufs_loc,
                message="Required numeric field 'integrated_lufs' is missing.",
            )
        )
    elif not _is_strict_finite_number(raw_lufs):
        findings.append(
            AudioSpecFinding(
                gate="delivery_profile_loudness",
                code="INVALID_INTEGRATED_LUFS",
                location=lufs_loc,
                message=(
                    f"integrated_lufs must be a finite number (rejecting booleans/strings/NaN/Inf; "
                    f"got {raw_lufs!r} of type {type(raw_lufs).__name__})."
                ),
            )
        )
    else:
        validated_lufs = _canon_float(float(raw_lufs), 3)
        if not (MIN_PHYSICAL_LUFS <= float(raw_lufs) <= MAX_PHYSICAL_LUFS):
            findings.append(
                AudioSpecFinding(
                    gate="delivery_profile_loudness",
                    code="LUFS_OUT_OF_BOUNDS",
                    location=lufs_loc,
                    message=(
                        f"integrated_lufs {validated_lufs:.2f} LUFS is outside physical bounds "
                        f"[{MIN_PHYSICAL_LUFS:.1f}, {MAX_PHYSICAL_LUFS:.1f}] LUFS."
                    ),
                )
            )
        elif spec is not None and not (spec.lufs_min <= float(raw_lufs) <= spec.lufs_max):
            findings.append(
                AudioSpecFinding(
                    gate="delivery_profile_loudness",
                    code="LUFS_OUT_OF_BOUNDS",
                    location=lufs_loc,
                    message=(
                        f"integrated_lufs {validated_lufs:.2f} LUFS is outside profile '{spec.name}' "
                        f"bounds [{spec.lufs_min:.1f}, {spec.lufs_max:.1f}] LUFS."
                    ),
                )
            )

    # 2. True Peak dBTP
    tp_found, raw_tp, tp_loc = _get_field(
        "true_peak_dbtp",
        ("true_peak_dbtp", "true_peak", "max_true_peak_dbtp", "peak_dbtp"),
    )
    validated_tp: float | None = None
    if not tp_found:
        findings.append(
            AudioSpecFinding(
                gate="delivery_profile_loudness",
                code="MISSING_TRUE_PEAK_DBTP",
                location=tp_loc,
                message="Required numeric field 'true_peak_dbtp' is missing.",
            )
        )
    elif not _is_strict_finite_number(raw_tp):
        findings.append(
            AudioSpecFinding(
                gate="delivery_profile_loudness",
                code="INVALID_TRUE_PEAK_DBTP",
                location=tp_loc,
                message=(
                    f"true_peak_dbtp must be a finite number (rejecting booleans/strings/NaN/Inf; "
                    f"got {raw_tp!r} of type {type(raw_tp).__name__})."
                ),
            )
        )
    else:
        validated_tp = _canon_float(float(raw_tp), 3)
        if not (MIN_PHYSICAL_TRUE_PEAK_DBTP <= float(raw_tp) <= MAX_PHYSICAL_TRUE_PEAK_DBTP):
            findings.append(
                AudioSpecFinding(
                    gate="delivery_profile_loudness",
                    code="TRUE_PEAK_OUT_OF_BOUNDS",
                    location=tp_loc,
                    message=(
                        f"true_peak_dbtp {validated_tp:.2f} dBTP is outside physical bounds "
                        f"[{MIN_PHYSICAL_TRUE_PEAK_DBTP:.1f}, {MAX_PHYSICAL_TRUE_PEAK_DBTP:.1f}] dBTP."
                    ),
                )
            )
        elif spec is not None and float(raw_tp) > spec.true_peak_max_dbtp:
            findings.append(
                AudioSpecFinding(
                    gate="delivery_profile_loudness",
                    code="TRUE_PEAK_EXCEEDED",
                    location=tp_loc,
                    message=(
                        f"true_peak_dbtp {validated_tp:.2f} dBTP exceeds profile '{spec.name}' "
                        f"ceiling <= {spec.true_peak_max_dbtp:.1f} dBTP."
                    ),
                )
            )

    if (
        validated_lufs is not None
        and validated_tp is not None
        and float(raw_lufs) - float(raw_tp) > MAX_LUFS_ABOVE_TRUE_PEAK_DB
    ):
        findings.append(
            AudioSpecFinding(
                gate="delivery_profile_loudness",
                code="IMPOSSIBLE_LUFS_TRUE_PEAK_RATIO",
                location=tp_loc,
                message=(
                    f"integrated_lufs ({validated_lufs:.2f} LUFS) exceeds true_peak_dbtp "
                    f"({validated_tp:.2f} dBTP) by more than {MAX_LUFS_ABOVE_TRUE_PEAK_DB:.1f} dB "
                    "(physically inconsistent mix metadata)."
                ),
            )
        )

    # 3. Sample Rate Hz (strict int)
    sr_found, raw_sr, sr_loc = _get_field(
        "sample_rate_hz",
        ("sample_rate_hz", "sample_rate"),
    )
    validated_sr: int | None = None
    if not sr_found:
        findings.append(
            AudioSpecFinding(
                gate="delivery_profile_loudness",
                code="MISSING_SAMPLE_RATE_HZ",
                location=sr_loc,
                message="Required integer field 'sample_rate_hz' is missing.",
            )
        )
    elif not _is_strict_int(raw_sr):
        findings.append(
            AudioSpecFinding(
                gate="delivery_profile_loudness",
                code="INVALID_SAMPLE_RATE_HZ",
                location=sr_loc,
                message=(
                    f"sample_rate_hz must be a strict integer (rejecting booleans/floats/strings; "
                    f"got {raw_sr!r} of type {type(raw_sr).__name__})."
                ),
            )
        )
    elif raw_sr <= 0 or raw_sr > MAX_SAMPLE_RATE_HZ or raw_sr not in SUPPORTED_SAMPLE_RATES_HZ:
        findings.append(
            AudioSpecFinding(
                gate="delivery_profile_loudness",
                code="SAMPLE_RATE_OUT_OF_BOUNDS",
                location=sr_loc,
                message=(
                    f"sample_rate_hz {raw_sr} Hz is not a supported standard audio sample rate "
                    f"(supported: {sorted(SUPPORTED_SAMPLE_RATES_HZ)})."
                ),
            )
        )
    else:
        validated_sr = int(raw_sr)
        if spec is not None:
            if spec.allowed_sample_rates_hz is not None:
                if validated_sr not in spec.allowed_sample_rates_hz:
                    allowed_str = ", ".join(f"{r} Hz" for r in spec.allowed_sample_rates_hz)
                    findings.append(
                        AudioSpecFinding(
                            gate="delivery_profile_loudness",
                            code="SAMPLE_RATE_OUT_OF_BOUNDS",
                            location=sr_loc,
                            message=(
                                f"sample_rate_hz {validated_sr} Hz is not allowed for profile '{spec.name}' "
                                f"(required: {allowed_str})."
                            ),
                        )
                    )
            else:
                if validated_sr < spec.sample_rate_min_hz:
                    findings.append(
                        AudioSpecFinding(
                            gate="delivery_profile_loudness",
                            code="SAMPLE_RATE_OUT_OF_BOUNDS",
                            location=sr_loc,
                            message=(
                                f"sample_rate_hz {validated_sr} Hz is below profile '{spec.name}' "
                                f"minimum {spec.sample_rate_min_hz} Hz."
                            ),
                        )
                    )
                elif validated_sr < spec.sample_rate_preferred_hz:
                    findings.append(
                        AudioSpecFinding(
                            gate="delivery_profile_loudness",
                            code="SUBOPTIMAL_SAMPLE_RATE",
                            location=sr_loc,
                            message=(
                                f"sample_rate_hz {validated_sr} Hz meets profile '{spec.name}' minimum "
                                f"({spec.sample_rate_min_hz} Hz), but {spec.sample_rate_preferred_hz} Hz is preferred."
                            ),
                            severity="warning",
                        )
                    )

    # 4. Channels (strict int)
    ch_found, raw_ch, ch_loc = _get_field(
        "channels",
        ("channels", "channel_count", "audio_channels"),
    )
    validated_ch: int | None = None
    if not ch_found:
        findings.append(
            AudioSpecFinding(
                gate="delivery_profile_loudness",
                code="MISSING_CHANNELS",
                location=ch_loc,
                message="Required integer field 'channels' is missing.",
            )
        )
    elif not _is_strict_int(raw_ch):
        findings.append(
            AudioSpecFinding(
                gate="delivery_profile_loudness",
                code="INVALID_CHANNELS",
                location=ch_loc,
                message=(
                    f"channels must be a strict integer (rejecting booleans/floats/strings; "
                    f"got {raw_ch!r} of type {type(raw_ch).__name__})."
                ),
            )
        )
    elif raw_ch <= 0 or raw_ch > MAX_CHANNELS:
        findings.append(
            AudioSpecFinding(
                gate="delivery_profile_loudness",
                code="CHANNELS_OUT_OF_BOUNDS",
                location=ch_loc,
                message=f"channels={raw_ch} is outside valid range (1..{MAX_CHANNELS}).",
            )
        )
    else:
        validated_ch = int(raw_ch)
        if spec is not None and validated_ch not in spec.allowed_channels:
            findings.append(
                AudioSpecFinding(
                    gate="delivery_profile_loudness",
                    code="CHANNELS_OUT_OF_BOUNDS",
                    location=ch_loc,
                    message=(
                        f"channels={validated_ch} is not allowed for profile '{spec.name}' "
                        f"(allowed: {list(spec.allowed_channels)})."
                    ),
                )
            )

    # 5. Optional numeric mix fields (strict finite checks whenever present)
    opt_lra_found, raw_lra, lra_loc = _get_field("loudness_range_lu", ("loudness_range_lu", "lra_lu"))
    validated_lra: float | None = None
    if opt_lra_found:
        if not _is_strict_finite_number(raw_lra) or not (0.0 <= float(raw_lra) <= 30.0):
            findings.append(
                AudioSpecFinding(
                    gate="delivery_profile_loudness",
                    code="INVALID_LOUDNESS_RANGE",
                    location=lra_loc,
                    message=f"loudness_range_lu must be a finite number in [0.0, 30.0] (got {raw_lra!r}).",
                )
            )
        else:
            validated_lra = _canon_float(float(raw_lra), 3)

    opt_bd_found, raw_bd, bd_loc = _get_field("bit_depth", ("bit_depth",))
    validated_bd: int | None = None
    if opt_bd_found:
        if not _is_strict_int(raw_bd) or raw_bd not in VALID_BIT_DEPTHS:
            findings.append(
                AudioSpecFinding(
                    gate="delivery_profile_loudness",
                    code="INVALID_BIT_DEPTH",
                    location=bd_loc,
                    message=f"bit_depth must be an integer in {sorted(VALID_BIT_DEPTHS)} (got {raw_bd!r}).",
                )
            )
        else:
            validated_bd = int(raw_bd)

    opt_dur_found, raw_dur, dur_loc = _get_field("duration_sec", ("duration_sec", "runtime_seconds"))
    validated_dur: float | None = None
    if opt_dur_found:
        if not _is_strict_finite_number(raw_dur) or not (0.0 < float(raw_dur) <= MAX_RUNTIME_SECONDS):
            findings.append(
                AudioSpecFinding(
                    gate="delivery_profile_loudness",
                    code="INVALID_DURATION",
                    location=dur_loc,
                    message=f"duration_sec must be a finite positive number <= {MAX_RUNTIME_SECONDS} (got {raw_dur!r}).",
                )
            )
        else:
            validated_dur = _canon_float(float(raw_dur), 3)

    mix_summary: dict[str, Any] = {
        "bit_depth": validated_bd,
        "channels": validated_ch,
        "duration_sec": validated_dur,
        "integrated_lufs": validated_lufs,
        "loudness_range_lu": validated_lra,
        "sample_rate_hz": validated_sr,
        "true_peak_dbtp": validated_tp,
    }
    return spec, mix_summary


# ---------------------------------------------------------------------------
# Gate 2: Strict Zero-AI-Voice Provenance Guard (FAIL-CLOSED)
# ---------------------------------------------------------------------------

def _is_legitimate_policy_negation(
    raw_text: str,
    folded_text: str,
    match_start: int,
    match_end: int,
) -> bool:
    """Return True ONLY for clean, non-obfuscated, unambiguous EN/ES single-negation policy phrasing."""
    # Never exempt obfuscated/homoglyph/ZWSP/Me-mark text
    if _has_adversarial_obfuscation(raw_text):
        return False

    # Inspect the clause leading up to the match (stop at sentence boundaries)
    pre_clause_raw = folded_text[max(0, match_start - 96) : match_start]
    pre_clause = re.split(r"[.;\n]", pre_clause_raw)[-1]

    # Reject any EN/ES double-negation or partial/hedging negation evasion
    if _DOUBLE_NEGATION_EVASION_RE.search(pre_clause):
        return False

    # Reject reversal/exception/interrogative suffix immediately after the match
    post_clause = folded_text[match_end : min(len(folded_text), match_end + 48)]
    if _NEGATION_REVERSAL_SUFFIX_RE.search(post_clause):
        return False

    # Require a clean anchored single-negation immediately preceding the term
    immediate_pre = folded_text[max(0, match_start - 44) : match_start]
    return bool(_CLEAN_SINGLE_NEGATION_RE.search(immediate_pre))


def _scan_text_for_ai_voice(
    raw_text: str,
    *,
    allow_policy_negation: bool,
    strict_voice_field: bool = False,
) -> str | None:
    """Scan text (with full homoglyph/ZWSP/Mn/Me/NFKC folding) for AI voice / TTS / cloning."""
    if not raw_text or not raw_text.strip():
        return None

    folded = fold_audio_spec_text(raw_text)
    if not folded.strip():
        return None

    # 1. Always-forbidden TTS / voice-cloning vendors (NEVER exempted by negation)
    m_vendor = (
        _ALWAYS_FORBIDDEN_VOICE_VENDORS_RE.search(folded)
        or festival_bundle._AI_VOICE_VENDOR_RE.search(folded)
    )
    if m_vendor:
        return m_vendor.group(1) if m_vendor.lastindex else m_vendor.group(0)

    # 2. Strict voice/narrator/engine fields reject single-word AI/TTS/synthetic/neural tokens
    if strict_voice_field:
        m_single = _STRICT_SINGLE_TOKEN_AI_RE.search(folded)
        if m_single:
            return m_single.group(1)
        m_eng = trailer_pack._EXTRA_AI_VOICE_ENGINE_RE.search(folded)
        if m_eng:
            return m_eng.group(1)
        m_syn = canon_continuity_qc.SYNTHETIC_VOICE_RE.search(folded)
        if m_syn:
            return m_syn.group(0).strip()
    else:
        m_peng = caption_sync._PROSE_AI_VOICE_ENGINE_RE.search(folded)
        if m_peng:
            return m_peng.group(1)

    # 3. Compact alphanumeric scan (catches "E.l.e.v.e.n.L.a.b.s", "T.T.S", "o-p-e-n-a-i-t-t-s", "v_o_i_c_e_c_l_o_n_e")
    compact_chars: list[str] = []
    compact_to_folded: list[int] = []
    for idx, ch in enumerate(folded):
        low = ch.lower()
        if ("a" <= low <= "z") or ("0" <= low <= "9"):
            compact_chars.append(low)
            compact_to_folded.append(idx)
    compact = "".join(compact_chars)

    for needle, label in _COMPACT_ALWAYS_FORBIDDEN_VENDORS:
        if needle in compact:
            return label

    for needle, label in _COMPACT_AI_VOICE_TOKENS:
        pos = compact.find(needle)
        while pos != -1:
            orig_start = compact_to_folded[pos]
            orig_end = compact_to_folded[pos + len(needle) - 1] + 1
            if needle == "aivoice" and orig_start > 0 and folded[orig_start - 1].isalpha():
                pos = compact.find(needle, pos + 1)
                continue
            if not allow_policy_negation or strict_voice_field:
                return label
            if not _is_legitimate_policy_negation(raw_text, folded, orig_start, orig_end):
                return label
            pos = compact.find(needle, pos + 1)

    # 4. Punctuation-evasion TTS / AI voice (e.g., "T.T.S", "T-T-S", "A.I. voice", "voz de I.A.")
    for m_ptts in caption_sync._PUNCT_EVASION_TTS_RE.finditer(folded):
        matched = m_ptts.group(1)
        if not allow_policy_negation or strict_voice_field:
            return matched
        if not _is_legitimate_policy_negation(raw_text, folded, m_ptts.start(1), m_ptts.end(1)):
            return matched

    # 5. EN & ES multi-word synthetic voice / TTS / voice-cloning prose patterns
    for pat in (
        festival_bundle._FORBIDDEN_AI_VOICE_PROSE_RE,
        caption_sync._ES_AI_VOICE_PROSE_RE,
        _EXTRA_AI_VOICE_PROSE_RE,
    ):
        for m in pat.finditer(folded):
            matched = m.group(1) if m.lastindex else m.group(0)
            m_start = m.start(1) if m.lastindex else m.start()
            m_end = m.end(1) if m.lastindex else m.end()
            if (
                not allow_policy_negation
                or strict_voice_field
                or _ALWAYS_FORBIDDEN_VOICE_VENDORS_RE.search(matched)
                or festival_bundle._AI_VOICE_VENDOR_RE.search(matched)
            ):
                return matched
            if not _is_legitimate_policy_negation(raw_text, folded, m_start, m_end):
                return matched

    return None


def _is_truthy_forbidden_flag(val: Any) -> bool:
    """Return True if a forbidden flag key has any non-false / enabled value."""
    if isinstance(val, bool):
        return val is True
    if val is None:
        return False
    if isinstance(val, (int, float)):
        return not math.isfinite(float(val)) or float(val) != 0.0
    if isinstance(val, str):
        folded = fold_audio_spec_text(val).strip().lower()
        return folded not in ("", "false", "0", "no", "none", "off", "disabled", "null")
    if isinstance(val, (list, tuple, dict, set)):
        return len(val) > 0
    return True


def _is_spoken_stem(stem: Any) -> tuple[bool, str]:
    """Return `(is_spoken, reason)` if a track/stem entry represents spoken dialogue/voice."""
    if isinstance(stem, str):
        folded = fold_audio_spec_text(stem).strip().lower()
        m = _SPOKEN_STEM_NAME_RE.search(folded)
        if m:
            return True, f"stem label {stem!r} indicates spoken track ({m.group(1)!r})"
        return False, ""

    if not isinstance(stem, Mapping):
        return False, ""

    for flag_k in ("has_speech", "spoken", "is_dialogue", "is_dialog", "has_dialogue", "has_voice", "voice_present"):
        if flag_k in stem and _is_truthy_forbidden_flag(stem[flag_k]):
            return True, f"stem sets {flag_k}={stem[flag_k]!r}"

    for role_k in ("type", "role", "kind", "category", "stem_type", "track_type", "bus"):
        val = stem.get(role_k)
        if isinstance(val, str) and val.strip():
            folded = fold_audio_spec_text(val).strip().lower()
            norm_tok = re.sub(r"[\s\-]+", "_", folded)
            if norm_tok in _SPOKEN_STEM_TOKENS or _SPOKEN_STEM_NAME_RE.search(folded):
                return True, f"stem {role_k}={val!r} is a spoken/dialogue track"

    for name_k in ("name", "stem_id", "track_id", "id", "label"):
        val = stem.get(name_k)
        if isinstance(val, str) and val.strip():
            folded = fold_audio_spec_text(val).strip().lower()
            m = _SPOKEN_STEM_NAME_RE.search(folded)
            if m:
                return True, f"stem {name_k}={val!r} indicates spoken/dialogue track ({m.group(1)!r})"

    return False, ""


def _check_zero_ai_voice_provenance(
    pack: Mapping[str, Any],
    findings: list[AudioSpecFinding],
) -> dict[str, Any]:
    """Gate 3: Fail-closed Zero-AI-Voice provenance, mode & anti-evasion audit."""
    vp_obj = pack.get("voice_provenance") if isinstance(pack.get("voice_provenance"), Mapping) else None
    voice_obj = pack.get("voice") if isinstance(pack.get("voice"), Mapping) else None
    audio_obj = pack.get("audio") if isinstance(pack.get("audio"), Mapping) else None
    meta_obj = pack.get("metadata") if isinstance(pack.get("metadata"), Mapping) else None

    voice_containers: list[tuple[str, Mapping[str, Any]]] = [("$", pack)]
    if vp_obj is not None:
        voice_containers.append(("$.voice_provenance", vp_obj))
    if voice_obj is not None:
        voice_containers.append(("$.voice", voice_obj))
    if audio_obj is not None:
        voice_containers.append(("$.audio", audio_obj))
    if meta_obj is not None:
        voice_containers.append(("$.metadata", meta_obj))

    # 3a. Resolve voice_mode / voice_provenance (ONLY "human_nico" or "captions_only")
    mode_hits: list[tuple[str, Any]] = []
    if "voice_mode" in pack:
        mode_hits.append(("$.voice_mode", pack["voice_mode"]))
    if "voice_provenance" in pack and not isinstance(pack["voice_provenance"], Mapping):
        mode_hits.append(("$.voice_provenance", pack["voice_provenance"]))
    if vp_obj is not None:
        for k in ("voice_mode", "mode", "provenance", "voice_provenance"):
            if k in vp_obj and not isinstance(vp_obj[k], Mapping):
                mode_hits.append((f"$.voice_provenance.{k}", vp_obj[k]))
    if voice_obj is not None:
        for k in ("voice_mode", "mode", "voice_provenance"):
            if k in voice_obj and not isinstance(voice_obj[k], Mapping):
                mode_hits.append((f"$.voice.{k}", voice_obj[k]))
    if audio_obj is not None:
        for k in ("voice_mode", "voice_provenance"):
            if k in audio_obj and not isinstance(audio_obj[k], Mapping):
                mode_hits.append((f"$.audio.{k}", audio_obj[k]))
    if meta_obj is not None:
        for k in ("voice_mode", "voice_provenance"):
            if k in meta_obj and not isinstance(meta_obj[k], Mapping):
                mode_hits.append((f"$.metadata.{k}", meta_obj[k]))

    valid_modes: list[str] = []
    if not mode_hits:
        findings.append(
            AudioSpecFinding(
                gate="zero_ai_voice_provenance",
                code="MISSING_VOICE_MODE",
                location="$.voice_mode",
                message=(
                    "Required voice_mode / voice_provenance is missing; allowed values ONLY: "
                    "'human_nico' or 'captions_only'."
                ),
            )
        )
    else:
        for m_loc, raw_mode in mode_hits:
            if not isinstance(raw_mode, str) or not raw_mode.strip():
                findings.append(
                    AudioSpecFinding(
                        gate="zero_ai_voice_provenance",
                        code="DISALLOWED_VOICE_MODE",
                        location=m_loc,
                        message=(
                            f"voice_mode must be 'human_nico' or 'captions_only' "
                            f"(got {raw_mode!r})."
                        ),
                    )
                )
                continue
            if _has_adversarial_obfuscation(raw_mode):
                findings.append(
                    AudioSpecFinding(
                        gate="zero_ai_voice_provenance",
                        code="SPOOFED_VOICE_MODE",
                        location=m_loc,
                        message=f"voice_mode contains forbidden obfuscated/confusable characters: {raw_mode!r}.",
                    )
                )
                continue
            stripped_mode = raw_mode.strip()
            if stripped_mode not in ALLOWED_VOICE_MODES:
                findings.append(
                    AudioSpecFinding(
                        gate="zero_ai_voice_provenance",
                        code="DISALLOWED_VOICE_MODE",
                        location=m_loc,
                        message=(
                            f"Disallowed voice_mode {raw_mode!r}; allowed values ONLY: "
                            "'human_nico' or 'captions_only'."
                        ),
                    )
                )
                continue
            valid_modes.append(stripped_mode)

        if len(set(valid_modes)) > 1:
            findings.append(
                AudioSpecFinding(
                    gate="zero_ai_voice_provenance",
                    code="CONFLICTING_VOICE_MODE",
                    location="$.voice_mode",
                    message=f"Conflicting voice_mode declarations in pack: {sorted(set(valid_modes))}.",
                )
            )

    effective_voice_mode: str | None = valid_modes[0] if len(set(valid_modes)) == 1 else None

    # 3b. Require explicit boolean `synthetic_voice_used: false`
    syn_found, _syn_val, _syn_loc, syn_hits = _extract_unique_field(
        voice_containers,
        ("synthetic_voice_used",),
    )
    if not syn_found:
        findings.append(
            AudioSpecFinding(
                gate="zero_ai_voice_provenance",
                code="MISSING_SYNTHETIC_VOICE_FLAG",
                location="$.synthetic_voice_used",
                message="Required boolean field 'synthetic_voice_used: false' is missing.",
            )
        )
    else:
        for s_loc, s_val in syn_hits:
            if s_val is not False:
                findings.append(
                    AudioSpecFinding(
                        gate="zero_ai_voice_provenance",
                        code="SYNTHETIC_VOICE_FLAG_VIOLATION",
                        location=s_loc,
                        message=(
                            f"synthetic_voice_used must be strictly boolean false "
                            f"(got {s_val!r} of type {type(s_val).__name__})."
                        ),
                    )
                )

    # 3c. Global scan of ALL keys/values for forbidden AI-voice flags & policy disables
    for kv_path, raw_key, val in _iter_kv(pack):
        k_low = re.sub(r"[\s\-]+", "_", fold_audio_spec_text(raw_key).strip().lower())

        # Check forbidden voice/TTS flag keys everywhere (even if key itself was homoglyph/ZWSP obfuscated)
        if k_low in _FORBIDDEN_VOICE_FLAG_KEYS:
            if k_low == "synthetic_voice_used" and val is False and raw_key == "synthetic_voice_used":
                continue
            if _is_truthy_forbidden_flag(val):
                findings.append(
                    AudioSpecFinding(
                        gate="zero_ai_voice_provenance",
                        code="FORBIDDEN_AI_VOICE_FLAG",
                        location=kv_path,
                        message=f"Forbidden AI voice / TTS / synthetic narrator field enabled: {raw_key}={val!r}.",
                    )
                )
            elif k_low == "synthetic_voice_used" and val is not False:
                findings.append(
                    AudioSpecFinding(
                        gate="zero_ai_voice_provenance",
                        code="SYNTHETIC_VOICE_FLAG_VIOLATION",
                        location=kv_path,
                        message=f"synthetic_voice_used must be strictly boolean false (got {val!r}).",
                    )
                )
            continue

        # Positive zero-AI-voice policy booleans must be strictly True when present
        if k_low in _REQUIRED_TRUE_VOICE_POLICY_KEYS and val is not True:
            findings.append(
                AudioSpecFinding(
                    gate="zero_ai_voice_provenance",
                    code="ZERO_AI_VOICE_POLICY_DISABLED",
                    location=kv_path,
                    message=f"Policy field {raw_key!r} must be strictly boolean true when present (got {val!r}).",
                )
            )
            continue

        # Dedicated voice/narrator/engine fields undergo strict voice-field audit (zero negation exemption)
        if k_low in _STRICT_VOICE_IDENTITY_KEYS and isinstance(val, str) and val.strip():
            hit = _scan_text_for_ai_voice(val, allow_policy_negation=False, strict_voice_field=True)
            if hit:
                findings.append(
                    AudioSpecFinding(
                        gate="zero_ai_voice_provenance",
                        code="AI_VOICE_METADATA_FORBIDDEN",
                        location=kv_path,
                        message=(
                            f"Forbidden AI voice / TTS / voice-clone indicator ({hit!r}) "
                            f"in {raw_key!r}: {val!r}."
                        ),
                    )
                )

    # 3d. Inspect tracks / stems arrays (if present) and dialogue_tracks count
    stem_lists: list[tuple[str, Sequence[Any]]] = []
    for container_loc, container_map in voice_containers:
        for sk in ("tracks", "stems", "audio_tracks", "audio_stems"):
            if sk in container_map:
                raw_stems = container_map[sk]
                sloc = f"{container_loc}.{sk}"
                if isinstance(raw_stems, Sequence) and not isinstance(raw_stems, (str, bytes, bytearray)):
                    stem_lists.append((sloc, raw_stems))
                else:
                    findings.append(
                        AudioSpecFinding(
                            gate="zero_ai_voice_provenance",
                            code="INVALID_STEMS_LIST",
                            location=sloc,
                            message=f"{sk} must be a JSON array of track/stem objects (got {type(raw_stems).__name__}).",
                        )
                    )

    dt_found, raw_dt, dt_loc, dt_hits = _extract_unique_field(
        voice_containers,
        ("dialogue_tracks", "dialogue_track_count", "spoken_tracks"),
    )
    validated_dialogue_tracks: int | None = None
    if dt_found:
        if len(dt_hits) > 1:
            first_loc, first_val = dt_hits[0]
            for other_loc, other_val in dt_hits[1:]:
                if _values_conflict(first_val, other_val):
                    findings.append(
                        AudioSpecFinding(
                            gate="zero_ai_voice_provenance",
                            code="CONFLICTING_DIALOGUE_TRACKS",
                            location=other_loc,
                            message=(
                                f"Conflicting dialogue_tracks counts: {first_loc}={first_val!r} "
                                f"vs {other_loc}={other_val!r}."
                            ),
                        )
                    )
        if not _is_strict_int(raw_dt) or raw_dt < 0:
            findings.append(
                AudioSpecFinding(
                    gate="zero_ai_voice_provenance",
                    code="INVALID_DIALOGUE_TRACK_COUNT",
                    location=dt_loc,
                    message=(
                        f"dialogue_tracks must be a non-negative integer (rejecting bool/float/str; "
                        f"got {raw_dt!r})."
                    ),
                )
            )
        else:
            validated_dialogue_tracks = int(raw_dt)

    # Audit every track/stem entry: ZERO negation exemption; spoken stems audited in strict voice mode
    spoken_stem_count = 0
    total_stems_count = 0
    for sloc, items in stem_lists:
        for idx, stem in enumerate(items):
            item_loc = f"{sloc}[{idx}]"
            total_stems_count += 1
            is_spoken, spoken_reason = _is_spoken_stem(stem)
            if is_spoken:
                spoken_stem_count += 1

            if isinstance(stem, str):
                hit = _scan_text_for_ai_voice(stem, allow_policy_negation=False, strict_voice_field=is_spoken)
                if hit:
                    findings.append(
                        AudioSpecFinding(
                            gate="zero_ai_voice_provenance",
                            code="AI_VOICE_STEM_FORBIDDEN",
                            location=item_loc,
                            message=f"Forbidden AI voice / TTS indicator ({hit!r}) in track/stem {stem!r}.",
                        )
                    )
            elif isinstance(stem, Mapping):
                for sub_loc, sub_k, sub_v in _iter_kv(stem, item_loc):
                    if not isinstance(sub_v, str) or not sub_v.strip():
                        continue
                    sub_k_low = re.sub(r"[\s\-]+", "_", fold_audio_spec_text(sub_k).strip().lower())
                    use_strict = is_spoken and sub_k_low in (
                        _STRICT_VOICE_IDENTITY_KEYS
                        | frozenset({"source", "engine", "provider", "model", "generator", "tool", "type", "role", "kind"})
                    )
                    hit = _scan_text_for_ai_voice(
                        sub_v,
                        allow_policy_negation=False,
                        strict_voice_field=use_strict,
                    )
                    if hit:
                        findings.append(
                            AudioSpecFinding(
                                gate="zero_ai_voice_provenance",
                                code="AI_VOICE_STEM_FORBIDDEN",
                                location=sub_loc,
                                message=(
                                    f"Forbidden AI voice / TTS / voice-clone indicator ({hit!r}) "
                                    f"in track/stem field {sub_k!r}: {sub_v!r}."
                                ),
                            )
                        )
            else:
                findings.append(
                    AudioSpecFinding(
                        gate="zero_ai_voice_provenance",
                        code="INVALID_STEM_ENTRY",
                        location=item_loc,
                        message=f"Track/stem entry must be a JSON object or string (got {type(stem).__name__}).",
                    )
                )

            if effective_voice_mode == "captions_only" and is_spoken:
                findings.append(
                    AudioSpecFinding(
                        gate="zero_ai_voice_provenance",
                        code="CAPTIONS_ONLY_SPOKEN_STEM_FORBIDDEN",
                        location=item_loc,
                        message=f"voice_mode='captions_only' forbids spoken dialogue stems ({spoken_reason}).",
                    )
                )

    # 3e. Mode-specific provenance checks
    validated_recorded_by: str | None = None
    if effective_voice_mode == "human_nico":
        rec_found, _raw_rec, _rec_loc, rec_hits = _extract_unique_field(
            voice_containers,
            ("recorded_by", "human_source", "voice_actor", "speaker", "narrator"),
        )
        if not rec_found:
            findings.append(
                AudioSpecFinding(
                    gate="zero_ai_voice_provenance",
                    code="MISSING_HUMAN_PROVENANCE",
                    location="$.recorded_by",
                    message=(
                        "voice_mode='human_nico' requires non-empty human recording provenance "
                        "(e.g. 'recorded_by' matching Nico / human source)."
                    ),
                )
            )
        else:
            for r_loc, r_val in rec_hits:
                ok_nico, nico_err = _has_genuine_nico_provenance(r_val)
                if not ok_nico:
                    findings.append(
                        AudioSpecFinding(
                            gate="zero_ai_voice_provenance",
                            code="INVALID_HUMAN_PROVENANCE",
                            location=r_loc,
                            message=nico_err or "Invalid human recording provenance for 'human_nico'.",
                        )
                    )
                    continue
                hit_rec = _scan_text_for_ai_voice(str(r_val), allow_policy_negation=False, strict_voice_field=True)
                if hit_rec:
                    findings.append(
                        AudioSpecFinding(
                            gate="zero_ai_voice_provenance",
                            code="AI_VOICE_METADATA_FORBIDDEN",
                            location=r_loc,
                            message=(
                                f"Human recording provenance contains forbidden AI voice / TTS "
                                f"indicator ({hit_rec!r}): {r_val!r}."
                            ),
                        )
                    )
                elif validated_recorded_by is None:
                    validated_recorded_by = str(r_val).strip()

        if validated_dialogue_tracks == 0:
            findings.append(
                AudioSpecFinding(
                    gate="zero_ai_voice_provenance",
                    code="HUMAN_NICO_ZERO_DIALOGUE_TRACKS",
                    location=dt_loc,
                    message="voice_mode='human_nico' declares dialogue_tracks=0 (expected >= 1 or captions_only mode).",
                    severity="warning",
                )
            )

    elif effective_voice_mode == "captions_only":
        if validated_dialogue_tracks is not None and validated_dialogue_tracks != 0:
            findings.append(
                AudioSpecFinding(
                    gate="zero_ai_voice_provenance",
                    code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                    location=dt_loc,
                    message=(
                        f"voice_mode='captions_only' requires dialogue_tracks == 0 "
                        f"(got {validated_dialogue_tracks})."
                    ),
                )
            )
        if not dt_found and not stem_lists:
            findings.append(
                AudioSpecFinding(
                    gate="zero_ai_voice_provenance",
                    code="MISSING_DIALOGUE_TRACK_DECLARATION",
                    location="$.dialogue_tracks",
                    message=(
                        "voice_mode='captions_only' requires explicit 'dialogue_tracks: 0' "
                        "or an explicit 'tracks'/'stems' list confirming zero spoken dialogue stems."
                    ),
                )
            )
        # Reject top-level/container flags indicating spoken dialogue is present
        for c_loc, c_map in voice_containers:
            for sp_k in ("has_speech", "spoken", "has_dialogue", "voice_present"):
                if sp_k in c_map and _is_truthy_forbidden_flag(c_map[sp_k]):
                    findings.append(
                        AudioSpecFinding(
                            gate="zero_ai_voice_provenance",
                            code="CAPTIONS_ONLY_DIALOGUE_FORBIDDEN",
                            location=f"{c_loc}.{sp_k}",
                            message=f"voice_mode='captions_only' forbids {sp_k}={c_map[sp_k]!r}.",
                        )
                    )

    # 3f. Role-aware credit check (e.g. {"role": "Narrator", "name": "Synthetic AI"})
    credits_val = pack.get("credits")
    if isinstance(credits_val, Sequence) and not isinstance(credits_val, (str, bytes, bytearray)):
        for idx, cred in enumerate(credits_val):
            if isinstance(cred, Mapping):
                role_s = str(cred.get("role") or "")
                name_s = str(cred.get("name") or "")
                if role_s and _CREDIT_VOICE_ROLE_RE.search(fold_audio_spec_text(role_s)):
                    if effective_voice_mode == "captions_only":
                        findings.append(
                            AudioSpecFinding(
                                gate="zero_ai_voice_provenance",
                                code="CAPTIONS_ONLY_VOICE_CREDIT_FORBIDDEN",
                                location=f"$.credits[{idx}]",
                                message=(
                                    f"voice_mode='captions_only' conflicts with voice/narration credit "
                                    f"role={role_s!r}, name={name_s!r}."
                                ),
                            )
                        )
                    if name_s:
                        hit_c = _scan_text_for_ai_voice(
                            name_s,
                            allow_policy_negation=False,
                            strict_voice_field=True,
                        )
                        if hit_c:
                            findings.append(
                                AudioSpecFinding(
                                    gate="zero_ai_voice_provenance",
                                    code="AI_VOICE_REFERENCE_DETECTED",
                                    location=f"$.credits[{idx}].name",
                                    message=(
                                        f"Forbidden AI voice / TTS / synthetic narrator credit "
                                        f"({hit_c!r}) for role {role_s!r}: {name_s!r}."
                                    ),
                                )
                            )

    # 3g. Global text scan across EVERY string in pack for AI voice / TTS / cloning / vendors
    for loc, raw_val in _iter_strings(pack):
        if not raw_val.strip():
            continue
        leaf_key = loc.rsplit(".", 1)[-1]
        leaf_key_norm = re.sub(r"\[\d+\]$", "", leaf_key)
        leaf_key_low = re.sub(r"[\s\-]+", "_", fold_audio_spec_text(leaf_key_norm).strip().lower())
        if leaf_key_low in ("sha256", "expected_sha256", "report_sha256", "source_sha256") and _SHA256_HEX_RE.match(
            raw_val.strip()
        ):
            continue
        # Never allow policy-negation exemption inside tracks/stems/credits/voice fields
        in_stem_or_credit = any(
            seg in loc
            for seg in (".tracks[", ".stems[", ".audio_tracks[", ".audio_stems[", ".credits[")
        )
        allow_neg = (not in_stem_or_credit) and (leaf_key_low in _POLICY_NEGATION_ELIGIBLE_KEYS)
        hit = _scan_text_for_ai_voice(raw_val, allow_policy_negation=allow_neg, strict_voice_field=False)
        if hit:
            findings.append(
                AudioSpecFinding(
                    gate="zero_ai_voice_provenance",
                    code="AI_VOICE_REFERENCE_DETECTED",
                    location=loc,
                    message=(
                        f"Forbidden AI voice / TTS / voice-clone / synthetic narrator indicator "
                        f"({hit!r}) detected."
                    ),
                )
            )

    gate_passed = not any(
        f.gate == "zero_ai_voice_provenance" and f.severity == "error" for f in findings
    )
    return {
        "dialogue_tracks": validated_dialogue_tracks,
        "recorded_by": validated_recorded_by,
        "spoken_stems_count": spoken_stem_count,
        "stems_audited": total_stems_count,
        "synthetic_voice_used": False if syn_found and all(v is False for _, v in syn_hits) else None,
        "voice_mode": effective_voice_mode,
        "zero_ai_voice_verified": gate_passed,
    }


# ---------------------------------------------------------------------------
# Gate 3: Mandatory "Made with AI" Visual/Metadata Disclosure
# ---------------------------------------------------------------------------

def _check_mandatory_ai_disclosure(
    pack: Mapping[str, Any],
    findings: list[AudioSpecFinding],
) -> dict[str, Any]:
    """Gate 4: Require explicit genuine Latin ASCII 'Made with AI' disclosure."""
    # Check explicit disclosure boolean flags anywhere in pack (including nested & obfuscated keys)
    for kv_path, raw_key, val in _iter_kv(pack):
        k_low = re.sub(r"[\s\-]+", "_", fold_audio_spec_text(raw_key).strip().lower())
        if k_low in _REQUIRED_TRUE_DISCLOSURE_FLAGS and val is not True:
            findings.append(
                AudioSpecFinding(
                    gate="mandatory_ai_disclosure",
                    code="MADE_WITH_AI_DISABLED",
                    location=kv_path,
                    message=f"{raw_key} must be strictly boolean true when present (got {val!r}).",
                )
            )
        elif k_low in _FORBIDDEN_TRUE_DISCLOSURE_FLAGS and _is_truthy_forbidden_flag(val):
            findings.append(
                AudioSpecFinding(
                    gate="mandatory_ai_disclosure",
                    code="MADE_WITH_AI_DISABLED",
                    location=kv_path,
                    message=f"Forbidden disclosure-suppression flag enabled: {raw_key}={val!r}.",
                )
            )

    # Reject explicit EN/ES negation of 'Made with AI' / 'Hecho con IA' anywhere in the pack
    for loc, raw_val in _iter_strings(pack):
        if raw_val.strip() and _has_negated_ai_disclosure(raw_val):
            findings.append(
                AudioSpecFinding(
                    gate="mandatory_ai_disclosure",
                    code="DISCLOSURE_NEGATED",
                    location=loc,
                    message="Pack text negates the mandatory 'Made with AI' visual/metadata disclosure.",
                )
            )

    # Collect explicit disclosure fields
    candidates: list[tuple[str, Any]] = []
    for top_k in ("ai_disclosure", "visual_disclosure", "disclosure"):
        if top_k in pack:
            val = pack[top_k]
            if isinstance(val, Mapping):
                for inner_k in ("statement", "text", "label", "notice", "ai_disclosure", "visual_disclosure"):
                    if inner_k in val:
                        candidates.append((f"$.{top_k}.{inner_k}", val[inner_k]))
            else:
                candidates.append((f"$.{top_k}", val))

    meta = pack.get("metadata")
    if isinstance(meta, Mapping):
        for mk in ("ai_disclosure", "visual_disclosure", "disclosure"):
            if mk in meta:
                val = meta[mk]
                if isinstance(val, Mapping):
                    for inner_k in ("statement", "text", "label", "notice", "ai_disclosure", "visual_disclosure"):
                        if inner_k in val:
                            candidates.append((f"$.metadata.{mk}.{inner_k}", val[inner_k]))
                else:
                    candidates.append((f"$.metadata.{mk}", val))

    verified_statement = ""
    verified_location = ""
    for cand_loc, cand_val in candidates:
        if isinstance(cand_val, str) and has_genuine_made_with_ai_disclosure(cand_val):
            verified_statement = cand_val.strip()
            verified_location = cand_loc
            break

    if not verified_statement:
        findings.append(
            AudioSpecFinding(
                gate="mandatory_ai_disclosure",
                code="MISSING_MADE_WITH_AI_DISCLOSURE",
                location="$.ai_disclosure",
                message=(
                    "Explicit visual/metadata disclosure field ('ai_disclosure', 'visual_disclosure', "
                    "or 'disclosure') containing genuine Latin ASCII 'Made with AI' is required "
                    "(homoglyph/ZWSP/Me-mark/BiDi/negation spoofing rejected)."
                ),
            )
        )

    ok = bool(verified_statement) and not any(
        f.gate == "mandatory_ai_disclosure" and f.severity == "error" for f in findings
    )
    return {
        "location": verified_location or None,
        "made_with_ai": ok,
        "statement": verified_statement,
        "verified": ok,
    }


# ---------------------------------------------------------------------------
# Gate 4: Canon v7.1 Lint, Hygiene & Brand Separation
# ---------------------------------------------------------------------------

def _check_canon_v7_1_pack(
    pack: Mapping[str, Any],
    findings: list[AudioSpecFinding],
) -> None:
    """Gate 5: Canon v7.1 lint across all text & structured fields (raw + confusable-folded)."""
    # 5a. Structured canon fields (canon_version, chapters, pricing, release_year/launch_date, secret keys)
    if "canon_version" in pack:
        raw_cv = pack["canon_version"]
        if not isinstance(raw_cv, str) or fold_audio_spec_text(raw_cv).strip().lower() != "v7.1":
            findings.append(
                AudioSpecFinding(
                    gate="canon_v7_1",
                    code="CANON_VERSION_MISMATCH",
                    location="$.canon_version",
                    message=f"canon_version must be 'v7.1' (got {raw_cv!r}).",
                )
            )

    for kv_path, raw_key, val in _iter_kv(pack):
        k_folded = fold_audio_spec_text(raw_key).strip()
        k_low = re.sub(r"[\s\-]+", "_", k_folded.lower())
        k_snake = re.sub(r"[\s\-]+", "_", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", k_folded).lower())
        padded_k = f"_{k_snake}_"

        # Forbidden secret key names
        if k_low in festival_bundle._FORBIDDEN_SECRET_KEY_NAMES or any(
            k_low.endswith(suf) for suf in festival_bundle._FORBIDDEN_SECRET_KEY_SUFFIXES
        ):
            findings.append(
                AudioSpecFinding(
                    gate="canon_v7_1",
                    code="SECRET_KEY_FORBIDDEN",
                    location=kv_path,
                    message=f"Forbidden secret-bearing key name {raw_key!r} is not allowed in audio spec pack.",
                )
            )
            continue

        # Forbidden store/marketplace, brand-separation, and investment key names
        if any(f"_{tok}_" in padded_k for tok in _FORBIDDEN_STORE_KEY_TOKENS):
            findings.append(
                AudioSpecFinding(
                    gate="canon_v7_1",
                    code="STORE_NAME_LEAK",
                    location=kv_path,
                    message=f"Forbidden store/marketplace key name {raw_key!r} is not allowed in audio spec pack.",
                )
            )
        if any(f"_{tok}_" in padded_k for tok in _FORBIDDEN_BRAND_KEY_TOKENS):
            findings.append(
                AudioSpecFinding(
                    gate="canon_v7_1",
                    code="BRAND_SEPARATION_LEAK",
                    location=kv_path,
                    message=f"Forbidden GoalChain/Solana/crypto key name {raw_key!r} is not allowed in audio spec pack.",
                )
            )
        if any(f"_{tok}_" in padded_k for tok in _FORBIDDEN_INVESTMENT_KEY_TOKENS):
            findings.append(
                AudioSpecFinding(
                    gate="canon_v7_1",
                    code="INVESTMENT_LANGUAGE_FORBIDDEN",
                    location=kv_path,
                    message=f"Forbidden investment/revenue-share key name {raw_key!r} is not allowed in audio spec pack.",
                )
            )

        # Explicit chapter count keys
        if k_low in festival_bundle._EXPLICIT_CHAPTER_COUNT_KEYS or k_low == "chapters":
            if isinstance(val, Sequence) and not isinstance(val, (str, bytes, bytearray)):
                if len(val) != CANON_CHAPTER_COUNT:
                    findings.append(
                        AudioSpecFinding(
                            gate="canon_v7_1",
                            code="CANON_CHAPTER_COUNT_DRIFT",
                            location=kv_path,
                            message=f"Canon v7.1 requires exactly {CANON_CHAPTER_COUNT} chapters (got list of {len(val)}).",
                        )
                    )
            elif not _is_strict_int(val) or val != CANON_CHAPTER_COUNT:
                findings.append(
                    AudioSpecFinding(
                        gate="canon_v7_1",
                        code="CANON_CHAPTER_COUNT_DRIFT",
                        location=kv_path,
                        message=f"Canon v7.1 requires exactly {CANON_CHAPTER_COUNT} chapters (got {val!r}).",
                    )
                )

        # Explicit launch/release date keys
        if k_low in festival_bundle._EXPLICIT_LAUNCH_DATE_KEYS:
            if isinstance(val, bool):
                findings.append(
                    AudioSpecFinding(
                        gate="canon_v7_1",
                        code="EXACT_LAUNCH_DATE",
                        location=kv_path,
                        message=f"Public launch year must be '2027' only (got {val!r}).",
                    )
                )
            elif isinstance(val, int):
                if val != 2027:
                    findings.append(
                        AudioSpecFinding(
                            gate="canon_v7_1",
                            code="EXACT_LAUNCH_DATE",
                            location=kv_path,
                            message=f"Public launch year must be 2027 only (got {val!r}).",
                        )
                    )
            elif isinstance(val, str):
                if fold_audio_spec_text(val).strip() != CANON_RELEASE_YEAR:
                    findings.append(
                        AudioSpecFinding(
                            gate="canon_v7_1",
                            code="EXACT_LAUNCH_DATE",
                            location=kv_path,
                            message=f"Public launch date/year must be '2027' only (got {val!r}).",
                        )
                    )
            elif val is not None:
                findings.append(
                    AudioSpecFinding(
                        gate="canon_v7_1",
                        code="EXACT_LAUNCH_DATE",
                        location=kv_path,
                        message=f"Public launch date/year must be '2027' only (got {val!r}).",
                    )
                )

        # Explicit pricing keys
        if k_low in festival_bundle._EXPLICIT_LAUNCH_PRICE_KEYS:
            if not _is_strict_finite_number(val) or abs(float(val) - CANON_LAUNCH_PRICE_USD) > 1e-6:
                findings.append(
                    AudioSpecFinding(
                        gate="canon_v7_1",
                        code="CANON_PRICING_DRIFT",
                        location=kv_path,
                        message=f"Canon v7.1 launch price must be ${CANON_LAUNCH_PRICE_USD:.2f} (got {val!r}).",
                    )
                )
        if k_low in festival_bundle._EXPLICIT_REGULAR_PRICE_KEYS:
            if not _is_strict_finite_number(val) or abs(float(val) - CANON_REGULAR_PRICE_USD) > 1e-6:
                findings.append(
                    AudioSpecFinding(
                        gate="canon_v7_1",
                        code="CANON_PRICING_DRIFT",
                        location=kv_path,
                        message=f"Canon v7.1 regular price must be ${CANON_REGULAR_PRICE_USD:.2f} (got {val!r}).",
                    )
                )

    # 5b. Per-string Canon v7.1, brand separation, investment, secret & placeholder audit
    rule_code_map = {
        "CANON-KORA-RELATION": "KORA_SISTER_DRIFT",
        "CANON-NO-EXACT-DATE": "EXACT_LAUNCH_DATE",
        "CANON-NO-STORE-NAMES": "STORE_NAME_LEAK",
        "CANON-BRAND-SEPARATION": "BRAND_SEPARATION_LEAK",
        "CANON-LEGACY-NAMES": "LEGACY_CANON_NAME",
        "CANON-PRICING": "CANON_PRICING_DRIFT",
        "CANON-CHAPTER-COUNT": "CANON_CHAPTER_COUNT_DRIFT",
    }

    for loc, raw_val in _iter_strings(pack):
        if not raw_val.strip():
            continue
        leaf_key = loc.rsplit(".", 1)[-1].lower()
        if leaf_key in ("sha256", "expected_sha256", "report_sha256", "source_sha256") and _SHA256_HEX_RE.match(
            raw_val.strip()
        ):
            continue

        folded = fold_audio_spec_text(raw_val)

        # Reject canon-lint pragma bypasses
        if festival_bundle._PRAGMA_BYPASS_RE.search(folded):
            findings.append(
                AudioSpecFinding(
                    gate="canon_v7_1",
                    code="PRAGMA_BYPASS_FORBIDDEN",
                    location=loc,
                    message="canon-lint ignore pragmas are forbidden inside audio spec metadata packs.",
                )
            )
            continue

        # Secret hygiene
        for desc, pat in festival_bundle._SECRET_PATTERNS:
            if pat.search(raw_val) or pat.search(folded):
                findings.append(
                    AudioSpecFinding(
                        gate="canon_v7_1",
                        code="SECRET_PATTERN_DETECTED",
                        location=loc,
                        message=f"Forbidden secret-like pattern detected ({desc}).",
                    )
                )
                break

        # Placeholder hygiene
        m_ph = festival_bundle._PLACEHOLDER_CI_RE.search(folded)
        if m_ph:
            findings.append(
                AudioSpecFinding(
                    gate="canon_v7_1",
                    code="PLACEHOLDER_DETECTED",
                    location=loc,
                    message=f"Unresolved placeholder token {m_ph.group(0)!r} is forbidden.",
                )
            )
        else:
            m_todo = festival_bundle._TODO_UPPER_RE.search(folded) or festival_bundle._TODO_MARKED_RE.search(folded)
            if m_todo:
                findings.append(
                    AudioSpecFinding(
                        gate="canon_v7_1",
                        code="PLACEHOLDER_DETECTED",
                        location=loc,
                        message=f"Unresolved TODO marker {m_todo.group(0)!r} is forbidden.",
                    )
                )
            else:
                m_br = festival_bundle._BRACKET_PLACEHOLDER_RE.search(folded)
                if m_br:
                    findings.append(
                        AudioSpecFinding(
                            gate="canon_v7_1",
                            code="PLACEHOLDER_DETECTED",
                            location=loc,
                            message=f"Unresolved template placeholder {m_br.group(0)!r} is forbidden.",
                        )
                    )

        # Run canon_lint on BOTH raw and confusable-folded text (closes Mn/Me + Armenian/IPA homoglyph gaps)
        seen_field_codes: set[tuple[str, str]] = set()
        candidates = [raw_val] if folded == raw_val else [raw_val, folded]
        for variant in candidates:
            for finding in canon_lint.lint_text(
                variant,
                file_label=loc,
                profile="book-public",
                require_ai_disclosure=False,
            ):
                mapped = rule_code_map.get(finding.rule_id)
                if mapped:
                    sig = (mapped, fold_audio_spec_text(finding.match).lower())
                    if sig not in seen_field_codes:
                        seen_field_codes.add(sig)
                        findings.append(
                            AudioSpecFinding(
                                gate="canon_v7_1",
                                code=mapped,
                                location=loc,
                                message=finding.message,
                            )
                        )

        # Extra Kora Chen & reverse-brother checks on folded text
        for m_kc in canon_continuity_qc.KORA_CHEN_RE.finditer(folded):
            pre_win = folded[max(0, m_kc.start() - 48) : m_kc.start()]
            if not canon_continuity_qc.KORA_NAME_NEGATION_RE.search(pre_win):
                findings.append(
                    AudioSpecFinding(
                        gate="canon_v7_1",
                        code="KORA_SISTER_DRIFT",
                        location=loc,
                        message=f"Canon v7.1 violation: Kora's surname is Vega, never Chen ({m_kc.group(0)!r}).",
                    )
                )
                break

        for m_kb in canon_continuity_qc.KORA_BROTHER_MILEO_EXTRA_RE.finditer(folded):
            pre_win = folded[max(0, m_kb.start() - 55) : m_kb.start()]
            if not canon_continuity_qc._KORA_REL_NEGATION_PREFIX_RE.search(pre_win):
                if not any(code == "KORA_SISTER_DRIFT" for code, _ in seen_field_codes):
                    findings.append(
                        AudioSpecFinding(
                            gate="canon_v7_1",
                            code="KORA_SISTER_DRIFT",
                            location=loc,
                            message="Kora Vega is Mileo Chen's partner, never his sibling.",
                        )
                    )
                break

        # Extra exact / non-2027 launch dates
        if not any(code == "EXACT_LAUNCH_DATE" for code, _ in seen_field_codes):
            for dpat in canon_continuity_qc.LAUNCH_DATE_PATTERNS:
                m_date = dpat.search(folded)
                if m_date:
                    findings.append(
                        AudioSpecFinding(
                            gate="canon_v7_1",
                            code="EXACT_LAUNCH_DATE",
                            location=loc,
                            message=(
                                f"Forbidden exact/non-2027 launch date ({m_date.group(0)!r}); "
                                "public copy must use '2027' only."
                            ),
                        )
                    )
                    break

        # Extra punctuation-split store name evasion (e.g., "A.m.a.z.o.n", "K.D.P", "K.i.n.d.l.e")
        if not any(code == "STORE_NAME_LEAK" for code, _ in seen_field_codes):
            m_store_split = _PUNCT_SPLIT_STORE_RE.search(folded)
            if m_store_split:
                findings.append(
                    AudioSpecFinding(
                        gate="canon_v7_1",
                        code="STORE_NAME_LEAK",
                        location=loc,
                        message=(
                            f"Forbidden obfuscated/punctuation-split store name ({m_store_split.group(1)!r}); "
                            "public copy must never name marketplaces."
                        ),
                    )
                )

        # Extra brand-separation & standalone wallet check (including punctuation-split evasion)
        if not any(code == "BRAND_SEPARATION_LEAK" for code, _ in seen_field_codes):
            m_brand = (
                canon_continuity_qc.EXTRA_BRAND_SEPARATION_CI_RE.search(folded)
                or festival_bundle._WALLET_TERM_RE.search(folded)
                or _PUNCT_SPLIT_BRAND_RE.search(folded)
            )
            if m_brand:
                findings.append(
                    AudioSpecFinding(
                        gate="canon_v7_1",
                        code="BRAND_SEPARATION_LEAK",
                        location=loc,
                        message=(
                            f"Strict brand-separation violation ({m_brand.group(0)!r}): "
                            "Fractured Code audio metadata must contain zero GoalChain/Solana/mainnet/token/crypto/wallet leaks."
                        ),
                    )
                )

        # Premature launch / pre-order / "available now" claims (EN & ES)
        for m_prem in _PREMATURE_LAUNCH_CLAIM_RE.finditer(folded):
            pre_win = folded[max(0, m_prem.start() - 48) : m_prem.start()]
            if (
                _has_adversarial_obfuscation(raw_val)
                or _DOUBLE_NEGATION_EVASION_RE.search(pre_win)
                or not _PREMATURE_CLAIM_NEGATION_RE.search(pre_win)
            ):
                findings.append(
                    AudioSpecFinding(
                        gate="canon_v7_1",
                        code="PREMATURE_LAUNCH_CLAIM",
                        location=loc,
                        message=(
                            f"Forbidden premature launch/pre-order claim ({m_prem.group(1)!r}); "
                            "Fractured Code must not claim live availability or pre-orders."
                        ),
                    )
                )
                break

        # Investment / financial-return / revenue-share claims (EN & ES)
        m_inv = (
            festival_bundle._INVESTMENT_CLAIM_RE.search(folded)
            or _EXTRA_INVESTMENT_CLAIM_RE.search(folded)
        )
        if m_inv:
            findings.append(
                AudioSpecFinding(
                    gate="canon_v7_1",
                    code="INVESTMENT_LANGUAGE_FORBIDDEN",
                    location=loc,
                    message=(
                        f"Investment / financial-return language ({m_inv.group(0)!r}) "
                        "is strictly forbidden in Fractured Code metadata."
                    ),
                )
            )

        # Chapter count / Chapter 16+ / epilogue drift
        if not any(code == "CANON_CHAPTER_COUNT_DRIFT" for code, _ in seen_field_codes):
            m_ch_overflow = canon_continuity_qc.CHAPTER_OVERFLOW_RE.search(folded)
            if m_ch_overflow:
                findings.append(
                    AudioSpecFinding(
                        gate="canon_v7_1",
                        code="CANON_CHAPTER_COUNT_DRIFT",
                        location=loc,
                        message=(
                            f"Out-of-range chapter reference ({m_ch_overflow.group(0)!r}): "
                            "Fractured Code v7.1 has 15 chapters + epilogue."
                        ),
                    )
                )
            else:
                m_ep = canon_continuity_qc.EPILOGUE_DRIFT_RE.search(folded)
                if m_ep:
                    findings.append(
                        AudioSpecFinding(
                            gate="canon_v7_1",
                            code="CANON_CHAPTER_COUNT_DRIFT",
                            location=loc,
                            message=(
                                f"Epilogue count drift ({m_ep.group(0)!r}): "
                                "Fractured Code v7.1 has 15 chapters + epilogue."
                            ),
                        )
                    )
                else:
                    for m_ch in canon_continuity_qc.CHAPTER_COUNT_TOTAL_RE.finditer(folded):
                        raw_cnt = m_ch.group("count").lower()
                        cnt = (
                            int(raw_cnt)
                            if raw_cnt.isdigit()
                            else canon_continuity_qc._WORD_NUM_MAP.get(raw_cnt, -1)
                        )
                        if cnt == CANON_CHAPTER_COUNT or cnt < 0:
                            continue
                        pre_ctx = folded[max(0, m_ch.start() - 40) : m_ch.start()]
                        if cnt >= 5 or canon_continuity_qc.CHAPTER_TOTAL_CONTEXT_RE.search(pre_ctx):
                            findings.append(
                                AudioSpecFinding(
                                    gate="canon_v7_1",
                                    code="CANON_CHAPTER_COUNT_DRIFT",
                                    location=loc,
                                    message=(
                                        f"Chapter count drift ({m_ch.group(0)!r}): "
                                        "Fractured Code v7.1 canon is 15 chapters + epilogue."
                                    ),
                                )
                            )
                            break

    # 5c. Cross-field Kora-as-sister check across combined title/notes/credits/synopsis/logline
    if not any(f.code == "KORA_SISTER_DRIFT" for f in findings):
        copy_bits: list[str] = []
        for k in ("title", "subtitle", "logline", "synopsis", "description", "notes", "mix_notes", "production_notes"):
            val = pack.get(k)
            if isinstance(val, str) and val.strip():
                copy_bits.append(val.strip())
        creds = pack.get("credits")
        if isinstance(creds, Sequence) and not isinstance(creds, (str, bytes, bytearray)):
            for c in creds:
                if isinstance(c, str) and c.strip():
                    copy_bits.append(c.strip())
                elif isinstance(c, Mapping):
                    for ck in ("role", "name", "notes"):
                        cv = c.get(ck)
                        if isinstance(cv, str) and cv.strip():
                            copy_bits.append(cv.strip())
        if copy_bits:
            joined_folded = fold_audio_spec_text(" ".join(copy_bits))
            for finding in canon_lint.lint_text(
                joined_folded,
                file_label="$.project_copy",
                profile="book-public",
                require_ai_disclosure=False,
            ):
                if finding.rule_id == "CANON-KORA-RELATION":
                    findings.append(
                        AudioSpecFinding(
                            gate="canon_v7_1",
                            code="KORA_SISTER_DRIFT",
                            location="$.project_copy",
                            message=finding.message,
                        )
                    )
                    break


# ---------------------------------------------------------------------------
# Core In-Memory Validator & File-Backed Runner
# ---------------------------------------------------------------------------

def validate_audio_spec_pack(
    pack: Mapping[str, Any],
    *,
    profile: str | None = None,
    config: AudioSpecConfig | None = None,
    source_name: str = "<in-memory>",
    source_sha256: str | None = None,
    source_bytes: int | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Validate an Audio Mix & Voice-Authenticity Metadata Pack in memory.

    Returns a deterministic, strict-finite JSON report dict (`verdict: "PASS" | "FAIL"`).
    Raises `AudioSpecError` (exit_code=2) if `pack` is not a dict, contains non-finite
    floats, or receives an invalid `--profile` / `--generated-at` argument.
    """
    cfg = config if config is not None else AudioSpecConfig()

    if not isinstance(pack, Mapping):
        raise AudioSpecError(
            f"Audio spec pack must be a JSON object (got {type(pack).__name__}).",
            findings=[
                AudioSpecFinding(
                    "io_and_strict_json",
                    "NON_OBJECT_TOP_LEVEL_JSON",
                    "$",
                    f"Expected JSON object, got {type(pack).__name__}.",
                )
            ],
            exit_code=2,
        )

    bad_paths = preqc._find_non_finite_paths(pack)
    if bad_paths:
        raise AudioSpecError(
            f"Non-finite floating-point value(s) forbidden in audio spec pack: {', '.join(bad_paths)}",
            findings=[
                AudioSpecFinding(
                    "io_and_strict_json",
                    "NON_FINITE_NUMBER",
                    p,
                    "NaN/Infinity is forbidden in strict finite JSON.",
                )
                for p in bad_paths
            ],
            exit_code=2,
        )

    clean_generated_at: str | None = None
    if generated_at is not None:
        clean_generated_at = _parse_utc_iso_timestamp(generated_at)

    findings: list[AudioSpecFinding] = []
    profile_spec, mix_summary = _check_delivery_profile_loudness(pack, profile, findings)
    voice_summary = _check_zero_ai_voice_provenance(pack, findings)
    disclosure_summary = _check_mandatory_ai_disclosure(pack, findings)
    _check_canon_v7_1_pack(pack, findings)

    # Deterministically sort & deduplicate errors and warnings
    seen_sigs: set[tuple[str, str, str, str, str]] = set()
    unique_errors: list[AudioSpecFinding] = []
    unique_warnings: list[AudioSpecFinding] = []
    for f in sorted(findings, key=lambda x: (x.severity, x.gate, x.location, x.code, x.message)):
        sig = (f.severity, f.gate, f.code, f.location, f.message)
        if sig in seen_sigs:
            continue
        seen_sigs.add(sig)
        if f.severity == "warning":
            unique_warnings.append(f)
        else:
            unique_errors.append(f)

    gates_out: dict[str, Any] = {}
    failed_gates: list[str] = []
    for gname in GATE_NAMES:
        err_cnt = sum(1 for e in unique_errors if e.gate == gname)
        warn_cnt = sum(1 for w in unique_warnings if w.gate == gname)
        g_passed = err_cnt == 0 and (not cfg.strict or warn_cnt == 0)
        if not g_passed:
            failed_gates.append(gname)
        gates_out[gname] = {
            "passed": g_passed,
            "violation_count": err_cnt,
            "warning_count": warn_cnt,
        }

    all_passed = len(unique_errors) == 0 and (not cfg.strict or len(unique_warnings) == 0)
    gates_out["all_passed"] = all_passed
    verdict = "PASS" if all_passed else "FAIL"

    if source_sha256 is None:
        canonical_in = json.dumps(
            pack,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        eff_sha = hashlib.sha256(canonical_in).hexdigest()
        eff_bytes = len(canonical_in) if source_bytes is None else int(source_bytes)
    else:
        eff_sha = source_sha256
        eff_bytes = int(source_bytes) if source_bytes is not None else 0

    report: dict[str, Any] = {
        "canon_version": CANON_VERSION,
        "config": cfg.to_dict(),
        "disclosure": disclosure_summary,
        "gates": gates_out,
        "mix_spec": mix_summary,
        "passed": all_passed,
        "profile": profile_spec.name if profile_spec is not None else None,
        "profile_spec": profile_spec.to_dict() if profile_spec is not None else None,
        "report_type": REPORT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "source": {
            "bytes": eff_bytes,
            "name": Path(source_name).name if source_name != "<in-memory>" else source_name,
            "sha256": eff_sha,
        },
        "strict": cfg.strict,
        "summary": {
            "failed_gates": failed_gates,
            "profile": profile_spec.name if profile_spec is not None else None,
            "verdict": verdict,
            "violations_count": len(unique_errors),
            "voice_mode": voice_summary["voice_mode"],
            "warnings_count": len(unique_warnings),
        },
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "verdict": verdict,
        "violations": [e.to_dict() for e in unique_errors],
        "voice_provenance": voice_summary,
        "warnings": [w.to_dict() for w in unique_warnings],
    }
    if clean_generated_at is not None:
        report["generated_at"] = clean_generated_at

    report["report_sha256"] = compute_report_sha256(report)
    return report


def run_audio_spec(
    pack_path: Path,
    *,
    profile: str | None = None,
    allowed_root: Path | None = None,
    output_root: Path | None = None,
    out_json: Path | None = None,
    config: AudioSpecConfig | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Read, validate, and optionally atomically write a JSON report for an audio-spec pack."""
    cfg = config if config is not None else AudioSpecConfig()

    # Validate output target BEFORE reading/writing (symlink/traversal/out-of-root guard)
    validated_out: Path | None = None
    if out_json is not None:
        validated_out = _validate_output_target(out_json, "--out", output_root=output_root)

    # Read & strictly parse input pack via O_NOFOLLOW + O_NONBLOCK
    pack_data, raw_sha, raw_bytes, resolved_in = read_json_pack_safe(
        pack_path,
        label="pack",
        allowed_root=allowed_root,
        max_bytes=cfg.max_bytes,
    )

    # Refuse overwriting input file
    if validated_out is not None:
        if os.path.realpath(os.fspath(validated_out)) == os.path.abspath(os.fspath(resolved_in)):
            raise AudioSpecError(
                f"Refusing to overwrite input pack via --out: {validated_out}",
                findings=[
                    AudioSpecFinding(
                        "io_and_strict_json",
                        "INPUT_OUTPUT_COLLISION",
                        "--out",
                        f"Cannot overwrite input file {validated_out}.",
                    )
                ],
                exit_code=2,
            )

    report = validate_audio_spec_pack(
        pack_data,
        profile=profile,
        config=cfg,
        source_name=resolved_in.name,
        source_sha256=raw_sha,
        source_bytes=raw_bytes,
        generated_at=generated_at,
    )

    if validated_out is not None:
        json_text = dump_json_strict(report)
        try:
            preqc._atomic_write_text(validated_out, json_text, label="--out")
        except (ValueError, OSError) as exc:
            raise AudioSpecError(
                str(exc),
                findings=[AudioSpecFinding("io_and_strict_json", "OUTPUT_WRITE_ERROR", "--out", str(exc))],
                exit_code=2,
            ) from exc

    return report


# ---------------------------------------------------------------------------
# CLI Wiring (`preqc audio-spec`)
# ---------------------------------------------------------------------------

def add_audio_spec_arguments(parser: argparse.ArgumentParser) -> None:
    """Attach canonical audio-spec CLI flags to an argparse parser or subparser."""
    parser.add_argument(
        "pack_pos",
        metavar="pack.json",
        nargs="?",
        type=Path,
        default=None,
        help="Path to the Audio Mix & Voice-Authenticity Metadata Pack JSON (O_NOFOLLOW + O_NONBLOCK enforced).",
    )
    parser.add_argument(
        "--pack",
        "--manifest",
        "--input",
        dest="pack_opt",
        type=Path,
        default=None,
        help="Alternative flag form for the input Audio Mix & Voice-Authenticity Metadata Pack JSON.",
    )
    parser.add_argument(
        "--profile",
        choices=("x", "youtube", "festival"),
        default=None,
        help="Target delivery profile (x | youtube | festival); overrides or supplies pack profile.",
    )
    parser.add_argument(
        "--json",
        dest="emit_json",
        action="store_true",
        help="Print deterministic JSON report to stdout (both PASS and FAIL verdicts).",
    )
    parser.add_argument(
        "--out",
        "--out-json",
        "--json-out",
        dest="out_json",
        type=Path,
        default=None,
        help="Optional output path for deterministic JSON report (atomic, O_NOFOLLOW enforced).",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail (exit code 1) on advisory warnings (e.g., 44.1 kHz on X profile) in addition to violations.",
    )
    parser.add_argument(
        "--root",
        "--allowed-root",
        dest="allowed_root",
        type=Path,
        default=None,
        help="Optional allowed root directory; refuses input paths escaping this root.",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=None,
        help="Optional allowed output root directory; refuses --out paths escaping this root.",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=DEFAULT_MAX_BYTES,
        help=f"Maximum input JSON pack size in bytes (default: {DEFAULT_MAX_BYTES}, max: {MAX_ALLOWED_BYTES}).",
    )
    parser.add_argument(
        "--generated-at",
        type=str,
        default=None,
        help=(
            "Optional explicit deterministic UTC ISO-8601 timestamp (omitted by default "
            "for byte-identical reproducibility with zero wall-clock drift)."
        ),
    )


def run_cli_args(args: argparse.Namespace) -> int:
    """Execute audio-spec from parsed argparse arguments and return POSIX exit code."""
    try:
        if args.pack_pos is not None and args.pack_opt is not None:
            raise AudioSpecError(
                "Provide either positional <pack.json> or --pack/--manifest/--input, not both.",
                exit_code=2,
            )
        pack_path = args.pack_pos if args.pack_pos is not None else args.pack_opt
        if pack_path is None:
            raise AudioSpecError(
                "Missing input metadata pack JSON path (<pack.json> or --pack).",
                exit_code=2,
            )

        cfg = AudioSpecConfig(
            max_bytes=args.max_bytes,
            strict=bool(args.strict),
        )
        report = run_audio_spec(
            pack_path,
            profile=args.profile,
            allowed_root=args.allowed_root,
            output_root=args.output_root,
            out_json=args.out_json,
            config=cfg,
            generated_at=args.generated_at,
        )
    except AudioSpecError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return exc.exit_code
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if getattr(args, "emit_json", False):
        sys.stdout.write(dump_json_strict(report))
        return 0 if report["verdict"] == "PASS" else 1

    summ = report["summary"]
    mix = report["mix_spec"]
    summary_line = (
        f"[preqc:audio-spec] verdict={summ['verdict']} profile={summ['profile'] or 'unknown'} "
        f"voice_mode={summ['voice_mode'] or 'invalid'} "
        f"lufs={mix['integrated_lufs']} tp={mix['true_peak_dbtp']} "
        f"sr={mix['sample_rate_hz']} ch={mix['channels']} "
        f"violations={summ['violations_count']} warnings={summ['warnings_count']} "
        f"failed_gates={','.join(summ['failed_gates']) or 'none'} "
        f"sha256={report['report_sha256']}"
    )
    if report["verdict"] == "PASS":
        print(summary_line)
        return 0

    print(summary_line, file=sys.stderr)
    for v in report["violations"]:
        print(
            f"  - [{v['gate']}/{v['code']}] {v['location']}: {v['message']}",
            file=sys.stderr,
        )
    if report["strict"]:
        for w in report["warnings"]:
            print(
                f"  - [WARN:{w['gate']}/{w['code']}] {w['location']}: {w['message']}",
                file=sys.stderr,
            )
    return 1


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="audio-spec",
        description=(
            "Deterministic fail-closed Audio Mix & Voice-Authenticity Metadata Pack Validator "
            "(Canon v7.1) for The Neural Wars: Fractured Code."
        ),
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"{TOOL_NAME}-audio-spec {TOOL_VERSION}",
    )
    add_audio_spec_arguments(parser)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return 0 if code == 0 else 2
    return run_cli_args(args)


if __name__ == "__main__":
    sys.exit(main())
