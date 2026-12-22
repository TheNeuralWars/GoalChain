"""Automated unit & integration tests for:
  1. Interactive Neural Wars Universe Atlas & Timeline (/universe)
  2. universe-canon.json schema, Canon v7.1 fidelity & strict brand separation
  3. JavaScript syntax & universe-atlas.js pure filtering/rendering behavior
  4. Automated Site, Funnel, SEO, Accessibility & Asset Health Audit CLI
  5. Full dist/ link check and banned-strings strict check

Run: python3 -m unittest discover -s tools/tests -v
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE_DIR = os.path.dirname(TOOLS_DIR)
SRC_DIR = os.path.join(SITE_DIR, "src")
DIST_DIR = os.path.join(SITE_DIR, "dist")

sys.path.insert(0, TOOLS_DIR)
import check_banned_strings as cbs
import site_health_audit as sha


def _write(path: str, content: str | bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(content, bytes) else "w"
    kwargs = {} if isinstance(content, bytes) else {"encoding": "utf-8"}
    with open(path, mode, **kwargs) as fh:
        fh.write(content)


def _valid_page_html(
    slug: str = "index",
    title: str = "GoalWorld · Indie Studio",
    body: str = "<h1>GoalWorld</h1><p>Welcome to Neo-Citania.</p>",
    extra_head: str = "",
) -> str:
    canonical = "https://goalworld.fun/" if slug == "index" else f"https://goalworld.fun/{slug}.html"
    ld = json.dumps({
        "@context": "https://schema.org",
        "@graph": [{
            "@type": "WebPage",
            "@id": f"{canonical}#webpage",
            "url": canonical,
            "name": title,
            "description": "An independent story and cinema studio home of The Neural Wars by Nico Pez.",
        }],
    })
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title}</title>
  <meta name="description" content="An independent story and cinema studio home of The Neural Wars by Nico Pez." />
  <link rel="canonical" href="{canonical}" />
  <meta property="og:title" content="{title}" />
  <meta property="og:description" content="An independent story and cinema studio home of The Neural Wars by Nico Pez." />
  <meta property="og:image" content="https://goalworld.fun/assets/img/og-image.jpg" />
  <meta name="twitter:card" content="summary_large_image" />
  {extra_head}
  <script type="application/ld+json">{ld}</script>
</head>
<body>
  <a class="skip-link" href="#main">Skip to content</a>
  <main id="main">{body}</main>
</body>
</html>
"""


class TestUniverseBuildAndCanon(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        res = subprocess.run(
            ["node", os.path.join(SITE_DIR, "build.mjs")],
            cwd=SITE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            raise AssertionError(f"build.mjs failed:\n{res.stdout}\n{res.stderr}")

        with open(os.path.join(DIST_DIR, "universe.html"), encoding="utf-8") as fh:
            cls.universe_html = fh.read()
        with open(os.path.join(DIST_DIR, "universe", "index.html"), encoding="utf-8") as fh:
            cls.universe_mirror_html = fh.read()
        with open(os.path.join(DIST_DIR, "book.html"), encoding="utf-8") as fh:
            cls.book_html = fh.read()
        with open(os.path.join(DIST_DIR, "sitemap.xml"), encoding="utf-8") as fh:
            cls.sitemap_xml = fh.read()
        with open(os.path.join(SRC_DIR, "data", "universe-canon.json"), encoding="utf-8") as fh:
            cls.canon_raw = fh.read()
            cls.canon = json.loads(cls.canon_raw)

        cls.universe_text = cbs.visible_text(cls.universe_html)

    def test_universe_page_built_and_mirrored(self) -> None:
        self.assertTrue(os.path.isfile(os.path.join(DIST_DIR, "universe.html")))
        self.assertTrue(os.path.isfile(os.path.join(DIST_DIR, "universe", "index.html")))
        self.assertTrue(os.path.isfile(os.path.join(DIST_DIR, "data", "universe-canon.json")))
        self.assertEqual(self.universe_html, self.universe_mirror_html)
        self.assertIn("https://goalworld.fun/universe.html", self.sitemap_xml)
        self.assertNotRegex(self.universe_html, r"\{\{[A-Z_]+\}\}")

    def test_universe_interactive_features_and_navigation(self) -> None:
        # Interactive SVG Connection Map + key canon nodes
        self.assertIn('class="atlas-map-svg"', self.universe_html)
        for node_id in (
            "mileo-chen",
            "kora-vega",
            "sierra-catalano",
            "darius-thorne",
            "the-architect",
            "neo-citania",
            "sub-grid",
            "pavilion-9",
            "node-17",
            "kuiper-monolith",
        ):
            self.assertIn(f'data-map-node="{node_id}"', self.universe_html)

        # Filter chips, search, spoiler-safe toggle
        for cat in ("all", "event", "character", "location", "tech"):
            self.assertIn(f'data-cat-filter="{cat}"', self.universe_html)
        self.assertIn('data-atlas-search', self.universe_html)
        self.assertIn('data-spoiler-mode="preview"', self.universe_html)
        self.assertIn('data-spoiler-mode="deep"', self.universe_html)
        self.assertIn("Spoiler-Free Preview", self.universe_text)
        self.assertIn("Deep Lore Notes", self.universe_text)

        # Subtle waitlist CTA pointing cleanly to /book.html#waitlist
        self.assertIn('href="/book.html#waitlist"', self.universe_html)
        self.assertIn('href="/book.html#sample"', self.universe_html)

        # Cross-linked from nav/footer and /book.html
        self.assertIn('href="/universe.html"', self.book_html)
        self.assertIn('src="/assets/js/universe-atlas.js"', self.universe_html)

    def test_universe_json_schema_and_referential_integrity(self) -> None:
        self.assertEqual("7.1", self.canon.get("version"))
        self.assertEqual("zero-book-1-ending-spoilers", self.canon.get("spoilerPolicy"))

        eras = self.canon.get("eras", [])
        entries = self.canon.get("entries", [])
        nodes = self.canon.get("map", {}).get("nodes", [])
        edges = self.canon.get("map", {}).get("edges", [])

        self.assertGreaterEqual(len(eras), 4)
        self.assertGreaterEqual(len(entries), 12)
        self.assertGreaterEqual(len(nodes), 8)
        self.assertGreaterEqual(len(edges), 10)

        era_ids = {e["id"] for e in eras}
        entry_ids = {e["id"] for e in entries}
        node_ids = {n["id"] for n in nodes}
        valid_categories = {"event", "character", "location", "tech"}
        seen_categories = set()

        for entry in entries:
            self.assertIn(entry["era"], era_ids, f"Unknown era on {entry['id']}")
            self.assertIn(entry["category"], valid_categories, f"Invalid category on {entry['id']}")
            seen_categories.add(entry["category"])
            self.assertTrue(entry.get("title", "").strip())
            self.assertTrue(entry.get("preview", "").strip())
            self.assertTrue(entry.get("deepLore", "").strip())
            self.assertTrue(entry.get("facts"), f"Missing facts on {entry['id']}")
            if entry.get("image"):
                img_path = os.path.join(SRC_DIR, entry["image"].lstrip("/"))
                self.assertTrue(os.path.isfile(img_path), f"Missing asset for {entry['id']}: {entry['image']}")
            if entry.get("mapNodeId"):
                self.assertIn(entry["mapNodeId"], node_ids, f"Invalid mapNodeId on {entry['id']}")
            for rel_id in entry.get("related", []):
                self.assertIn(rel_id, entry_ids, f"Broken related entry {rel_id} on {entry['id']}")

        self.assertEqual(valid_categories, seen_categories, "All four filter categories must have entries")

        for node in nodes:
            self.assertIn(node["entryId"], entry_ids, f"Node {node['id']} points to missing entry {node['entryId']}")
        for edge in edges:
            self.assertIn(edge["from"], node_ids, f"Edge from missing node {edge['from']}")
            self.assertIn(edge["to"], node_ids, f"Edge to missing node {edge['to']}")
            self.assertTrue(edge.get("relation", "").strip())

    def test_canon_v71_rules_and_zero_brand_leaks(self) -> None:
        # Canon v7.1 facts present
        self.assertIn("Neo-Citania", self.universe_text)
        self.assertIn("15 chapters + epilogue", self.universe_text)
        self.assertIn("$0.99 launch week", self.universe_text)
        self.assertIn("$3.99 regular", self.universe_text)
        self.assertIn("2027", self.universe_text)
        self.assertIn("Made with AI", self.universe_text)
        self.assertRegex(self.universe_text, r"Kora Vega[^.]{0,120}partner", re.IGNORECASE)

        # Strict brand separation on /universe and universe-canon.json
        for pattern in (
            r"\bGoalChain\b",
            r"\bSolana\b",
            r"\btokens?\b",
            r"\bcrypto(?:currency)?\b",
            r"\bblockchain\b",
            r"\bweb3\b",
            r"\bwallet\b",
            r"\bMatchday\b",
            r"\bDevnet\b",
            r"play\.goalworld\.fun",
            r"Neo[- ]Veridia",
            r"\bAmazon\b",
            r"\bKindle\b",
            r"\bKDP\b",
            r"\bpre-?order\b",
            r"Kora[^.]{0,80}\bsister\b",
            r"\bsister\b[^.]{0,80}Kora",
            r"\bKora\s+Chen\b",
        ):
            rx = re.compile(pattern, re.IGNORECASE)
            self.assertNotRegex(self.universe_html, rx, f"dist/universe.html violated {pattern}")
            self.assertNotRegex(self.universe_text, rx, f"dist/universe.html visible text violated {pattern}")
            self.assertNotRegex(self.canon_raw, rx, f"universe-canon.json violated {pattern}")


class TestUniverseAtlasJS(unittest.TestCase):
    def test_all_js_files_pass_node_syntax_check(self) -> None:
        js_dir = os.path.join(SRC_DIR, "assets", "js")
        js_files = sorted(fn for fn in os.listdir(js_dir) if fn.endswith(".js"))
        self.assertIn("universe-atlas.js", js_files)
        for fn in js_files:
            full = os.path.join(js_dir, fn)
            res = subprocess.run(["node", "--check", full], capture_output=True, text=True, check=False)
            self.assertEqual(0, res.returncode, f"node --check failed on {fn}:\n{res.stderr}")

    def test_universe_atlas_filter_spoiler_and_map_logic(self) -> None:
        script = r"""
        const assert = require("node:assert/strict");
        const fs = require("node:fs");
        const path = require("node:path");
        const atlas = require(path.resolve("src/assets/js/universe-atlas.js"));
        const canon = JSON.parse(fs.readFileSync(path.resolve("src/data/universe-canon.json"), "utf8"));

        // Category filtering
        const chars = atlas.filterEntries(canon.entries, { era: "all", category: "character", query: "" });
        assert.ok(chars.length >= 4);
        assert.ok(chars.every((e) => e.category === "character"));

        // Era filtering
        const book1 = atlas.filterEntries(canon.entries, { era: "fractured-code", category: "all", query: "" });
        assert.ok(book1.length >= 6);
        assert.ok(book1.every((e) => e.era === "fractured-code"));

        // Multi-term search
        const koraHits = atlas.filterEntries(canon.entries, { era: "all", category: "all", query: "kora partner" });
        assert.ok(koraHits.some((e) => e.id === "kora-vega"));

        const freqHits = atlas.filterEntries(canon.entries, { era: "all", category: "all", query: "528 Hz" });
        assert.ok(freqHits.length >= 3);

        // Spoiler-Free Preview vs Deep Lore Notes toggle
        const previewHtml = atlas.renderDossierHtml(canon, "kora-vega", false);
        assert.ok(previewHtml.includes("deep-lore-locked"));
        assert.ok(!previewHtml.includes("deep-lore-box"));

        const deepHtml = atlas.renderDossierHtml(canon, "kora-vega", true);
        assert.ok(deepHtml.includes("deep-lore-box"));
        assert.ok(deepHtml.includes("canon-swatch"));
        assert.ok(deepHtml.includes("#B87333"));

        // SVG Connection Map highlighting
        const svgHtml = atlas.renderMapSvg(canon, "kora-vega");
        assert.ok(svgHtml.includes('is-selected" transform="translate('));
        assert.ok(svgHtml.includes('data-map-node="kora-vega" aria-pressed="true"'));
        assert.ok(svgHtml.includes('data-edge-from="mileo-chen" data-edge-to="kora-vega"'));
        assert.ok(svgHtml.includes("is-active"));
        console.log("JS_LOGIC_OK");
        """
        res = subprocess.run(["node", "-e", script], cwd=SITE_DIR, capture_output=True, text=True, check=False)
        self.assertEqual(0, res.returncode, f"JS logic harness failed:\n{res.stdout}\n{res.stderr}")
        self.assertIn("JS_LOGIC_OK", res.stdout)


class TestSiteHealthAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        res = subprocess.run(
            ["node", os.path.join(SITE_DIR, "build.mjs")],
            cwd=SITE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            raise AssertionError(f"build.mjs failed:\n{res.stdout}\n{res.stderr}")

    def test_dist_passes_health_audit_strict_table_and_json(self) -> None:
        # Table mode CLI
        res_tbl = subprocess.run(
            [sys.executable, os.path.join(TOOLS_DIR, "site_health_audit.py"), DIST_DIR, "--strict"],
            cwd=SITE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, res_tbl.returncode, f"site_health_audit --strict failed:\n{res_tbl.stdout}\n{res_tbl.stderr}")
        self.assertIn("VERDICT: PASS (0 errors, 0 warnings)", res_tbl.stdout)
        self.assertIn("universe.html", res_tbl.stdout)

        # JSON mode CLI
        res_json = subprocess.run(
            [sys.executable, os.path.join(TOOLS_DIR, "site_health_audit.py"), DIST_DIR, "--strict", "--format", "json"],
            cwd=SITE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, res_json.returncode, f"site_health_audit --format json failed:\n{res_json.stderr}")
        payload = json.loads(res_json.stdout)
        self.assertTrue(payload["passed"])
        self.assertEqual(0, payload["summary"]["errors"])
        self.assertEqual(0, payload["summary"]["warnings"])
        self.assertEqual(0, len(payload["findings"]))
        self.assertIsNotNone(payload["universe_data"])
        self.assertTrue(payload["universe_data"]["valid"])

    def test_check_links_and_banned_strings_strict_pass_on_dist(self) -> None:
        res_links = subprocess.run(
            [sys.executable, os.path.join(TOOLS_DIR, "check_links.py"), DIST_DIR],
            cwd=SITE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, res_links.returncode, f"check_links.py failed:\n{res_links.stdout}\n{res_links.stderr}")

        res_banned = subprocess.run(
            [sys.executable, os.path.join(TOOLS_DIR, "check_banned_strings.py"), DIST_DIR, "--strict"],
            cwd=SITE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, res_banned.returncode, f"check_banned_strings.py failed:\n{res_banned.stdout}\n{res_banned.stderr}")

        # Zero warnings and zero blocks on universe.html specifically
        rules = cbs.load_rules(os.path.join(TOOLS_DIR, "banned_strings.json"))
        with open(os.path.join(DIST_DIR, "universe.html"), encoding="utf-8") as fh:
            u_text = cbs.visible_text(fh.read())
        self.assertEqual([], cbs.scan_text(u_text, rules))

    def test_audit_catches_seo_a11y_canon_funnel_and_asset_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Bad SEO + bad JSON-LD + missing preload target
            bad_seo = """<!doctype html>
<html>
<head>
  <title></title>
  <link rel="preload" as="image" href="/assets/img/does-not-exist.webp" />
  <script type="application/ld+json">{ invalid json</script>
</head>
<body>
  <main id="main">
    <h1>One</h1>
    <h1>Two</h1>
    <img src="/assets/img/x.webp" />
    <button type="button"></button>
  </main>
</body>
</html>"""
            _write(os.path.join(tmp, "index.html"), bad_seo)

            # 2. Brand leak + canon error + spoiler leak + missing waitlist CTA on /universe.html
            bad_universe = _valid_page_html(
                slug="universe",
                title="The Neural Wars Universe Atlas",
                body=(
                    "<h1>Universe</h1>"
                    "<p>Explore Neo-Veridia with Solana tokens on GoalChain. "
                    "Kora Vega is Mileo's sister on Kindle. Reconfigured Renaissance Protocol.</p>"
                ),
            )
            _write(os.path.join(tmp, "universe.html"), bad_universe)

            # 3. Broken Kit form ID on /book.html
            bad_book = _valid_page_html(
                slug="book",
                title="Fractured Code · Book 1",
                body=(
                    "<h1>Fractured Code</h1>"
                    "<p>Made with AI art.</p>"
                    '<form action="https://app.kit.com/forms/999999/subscriptions" method="post">'
                    '<input type="email" name="email_address" /><button type="submit">Join</button>'
                    "</form>"
                ),
            )
            _write(os.path.join(tmp, "book.html"), bad_book)

            # 4. Oversized image (> 1.5 MB)
            _write(os.path.join(tmp, "assets", "img", "huge.png"), b"\x89PNG" + b"0" * (sha.DEFAULT_MAX_IMAGE_BYTES + 1024))

            report = sha.audit_dist(tmp, strict=True)
            self.assertFalse(report["passed"])
            codes = {f["code"] for f in report["findings"]}

            expected_codes = {
                "seo-missing-title",
                "seo-missing-description",
                "seo-missing-canonical",
                "seo-missing-og-image",
                "seo-missing-twitter-card",
                "seo-invalid-jsonld",
                "a11y-missing-lang",
                "a11y-missing-viewport",
                "a11y-multiple-h1",
                "a11y-img-missing-alt",
                "a11y-unlabeled-control",
                "brand-solana",
                "brand-tokens",
                "brand-goalchain",
                "canon-neo-veridia",
                "canon-kora-sister",
                "store-kindle",
                "spoiler-reconfigured-renaissance",
                "canon-missing-ai-disclosure",
                "funnel-universe-waitlist-missing",
                "funnel-kit-form-missing",
                "asset-missing-preload",
                "asset-oversized-image",
            }
            self.assertTrue(expected_codes.issubset(codes), f"Missing expected finding codes: {expected_codes - codes}")
            self.assertEqual(1, sha.main([tmp, "--strict"]))

    def test_audit_cli_missing_dir_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "nonexistent_dist")
            self.assertEqual(2, sha.main([missing]))


if __name__ == "__main__":
    unittest.main()
