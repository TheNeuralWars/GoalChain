#!/usr/bin/env python3
"""Offline unit tests for scripts/editorial_suite/bilingual_parity.py and canon/v7.1/es_glossary_v7_1.json."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SUITE_DIR = os.path.dirname(TESTS_DIR)
REPO_ROOT = os.path.dirname(os.path.dirname(SUITE_DIR))
CLI_PATH = os.path.join(SUITE_DIR, "bilingual_parity.py")
GLOSSARY_PATH = os.path.join(REPO_ROOT, "canon", "v7.1", "es_glossary_v7_1.json")

if SUITE_DIR not in sys.path:
    sys.path.insert(0, SUITE_DIR)

import bilingual_parity as bp  # noqa: E402


CLEAN_EN_CHAPTER = """# Chapter 1 — The 158th Leaf

In Neo-Citania, Mileo Chen examined the oak outside the spire and noticed the 158th leaf defying the 432 Hz hum of the Link.

Emma Lockhart gripped the crayon drawing inside the cell while Protocol 23-R flashed across the terminal.

"Hold the signal at 528 Hz," Kora Vega whispered. As Mileo's partner in The Fractured, she trusted Sierra Catalano and the Serpent's Coil above all else.

"Do not break formation," Sierra Catalano answered across the Yggdrasil Network.

The Neural Wars: Fractured Code spans 15 chapters + epilogue, planned for 2027 at $0.99 launch week and $3.99 regular.
"""

CLEAN_ES_CHAPTER = """# Capítulo 1 — La 158.ª hoja

En Neo-Citania, Mileo Chen observó el roble frente a la torre y descubrió la 158.ª hoja desafiando el zumbido de 432 Hz de El Vínculo.

Emma Lockhart apretaba el dibujo de crayón dentro de la celda mientras el Protocolo 23-R parpadeaba en la terminal.

—Mantén la señal en 528 Hz —susurró Kora Vega. Como pareja de Mileo en Los Fracturados, confiaba en Sierra Catalano y en la Espiral de la Serpiente por encima de todo.

—No rompas la formación —respondió Sierra Catalano a través de la Red Yggdrasil.

Las Guerras Neuronales: Código Fracturado consta de 15 capítulos + epílogo, previsto para 2027 a $0.99 en semana de lanzamiento y $3.99 regular.
"""


class BilingualParityTests(unittest.TestCase):
    def _write_pair(self, tmpdir: str, en_text: str, es_text: str) -> tuple[str, str]:
        en_file = os.path.join(tmpdir, "ch01_en.md")
        es_file = os.path.join(tmpdir, "ch01_es.md")
        with open(en_file, "w", encoding="utf-8") as f:
            f.write(en_text)
        with open(es_file, "w", encoding="utf-8") as f:
            f.write(es_text)
        return en_file, es_file

    def _run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, CLI_PATH, *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_glossary_file_loads_and_locks_required_canon_terms(self):
        glossary = bp.load_glossary(GLOSSARY_PATH)
        self.assertEqual(glossary["canon_version"], "7.1")
        es_terms = {entry["es"] for entry in glossary["locked_terms"]}
        for required in (
            "Neo-Citania",
            "Kora Vega",
            "pareja",
            "Mileo Chen",
            "Emma Lockhart",
            "Sierra Catalano",
            "158.ª hoja",
            "Espiral de la Serpiente",
            "Protocolo 23-R",
            "432 Hz",
            "528 Hz",
            "15 capítulos + epílogo",
            "$0.99",
            "$3.99",
            "2027",
            "Código Fracturado",
        ):
            self.assertIn(required, es_terms, f"Missing locked ES canon term: {required}")

    def test_clean_en_es_pair_passes_strict_and_json_report(self):
        with tempfile.TemporaryDirectory() as td:
            en_f, es_f = self._write_pair(td, CLEAN_EN_CHAPTER, CLEAN_ES_CHAPTER)
            proc = self._run_cli("--en", en_f, "--es", es_f, "--glossary", GLOSSARY_PATH, "--strict", "--json")
            self.assertEqual(proc.returncode, 0, f"Unexpected failure:\n{proc.stdout}\n{proc.stderr}")
            data = json.loads(proc.stdout)
            self.assertEqual(data["status"], "PASS")
            self.assertEqual(data["canon_version"], "7.1")
            self.assertEqual(data["summary"]["errors"], 0)
            self.assertEqual(data["summary"]["warnings"], 0)
            self.assertGreaterEqual(data["summary"]["glossary_terms_checked"], 14)
            self.assertEqual(
                data["summary"]["glossary_terms_matched"],
                data["summary"]["glossary_terms_checked"],
            )
            self.assertEqual(len(data["chapters"]), 1)
            self.assertEqual(data["chapters"][0]["en_dialogue_turns"], 2)
            self.assertEqual(data["chapters"][0]["es_dialogue_turns"], 2)

    def test_directory_parity_and_chapter_count_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            en_dir = os.path.join(td, "en")
            es_dir = os.path.join(td, "es")
            os.makedirs(en_dir)
            os.makedirs(es_dir)
            with open(os.path.join(en_dir, "01.md"), "w", encoding="utf-8") as f:
                f.write(CLEAN_EN_CHAPTER)
            with open(os.path.join(en_dir, "02.md"), "w", encoding="utf-8") as f:
                f.write(CLEAN_EN_CHAPTER)
            with open(os.path.join(es_dir, "01.md"), "w", encoding="utf-8") as f:
                f.write(CLEAN_ES_CHAPTER)

            report = bp.audit_bilingual_parity(en_dir, es_dir, glossary_path=GLOSSARY_PATH, strict=True)
            self.assertEqual(report["status"], "FAIL")
            codes = {f["code"] for f in report["findings"]}
            self.assertIn("parity-chapter-count-mismatch", codes)
            self.assertIn("parity-missing-pair", codes)

    def test_structural_paragraph_and_dialogue_drift_detected(self):
        with tempfile.TemporaryDirectory() as td:
            en_text = (
                "# Chapter 1\n\n"
                "Mileo Chen walked through Neo-Citania.\n\n"
                '"First line," he said.\n\n'
                '"Second line," Kora Vega replied.\n\n'
                '"Third line," Sierra Catalano added.\n\n'
                "Final paragraph in Neo-Citania.\n"
            )
            es_text = "# Capítulo 1\n\nMileo Chen caminó por Neo-Citania con Kora Vega y Sierra Catalano en un único bloque narrativo sin diálogos."
            en_f, es_f = self._write_pair(td, en_text, es_text)
            report = bp.audit_bilingual_parity(en_f, es_f, glossary_path=GLOSSARY_PATH)
            self.assertEqual(report["status"], "FAIL")
            codes = {f["code"] for f in report["findings"]}
            self.assertIn("parity-paragraph-drift", codes)
            self.assertIn("parity-dialogue-missing", codes)

    def test_glossary_lock_rejects_missing_and_forbidden_terms(self):
        with tempfile.TemporaryDirectory() as td:
            bad_es = (
                CLEAN_ES_CHAPTER
                .replace("Neo-Citania", "Neo-Veridia")
                .replace("158.ª hoja", "158va hoja")
                .replace("Espiral de la Serpiente", "Bobina de la Serpiente")
                .replace("Protocolo 23-R", "Protocolo 23R")
            )
            en_f, es_f = self._write_pair(td, CLEAN_EN_CHAPTER, bad_es)
            report = bp.audit_bilingual_parity(en_f, es_f, glossary_path=GLOSSARY_PATH)
            self.assertEqual(report["status"], "FAIL")
            codes = {f["code"] for f in report["findings"]}
            self.assertIn("city-neo-veridia", codes)
            self.assertIn("glossary-missing-city_neo_citania", codes)
            self.assertIn("glossary-forbidden-motif_158th_leaf", codes)
            self.assertIn("glossary-forbidden-tech_serpents_coil", codes)
            self.assertIn("glossary-forbidden-protocol_23_r", codes)
            self.assertIn("protocol-23r-drift", codes)

    def test_kora_hermana_and_kora_chen_blocked(self):
        variants = [
            "Kora Vega era la hermana de Mileo Chen en Neo-Citania.",
            "La hermana menor de Mileo observaba la 158.ª hoja.",
            "Kora Vega es el hermano de Mileo.",
            "Kora Chen activó el Protocolo 23-R.",
            "Kora Vega no es su pareja en esta versión.",
        ]
        for snippet in variants:
            with self.subTest(snippet=snippet):
                with tempfile.TemporaryDirectory() as td:
                    en_f, es_f = self._write_pair(td, CLEAN_EN_CHAPTER, CLEAN_ES_CHAPTER + "\n" + snippet + "\n")
                    report = bp.audit_bilingual_parity(en_f, es_f, glossary_path=GLOSSARY_PATH)
                    self.assertEqual(report["status"], "FAIL")
                    codes = {f["code"] for f in report["findings"]}
                    self.assertTrue(
                        codes & {"kora-hermana-drift", "kora-not-partner-negation", "glossary-forbidden-char_kora_vega"},
                        f"Expected Kora drift code for {snippet!r}, got {codes}",
                    )

    def test_wrong_chapter_count_and_price_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            bad_es = (
                CLEAN_ES_CHAPTER
                .replace("15 capítulos + epílogo", "12 capítulos + epílogo")
                .replace("$3.99", "$4.99")
            )
            en_f, es_f = self._write_pair(td, CLEAN_EN_CHAPTER, bad_es)
            report = bp.audit_bilingual_parity(en_f, es_f, glossary_path=GLOSSARY_PATH)
            self.assertEqual(report["status"], "FAIL")
            codes = {f["code"] for f in report["findings"]}
            self.assertIn("chapter-count-drift", codes)
            self.assertIn("price-drift", codes)

    def test_brand_and_crypto_leaks_blocked_while_ordinary_billetera_allowed(self):
        leaks = [
            ("GoalChain", "brand-goalchain-leak"),
            ("Solana", "brand-solana-leak"),
            ("criptomonedas en blockchain", "brand-crypto-leak"),
            ("conecta tu wallet y reclama tu NFT", "brand-token-wallet-nft-leak"),
            ("compra un token en Devnet en play.goalworld.fun", "brand-token-wallet-nft-leak"),
            ("billetera cripto oficial", "brand-token-wallet-nft-leak"),
        ]
        for leak_text, expected_code in leaks:
            with self.subTest(leak=leak_text):
                with tempfile.TemporaryDirectory() as td:
                    en_f, es_f = self._write_pair(td, CLEAN_EN_CHAPTER, CLEAN_ES_CHAPTER + "\n" + leak_text + "\n")
                    report = bp.audit_bilingual_parity(en_f, es_f, glossary_path=GLOSSARY_PATH)
                    self.assertEqual(report["status"], "FAIL")
                    codes = {f["code"] for f in report["findings"]}
                    self.assertIn(expected_code, codes)

        # Ordinary physical leather wallet in Spanish fiction should NOT trigger crypto wallet leak
        with tempfile.TemporaryDirectory() as td:
            prose = CLEAN_ES_CHAPTER + "\nMileo guardó su credencial dentro de su billetera gastada.\n"
            en_f, es_f = self._write_pair(td, CLEAN_EN_CHAPTER, prose)
            report = bp.audit_bilingual_parity(en_f, es_f, glossary_path=GLOSSARY_PATH)
            self.assertEqual(report["status"], "PASS", f"False positive on ordinary billetera: {report['findings']}")

    def test_store_names_exact_dates_and_preorder_blocked(self):
        drifts = [
            ("Disponible en Amazon y Kindle.", "store-name-leak"),
            ("Publicado vía KDP y Apple Books.", "store-name-leak"),
            ("Estreno el 15 de marzo de 2027.", "release-exact-date-2027"),
            ("Fecha confirmada: 2027-02-08.", "release-exact-date-2027"),
            ("Llega en Q1 2027.", "release-exact-date-2027"),
            ("Lanzamiento en febrero de 2027.", "release-exact-date-2027"),
            ("Lanzamiento en 2026.", "release-stale-year"),
            ("Preventa abierta, ya disponible hoy.", "unverified-launch-claim"),
        ]
        for text, expected_code in drifts:
            with self.subTest(drift=text):
                with tempfile.TemporaryDirectory() as td:
                    en_f, es_f = self._write_pair(td, CLEAN_EN_CHAPTER, CLEAN_ES_CHAPTER + "\n" + text + "\n")
                    report = bp.audit_bilingual_parity(en_f, es_f, glossary_path=GLOSSARY_PATH)
                    self.assertEqual(report["status"], "FAIL")
                    codes = {f["code"] for f in report["findings"]}
                    self.assertIn(expected_code, codes)

    def test_register_consistency_warnings_and_strict_escalation(self):
        with tempfile.TemporaryDirectory() as td:
            mixed_es = (
                CLEAN_ES_CHAPTER
                + "\n—Che, vos tenés que venir ahora, aunque tú sabes que no puedes fallar.\n"
            )
            en_f, es_f = self._write_pair(td, CLEAN_EN_CHAPTER, mixed_es)

            # Non-strict mode: WARN -> exit 0
            proc_warn = self._run_cli("--en", en_f, "--es", es_f, "--glossary", GLOSSARY_PATH, "--json")
            self.assertEqual(proc_warn.returncode, 0)
            rep_warn = json.loads(proc_warn.stdout)
            self.assertEqual(rep_warn["status"], "WARN")
            codes = {f["code"] for f in rep_warn["findings"]}
            self.assertIn("register-rioplatense-in-neutral", codes)
            self.assertIn("register-mixed-voseo-tuteo", codes)

            # Strict mode: WARN escalates to FAIL -> exit 1
            proc_strict = self._run_cli("--en", en_f, "--es", es_f, "--glossary", GLOSSARY_PATH, "--strict", "--json")
            self.assertEqual(proc_strict.returncode, 1)
            rep_strict = json.loads(proc_strict.stdout)
            self.assertEqual(rep_strict["status"], "FAIL")

    def test_missing_input_returns_exit_code_2(self):
        proc = self._run_cli("--en", "/nonexistent/en.md", "--es", "/nonexistent/es.md", "--json")
        self.assertEqual(proc.returncode, 2)
        data = json.loads(proc.stdout)
        self.assertEqual(data["status"], "INPUT_ERROR")

    def test_backwards_compatible_compare_editions_function(self):
        with tempfile.TemporaryDirectory() as td:
            en_dir = os.path.join(td, "en")
            es_dir = os.path.join(td, "es")
            os.makedirs(en_dir)
            os.makedirs(es_dir)
            with open(os.path.join(en_dir, "ch01.md"), "w", encoding="utf-8") as f:
                f.write(CLEAN_EN_CHAPTER)
            with open(os.path.join(es_dir, "ch01.md"), "w", encoding="utf-8") as f:
                f.write(CLEAN_ES_CHAPTER)
            report = bp.compare_editions(es_dir, en_dir, glossary_path=GLOSSARY_PATH)
            self.assertEqual(report["status"], "PASS")

    def test_unicode_nfd_and_zero_width_soft_hyphen_bypasses_blocked(self):
        # Decomposed NFD valid Spanish ('Co\u0301digo') still matches locked Canon v7.1 glossary
        with tempfile.TemporaryDirectory() as td:
            nfd_es = CLEAN_ES_CHAPTER.replace("Código", "Co\u0301digo")
            en_f, es_f = self._write_pair(td, CLEAN_EN_CHAPTER, nfd_es)
            clean_rep = bp.audit_bilingual_parity(en_f, es_f, glossary_path=GLOSSARY_PATH, strict=True)
            self.assertEqual(clean_rep["status"], "PASS", f"NFD valid ES failed: {clean_rep['findings']}")

        # Adversarial NFD + zero-width / soft-hyphen bypasses must NOT evade canon/glossary/brand rules
        bypasses = [
            ("Kora Vega, her\u200bmana de Mileo.", "kora-hermana-drift"),
            ("Kora Vega, her\u00admana menor.", "kora-hermana-drift"),
            ("Co\u200b\u0301digo Ro\u200bto en 12 capi\u0301tulos.", "glossary-forbidden-title_fractured_code"),
            ("Go\u2060al\ufeffChain en So\u200flana.", "brand-goalchain-leak"),
        ]
        for snippet, expected_code in bypasses:
            with self.subTest(snippet=snippet):
                with tempfile.TemporaryDirectory() as td:
                    en_f, es_f = self._write_pair(td, CLEAN_EN_CHAPTER, CLEAN_ES_CHAPTER + "\n" + snippet + "\n")
                    rep = bp.audit_bilingual_parity(en_f, es_f, glossary_path=GLOSSARY_PATH)
                    self.assertEqual(rep["status"], "FAIL")
                    self.assertIn(expected_code, {f["code"] for f in rep["findings"]})

    def test_chapter_guide_json_bilingual_canon_v7_1_parity(self):
        chapter_guide_path = os.path.join(REPO_ROOT, "goalworld_site", "src", "data", "chapter-guide.json")
        self.assertTrue(os.path.isfile(chapter_guide_path), "Missing goalworld_site/src/data/chapter-guide.json")
        with open(chapter_guide_path, encoding="utf-8") as fh:
            data = json.load(fh)

        self.assertEqual(data["edition"], "Official v7.1")
        self.assertEqual(data["structure"], {"chapters": 15, "epilogue": True, "total_entries": 16})
        entries = data["entries"]
        self.assertEqual(len(entries), 16)
        self.assertEqual([e["id"] for e in entries], [f"ch-{i:02d}" for i in range(1, 16)] + ["epilogue"])
        for entry in entries:
            self.assertEqual(list(entry["en"].keys()), list(entry["es"].keys()))
            self.assertEqual(len(entry["en"]["focus_tags"]), len(entry["es"]["focus_tags"]))

        glossary = bp.load_glossary(GLOSSARY_PATH)
        en_blob = "\n---\n".join(
            list(data["section"]["en"].values())
            + [a["en"] for a in data["acts"]]
            + [e["en"][k] for e in entries for k in ("label", "title", "spoiler_free_hook")]
            + [t for e in entries for t in e["en"]["focus_tags"]]
        )
        es_blob = "\n---\n".join(
            list(data["section"]["es"].values())
            + [a["es"] for a in data["acts"]]
            + [e["es"][k] for e in entries for k in ("label", "title", "spoiler_free_hook")]
            + [t for e in entries for t in e["es"]["focus_tags"]]
        )
        self.assertEqual([], bp._check_forbidden_es_rules("chapter-guide.json(es)", es_blob, glossary))
        checked, matched, gloss_hits = bp._check_glossary_compliance("chapter-guide.json", en_blob, es_blob, glossary)
        self.assertGreaterEqual(checked, 14)
        self.assertEqual(checked, matched, f"Glossary parity drift: {[h.to_dict() for h in gloss_hits]}")
        self.assertEqual([], [h.to_dict() for h in gloss_hits])
        self.assertEqual(
            [],
            bp._check_register_consistency("chapter-guide.json(es)", es_blob, glossary, target_register="neutral"),
        )


if __name__ == "__main__":
    unittest.main()
