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
        # Interactive SVG Connection Map + key canon nodes + ARIA/roving-tabindex hardening
        self.assertIn('class="atlas-map-svg"', self.universe_html)
        self.assertIn('class="atlas-map-svg" viewBox="0 0 960 540" role="group"', self.universe_html)
        self.assertNotIn('class="atlas-map-svg" viewBox="0 0 960 540" role="img"', self.universe_html)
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

        # Exactly one active roving tabindex="0" node on the SVG map; rest are tabindex="-1"
        tab0_nodes = re.findall(r'role="button"\s+tabindex="0"\s+data-map-node="([^"]+)"', self.universe_html)
        tabm1_nodes = re.findall(r'role="button"\s+tabindex="-1"\s+data-map-node="([^"]+)"', self.universe_html)
        self.assertEqual(["mileo-chen"], tab0_nodes)
        self.assertEqual(len(self.canon["map"]["nodes"]) - 1, len(tabm1_nodes))

        # Dedicated status live region; dossier focusable without verbose aria-live on full panel
        self.assertIn('role="status" aria-live="polite" data-map-live', self.universe_html)
        self.assertIn('tabindex="-1" data-map-dossier', self.universe_html)
        self.assertNotRegex(self.universe_html, r'<aside[^>]*data-map-dossier[^>]*aria-live=')

        # Collapsed timeline panels carry aria-hidden="true" inert; initially-open Day 1 card does not
        self.assertIn('class="expand-panel open" id="atlas-detail-day-1-158th-leaf">', self.universe_html)
        self.assertIn('class="expand-panel" id="atlas-detail-kora-vega" aria-hidden="true" inert>', self.universe_html)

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
            r"\bNFTs?\b",
            r"\bon-?chain\b",
            r"\bstaking\b",
            r"\bairdrops?\b",
            r"\bDeFi\b",
            r"\btokenomics\b",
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

    def test_bootstrap_and_jsonld_script_escaping_and_canon_cleanliness(self) -> None:
        # Bootstrap JSON & JSON-LD must not contain raw <, >, &, U+2028, or U+2029 inside <script>
        boot_m = re.search(
            r'<script type="application/json" id="universe-canon-bootstrap">([\s\S]*?)</script>',
            self.universe_html,
        )
        self.assertIsNotNone(boot_m, "Missing #universe-canon-bootstrap script")
        boot_raw = boot_m.group(1)
        for ch in ("<", ">", "&", "\u2028", "\u2029"):
            self.assertNotIn(ch, boot_raw, f"Unescaped {ch!r} in bootstrap JSON")
        self.assertEqual(self.canon, json.loads(boot_raw))

        ld_blocks = re.findall(
            r'<script type="application/ld\+json">([\s\S]*?)</script>',
            self.universe_html,
        )
        self.assertTrue(ld_blocks, "Missing JSON-LD on universe.html")
        for block in ld_blocks:
            for ch in ("<", ">", "&", "\u2028", "\u2029"):
                self.assertNotIn(ch, block, f"Unescaped {ch!r} in JSON-LD script")
            json.loads(block)

        # No raw markdown backticks in user-visible canon copy; Era IV accent updated for dark-mode contrast
        for entry in self.canon["entries"]:
            for field in ("preview", "deepLore"):
                self.assertNotIn("`", entry.get(field, ""), f"Raw backtick in {entry['id']}.{field}")
            for fact in entry.get("facts", []):
                self.assertNotIn("`", fact, f"Raw backtick in {entry['id']}.facts")
        era4 = next(e for e in self.canon["eras"] if e["id"] == "earths-new-song")
        self.assertEqual("#d6924a", era4["accent"])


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

        // SVG Connection Map highlighting + ARIA role="group" + roving tabindex
        const svgHtml = atlas.renderMapSvg(canon, "kora-vega");
        assert.ok(svgHtml.includes('role="group"'));
        assert.ok(!svgHtml.includes('role="img"'));
        assert.ok(svgHtml.includes('is-selected" transform="translate('));
        assert.ok(svgHtml.includes('tabindex="0" data-map-node="kora-vega" aria-pressed="true"'));
        assert.ok(svgHtml.includes('tabindex="-1" data-map-node="mileo-chen" aria-pressed="false"'));
        assert.ok(svgHtml.includes('class="atlas-node-focus"'));
        assert.ok(svgHtml.includes('data-edge-from="mileo-chen" data-edge-to="kora-vega"'));
        assert.ok(svgHtml.includes("is-active"));
        console.log("JS_LOGIC_OK");
        """
        res = subprocess.run(["node", "-e", script], cwd=SITE_DIR, capture_output=True, text=True, check=False)
        self.assertEqual(0, res.returncode, f"JS logic harness failed:\n{res.stdout}\n{res.stderr}")
        self.assertIn("JS_LOGIC_OK", res.stdout)

    def test_universe_atlas_sanitizers_neutralize_crafted_json_injection(self) -> None:
        script = r"""
        const assert = require("node:assert/strict");
        const path = require("node:path");
        const atlas = require(path.resolve("src/assets/js/universe-atlas.js"));

        // Pure sanitizer checks
        assert.equal(atlas.safeColor("#B87333", "#e5a93c"), "#B87333");
        assert.equal(atlas.safeColor("#fff", "#e5a93c"), "#fff");
        assert.equal(atlas.safeColor("red; background:url(javascript:alert(1))", "#e5a93c"), "#e5a93c");
        assert.equal(atlas.safeColor("expression(alert(1))", "#123456"), "#123456");

        assert.equal(atlas.safeAssetUrl("/assets/img/char-kora-vega.webp"), "/assets/img/char-kora-vega.webp");
        assert.equal(atlas.safeAssetUrl("javascript:alert(1)"), "");
        assert.equal(atlas.safeAssetUrl("https://evil.example/x.png"), "");
        assert.equal(atlas.safeAssetUrl("//evil.example/x.png"), "");
        assert.equal(atlas.safeAssetUrl("/assets/../etc/passwd"), "");
        assert.equal(atlas.safeAssetUrl("data:image/svg+xml,<svg/>"), "");

        assert.equal(atlas.safeNum(42.5, 0), 42.5);
        assert.equal(atlas.safeNum("100\" onload=\"alert(1)", 7), 7);
        assert.equal(atlas.safeNum(Infinity, 9), 9);

        assert.equal(atlas.safeViewBox("0 0 960 540"), "0 0 960 540");
        assert.equal(atlas.safeViewBox("0 0 960 540\" onload=\"alert(1)"), "0 0 960 540");

        // End-to-end rendering with hostile crafted canon payload
        const hostile = {
          eras: [{
            id: "era-x",
            numeral: "Era I",
            label: "Test <script>alert(1)</script>",
            span: "2148",
            accent: "#000;background:url(javascript:alert(1))",
            summary: "Summary"
          }],
          entries: [{
            id: "e1\" onclick=\"alert(1)",
            era: "era-x",
            category: "character",
            date: "2148",
            title: "<b>Hostile</b>",
            subtitle: "Sub",
            preview: "Preview",
            deepLore: "Deep <img src=x onerror=alert(1)>",
            facts: ["Fact <script>1</script>"],
            palette: ["#0080FF", "red;xss:1"],
            image: "javascript:alert(1)",
            mapNodeId: "n1"
          }],
          map: {
            viewBox: "0 0 960 540\" onload=\"alert(1)",
            nodes: [{
              id: "n1",
              label: "Node <svg/onload=alert(1)>",
              sublabel: "Sub",
              kind: "evil\" onclick=\"alert(1)",
              entryId: "e1\" onclick=\"alert(1)",
              x: "100\" onload=\"alert(1)",
              y: NaN,
              accent: "url(javascript:alert(1))"
            }],
            edges: [{
              from: "n1",
              to: "n1",
              relation: "Rel",
              emphasis: "bad\" onclick=\"alert(1)"
            }]
          }
        };

        const rendered = [
          atlas.renderMapSvg(hostile, "n1"),
          atlas.renderMapNodeButtons(hostile, "n1"),
          atlas.renderDossierHtml(hostile, "n1", true),
          atlas.renderEraScrubberHtml(hostile, "all"),
          atlas.renderTimelineHtml(hostile, { era: "all", category: "all", query: "", deepLore: true, expanded: {} })
        ].join("\n");

        for (const forbidden of [
          "javascript:",
          "xss:1",
          "<script>",
          "<svg/onload",
          "<img src=x",
          "\" onload=",
          "\" onclick=",
          "kind-evil",
          "edge-bad"
        ]) {
          assert.ok(!rendered.includes(forbidden), `Rendered output leaked forbidden token: ${forbidden}`);
        }
        assert.ok(rendered.includes('viewBox="0 0 960 540"'));
        assert.ok(rendered.includes('transform="translate(0,0)"'));
        assert.ok(rendered.includes("kind-location"));
        assert.ok(rendered.includes("edge-path"));
        assert.ok(rendered.includes('aria-hidden="true" inert'));
        console.log("JS_SANITIZE_OK");
        """
        res = subprocess.run(["node", "-e", script], cwd=SITE_DIR, capture_output=True, text=True, check=False)
        self.assertEqual(0, res.returncode, f"JS sanitizer harness failed:\n{res.stdout}\n{res.stderr}")
        self.assertIn("JS_SANITIZE_OK", res.stdout)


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

    def test_audit_catches_v11_hardening_a11y_canon_links_and_data_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1. SVG interactive inside role="img", duplicate IDs, aria-hidden-only button,
            #    unlabeled input, <svg><title> must NOT corrupt <head><title>, broken link,
            #    missing same-page & cross-page anchors, and path traversal.
            bad_index = _valid_page_html(
                slug="index",
                title="GoalWorld · Clean Head Title",
                body=(
                    '<h1 id="dup">GoalWorld</h1>'
                    '<div id="dup">Duplicate id</div>'
                    '<svg role="img" aria-label="Bad map">'
                    '  <title>Very long SVG title that must never be appended to document title length checks</title>'
                    '  <g role="button" tabindex="0">Node</g>'
                    '</svg>'
                    '<button type="button"><span aria-hidden="true">&times;</span></button>'
                    '<input type="text" name="unlabeled_field" />'
                    '<a href="/does-not-exist.html">Missing page</a>'
                    '<a href="#no-such-anchor">Bad local anchor</a>'
                    '<a href="/book.html#missing-section">Bad cross anchor</a>'
                    '<a href="/../../etc/passwd">Traversal link</a>'
                    '<img src="/assets/img/missing-ref.webp" alt="Missing asset" />'
                ),
                extra_head='<link rel="preload" as="image" href="/../../etc/hosts" />',
            )
            _write(os.path.join(tmp, "index.html"), bad_index)

            # 2. Mirror page with unsafe relative asset path
            bad_mirror = _valid_page_html(
                slug="about",
                title="About GoalWorld · Mirror Page",
                body='<h1>About</h1><img src="assets/img/rel.webp" alt="Relative asset" />',
            )
            _write(os.path.join(tmp, "about", "index.html"), bad_mirror)

            # 3. Book surface with expanded crypto terms, Canon v7.1 drift, missing partner/chapters/year,
            #    and Kit form missing submit control
            bad_book = _valid_page_html(
                slug="book",
                title="Fractured Code · Book 1",
                body=(
                    "<h1>Fractured Code</h1>"
                    "<p>Made with AI. Launching 2026 with 14 chapters for $4.99. "
                    "Mint NFTs on-chain with staking, airdrop, DeFi, and tokenomics.</p>"
                    '<form action="https://app.kit.com/forms/10366763/subscriptions" '
                    'data-kit-endpoint="https://app.kit.com/forms/10366763/subscriptions" '
                    'data-sv-form="10366763" method="post">'
                    '<label for="e">Email</label><input id="e" type="email" name="email_address" />'
                    '<button type="button">Not submit</button>'
                    "</form>"
                ),
            )
            _write(os.path.join(tmp, "book.html"), bad_book)

            # 4. Malformed / hostile data/universe-canon.json
            bad_canon = {
                "version": "6.0",
                "edition": {
                    "releaseWindow": "2026",
                    "structure": "12 chapters",
                    "launchPrice": "$1.99",
                    "regularPrice": "$5.99",
                },
                "eras": [{"id": "era-1", "accent": "red;xss:1"}],
                "entries": [{
                    "id": "entry-1",
                    "era": "unknown-era",
                    "mapNodeId": "unknown-node",
                    "related": ["missing-entry"],
                    "palette": ["javascript:alert(1)"],
                    "image": "javascript:alert(1)",
                    "preview": "NFT drop on-chain",
                }, {
                    "id": "entry-2",
                    "era": "era-1",
                    "image": "/assets/img/nonexistent.webp",
                    "preview": "Missing image file",
                }],
                "map": {
                    "nodes": [{
                        "id": "n1",
                        "entryId": "missing-entry",
                        "x": "bad-x",
                        "y": 10,
                        "accent": "not-a-hex",
                    }],
                    "edges": [{"from": "n1", "to": "missing-node", "relation": "broken"}],
                },
            }
            _write(os.path.join(tmp, "data", "universe-canon.json"), json.dumps(bad_canon))

            # 5. Broken symlink in assets/img/
            img_dir = os.path.join(tmp, "assets", "img")
            os.makedirs(img_dir, exist_ok=True)
            os.symlink(os.path.join(tmp, "no-such-target.webp"), os.path.join(img_dir, "broken.webp"))

            report = sha.audit_dist(tmp, strict=True)
            self.assertFalse(report["passed"])
            codes = {f["code"] for f in report["findings"]}

            # <svg><title> must not trigger seo-long-title on index.html
            index_codes = {f["code"] for f in report["findings"] if f["target"] == "index.html"}
            self.assertNotIn("seo-long-title", index_codes)

            expected_codes = {
                "a11y-svg-interactive-in-img",
                "a11y-duplicate-id",
                "a11y-unlabeled-control",
                "a11y-unlabeled-input",
                "link-broken-target",
                "link-missing-anchor",
                "link-path-traversal",
                "asset-missing-ref",
                "asset-unreadable",
                "brand-nft",
                "brand-onchain",
                "brand-staking",
                "brand-airdrop",
                "brand-defi",
                "brand-tokenomics",
                "canon-stale-launch-year",
                "canon-chapter-count-drift",
                "canon-pricing-drift",
                "canon-missing-chapter-count",
                "canon-missing-launch-year",
                "canon-kora-partner-missing",
                "funnel-kit-submit-missing",
                "canon-version-mismatch",
                "canon-missing-pricing",
                "canon-unsafe-color",
                "asset-unsafe-canon-img",
                "asset-missing-canon-img",
                "canon-invalid-coord",
                "canon-broken-ref",
            }
            self.assertTrue(expected_codes.issubset(codes), f"Missing expected v1.1 finding codes: {expected_codes - codes}")

    def test_audit_cli_invalid_inputs_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "nonexistent_dist")
            self.assertEqual(2, sha.main([missing]))
            not_a_dir = os.path.join(tmp, "plain.html")
            _write(not_a_dir, "<html></html>")
            self.assertEqual(2, sha.main([not_a_dir]))
            self.assertEqual(2, sha.main([DIST_DIR, "--max-image-bytes", "0"]))


if __name__ == "__main__":
    unittest.main()
