"""Tests for tools/check_banned_strings.py — run: python3 -m pytest goalworld_site/tools/tests -q (or python3 -m unittest)."""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import check_banned_strings as cbs

RULES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "banned_strings.json")


class T(unittest.TestCase):
    def setUp(self):
        self.rules = cbs.load_rules(RULES)
        self.tmp = tempfile.mkdtemp()

    def page(self, name, body):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(f"<html><head><meta name='description' content='x'></head><body>{body}</body></html>")
        return p

    def test_visible_text_skips_scripts_keeps_alt(self):
        t = cbs.visible_text("<p>Hi</p><script>var a='World Cup'</script><img alt='Neo-Veridia skyline'>")
        self.assertIn("Neo-Veridia", t)
        self.assertNotIn("World Cup", t)

    def test_detects_known_live_violations(self):
        hits = cbs.scan_text("The draft grew from about 17k to about 74k words. A human edit, AI voices and music.", self.rules)
        ids = {h["rule"] for h in hits}
        self.assertEqual({"trust-17k-74k", "policy-ai-voices"}, ids)

    def test_kora_sister_rule_is_scoped(self):
        self.assertTrue(cbs.scan_text("Kora, his long-lost sister, returns.", self.rules))
        self.assertFalse([h for h in cbs.scan_text("His sister Iris. Kora Vega leads the Fractured.", self.rules) if h["rule"] == "canon-kora-sister"])

    def test_clean_copy_passes_strict(self):
        p = self.page("ok.html", "<h1>Fractured Code</h1><p>A dystopian techno-thriller set in Neo-Citania, 2148.</p>")
        self.assertEqual(0, cbs.main([p, "--strict"]))

    def test_strict_fails_on_block_but_report_mode_does_not(self):
        p = self.page("bad.html", "<p>Play-to-earn rewards</p>")
        self.assertEqual(1, cbs.main([p, "--strict"]))
        self.assertEqual(0, cbs.main([p]))

    def test_disclaimers_are_not_violations(self):
        for ok in ("only after legal review, never as an investment.", "Nothing on this site is financial, investment or betting advice"):
            self.assertFalse([h for h in cbs.scan_text(ok, self.rules) if h["rule"] == "legal-invest"], ok)
        self.assertTrue(cbs.scan_text("Early investors share revenue.", self.rules))

    def test_warn_only_never_fails(self):
        p = self.page("warn.html", "<p>A hard sci-fi saga.</p>")
        self.assertEqual(0, cbs.main([p, "--strict"]))

    def test_bad_rules_file_exit_2(self):
        bad = os.path.join(self.tmp, "r.json")
        with open(bad, "w", encoding="utf-8") as fh:
            json.dump({"rules": [{"id": "x", "pattern": "(", "reason": "r", "severity": "block"}]}, fh)
        p = self.page("a.html", "<p>x</p>")
        self.assertEqual(2, cbs.main([p, "--rules", bad]))

    def test_no_files_exit_2(self):
        self.assertEqual(2, cbs.main([os.path.join(self.tmp, "empty_dir_missing")]))


if __name__ == "__main__":
    unittest.main()
