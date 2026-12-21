"""Automated tests for the P0 Book Funnel & GoalWorld/GoalChain Brand Separation.

Run: python3 -m unittest discover -s tools/tests -v
"""
import json
import os
import re
import subprocess
import sys
import unittest
from html.parser import HTMLParser

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE_DIR = os.path.dirname(TOOLS_DIR)
DIST_DIR = os.path.join(SITE_DIR, "dist")

sys.path.insert(0, TOOLS_DIR)
import check_banned_strings as cbs


class ElementInspector(HTMLParser):
    """Lightweight HTML parser that captures ids, elements, and tag attributes."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = set()
        self.forms = []
        self.inputs = []
        self.links = []
        self.progressbars = []
        self.sticky_cta_links = []
        self._in_sticky_cta = 0
        self._current_a_href = None
        self._current_a_text = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        if tag == "form":
            self.forms.append(a)
        elif tag == "input":
            self.inputs.append(a)
        elif tag == "a" and "href" in a:
            self.links.append(a["href"])
            if self._in_sticky_cta > 0:
                self._current_a_href = a["href"]
                self._current_a_text = []
        if a.get("role") == "progressbar":
            self.progressbars.append(a)
        classes = (a.get("class") or "").split()
        if tag == "div" and "sticky-cta" in classes:
            self._in_sticky_cta += 1
        elif self._in_sticky_cta > 0 and tag == "div":
            self._in_sticky_cta += 1

    def handle_endtag(self, tag):
        if tag == "a" and self._current_a_href is not None:
            text = re.sub(r"\s+", " ", "".join(self._current_a_text)).strip()
            self.sticky_cta_links.append((self._current_a_href, text))
            self._current_a_href = None
            self._current_a_text = []
        if tag == "div" and self._in_sticky_cta > 0:
            self._in_sticky_cta -= 1

    def handle_data(self, data):
        if self._current_a_href is not None:
            self._current_a_text.append(data)


class TestBookFunnel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        res = subprocess.run(
            ["node", os.path.join(SITE_DIR, "build.mjs")],
            cwd=SITE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            raise AssertionError(f"build.mjs failed:\n{res.stdout}\n{res.stderr}")

        with open(os.path.join(DIST_DIR, "book.html"), encoding="utf-8") as f:
            cls.book_html = f.read()
        with open(os.path.join(DIST_DIR, "index.html"), encoding="utf-8") as f:
            cls.index_html = f.read()
        with open(os.path.join(DIST_DIR, "about.html"), encoding="utf-8") as f:
            cls.about_html = f.read()
        with open(os.path.join(DIST_DIR, "assets", "js", "site.js"), encoding="utf-8") as f:
            cls.site_js = f.read()

        cls.book_doc = ElementInspector()
        cls.book_doc.feed(cls.book_html)
        cls.book_text = cbs.visible_text(cls.book_html)

        cls.index_doc = ElementInspector()
        cls.index_doc.feed(cls.index_html)

        cls.about_text = cbs.visible_text(cls.about_html)

    def test_sample_section_and_reading_enhancements(self):
        self.assertIn("sample", self.book_doc.ids)
        self.assertIn("sample-more", self.book_doc.ids)
        self.assertIn("post-sample", self.book_doc.ids)
        # Verbatim Chapter 1 prose preserved
        self.assertIn("seventy-fourth-floor bay window with military discipline", self.book_text)
        self.assertIn("Emma Lockhart", self.book_text)
        self.assertIn("Grief wasn’t a system error.", self.book_text)
        # Reading time estimate & chapter structure summary
        self.assertRegex(self.book_text, r"~?\d+\s*min", "Missing reading time estimate")
        self.assertRegex(self.book_text, r"15\s+chapters\s*\+\s*epilogue", "Missing 15 chapters + epilogue structure")
        # Progressive reading progress bar
        self.assertTrue(
            any(pb.get("data-reading-progress") == "#sample" for pb in self.book_doc.progressbars),
            "Missing reading progress bar targeting #sample",
        )
        # Post-sample CTA routes directly into #waitlist
        self.assertIn("#waitlist", self.book_doc.links)

    def test_waitlist_section_kit_hook_and_arc_checkbox(self):
        self.assertIn("waitlist", self.book_doc.ids)
        waitlist_forms = [f for f in self.book_doc.forms if "data-kit-endpoint" in f]
        self.assertEqual(1, len(waitlist_forms), "Expected one waitlist form with data-kit-endpoint attribute")
        # Wired to Kit Free form 10366763
        self.assertEqual("https://app.kit.com/forms/10366763/subscriptions", waitlist_forms[0]["data-kit-endpoint"])
        self.assertEqual("https://app.kit.com/forms/10366763/subscriptions", waitlist_forms[0].get("action"))
        self.assertEqual("post", waitlist_forms[0].get("method"))
        self.assertIn("check your email to confirm", self.site_js)

        # Email input + ARC checkbox
        email_inputs = [i for i in self.book_doc.inputs if i.get("type") == "email"]
        arc_inputs = [i for i in self.book_doc.inputs if i.get("type") == "checkbox" and i.get("name") == "arc_interest"]
        self.assertTrue(email_inputs, "Missing email input in waitlist form")
        self.assertTrue(arc_inputs, "Missing optional ARC checkbox in waitlist form")
        self.assertRegex(
            self.book_text,
            r"Interested in Advance Reader Copy \(ARC\).*first 100 readers",
            "Missing required ARC checkbox label copy",
        )
        # Privacy reassurance link
        self.assertIn("/privacy.html", self.book_doc.links)
        # JS handles empty Kit endpoint honestly without faking signup
        self.assertIn("data-kit-endpoint", self.site_js)
        self.assertIn("goalworld.fun/book", self.site_js)
        self.assertIn("@nicopez", self.site_js)
        # Kit Free payload includes required attribution and ARC fields
        self.assertIn('"email_address"', self.site_js)
        self.assertIn('"fields[source]", "book-page"', self.site_js)
        self.assertIn('"fields[funnel]", "fc-v71-2027"', self.site_js)
        self.assertIn('"fields[lang]", "en"', self.site_js)
        self.assertRegex(
            self.site_js,
            r'"fields\[arc_interest\]",\s*wantsArc\s*\?\s*"yes"\s*:\s*"no"',
            "Missing fields[arc_interest] yes/no mapping in site.js",
        )

    def test_author_credit_and_release_policy(self):
        self.assertIn("Nico Pez", self.book_text)
        # JSON-LD Book author is Nico Pez only
        ld_blocks = re.findall(
            r'<script type="application/ld\+json">([\s\S]*?)</script>', self.book_html
        )
        book_ld = None
        for blk in ld_blocks:
            parsed = json.loads(blk)
            if parsed.get("@type") == "Book":
                book_ld = parsed
                break
        self.assertIsNotNone(book_ld, "Missing Book JSON-LD")
        self.assertEqual("Nico Pez", book_ld["author"]["name"])
        self.assertEqual("Official Edition (v7.1)", book_ld["bookEdition"])
        # No store/marketplace names or banned pre-order claims
        for forbidden in (r"\bAmazon\b", r"\bKindle\b", r"\bKDP\b", r"\bpre-?order\b"):
            self.assertNotRegex(self.book_text, re.compile(forbidden, re.IGNORECASE))
        # Releasing 2027 (no exact launch date)
        self.assertIn("2027", self.book_text)

    def test_canon_integrity(self):
        self.assertIn("Neo-Citania", self.book_text)
        self.assertNotRegex(self.book_text, re.compile(r"Neo[- ]Veridia", re.IGNORECASE))
        self.assertIn("Mileo Chen", self.book_text)
        self.assertIn("Kora Vega", self.book_text)
        self.assertIn("Sierra Catalano", self.book_text)
        self.assertIn("Darius Thorne", self.book_text)
        self.assertIn("Owen Roth", self.book_text)
        # Owen Roth canon: Western Sector Council Chief Containment Engineer outside perimeter fence
        self.assertRegex(
            self.book_text,
            r"Owen Roth[^.]{0,180}Chief Containment Engineer[^.]{0,120}Western Sector Council",
            "Owen Roth must be described as Chief Containment Engineer for the Western Sector Council",
        )
        self.assertRegex(
            self.book_text,
            r"Owen Roth[^.]{0,220}perimeter fence",
            "Owen Roth must be placed outside Neo-Citania's perimeter fence",
        )
        self.assertNotRegex(
            self.book_text,
            re.compile(r"Sector 14[^.]{0,140}Owen Roth", re.IGNORECASE),
            "Owen Roth must NOT be placed inside Sierra Catalano's Sector 14 underground",
        )
        self.assertNotRegex(self.book_text, re.compile(r"\bEli Roth\b", re.IGNORECASE))
        self.assertNotRegex(self.book_text, re.compile(r"Voice of the Void", re.IGNORECASE))
        self.assertNotRegex(self.book_text, re.compile(r"hard sci[- ]?fi", re.IGNORECASE))
        self.assertNotRegex(self.book_text, re.compile(r"synthetic[- ]voice[- ]free", re.IGNORECASE))

    def test_honest_ai_disclosure_and_brand_separation(self):
        self.assertIn("craft", self.book_doc.ids)
        self.assertIn("publisher", self.book_doc.ids)
        self.assertNotIn("brand-separation", self.book_doc.ids)
        self.assertIn("Honest Craft & AI Disclosure", self.book_text)
        self.assertIn("Made with AI", self.book_text)
        # P0 authorship consistency: no unqualified human-authored claim contradicting about.html
        self.assertNotRegex(
            self.book_text,
            re.compile(r"100%\s*human[- ]authored|\bhuman[- ]authored\b", re.IGNORECASE),
            "book.html must not contain unqualified human-authored claims",
        )
        self.assertRegex(
            self.book_text,
            re.compile(r"written\s+(?:and|&)\s+directed\s+by\s+Nico\s+Pez", re.IGNORECASE),
            "Missing unified written & directed by Nico Pez attribution on book.html",
        )
        self.assertRegex(self.book_text, re.compile(r"captions[- ]only", re.IGNORECASE))
        self.assertIn("no synthetic narration", self.book_text)
        # about.html aligned with book.html and drops retired heading
        self.assertNotIn("One creator, a crew of agents", self.about_text)
        self.assertRegex(
            self.about_text,
            re.compile(r"Written\s*&\s*directed\s+by\s+Nico\s+Pez", re.IGNORECASE),
            "about.html must align with book.html authorship disclosure",
        )
        self.assertIn("Made with AI", self.about_text)
        self.assertRegex(self.about_text, re.compile(r"captions[- ]only", re.IGNORECASE))

        # P1 brand-separation purity: /book is a 100% pure GoalWorld story & cinema studio funnel
        self.assertIn("Published by GoalWorld", self.book_text)
        self.assertRegex(
            self.book_text,
            r"zero accounts or plugins required",
            "Missing clean zero-accounts/plugins reader reassurance on book.html",
        )
        for forbidden in (
            r"\bGoalChain\b",
            r"\bSolana\b",
            r"\bMatchday\b",
            r"\bDevnet\b",
            r"crypto\s+wallet",
            r"\bcrypto\b",
            r"\bwallet\b",
            r"\bblockchain\b",
            r"play\.goalworld\.fun",
        ):
            rx = re.compile(forbidden, re.IGNORECASE)
            self.assertNotRegex(self.book_html, rx, f"dist/book.html raw HTML must not contain {forbidden}")
            self.assertNotRegex(self.book_text, rx, f"dist/book.html visible text must not contain {forbidden}")

        # GoalWorld vs GoalChain technical lab note stays only on about.html; shared footer is clean
        self.assertRegex(self.about_text, r"GoalWorld.*GoalChain", "Missing brand separation note in about.html")
        self.assertNotIn("footer-brand-sep", self.index_html)
        self.assertNotIn("footer-brand-sep", self.book_html)

    def test_sticky_cta_decoupled_on_book_only(self):
        # /book sticky mobile CTA: Read Ch. 1 free + Join waitlist (no play.goalworld.fun)
        book_hrefs = [h for h, _ in self.book_doc.sticky_cta_links]
        book_labels = [t for _, t in self.book_doc.sticky_cta_links]
        self.assertEqual(["#sample", "#waitlist"], book_hrefs)
        self.assertEqual(["Read Ch. 1 free", "Join waitlist"], book_labels)
        self.assertFalse(any("play.goalworld.fun" in h for h in book_hrefs))

        # Other pages keep original sticky CTA unchanged
        index_hrefs = [h for h, _ in self.index_doc.sticky_cta_links]
        index_labels = [t for _, t in self.index_doc.sticky_cta_links]
        self.assertEqual(["/book.html#sample", "https://play.goalworld.fun/"], index_hrefs)
        self.assertEqual(["Read Book 1 free", "Play"], index_labels)

    def test_banned_strings_strict_passes(self):
        # Strict check on src/pages (default) and built dist/book.html
        self.assertEqual(0, cbs.main(["--strict"]))
        self.assertEqual(0, cbs.main([os.path.join(DIST_DIR, "book.html"), "--strict"]))
        # Zero warnings on book.html too
        rules = cbs.load_rules(os.path.join(TOOLS_DIR, "banned_strings.json"))
        hits = cbs.scan_text(self.book_text, rules)
        self.assertEqual([], hits, f"Unexpected banned_strings hits on dist/book.html: {hits}")

    def test_local_link_check_passes(self):
        res = subprocess.run(
            [sys.executable, os.path.join(TOOLS_DIR, "check_links.py"), "--local-only"],
            cwd=SITE_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, res.returncode, f"check_links.py failed:\n{res.stdout}\n{res.stderr}")


if __name__ == "__main__":
    unittest.main()
