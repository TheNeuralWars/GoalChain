"""Press-Kit, Intent-Queue EN/ES Parity & Kit Form 10366763 Integrity Test Suite.

Covers 8 focused release-blocking contracts for GoalWorld / *The Neural Wars: Fractured Code*
(Canon v7.1):

  1. Press-Kit ZIP archive security, CRC integrity, zero path-traversal, zero unexpected
     binaries/secrets, and dist/assets/press-metadata.json byte/JSON parity.
  2. Press-Kit ZIP text/JSON/SVG Canon v7.1 + strict brand-separation audit (zero
     GoalChain/Solana/crypto/token/wallet, zero store names, zero exact launch dates, 2027 only).
  3. dist/assets/press-metadata.json Canon v7.1 contract (15 chapters + epilogue,
     $0.99 launch week / $3.99 regular, Kora Vega as Mileo Chen's partner / never sister,
     2027-only release window, Made with AI visual disclosure, zero AI voices).
  4. EN/ES Intent-Queue structural & ID parity (intent-queue-2027.json vs
     intent-queue-es-2027.json: equal card counts, globally unique IDs & refs, FC-R01..FC-R12
     pairing, ?ref= URL binding, X 280-char t.co limits).
  5. EN/ES Intent-Queue Canon v7.1, bilingual glossary & zero cross-brand leak audit.
  6. Kit form 10366763 HTML integrity & language binding across EN/ES literary pages
     (book.html, reader.html, es/book.html + extensionless mirrors + literary CTA links).
  7. Kit form 10366763 runtime ?ref= attribution & fields[lang] (en vs es) verification in
     Node VM + static/runtime zero-cookie script audit across all literary pages & JS bundles.
  8. Fail-closed negative probes verifying the helper validator strictly rejects synthetic
     press-metadata payloads with banned store names, crypto/brand leaks, Kora Vega called
     'sister'/'hermana'/'Kora Chen', exact launch dates, wrong chapter counts, or wrong prices.

Run:
  python3 -m unittest discover -s goalworld_site/tools/tests -p 'test_press_kit_and_canon_parity.py' -v
"""

from __future__ import annotations

import copy
import html as html_lib
import json
import os
import re
import stat
import subprocess
import sys
import unittest
import urllib.parse
import zipfile
from html.parser import HTMLParser
from typing import Any, Mapping, Sequence

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(TESTS_DIR)
SITE_DIR = os.path.dirname(TOOLS_DIR)
DIST_DIR = os.path.join(SITE_DIR, "dist")
SRC_DIR = os.path.join(SITE_DIR, "src")
REPO_ROOT = os.path.dirname(SITE_DIR)
EDITORIAL_DIR = os.path.join(REPO_ROOT, "scripts", "editorial_suite")
ES_GLOSSARY_PATH = os.path.join(REPO_ROOT, "canon", "v7.1", "es_glossary_v7_1.json")

for _path in (TOOLS_DIR, EDITORIAL_DIR):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import bilingual_parity as bp  # noqa: E402
import intent_deck as ideck  # noqa: E402
import launch_readiness_gate as lrg  # noqa: E402
import living_canon_compiler as lcc  # noqa: E402

KIT_FORM_ID = "10366763"
KIT_UID = "27c86ced0b"
KIT_ENDPOINT = f"https://app.kit.com/forms/{KIT_FORM_ID}/subscriptions"

# Press-kit ZIP security ceilings & allowlists
ALLOWED_ZIP_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".svg", ".json", ".txt", ".md"})
TEXT_ZIP_EXTENSIONS = frozenset({".json", ".svg", ".txt", ".md"})
IMAGE_ZIP_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".svg"})
FORBIDDEN_ZIP_FILENAMES = frozenset(
    {
        "press-kit.zip",
        "press-hero-neo-veridia.jpg",
        ".ds_store",
        ".env",
        "id_rsa",
        "id_ed25519",
        "credentials.json",
    }
)
FORBIDDEN_BINARY_MAGICS: tuple[tuple[str, bytes], ...] = (
    ("ELF executable", b"\x7fELF"),
    ("Windows PE/MZ executable", b"MZ"),
    ("Mach-O 32-bit", b"\xfe\xed\xfa\xce"),
    ("Mach-O 64-bit", b"\xfe\xed\xfa\xcf"),
    ("Mach-O 32-bit LE", b"\xce\xfa\xed\xfe"),
    ("Mach-O 64-bit LE", b"\xcf\xfa\xed\xfe"),
    ("Mach-O fat/Java class", b"\xca\xfe\xba\xbe"),
    ("Shebang script", b"#!"),
    ("Nested ZIP archive", b"PK\x03\x04"),
    ("GZIP archive", b"\x1f\x8b"),
    ("SQLite database", b"SQLite format 3\x00"),
)
MAX_ZIP_TOTAL_BYTES = 50 * 1024 * 1024
MAX_ZIP_COMPRESSION_RATIO = 100.0

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("secret-private-key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"), "PEM private key block"),
    ("secret-aws-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS access key ID"),
    ("secret-google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), "Google API key"),
    ("secret-github-pat", re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"), "GitHub token"),
    ("secret-stripe-key", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b"), "Stripe secret key"),
    ("secret-slack-token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b"), "Slack token"),
    (
        "secret-env-assignment",
        re.compile(r"\b(?:API_KEY|SECRET_KEY|PRIVATE_KEY|ACCESS_TOKEN|KIT_API_SECRET)\s*[:=]\s*['\"]?[A-Za-z0-9_\-./+=]{12,}"),
        "Hardcoded secret/API key assignment",
    ),
    (
        "secret-bearer-token",
        re.compile(r"\bAuthorization\s*:\s*Bearer\s+[A-Za-z0-9._-]{20,}", re.IGNORECASE),
        "Hardcoded Bearer authorization header",
    ),
)

# Brand-separation rules (zero GoalChain/Solana/crypto/token/wallet/game leaks)
BRAND_LEAK_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("brand-goalchain", re.compile(r"\bGoal[\s\-_.]?Chain\b", re.IGNORECASE), "GoalChain leak on literary/press surface"),
    ("brand-solana", re.compile(r"\bSolana\b", re.IGNORECASE), "Solana leak on literary/press surface"),
    ("brand-crypto", re.compile(r"\bcrypto(?:currenc(?:y|ies)|s)?\b|\bcripto(?:monedas?|activos?|divisas?|s)?\b", re.IGNORECASE), "Crypto leak on literary/press surface"),
    ("brand-token", re.compile(r"\btokens?\b|\btokenomics\b", re.IGNORECASE), "Token/tokenomics leak on literary/press surface"),
    ("brand-wallet", re.compile(r"\bwallets?\b|\bbilleteras?\s+(?:digital(?:es)?|cripto|web\s*3|solana)\b", re.IGNORECASE), "Wallet leak on literary/press surface"),
    ("brand-blockchain", re.compile(r"\bblockchain\b", re.IGNORECASE), "Blockchain leak on literary/press surface"),
    ("brand-web3", re.compile(r"\bweb\s*3\b", re.IGNORECASE), "Web3 leak on literary/press surface"),
    ("brand-nft", re.compile(r"\bNFTs?\b", re.IGNORECASE), "NFT leak on literary/press surface"),
    ("brand-onchain", re.compile(r"\bon-?chain\b", re.IGNORECASE), "On-chain leak on literary/press surface"),
    ("brand-staking", re.compile(r"\bstaking\b|\bairdrops?\b|\bDeFi\b", re.IGNORECASE), "DeFi/staking/airdrop leak on literary/press surface"),
    ("brand-matchday", re.compile(r"\bMatchday\b|\bDevnet\b|play\.goalworld\.fun", re.IGNORECASE), "Matchday/Devnet game leak on literary/press surface"),
)

# Banned unverified retailer/marketplace names & pre-launch claims
STORE_AND_CLAIM_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("store-amazon", re.compile(r"\bAmazon\b", re.IGNORECASE), "Banned unverified store name: Amazon"),
    ("store-kindle", re.compile(r"\bKindle\b", re.IGNORECASE), "Banned unverified store name: Kindle"),
    ("store-kdp", re.compile(r"\bKDP\b", re.IGNORECASE), "Banned unverified store/program name: KDP"),
    ("store-apple-books", re.compile(r"\bApple\s+Books\b", re.IGNORECASE), "Banned unverified store name: Apple Books"),
    ("store-kobo", re.compile(r"\bKobo\b", re.IGNORECASE), "Banned unverified store name: Kobo"),
    ("store-barnes-noble", re.compile(r"\bBarnes\s*(?:&|and)\s*Noble\b|\bB\s*&\s*N\b", re.IGNORECASE), "Banned unverified store name: Barnes & Noble"),
    ("store-gumroad", re.compile(r"\bGumroad\b", re.IGNORECASE), "Banned unverified store name: Gumroad"),
    ("store-audible", re.compile(r"\bAudible\b", re.IGNORECASE), "Banned unverified store name: Audible"),
    ("store-ingramspark", re.compile(r"\bIngramSpark\b", re.IGNORECASE), "Banned unverified distributor name: IngramSpark"),
    ("store-draft2digital", re.compile(r"\bDraft2Digital\b", re.IGNORECASE), "Banned unverified distributor name: Draft2Digital"),
    ("store-google-play-books", re.compile(r"\bGoogle\s+Play\s+Books\b", re.IGNORECASE), "Banned unverified store name: Google Play Books"),
    ("store-smashwords", re.compile(r"\bSmashwords\b", re.IGNORECASE), "Banned unverified store name: Smashwords"),
    ("claim-preorder", re.compile(r"\bpre[-\s\u2010-\u2015]?orders?\b|\bpre[-\s\u2010-\u2015]?ordering\b|\bpre[-\s\u2010-\u2015]?ventas?\b|\bprerreservas?\b", re.IGNORECASE), "Banned pre-order claim"),
    ("claim-available-now", re.compile(r"\bavailable\s+(?:now|today)\b|\bout\s+now\b|\b(?:buy|order)\s+now\b|\bya\s+disponible\b|\bdisponible\s+(?:ya|ahora|hoy)\b|\b(?:compra|c[oó]mpralo)\s+(?:ya|ahora)\b", re.IGNORECASE), "Banned available-now claim"),
)

# Exact 2027 launch dates & stale 2025/2026 release claims (Canon v7.1 allows '2027' only)
EXACT_DATE_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "date-exact-month-day-2027",
        re.compile(
            r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+2027\b"
            r"|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?,?\s+2027\b"
            r"|\b\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre)(?:\s+de)?\s+2027\b",
            re.IGNORECASE,
        ),
        "Exact month/day 2027 launch date forbidden (must be '2027' only)",
    ),
    (
        "date-exact-iso-2027",
        re.compile(r"\b2027-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?\b"),
        "Exact ISO 2027 launch date forbidden (must be '2027' only)",
    ),
    (
        "date-exact-numeric-2027",
        re.compile(r"\b\d{1,2}[/.\-]\d{1,2}[/.\-]2027\b|\b2027[/.](?:0?[1-9]|1[0-2])(?:[/.]\d{1,2})?\b"),
        "Exact numeric 2027 launch date forbidden (must be '2027' only)",
    ),
    (
        "date-exact-quarter-2027",
        re.compile(
            r"\b(?:Q|T)[1-4]\s+(?:of\s+|de\s+)?2027\b"
            r"|\bH[12]\s+2027\b"
            r"|\b(?:first|second|third|fourth|1st|2nd|3rd|4th)\s+quarter\s+(?:of\s+)?2027\b"
            r"|\b(?:early|mid|late|end\s+of|finales\s+de|principios\s+de|mediados\s+de)[-\s]+2027\b",
            re.IGNORECASE,
        ),
        "Quarter/window-narrowing 2027 launch date forbidden (must be '2027' only)",
    ),
    (
        "date-exact-month-season-2027",
        re.compile(
            r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?|spring|summer|fall|autumn|winter)\.?\s+(?:of\s+)?2027\b"
            r"|\b(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre|primavera|verano|oto[ñn]o|invierno)\s+(?:de\s+|del\s+)?2027\b",
            re.IGNORECASE,
        ),
        "Month/season 2027 launch date forbidden (must be '2027' only)",
    ),
    (
        "date-stale-launch-year",
        re.compile(
            r"\b(?:releas(?:e|es|ing)|launch(?:es|ing)?|coming|publish(?:ed|ing)?|debut|waitlist|edition|book\s*1|lanzamiento|estreno|lista\s+de\s+espera)[^.!?\n]{0,45}\b202[56]\b"
            r"|\b202[56]\b[^.!?\n]{0,35}\b(?:release|launch|debut|waitlist|edition|publication|lanzamiento|estreno)\b",
            re.IGNORECASE,
        ),
        "Stale 2025/2026 launch claim forbidden (must be '2027' only)",
    ),
)

# Canon v7.1 lore, structure, pricing & policy drift rules (bilingual EN + ES)
CANON_DRIFT_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("canon-neo-veridia", re.compile(r"\bNeo[\s\-_.]*Veridia\b", re.IGNORECASE), "Pre-v7 city name 'Neo-Veridia' (canon is 'Neo-Citania')"),
    ("canon-void-voice", re.compile(r"Voice\s+of\s+the\s+Void|Voz\s+del\s+Vac[ií]o", re.IGNORECASE), "Non-canon phrase 'Voice of the Void'"),
    (
        "canon-kora-sister",
        re.compile(
            r"\bKora(?:\s+Vega)?\b[^.!?\n]{0,120}\b(?:sisters?|siblings?|hermanas?|hermanitas?)\b"
            r"|\b(?:sisters?|siblings?|hermanas?|hermanitas?)\b[^.!?\n]{0,120}\bKora\b"
            r"|\bMileo(?:\s+Chen)?['’]s\s+(?:(?:little|younger|older|big|baby|kid|twin)\s+)?(?:sister|sibling)\b"
            r"|\bhermana(?:\s+(?:menor|mayor|peque[ñn]a|gemela))?\s+de\s+Mileo\b"
            r"|\bKora[\s\-_.]*Chen\b",
            re.IGNORECASE,
        ),
        "Canon v7.1 violation: Kora Vega is Mileo Chen's partner/pareja, NEVER sister/hermana/Kora Chen",
    ),
    (
        "canon-kora-negated-partner",
        re.compile(
            r"\bKora(?:\s+Vega)?\b,?\s+(?:is|was|remains)(?:\s+(?:not|never|no\s+longer)|n['’]t)\s+(?:(?:his|her|Mileo(?:\s+Chen)?['’]s|a|the)\s+){0,3}partners?\b"
            r"|\bKora(?:\s+Vega)?\b[^.!?\n]{0,60}\b(?:ex-?\s?partner|former\s+partner|ex\s*pareja)\b",
            re.IGNORECASE,
        ),
        "Canon v7.1 violation: Kora Vega's partner relationship must not be negated",
    ),
    (
        "canon-wrong-chapter-count",
        re.compile(
            r"\b(?:(?:[2-9]|1[0-4]|1[6-9]|[2-9]\d)[ \t]+chapters\b"
            r"|(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|sixteen|seventeen|eighteen|nineteen|twenty)[ \t]+chapters\b"
            r"|(?:[2-9]|1[0-4]|1[6-9]|[2-9]\d)[ \t]+cap[ií]tulos\b)",
            re.IGNORECASE,
        ),
        "Canon v7.1 violation: Book 1 structure is strictly 15 chapters + epilogue",
    ),
    (
        "canon-wrong-price",
        re.compile(
            # Any non-USD currency symbol price (e.g. €0.99, £3.99, €4.99)
            r"[€£][ \t]?\d+(?:[.,]\d{1,2})?"
            # Any USD $ price other than exact $0.99 or $3.99 (including comma decimals $0,99 or $4.99)
            r"|\$[ \t]?(?!0\.99\b|3\.99\b)\d+(?:[.,]\d{1,3})?"
            # Any US$ / USD prefix price other than exact 0.99 or 3.99
            r"|\b(?:US\$|USD)[ \t]*(?!0\.99\b|3\.99\b)\d+(?:[.,]\d{1,3})?"
            # Any EUR/GBP/euros suffix price regardless of digits
            r"|(?<![\d.,])\d+(?:[.,]\d{1,2})?[ \t]?(?:EUR|GBP|euros?)\b"
            # Any USD/dollars/dólares suffix price other than exact 0.99 or 3.99 (catches integer '5 dollars' too)
            r"|(?<![\d.,])(?!0\.99\b|3\.99\b)\d+(?:[.,]\d{1,2})?[ \t]?(?:USD|dollars?|d[oó]lares?)\b",
            re.IGNORECASE,
        ),
        "Canon v7.1 violation: allowed public pricing is strictly USD $0.99 launch week / $3.99 regular",
    ),
    (
        "policy-ai-voices",
        re.compile(r"\bAI\s+voices?\b|\bTTS\b|text[- ]to[- ]speech|\bvoces\s+(?:de\s+)?IA\b", re.IGNORECASE),
        "Policy violation: AI voices / TTS are forbidden (Nico's voice or captions only)",
    ),
    (
        "trust-17k-74k",
        re.compile(r"17\s?k\b[^.]{0,40}74\s?k|17,000[^.]{0,40}74,000", re.IGNORECASE),
        "Banned expansion boast (17k -> 74k)",
    ),
)

COOKIE_OR_TRACKER_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("cookie-document-cookie", re.compile(r"\bdocument\s*\.\s*cookie\b"), "Direct document.cookie access"),
    ("cookie-store-api", re.compile(r"\bcookieStore\s*\.\s*(?:set|delete)\b"), "Cookie Store API mutation"),
    ("cookie-set-header", re.compile(r"\bSet-Cookie\b", re.IGNORECASE), "Set-Cookie directive in client script"),
    (
        "tracker-third-party",
        re.compile(
            r"googletagmanager\.com|google-analytics\.com|connect\.facebook\.net|fbevents\.js|"
            r"static\.hotjar\.com|plausible\.io|cdn\.segment\.com|mixpanel\.com|ck\.page|convertkit\.com/[^\"'\s]*\.js",
            re.IGNORECASE,
        ),
        "Third-party tracking/analytics/cookie script",
    ),
)


# ---------------------------------------------------------------------------
# Reusable Validators (used by both live assertions and fail-closed probes)
# ---------------------------------------------------------------------------


def resolve_dist_artifact(dist_dir: str, candidates: Sequence[str]) -> str:
    """Resolve an artifact inside dist_dir from ordered candidate relative paths (fail closed)."""
    for rel in candidates:
        full = os.path.join(dist_dir, rel)
        if os.path.isfile(full):
            return full
    raise AssertionError(f"Required dist artifact missing; checked {list(candidates)} under {dist_dir}")


def validate_canon_and_brand_text(text: str, *, label: str = "text") -> list[dict[str, str]]:
    """Scan text (normalizing HTML entities, Unicode homoglyphs/invisibles) for Canon v7.1 & brand-wall violations."""
    violations: list[dict[str, str]] = []
    unescaped = html_lib.unescape(text)
    normalized = lcc.normalize_for_scan(unescaped)
    stripped = lcc.strip_combining_marks(normalized)
    variants = [normalized] if stripped == normalized else [normalized, stripped]

    all_rules = BRAND_LEAK_RULES + STORE_AND_CLAIM_RULES + EXACT_DATE_RULES + CANON_DRIFT_RULES
    seen: set[tuple[str, str]] = set()
    for variant in variants:
        for code, rx, reason in all_rules:
            for match in rx.finditer(variant):
                key = (code, match.group(0).lower())
                if key in seen:
                    continue
                seen.add(key)
                violations.append(
                    {
                        "code": code,
                        "label": label,
                        "match": match.group(0),
                        "reason": reason,
                    }
                )
    return violations


def validate_press_metadata(payload: Mapping[str, Any]) -> list[dict[str, str]]:
    """Fail-closed Canon v7.1 + brand-separation validator for press-metadata.json payloads."""
    violations: list[dict[str, str]] = []
    if not isinstance(payload, Mapping):
        return [{"code": "meta-type", "label": "press-metadata.json", "match": type(payload).__name__, "reason": "Root payload must be a JSON object"}]

    # 1. Full flattened text scan (keys + values) against Canon v7.1, brand wall, stores, dates & secrets
    flat_blob = lcc.json_text_blob(payload)
    violations.extend(validate_canon_and_brand_text(flat_blob, label="press-metadata.json"))
    for code, rx, reason in SECRET_PATTERNS:
        m = rx.search(flat_blob)
        if m:
            violations.append({"code": code, "label": "press-metadata.json", "match": m.group(0)[:24], "reason": reason})

    # 2. Structured Canon v7.1 invariants
    publisher = payload.get("publisher") if isinstance(payload.get("publisher"), Mapping) else {}
    author = payload.get("author") if isinstance(payload.get("author"), Mapping) else {}
    book = payload.get("book") if isinstance(payload.get("book"), Mapping) else {}
    pricing = book.get("pricing") if isinstance(book.get("pricing"), Mapping) else {}
    ai_disc = payload.get("ai_disclosure") if isinstance(payload.get("ai_disclosure"), Mapping) else {}
    characters = payload.get("characters") if isinstance(payload.get("characters"), list) else []

    if publisher.get("name") != "GoalWorld":
        violations.append({"code": "meta-publisher", "label": "publisher.name", "match": str(publisher.get("name")), "reason": "Publisher must be 'GoalWorld'"})
    if author.get("name") != "Nico Pez":
        violations.append({"code": "meta-author", "label": "author.name", "match": str(author.get("name")), "reason": "Author must be 'Nico Pez'"})
    if book.get("series") != "The Neural Wars":
        violations.append({"code": "meta-series", "label": "book.series", "match": str(book.get("series")), "reason": "Series must be 'The Neural Wars'"})
    if book.get("title") != "The Neural Wars: Fractured Code":
        violations.append({"code": "meta-title", "label": "book.title", "match": str(book.get("title")), "reason": "Book title must be 'The Neural Wars: Fractured Code'"})
    if "v7.1" not in str(book.get("edition", "")):
        violations.append({"code": "meta-edition", "label": "book.edition", "match": str(book.get("edition")), "reason": "Edition must reference Canon v7.1"})

    chapters = book.get("chapters")
    if isinstance(chapters, bool) or chapters != 15:
        violations.append({"code": "meta-chapters", "label": "book.chapters", "match": str(chapters), "reason": "Canon v7.1 requires exactly 15 chapters"})
    if book.get("has_epilogue") is not True:
        violations.append({"code": "meta-epilogue", "label": "book.has_epilogue", "match": str(book.get("has_epilogue")), "reason": "Canon v7.1 requires has_epilogue=true"})
    structure = str(book.get("structure", ""))
    if not re.search(r"\b15\s+chapters\s*\+\s*epilogue\b", structure, re.IGNORECASE):
        violations.append({"code": "meta-structure", "label": "book.structure", "match": structure, "reason": "book.structure must state '15 chapters + epilogue'"})

    release_year = str(book.get("release_year", "")).strip()
    if release_year != "2027":
        violations.append({"code": "meta-release-year", "label": "book.release_year", "match": release_year, "reason": "book.release_year must be strictly '2027'"})

    if pricing.get("currency") != "USD" or pricing.get("launch_week") != "$0.99" or pricing.get("regular") != "$3.99":
        violations.append(
            {
                "code": "meta-pricing",
                "label": "book.pricing",
                "match": json.dumps(dict(pricing), sort_keys=True),
                "reason": "Pricing must be USD $0.99 launch week / $3.99 regular",
            }
        )

    setting = str(book.get("setting", ""))
    if "Neo-Citania" not in setting or "2148" not in setting:
        violations.append({"code": "meta-setting", "label": "book.setting", "match": setting, "reason": "Setting must specify Neo-Citania, 2148"})

    synopsis = str(book.get("synopsis", ""))
    for token in ("Neo-Citania", "432 Hz", "528 Hz", "Mileo Chen", "Kora Vega", "Serpent's Coil", "Yggdrasil"):
        if token not in synopsis:
            violations.append({"code": "meta-synopsis-missing", "label": "book.synopsis", "match": token, "reason": f"Synopsis missing Canon v7.1 anchor {token!r}"})

    # Kora Vega canonical partner check (in both characters list and synopsis)
    char_by_name = {c.get("name"): c for c in characters if isinstance(c, Mapping) and isinstance(c.get("name"), str)}
    kora = char_by_name.get("Kora Vega")
    if not kora:
        violations.append({"code": "meta-kora-missing", "label": "characters", "match": "Kora Vega", "reason": "Missing Kora Vega character entry"})
    else:
        kora_blob = f"{kora.get('role', '')} {kora.get('canon_notes', '')}"
        if kora.get("age") != 24:
            violations.append({"code": "meta-kora-age", "label": "characters[Kora Vega].age", "match": str(kora.get("age")), "reason": "Kora Vega age must be 24 in Canon v7.1"})
        if not re.search(r"\bpartner\b", kora_blob, re.IGNORECASE) or not re.search(r"\bMileo\b", kora_blob, re.IGNORECASE):
            violations.append({"code": "meta-kora-partner", "label": "characters[Kora Vega]", "match": kora_blob, "reason": "Kora Vega must be described as Mileo Chen's partner"})

    if not re.search(r"Kora\s+Vega[^.!?\n]{0,120}\bpartner\b|\bpartner\b[^.!?\n]{0,120}Kora\s+Vega", synopsis, re.IGNORECASE):
        violations.append({"code": "meta-synopsis-kora-partner", "label": "book.synopsis", "match": "Kora Vega", "reason": "Synopsis must identify Kora Vega as partner"})

    mileo = char_by_name.get("Mileo Chen")
    if not mileo or mileo.get("age") != 32:
        violations.append({"code": "meta-mileo", "label": "characters[Mileo Chen]", "match": str(mileo), "reason": "Mileo Chen (age 32) required in characters"})
    sierra = char_by_name.get("Sierra Catalano")
    if not sierra or sierra.get("age") != 35:
        violations.append({"code": "meta-sierra", "label": "characters[Sierra Catalano]", "match": str(sierra), "reason": "Sierra Catalano (age 35) required in characters"})

    if ai_disc.get("visual_media_label") != "Made with AI":
        violations.append({"code": "meta-ai-label", "label": "ai_disclosure.visual_media_label", "match": str(ai_disc.get("visual_media_label")), "reason": "Visual AI disclosure label must be 'Made with AI'"})

    return violations


def _is_unsafe_zip_path(name: str) -> str | None:
    if not name or "\x00" in name:
        return "empty or NUL byte"
    if any(ord(ch) < 32 for ch in name):
        return "control character in path"
    if name.startswith(("/", "\\")):
        return "absolute path"
    if "\\" in name:
        return "backslash path separator"
    if re.match(r"^[A-Za-z]:", name):
        return "Windows drive letter"
    parts = name.split("/")
    if any(p == ".." for p in parts):
        return "path traversal (..)"
    return None


def _validate_image_magic(ext: str, data: bytes) -> str | None:
    if ext == ".png":
        return None if data.startswith(b"\x89PNG\r\n\x1a\n") else "PNG header mismatch"
    if ext in {".jpg", ".jpeg"}:
        return None if data.startswith(b"\xff\xd8\xff") else "JPEG header mismatch"
    if ext == ".webp":
        return None if (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP") else "WEBP header mismatch"
    if ext == ".svg":
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return "SVG is not valid UTF-8"
        if "<svg" not in text.lower():
            return "SVG missing <svg root element"
        if re.search(r"<script\b|javascript:|on[a-z]+\s*=", text, re.IGNORECASE):
            return "SVG contains active script/event handler"
        return None
    return f"unsupported image extension {ext}"


class LiteraryHtmlInspector(HTMLParser):
    """Lightweight HTML parser for inspecting forms, inputs, buttons, scripts, links, event handlers, and noscript blocks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.forms: list[dict[str, str]] = []
        self.form_inputs: list[list[dict[str, str]]] = []
        self.form_buttons: list[list[dict[str, str]]] = []
        self.form_noscripts: list[str] = []
        self.scripts: list[dict[str, str]] = []
        self.links: list[str] = []
        self.inline_event_handlers: list[tuple[str, str]] = []
        self.javascript_urls: list[tuple[str, str, str]] = []
        self._in_form = False
        self._in_noscript = False
        self._in_script = False
        self._script_attrs: dict[str, str] = {}
        self._script_body: list[str] = []
        self._noscript_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        t = tag.lower()
        for k, v in a.items():
            if k.startswith("on") and len(k) > 2:
                self.inline_event_handlers.append((t, k))
            if k in {"href", "src", "action", "formaction", "data"} and re.match(r"^\s*javascript\s*:", v, re.IGNORECASE):
                self.javascript_urls.append((t, k, v))
        if t == "html":
            self.html_lang = a.get("lang", "").strip() or None
        elif t == "form":
            self._in_form = True
            self.forms.append(a)
            self.form_inputs.append([])
            self.form_buttons.append([])
            self.form_noscripts.append("")
        elif t == "input" and self._in_form:
            self.form_inputs[-1].append(a)
        elif t == "button" and self._in_form:
            self.form_buttons[-1].append(a)
        elif t == "noscript" and self._in_form:
            self._in_noscript = True
            self._noscript_chunks = []
        elif t == "script":
            self._in_script = True
            self._script_attrs = a
            self._script_body = []
        elif t == "a" and a.get("href"):
            self.links.append(a["href"])

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "form" and self._in_form:
            self._in_form = False
        elif t == "noscript" and self._in_noscript:
            self._in_noscript = False
            self.form_noscripts[-1] += " " + "".join(self._noscript_chunks)
            self._noscript_chunks = []
        elif t == "script" and self._in_script:
            self._in_script = False
            entry = dict(self._script_attrs)
            entry["_body"] = "".join(self._script_body)
            self.scripts.append(entry)
            self._script_attrs = {}
            self._script_body = []

    def handle_data(self, data: str) -> None:
        if self._in_noscript:
            self._noscript_chunks.append(data)
        if self._in_script:
            self._script_body.append(data)


def _run_node_json(script: str) -> Any:
    res = subprocess.run(
        ["node", "-e", script],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise AssertionError(
            f"Node VM check failed (rc={res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return json.loads(res.stdout)


# ---------------------------------------------------------------------------
# 8 Focused Release-Blocking Tests
# ---------------------------------------------------------------------------


class TestPressKitAndCanonParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        build_res = subprocess.run(
            ["node", os.path.join(SITE_DIR, "build.mjs")],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if build_res.returncode != 0:
            raise AssertionError(
                f"node goalworld_site/build.mjs failed (rc={build_res.returncode}):\n"
                f"STDOUT:\n{build_res.stdout}\nSTDERR:\n{build_res.stderr}"
            )

        cls.press_meta_path = resolve_dist_artifact(
            DIST_DIR, ("assets/press-metadata.json", "press-metadata.json")
        )
        cls.press_zip_path = resolve_dist_artifact(
            DIST_DIR, ("assets/img/press/press-kit.zip", "press-kit.zip", "press/press-kit.zip")
        )
        cls.en_queue_path = resolve_dist_artifact(
            DIST_DIR, ("data/intent-queue-2027.json", "intent-queue-2027.json")
        )
        cls.es_queue_path = resolve_dist_artifact(
            DIST_DIR, ("data/intent-queue-es-2027.json", "intent-queue-es-2027.json")
        )

        with open(cls.press_meta_path, encoding="utf-8") as fh:
            cls.press_meta_raw = fh.read()
        cls.press_meta = json.loads(cls.press_meta_raw)

        with open(cls.en_queue_path, encoding="utf-8") as fh:
            cls.en_queue = json.loads(fh.read())
        with open(cls.es_queue_path, encoding="utf-8") as fh:
            cls.es_queue = json.loads(fh.read())

        cls.es_glossary = bp.load_glossary(ES_GLOSSARY_PATH)

    # 1. Press-Kit ZIP archive integrity, path-traversal guard, zero unexpected binaries/secrets
    def test_01_press_kit_zip_archive_security_and_integrity(self) -> None:
        self.assertGreater(os.path.getsize(self.press_zip_path), 0, "press-kit.zip must be non-empty")

        with zipfile.ZipFile(self.press_zip_path, "r") as zf:
            bad_crc = zf.testzip()
            self.assertIsNone(bad_crc, f"press-kit.zip CRC corruption detected at member: {bad_crc}")

            infos = zf.infolist()
            self.assertGreater(len(infos), 0, "press-kit.zip must contain files")

            seen_lower: set[str] = set()
            total_uncompressed = 0
            members: dict[str, bytes] = {}

            for info in infos:
                unsafe = _is_unsafe_zip_path(info.filename)
                self.assertIsNone(unsafe, f"Unsafe ZIP path {info.filename!r}: {unsafe}")

                unix_mode = info.external_attr >> 16
                self.assertFalse(stat.S_ISLNK(unix_mode), f"Symlink forbidden in press-kit.zip: {info.filename}")
                if unix_mode:
                    self.assertFalse(
                        stat.S_ISFIFO(unix_mode)
                        or stat.S_ISCHR(unix_mode)
                        or stat.S_ISBLK(unix_mode)
                        or stat.S_ISSOCK(unix_mode),
                        f"Special Unix device entry forbidden in press-kit.zip: {info.filename}",
                    )

                if info.is_dir():
                    continue

                norm_lower = info.filename.lower()
                self.assertNotIn(norm_lower, seen_lower, f"Duplicate/case-colliding ZIP entry: {info.filename}")
                seen_lower.add(norm_lower)

                base = os.path.basename(info.filename).lower()
                self.assertNotIn(base, FORBIDDEN_ZIP_FILENAMES, f"Forbidden filename in press-kit.zip: {info.filename}")
                self.assertFalse(
                    any(tok in base for tok in ("secret", "credential", "private", ".pem", ".key", "neo-veridia")),
                    f"Suspicious/legacy filename in press-kit.zip: {info.filename}",
                )

                ext = os.path.splitext(base)[1]
                self.assertIn(
                    ext,
                    ALLOWED_ZIP_EXTENSIONS,
                    f"Unexpected binary/file extension {ext!r} in press-kit.zip: {info.filename}",
                )

                self.assertGreater(info.file_size, 0, f"0-byte entry in press-kit.zip: {info.filename}")
                if info.file_size > 1024 * 1024 and info.compress_size > 0:
                    ratio = info.file_size / info.compress_size
                    self.assertLessEqual(ratio, MAX_ZIP_COMPRESSION_RATIO, f"Zip-bomb ratio on {info.filename}")

                data = zf.read(info)
                self.assertEqual(len(data), info.file_size, f"Decompressed size mismatch on {info.filename}")
                total_uncompressed += len(data)
                self.assertLessEqual(total_uncompressed, MAX_ZIP_TOTAL_BYTES, "press-kit.zip exceeds safety ceiling")

                for magic_label, magic_bytes in FORBIDDEN_BINARY_MAGICS:
                    self.assertFalse(
                        data.startswith(magic_bytes),
                        f"Unexpected binary ({magic_label}) detected in press-kit.zip member {info.filename}",
                    )

                if ext in IMAGE_ZIP_EXTENSIONS:
                    img_err = _validate_image_magic(ext, data)
                    self.assertIsNone(img_err, f"Invalid image asset {info.filename}: {img_err}")

                if ext in TEXT_ZIP_EXTENSIONS:
                    decoded = data.decode("utf-8")
                    for sec_code, sec_rx, sec_reason in SECRET_PATTERNS:
                        self.assertIsNone(
                            sec_rx.search(decoded),
                            f"Secret leak ({sec_code}: {sec_reason}) in press-kit.zip:{info.filename}",
                        )

                members[info.filename] = data

        # Core expected press assets & press-metadata.json exact parity with dist
        required_members = {
            "press-kit/press-metadata.json",
            "press-kit/goalworld-logo.svg",
            "press-kit/goalworld-logo-512.png",
            "press-kit/press-hero-neo-citania.jpg",
            "press-kit/press-cover-fractured-code.jpg",
            "press-kit/press-keyframe-severing.jpg",
        }
        self.assertTrue(
            required_members.issubset(members.keys()),
            f"Missing core press-kit members: {sorted(required_members - set(members.keys()))}",
        )
        zipped_meta = json.loads(members["press-kit/press-metadata.json"].decode("utf-8"))
        self.assertEqual(zipped_meta, self.press_meta, "press-kit/press-metadata.json drifted from dist press-metadata.json")

    # 2. Every text/JSON/SVG inside press-kit.zip passes Canon v7.1 + brand-separation checks
    def test_02_press_kit_zip_text_and_json_canon_v71_and_brand_wall(self) -> None:
        scanned_text_entries = 0
        with zipfile.ZipFile(self.press_zip_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                ext = os.path.splitext(info.filename.lower())[1]
                if ext not in TEXT_ZIP_EXTENSIONS:
                    continue
                scanned_text_entries += 1
                raw_text = zf.read(info).decode("utf-8")
                self.assertTrue(raw_text.strip(), f"Text member in press-kit.zip is empty: {info.filename}")

                # Scan raw text AND decoded JSON string blob (defeats \uXXXX escapes)
                violations = validate_canon_and_brand_text(raw_text, label=f"press-kit.zip:{info.filename}")
                if ext == ".json":
                    parsed = json.loads(raw_text)
                    violations.extend(
                        validate_canon_and_brand_text(
                            lcc.json_text_blob(parsed),
                            label=f"press-kit.zip:{info.filename}(decoded)",
                        )
                    )
                    if os.path.basename(info.filename) == "press-metadata.json":
                        violations.extend(validate_press_metadata(parsed))

                self.assertEqual(
                    [],
                    violations,
                    f"Canon v7.1 / brand-separation violation(s) in press-kit.zip:{info.filename}: {violations}",
                )

        self.assertGreaterEqual(scanned_text_entries, 2, "Expected at least press-metadata.json and goalworld-logo.svg inside press-kit.zip")

        # Cross-verify against launch_readiness_gate's strict press_kit_zip gate
        gate = lrg.run_gate_press_kit_zip(DIST_DIR, strict=True, explicit_zip=self.press_zip_path)
        gate_dict = gate.to_dict()
        self.assertEqual("PASS", gate.status, f"launch_readiness_gate press_kit_zip failed: {gate_dict['findings']}")
        self.assertEqual(0, gate_dict["errors"])
        self.assertEqual(0, gate_dict["warnings"])
        self.assertEqual([], gate_dict["findings"])

    # 3. dist/assets/press-metadata.json Canon v7.1 contract
    def test_03_press_metadata_json_canon_v71_contract(self) -> None:
        violations = validate_press_metadata(self.press_meta)
        self.assertEqual([], violations, f"press-metadata.json failed Canon v7.1 contract: {violations}")

        book = self.press_meta["book"]
        self.assertEqual(15, book["chapters"])
        self.assertTrue(book["has_epilogue"])
        self.assertEqual("15 chapters + epilogue", book["structure"])
        self.assertEqual("$0.99", book["pricing"]["launch_week"])
        self.assertEqual("$3.99", book["pricing"]["regular"])
        self.assertEqual("2027", book["release_year"])

        # Explicit check: Kora Vega is Mileo Chen's partner, never sister/hermana
        kora = next((c for c in self.press_meta["characters"] if c.get("name") == "Kora Vega"), None)
        self.assertIsNotNone(kora)
        self.assertIn("partner", kora["role"].lower())
        self.assertIn("mileo chen", kora["role"].lower())
        self.assertNotRegex(self.press_meta_raw, r"\b(?:sister|sibling|hermana|Kora\s+Chen)\b", re.IGNORECASE)

        # Verify every URL in press-metadata.json (book.urls + assets + portraits) resolves to a real dist/ file
        urls_to_check: list[tuple[str, str]] = []
        for k, v in (book.get("urls") or {}).items():
            urls_to_check.append((f"book.urls.{k}", str(v)))
        for k, v in (self.press_meta.get("assets") or {}).items():
            if isinstance(v, Mapping):
                for pk, pv in v.items():
                    urls_to_check.append((f"assets.{k}.{pk}", str(pv)))
            else:
                urls_to_check.append((f"assets.{k}", str(v)))
        self.assertGreaterEqual(len(urls_to_check), 10, "Expected >=10 URLs in press-metadata.json")
        for field_label, url in urls_to_check:
            parsed = urllib.parse.urlsplit(url)
            self.assertEqual("https", parsed.scheme, f"press-metadata.json {field_label} must use https: {url}")
            self.assertEqual("goalworld.fun", parsed.netloc, f"press-metadata.json {field_label} must be same-origin: {url}")
            rel = parsed.path.lstrip("/")
            self.assertTrue(
                os.path.isfile(os.path.join(DIST_DIR, rel)),
                f"press-metadata.json {field_label} resolves to missing dist/{rel}",
            )

        # Verify public dist/press.html copy also complies with Canon v7.1, pricing, Kora partner & Made with AI
        with open(os.path.join(DIST_DIR, "press.html"), encoding="utf-8") as fh:
            press_html = fh.read()
        press_text = re.sub(r"<script\b[^>]*>[\s\S]*?</script>|<style\b[^>]*>[\s\S]*?</style>|<[^>]+>", " ", press_html)
        press_text = html_lib.unescape(press_text)
        self.assertEqual([], validate_canon_and_brand_text(press_text, label="dist/press.html"))
        self.assertIn("$0.99", press_text)
        self.assertIn("$3.99", press_text)
        self.assertIn("2027", press_text)
        self.assertIn("Made with AI", press_text)
        self.assertRegex(press_text, r"Kora\s+Vega[^.]{0,80}\bpartner\b", "press.html must identify Kora Vega as partner")

    # 4. EN/ES Intent-Queue structural, card-count, ID, reel, and URL/ref parity
    def test_04_intent_queue_en_es_structural_and_id_parity(self) -> None:
        # Built dist queues must match checked-in src/data queues verbatim
        for rel, built in (
            ("data/intent-queue-2027.json", self.en_queue),
            ("data/intent-queue-es-2027.json", self.es_queue),
        ):
            with open(os.path.join(SRC_DIR, rel), encoding="utf-8") as fh:
                self.assertEqual(json.load(fh), built, f"dist/{rel} drifted from src/{rel}")

        # Top-level metadata parity
        for key, expected in (
            ("canon_version", "7.1"),
            ("author", "Nico Pez"),
            ("release_window", "2027"),
            ("kit_form_id", KIT_FORM_ID),
            ("approval_policy", "human-tap-only-zero-autopost"),
            ("attribution_policy", "zero-cookie-query-ref"),
        ):
            self.assertEqual(expected, self.en_queue.get(key), f"EN queue {key} mismatch")
            self.assertEqual(expected, self.es_queue.get(key), f"ES queue {key} mismatch")

        self.assertEqual({"launch_week": "$0.99", "regular": "$3.99"}, self.en_queue.get("pricing"))
        self.assertEqual({"launch_week": "$0.99", "regular": "$3.99"}, self.es_queue.get("pricing"))
        self.assertEqual("15 chapters + epilogue", self.en_queue.get("structure"))
        self.assertEqual("15 capítulos + epílogo", self.es_queue.get("structure"))
        self.assertEqual("es", self.es_queue.get("language"))

        en_cards = self.en_queue.get("cards", [])
        es_cards = self.es_queue.get("cards", [])
        self.assertGreaterEqual(len(en_cards), 12, "Expected full 12-card EN intent queue")
        self.assertEqual(len(en_cards), len(es_cards), "EN and ES intent queues must have equal card counts")

        # Unique IDs and unique ref slugs within each queue AND globally across EN + ES
        en_ids = [c["id"] for c in en_cards]
        es_ids = [c["id"] for c in es_cards]
        self.assertEqual(len(en_ids), len(set(en_ids)), "Duplicate EN card IDs")
        self.assertEqual(len(es_ids), len(set(es_ids)), "Duplicate ES card IDs")
        self.assertEqual(set(), set(en_ids) & set(es_ids), "EN and ES card IDs must not collide")

        en_refs = [c["ref"] for c in en_cards]
        es_refs = [c["ref"] for c in es_cards]
        self.assertEqual(len(en_refs), len(set(en_refs)), "Duplicate EN ref slugs")
        self.assertEqual(len(es_refs), len(set(es_refs)), "Duplicate ES ref slugs")
        self.assertEqual(set(), set(en_refs) & set(es_refs), "EN and ES ref slugs must be disjoint")

        # 1-to-1 reel_id + channel parity between EN and ES cards, plus URL/?ref= & X 280-char bounds
        self.assertEqual([c["reel_id"] for c in en_cards], [c["reel_id"] for c in es_cards])
        self.assertEqual([c["channel"] for c in en_cards], [c["channel"] for c in es_cards])

        for lang_tag, cards in (("en", en_cards), ("es", es_cards)):
            for card in cards:
                cid = card["id"]
                parsed = urllib.parse.urlsplit(card["target_url"])
                self.assertEqual("https", parsed.scheme, f"{cid}: target_url must use https")
                self.assertEqual("goalworld.fun", parsed.netloc, f"{cid}: target_url must stay on goalworld.fun")
                if lang_tag == "es":
                    self.assertTrue(
                        parsed.path.startswith("/es/"),
                        f"{cid}: ES intent card must target /es/* surface, got {card['target_url']}",
                    )
                else:
                    self.assertFalse(
                        parsed.path.startswith("/es/"),
                        f"{cid}: EN intent card must target EN surface, got {card['target_url']}",
                    )

                # Every target_url must resolve to BOTH a canonical .html file AND extensionless mirror in dist/
                clean_slug = parsed.path.strip("/")
                self.assertTrue(clean_slug, f"{cid}: empty target_url path")
                self.assertFalse(parsed.path.endswith("/"), f"{cid}: unexpected trailing slash in target_url: {card['target_url']}")
                self.assertTrue(
                    os.path.isfile(os.path.join(DIST_DIR, f"{clean_slug}.html")),
                    f"{cid}: target_url does not resolve to dist/{clean_slug}.html",
                )
                self.assertTrue(
                    os.path.isfile(os.path.join(DIST_DIR, clean_slug, "index.html")),
                    f"{cid}: target_url missing extensionless mirror dist/{clean_slug}/index.html",
                )

                # Reject raw HTML tags / script markup inside intent-queue text fields
                for field_name in ("reel_title", "craft_note", "pillar", "x_post", "meta_threads_copy", "cta_label"):
                    val = str(card.get(field_name, ""))
                    self.assertNotRegex(
                        val,
                        r"<\s*/?\s*(?:script|iframe|img|svg|object|embed|style|a)\b|javascript\s*:",
                        f"{cid}.{field_name}: suspicious HTML/script payload in intent queue copy",
                    )

                expected_tracked = f"{card['target_url']}?ref={card['ref']}"
                self.assertIn(expected_tracked, card["x_post"], f"{cid}: x_post missing tracked URL {expected_tracked}")
                self.assertIn(expected_tracked, card["meta_threads_copy"], f"{cid}: meta_threads_copy missing tracked URL")
                self.assertLessEqual(
                    ideck.count_x_weighted_chars(card["x_post"]),
                    ideck.X_MAX_WEIGHTED_CHARS,
                    f"{cid}: x_post exceeds X 280-char t.co weighted limit",
                )

        # Verify consistent EN/ES pricing formatting ($0.99 and $3.99 present in both queues)
        for q_label, q_cards in (("EN", en_cards), ("ES", es_cards)):
            joined_copy = "\n".join(f"{c['x_post']}\n{c['meta_threads_copy']}" for c in q_cards)
            self.assertIn("$0.99", joined_copy, f"{q_label} intent queue missing $0.99 launch pricing")
            self.assertIn("$3.99", joined_copy, f"{q_label} intent queue missing $3.99 regular pricing")
            self.assertNotIn("$0,99", joined_copy, f"{q_label} intent queue must use consistent '$0.99' decimal formatting")
            self.assertNotIn("$3,99", joined_copy, f"{q_label} intent queue must use consistent '$3.99' decimal formatting")

    # 5. EN/ES Intent-Queue Canon v7.1 copy, bilingual glossary & zero cross-brand leaks
    def test_05_intent_queue_en_es_canon_v71_and_zero_brand_leaks(self) -> None:
        for label, queue in (("intent-queue-2027.json", self.en_queue), ("intent-queue-es-2027.json", self.es_queue)):
            compiled, issues, summary = ideck.validate_queue(queue)
            self.assertEqual(len(queue["cards"]), len(compiled), f"{label}: all cards must compile cleanly")
            self.assertEqual(0, summary["errors"], f"{label}: intent_deck errors: {[i.to_dict() for i in issues]}")
            self.assertEqual(0, summary["warnings"], f"{label}: intent_deck warnings: {[i.to_dict() for i in issues]}")

            blob = lcc.json_text_blob(queue)
            violations = validate_canon_and_brand_text(blob, label=label)
            self.assertEqual([], violations, f"{label}: Canon v7.1 / brand-wall violations: {violations}")

            for card in queue["cards"]:
                if card.get("visual_asset"):
                    self.assertIn("Made with AI", card.get("craft_note", ""), f"{card['id']}: missing 'Made with AI' in craft_note")
                    self.assertIn("Made with AI", card.get("x_post", ""), f"{card['id']}: missing 'Made with AI' in x_post")

        # Verify Kora Vega cards explicitly use partner (EN) / pareja (ES)
        en_kora_blob = " ".join(
            f"{c['reel_title']} {c['x_post']} {c['meta_threads_copy']}"
            for c in self.en_queue["cards"]
            if "Kora Vega" in f"{c['reel_title']} {c['x_post']} {c['meta_threads_copy']}"
        )
        es_kora_blob = " ".join(
            f"{c['reel_title']} {c['x_post']} {c['meta_threads_copy']}"
            for c in self.es_queue["cards"]
            if "Kora Vega" in f"{c['reel_title']} {c['x_post']} {c['meta_threads_copy']}"
        )
        self.assertRegex(en_kora_blob, r"\bpartner\b", "EN Kora Vega cards must establish partner relationship")
        self.assertRegex(es_kora_blob, r"\bpareja\b", "ES Kora Vega cards must establish pareja relationship")

        # Full Spanish glossary, forbidden ES canon rules & neutral register audit on ES queue
        es_copy_blob = "\n".join(
            f"{c['reel_title']}\n{c['craft_note']}\n{c['pillar']}\n{c['x_post']}\n{c['meta_threads_copy']}\n{c['cta_label']}"
            for c in self.es_queue["cards"]
        )
        forbidden_es = bp._check_forbidden_es_rules("intent-queue-es-2027.json", es_copy_blob, self.es_glossary)
        self.assertEqual([], [f.to_dict() for f in forbidden_es], "ES intent queue triggered forbidden ES Canon rules")
        _, _, gloss_hits = bp._check_glossary_compliance("intent-queue-es-2027.json", "", es_copy_blob, self.es_glossary)
        self.assertEqual([], [f.to_dict() for f in gloss_hits], "ES intent queue triggered glossary drift")
        reg_hits = bp._check_register_consistency("intent-queue-es-2027.json", es_copy_blob, self.es_glossary, target_register="neutral")
        self.assertEqual([], [f.to_dict() for f in reg_hits], "ES intent queue triggered register drift")

    # 6. Kit form 10366763 HTML integrity & lang binding across EN/ES literary pages
    def test_06_kit_form_10366763_en_es_html_integrity_and_lang_binding(self) -> None:
        form_pages = (
            ("book.html", "en", "en", None),
            ("book/index.html", "en", "en", None),
            ("reader.html", "en", "en", "reader-page"),
            ("reader/index.html", "en", "en", "reader-page"),
            ("es/book.html", "es", "es", "es-book-page"),
            ("es/book/index.html", "es", "es", "es-book-page"),
        )

        for rel, expected_html_lang, expected_form_lang, expected_source in form_pages:
            full_path = os.path.join(DIST_DIR, rel)
            self.assertTrue(os.path.isfile(full_path), f"Missing built literary page: dist/{rel}")
            with open(full_path, encoding="utf-8") as fh:
                raw_html = fh.read()

            doc = LiteraryHtmlInspector()
            doc.feed(raw_html)
            self.assertEqual(expected_html_lang, doc.html_lang, f"dist/{rel}: unexpected <html lang>")

            waitlist_forms = [
                (idx, f) for idx, f in enumerate(doc.forms) if "data-waitlist-form" in f or "data-kit-endpoint" in f
            ]
            self.assertEqual(1, len(waitlist_forms), f"dist/{rel}: expected exactly 1 Kit waitlist form")
            f_idx, form = waitlist_forms[0]

            self.assertEqual(KIT_ENDPOINT, form.get("data-kit-endpoint"), f"dist/{rel}: wrong data-kit-endpoint")
            self.assertEqual(KIT_ENDPOINT, form.get("action"), f"dist/{rel}: wrong form action")
            self.assertEqual("post", form.get("method", "").lower(), f"dist/{rel}: form method must be post")
            self.assertEqual(KIT_FORM_ID, form.get("data-sv-form"), f"dist/{rel}: wrong data-sv-form ID")
            self.assertEqual(KIT_UID, form.get("data-uid"), f"dist/{rel}: wrong data-uid")

            if expected_form_lang is not None:
                self.assertEqual(expected_form_lang, form.get("data-waitlist-lang"), f"dist/{rel}: wrong data-waitlist-lang")
            if expected_source is not None:
                self.assertEqual(expected_source, form.get("data-waitlist-source"), f"dist/{rel}: wrong data-waitlist-source")
            if expected_html_lang == "es":
                self.assertEqual("es-book", form.get("data-page-slug"), f"dist/{rel}: ES form must declare data-page-slug='es-book'")

            inputs = doc.form_inputs[f_idx]
            email_inputs = [i for i in inputs if i.get("type") == "email" and i.get("name") == "email_address" and "required" in i]
            arc_inputs = [i for i in inputs if i.get("type") == "checkbox" and i.get("name") == "arc_interest" and i.get("value") == "yes"]
            self.assertEqual(1, len(email_inputs), f"dist/{rel}: missing required email_address input")
            self.assertEqual(1, len(arc_inputs), f"dist/{rel}: missing optional arc_interest checkbox")

            # Submit button must exist and never override formaction/formmethod (no form hijacking)
            buttons = doc.form_buttons[f_idx]
            submit_btns = [b for b in buttons if b.get("type", "submit").lower() == "submit"]
            self.assertEqual(1, len(submit_btns), f"dist/{rel}: expected exactly 1 submit button inside Kit form")
            for btn in buttons:
                self.assertNotIn("formaction", btn, f"dist/{rel}: forbidden formaction override on waitlist button")
                self.assertNotIn("formmethod", btn, f"dist/{rel}: forbidden formmethod override on waitlist button")
            self.assertEqual([], doc.inline_event_handlers, f"dist/{rel}: inline on*= event handlers forbidden")
            self.assertEqual([], doc.javascript_urls, f"dist/{rel}: javascript: URLs forbidden")

            noscript_text = doc.form_noscripts[f_idx].lower()
            self.assertIn("kit", noscript_text, f"dist/{rel}: noscript fallback should mention Kit")
            self.assertRegex(
                noscript_text,
                r"confirm(?:ation|aci[oó]n)",
                f"dist/{rel}: noscript fallback must preserve double opt-in confirmation guidance",
            )

        # Other literary pages must never embed stray/wrong Kit form IDs and must route waitlist CTAs cleanly
        other_literary = (
            ("universe.html", "en", "/book.html#waitlist"),
            ("es/universe.html", "es", "/es/book.html#waitlist"),
            ("dossier.html", "en", "/book.html#waitlist"),
            ("press.html", "en", None),
        )
        for rel, expected_lang, expected_waitlist_link in other_literary:
            with open(os.path.join(DIST_DIR, rel), encoding="utf-8") as fh:
                raw_html = fh.read()
            doc = LiteraryHtmlInspector()
            doc.feed(raw_html)
            self.assertEqual(expected_lang, doc.html_lang, f"dist/{rel}: unexpected <html lang>")
            # No mismatched Kit form ID anywhere in raw markup
            kit_ids = set(re.findall(r"app\.kit\.com/forms/(\d+)/subscriptions", raw_html))
            self.assertTrue(kit_ids <= {KIT_FORM_ID}, f"dist/{rel}: unexpected Kit form IDs {kit_ids}")
            if expected_waitlist_link:
                self.assertIn(expected_waitlist_link, doc.links, f"dist/{rel}: missing CTA link to {expected_waitlist_link}")

    # 7. Runtime ?ref= attribution & fields[lang] (en vs es) + zero cookie-setting scripts
    def test_07_kit_ref_attribution_fields_lang_runtime_and_zero_cookie_scripts(self) -> None:
        # A. Static zero-cookie & zero-third-party-script audit across ALL EN/ES literary pages & JS bundles
        literary_html_paths = (
            "book.html", "book/index.html",
            "reader.html", "reader/index.html",
            "universe.html", "universe/index.html",
            "dossier.html", "dossier/index.html",
            "press.html", "press/index.html",
            "es/book.html", "es/book/index.html",
            "es/universe.html", "es/universe/index.html",
        )
        for rel in literary_html_paths:
            with open(os.path.join(DIST_DIR, rel), encoding="utf-8") as fh:
                raw_html = fh.read()
            doc = LiteraryHtmlInspector()
            doc.feed(raw_html)
            self.assertEqual([], doc.inline_event_handlers, f"dist/{rel}: inline on*= event handlers forbidden")
            self.assertEqual([], doc.javascript_urls, f"dist/{rel}: javascript: URLs forbidden")
            for script in doc.scripts:
                src = script.get("src", "").strip()
                stype = script.get("type", "").strip().lower()
                body = script.get("_body", "")
                if src:
                    self.assertTrue(
                        src.startswith("/assets/js/"),
                        f"dist/{rel}: external/non-first-party script forbidden on literary page: {src}",
                    )
                else:
                    self.assertIn(
                        stype,
                        {"application/ld+json", "application/json"},
                        f"dist/{rel}: inline executable <script> forbidden (found type={stype!r})",
                    )
                for code, rx, reason in COOKIE_OR_TRACKER_PATTERNS:
                    self.assertIsNone(rx.search(src), f"dist/{rel}: {code} ({reason}) in script src={src!r}")
                    if stype not in {"application/ld+json", "application/json"}:
                        self.assertIsNone(rx.search(body), f"dist/{rel}: {code} ({reason}) in inline script")

        js_dir = os.path.join(DIST_DIR, "assets", "js")
        js_files = sorted(fn for fn in os.listdir(js_dir) if fn.endswith(".js"))
        self.assertIn("site.js", js_files)
        for fn in js_files:
            with open(os.path.join(js_dir, fn), encoding="utf-8") as fh:
                js_src = fh.read()
            for code, rx, reason in COOKIE_OR_TRACKER_PATTERNS:
                self.assertIsNone(rx.search(js_src), f"dist/assets/js/{fn}: forbidden {code} ({reason})")

        site_js_path = os.path.join(js_dir, "site.js")
        with open(site_js_path, encoding="utf-8") as fh:
            site_js_src = fh.read()
        for forbidden_api in ("document.cookie", "cookieStore", "localStorage", "sessionStorage", "indexedDB"):
            self.assertNotIn(forbidden_api, site_js_src, f"site.js must remain stateless (no {forbidden_api})")

        # B. Live Node VM execution of dist/assets/js/site.js verifying ?ref= attribution,
        #    fields[lang] (en vs es), Kit 10366763 POST target, and zero cookie mutations
        node_script = f"""
const fs = require("node:fs");
const vm = require("node:vm");
const code = fs.readFileSync({json.dumps(site_js_path)}, "utf8");

async function runCase(cfg) {{
  let cookieTouched = false;
  const fetches = [];
  let submitHandler = null;

  class FakeFormData {{
    constructor() {{ this.entries = {{}}; }}
    append(k, v) {{ this.entries[String(k)] = String(v); }}
  }}

  const emailEl = {{
    value: cfg.email,
    attrs: {{}},
    setAttribute(k, v) {{ this.attrs[k] = v; }},
    removeAttribute(k) {{ delete this.attrs[k]; }},
    addEventListener() {{}},
    focus() {{}},
  }};
  const arcEl = {{ checked: !!cfg.arc }};
  const submitBtn = {{ disabled: false, textContent: "Submit" }};
  const statusEl = {{ hidden: true, className: "", textContent: "", appendChild() {{}} }};
  const form = {{
    getAttribute(k) {{ return Object.prototype.hasOwnProperty.call(cfg.formAttrs, k) ? cfg.formAttrs[k] : null; }},
    querySelector(sel) {{
      if (sel === 'input[type="email"]') return emailEl;
      if (sel === 'input[type="checkbox"]') return arcEl;
      if (sel === 'button[type="submit"]') return submitBtn;
      if (sel === '[data-waitlist-status]') return statusEl;
      return null;
    }},
    addEventListener(ev, fn) {{ if (ev === "submit") submitHandler = fn; }},
    reset() {{}},
  }};

  const doc = {{
    documentElement: {{ lang: cfg.htmlLang, clientHeight: 900 }},
    querySelector(sel) {{ return sel === "[data-waitlist-form]" ? form : null; }},
    querySelectorAll() {{ return []; }},
    getElementById() {{ return null; }},
    createElement() {{ return {{ href: "", textContent: "", rel: "", appendChild() {{}} }}; }},
    createTextNode(t) {{ return {{ text: t }}; }},
    addEventListener() {{}},
  }};
  Object.defineProperty(doc, "cookie", {{
    get() {{ cookieTouched = true; return ""; }},
    set() {{ cookieTouched = true; throw new Error("Cookie write attempted!"); }},
  }});

  const win = {{
    location: {{ pathname: cfg.pathname, search: cfg.search }},
    innerHeight: 900,
    addEventListener() {{}},
    requestAnimationFrame(fn) {{ return 1; }},
    setTimeout(fn) {{ return 1; }},
  }};

  const sandbox = {{
    window: win,
    globalThis: win,
    document: doc,
    FormData: FakeFormData,
    URLSearchParams,
    fetch: (url, opts) => {{
      fetches.push({{ url, method: opts.method, fields: opts.body.entries }});
      return Promise.resolve({{ ok: true, status: 200, json: () => Promise.resolve({{ status: "success" }}) }});
    }},
  }};
  sandbox.self = win;
  vm.runInNewContext(code, sandbox);

  if (!submitHandler) throw new Error("waitlist submit handler not attached");
  submitHandler({{ preventDefault() {{}} }});
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));
  return {{
    name: cfg.name,
    cookieTouched,
    fetches,
    resolvedDirect: win.GWAttribution.resolveSource(cfg.search, cfg.pathname, cfg.formAttrs["data-waitlist-source"] || "book-page", cfg.formAttrs["data-page-slug"] || ""),
  }};
}}

(async () => {{
  const cases = [
    {{
      name: "en_book_ref",
      htmlLang: "en",
      pathname: "/book.html",
      search: "?ref=x-h01",
      email: "reader@example.com",
      arc: true,
      formAttrs: {{ "data-kit-endpoint": {json.dumps(KIT_ENDPOINT)}, "data-waitlist-lang": "en" }},
    }},
    {{
      name: "en_book_default",
      htmlLang: "en",
      pathname: "/book.html",
      search: "",
      email: "reader@example.com",
      arc: false,
      formAttrs: {{ "data-kit-endpoint": {json.dumps(KIT_ENDPOINT)}, "data-waitlist-lang": "en" }},
    }},
    {{
      name: "en_reader_ref",
      htmlLang: "en",
      pathname: "/reader.html",
      search: "?ref=reel-r05",
      email: "reader@example.com",
      arc: false,
      formAttrs: {{ "data-kit-endpoint": {json.dumps(KIT_ENDPOINT)}, "data-waitlist-source": "reader-page" }},
    }},
    {{
      name: "es_book_ref",
      htmlLang: "es",
      pathname: "/es/book.html",
      search: "?ref=es-h03",
      email: "lector@ejemplo.com",
      arc: true,
      formAttrs: {{
        "data-kit-endpoint": {json.dumps(KIT_ENDPOINT)},
        "data-waitlist-lang": "es",
        "data-waitlist-source": "es-book-page",
        "data-page-slug": "es-book",
      }},
    }},
    {{
      name: "es_book_default",
      htmlLang: "es",
      pathname: "/es/book.html",
      search: "",
      email: "lector@ejemplo.com",
      arc: false,
      formAttrs: {{
        "data-kit-endpoint": {json.dumps(KIT_ENDPOINT)},
        "data-waitlist-lang": "es",
        "data-waitlist-source": "es-book-page",
        "data-page-slug": "es-book",
      }},
    }},
    {{
      name: "hostile_ref_and_lang_sanitized",
      htmlLang: "en",
      pathname: "/book.html",
      search: "?ref=pii@example.com",
      email: "reader@example.com",
      arc: false,
      formAttrs: {{ "data-kit-endpoint": {json.dumps(KIT_ENDPOINT)}, "data-waitlist-lang": "fr;alert(1)" }},
    }},
    {{
      name: "xss_ref_and_hostile_default_source_sanitized",
      htmlLang: "en",
      pathname: "/book.html",
      search: "?ref=%22%3E%3Cscript%3Ealert(1)%3C%2Fscript%3E",
      email: "reader@example.com",
      arc: false,
      formAttrs: {{
        "data-kit-endpoint": {json.dumps(KIT_ENDPOINT)},
        "data-waitlist-lang": "en",
        "data-waitlist-source": "evil\\"><script>alert(1)</script>",
      }},
    }},
    {{
      name: "tampered_non_kit_endpoint_blocked",
      htmlLang: "en",
      pathname: "/book.html",
      search: "?ref=x-h01",
      email: "reader@example.com",
      arc: true,
      formAttrs: {{
        "data-kit-endpoint": "https://evil.example/forms/10366763/subscriptions",
        "data-waitlist-lang": "en",
      }},
    }},
  ];
  const results = [];
  for (const c of cases) results.push(await runCase(c));
  console.log(JSON.stringify(results));
}})();
"""
        results = {row["name"]: row for row in _run_node_json(node_script)}

        expected_matrix = {
            "en_book_ref": ("book:x-h01", "en", "yes"),
            "en_book_default": ("book-page", "en", "no"),
            "en_reader_ref": ("reader:reel-r05", "en", "no"),
            "es_book_ref": ("es-book:es-h03", "es", "yes"),
            "es_book_default": ("es-book-page", "es", "no"),
            "hostile_ref_and_lang_sanitized": ("book-page", "en", "no"),
            "xss_ref_and_hostile_default_source_sanitized": ("book:scriptalert1script", "en", "no"),
        }
        for case_name, (exp_source, exp_lang, exp_arc) in expected_matrix.items():
            row = results[case_name]
            self.assertFalse(row["cookieTouched"], f"{case_name}: site.js must never read or set document.cookie")
            self.assertEqual(1, len(row["fetches"]), f"{case_name}: expected exactly 1 Kit POST")
            req = row["fetches"][0]
            self.assertEqual(KIT_ENDPOINT, req["url"])
            self.assertEqual("POST", req["method"])
            fields = req["fields"]
            self.assertEqual(exp_source, fields["fields[source]"], f"{case_name}: fields[source] mismatch")
            self.assertEqual(exp_lang, fields["fields[lang]"], f"{case_name}: fields[lang] mismatch")
            self.assertEqual("fc-v71-2027", fields["fields[funnel]"], f"{case_name}: fields[funnel] mismatch")
            self.assertEqual(exp_arc, fields["fields[arc_interest]"], f"{case_name}: fields[arc_interest] mismatch")
            self.assertNotRegex(fields["fields[source]"], r"[<>\"'`;\s]", f"{case_name}: unsanitized chars in fields[source]")

        # Untrusted non-Kit endpoint must NEVER transmit email via fetch
        blocked = results["tampered_non_kit_endpoint_blocked"]
        self.assertFalse(blocked["cookieTouched"])
        self.assertEqual([], blocked["fetches"], "site.js must refuse to POST email to non-Kit endpoint")

    # 8. Fail-closed probe: validator rejects every banned store, Unicode/entity evasion, crypto leak, Kora drift, exact dates & wrong prices
    def test_08_fail_closed_probe_rejects_banned_store_crypto_and_kora_sister(self) -> None:
        # Sanity control: untouched live press-metadata.json passes with 0 violations
        self.assertEqual([], validate_press_metadata(copy.deepcopy(self.press_meta)))

        # Probe A: each banned store tested INDIVIDUALLY (no single keyword masking another) + Unicode/entity obfuscations
        for store_phrase, expected_code in (
            ("Available via Amazon in 2027.", "store-amazon"),
            ("Reader edition for Kindle in 2027.", "store-kindle"),
            ("Published through KDP in 2027.", "store-kdp"),
            ("Coming to Barnes & Noble in 2027.", "store-barnes-noble"),
            ("Coming to Barnes &amp; Noble in 2027.", "store-barnes-noble"),
            ("Coming to Apple Books in 2027.", "store-apple-books"),
            ("Direct download via Gumroad in 2027.", "store-gumroad"),
            ("Coming to Kobo in 2027.", "store-kobo"),
            ("A\u200bmazon release in 2027.", "store-amazon"),
            ("&#75;obo release in 2027.", "store-kobo"),
            ("Pre\u2011orders open for 2027.", "claim-preorder"),
            ("Preventas abiertas para 2027.", "claim-preorder"),
            ("Disponible hoy en todo el mundo.", "claim-available-now"),
        ):
            bad_store = copy.deepcopy(self.press_meta)
            bad_store["book"]["synopsis"] = bad_store["book"]["synopsis"] + " " + store_phrase
            hits = validate_press_metadata(bad_store)
            codes = {h["code"] for h in hits}
            self.assertIn(expected_code, codes, f"Fail-closed probe missed banned store/claim {store_phrase!r}: {hits}")

        # Probe B: each crypto / cross-brand leak tested individually
        for leak_phrase, expected_code in (
            ("Backed by GoalChain.", "brand-goalchain"),
            ("Built on Solana.", "brand-solana"),
            ("Includes a crypto perk.", "brand-crypto"),
            ("Utility token drop.", "brand-token"),
            ("Connect your wallet.", "brand-wallet"),
        ):
            bad_brand = copy.deepcopy(self.press_meta)
            bad_brand["author"]["bio"] = bad_brand["author"]["bio"] + " " + leak_phrase
            hits = validate_press_metadata(bad_brand)
            codes = {h["code"] for h in hits}
            self.assertIn(expected_code, codes, f"Fail-closed probe missed crypto/brand leak {leak_phrase!r}: {hits}")

        # Probe C: each Kora Vega drift variant tested individually (incl. Unicode zero-width bypass)
        for bad_kora_role in (
            "Unlinked Fractured Operative and Mileo Chen's sister",
            "Operativa sin vínculo y hermana de Mileo Chen",
            "Kora Chen, unlinked operative in Tunnel Six",
            "Kora\u200b Chen, unlinked operative in Tunnel Six",
            "Mileo's younger sibling in Tunnel Six",
        ):
            bad_kora = copy.deepcopy(self.press_meta)
            for char in bad_kora["characters"]:
                if char.get("name") == "Kora Vega":
                    char["role"] = bad_kora_role
            hits = validate_press_metadata(bad_kora)
            codes = {h["code"] for h in hits}
            self.assertIn(
                "canon-kora-sister",
                codes,
                f"Fail-closed probe missed Kora sister/hermana drift {bad_kora_role!r}: {hits}",
            )

        # Probe D: exact 2027 launch dates (EN, ES, ISO, month-only, quarter) all fail closed
        for bad_date_phrase, expected_code in (
            ("March 15, 2027", "date-exact-month-day-2027"),
            ("8 de febrero de 2027", "date-exact-month-day-2027"),
            ("2027-02-08", "date-exact-iso-2027"),
            ("February 2027", "date-exact-month-season-2027"),
            ("Q1 2027", "date-exact-quarter-2027"),
        ):
            bad_date = copy.deepcopy(self.press_meta)
            bad_date["book"]["release_year"] = bad_date_phrase
            date_codes = {h["code"] for h in validate_press_metadata(bad_date)}
            self.assertTrue(
                {"meta-release-year", expected_code} <= date_codes,
                f"Exact date probe failed for {bad_date_phrase!r}: {date_codes}",
            )

        # Probe E: wrong prices (incl. non-USD €0.99/£3.99, comma decimals $0,99, currency-first USD 4.99, integer 5 dollars)
        for bad_price in ("$4.99", "€0.99", "£3.99", "$0,99", "USD 4.99", "5 dollars", "5 dólares"):
            price_hits = validate_canon_and_brand_text(f"Launch edition at {bad_price}.", label="price-probe")
            price_codes = {h["code"] for h in price_hits}
            self.assertIn("canon-wrong-price", price_codes, f"Price probe missed {bad_price!r}: {price_hits}")
        self.assertEqual([], validate_canon_and_brand_text("Launch $0.99 launch week / $3.99 regular.", label="price-ok"))

        bad_struct = copy.deepcopy(self.press_meta)
        bad_struct["book"]["chapters"] = 14
        bad_struct["book"]["structure"] = "14 chapters + epilogue"
        bad_struct["book"]["pricing"]["regular"] = "$4.99"
        struct_codes = {h["code"] for h in validate_press_metadata(bad_struct)}
        self.assertTrue(
            {"meta-chapters", "meta-structure", "canon-wrong-chapter-count", "meta-pricing", "canon-wrong-price"} <= struct_codes,
            f"Structure/price probe failed: {struct_codes}",
        )

    # 9. Intent-Queue EN/ES Approval Deck HTML rendering: zero XSS/script breakout & strict attribute escaping
    def test_09_intent_queue_approval_deck_html_xss_and_escaping_integrity(self) -> None:
        # A. Render BOTH live EN and ES queues and verify CSP, escaping, and X intent URL hygiene
        for label, queue in (("EN", self.en_queue), ("ES", self.es_queue)):
            compiled, issues, summary = ideck.validate_queue(queue)
            self.assertEqual(0, summary["errors"], f"{label}: unexpected validation errors: {issues}")
            deck_html = ideck.render_approval_deck_html(compiled, queue, generated_utc="2026-12-22 12:00 UTC")
            self.assertIn("default-src 'none'", deck_html, f"{label}: approval deck missing strict CSP")
            self.assertIn("Made with AI", deck_html, f"{label}: approval deck missing Made with AI badges")

            inspector = LiteraryHtmlInspector()
            inspector.feed(deck_html)
            self.assertEqual([], inspector.inline_event_handlers, f"{label}: approval deck has inline on*= handlers")
            self.assertEqual([], inspector.javascript_urls, f"{label}: approval deck has javascript: URLs")
            self.assertEqual(1, len(inspector.scripts), f"{label}: expected exactly 1 static local script block")
            for href in inspector.links:
                self.assertTrue(
                    href.startswith("https://x.com/intent/tweet?text="),
                    f"{label}: unexpected external link in approval deck: {href!r}",
                )

        # B. Adversarial XSS / </script> breakout / attribute breakout / U+2028 injection probe
        evil_title = '"><script>alert(1)</script><img src=x onerror=alert(2)>'
        evil_copy = "</script><svg onload=alert(3)> ' onmouseover='alert(4)\u2028\u2029"
        poisoned_card = ideck.CompiledCard(
            id='CARD-XSS" onclick="alert(1)',
            reel_id="FC-R99",
            reel_title=evil_title,
            visual_asset=True,
            craft_note=evil_copy,
            channel="x",
            pillar=evil_title,
            surface="book",
            target_url="https://goalworld.fun/book",
            ref="x-xss",
            tracked_url="https://goalworld.fun/book?ref=x-xss",
            source_tag="book:x-xss",
            x_post_composed=evil_copy,
            x_weighted_len=42,
            x_intent_url="javascript:alert(9)",  # renderer must ignore unsafe intent URL and rebuild https://x.com/intent/tweet?text=...
            meta_threads_copy=evil_copy,
            cta_label=evil_title,
        )
        poisoned_meta = {
            "book_title": evil_title,
            "campaign": 'fc" onload="alert(5)',
            "kit_form_id": "10366763<script>alert(6)</script>",
            "release_window": "2027</title><script>alert(7)</script>",
        }
        rendered = ideck.render_approval_deck_html([poisoned_card], poisoned_meta, generated_utc="2026-12-22 12:00 UTC")

        # Must NEVER allow raw script/svg/img injection, unescaped U+2028/U+2029, or javascript: href
        self.assertNotIn("<script>alert(", rendered)
        self.assertNotIn("<svg onload=", rendered)
        self.assertNotIn("<img src=x onerror=", rendered)
        self.assertNotIn("\u2028", rendered)
        self.assertNotIn("\u2029", rendered)
        self.assertNotIn('href="javascript:', rendered.lower())

        # Parse rendered HTML back: still strictly 1 script block, zero inline handlers, zero javascript: URLs
        adv_doc = LiteraryHtmlInspector()
        adv_doc.feed(rendered)
        self.assertEqual(1, len(adv_doc.scripts), "XSS payload injected an extra <script> tag!")
        self.assertEqual([], adv_doc.inline_event_handlers, f"Attribute breakout injected event handlers: {adv_doc.inline_event_handlers}")
        self.assertEqual([], adv_doc.javascript_urls, f"Unsafe javascript: URL survived rendering: {adv_doc.javascript_urls}")
        self.assertTrue(
            adv_doc.links and all(u.startswith("https://x.com/intent/tweet?text=") for u in adv_doc.links),
            f"Poisoned x_intent_url was not safely rebuilt: {adv_doc.links}",
        )


if __name__ == "__main__":
    unittest.main()
