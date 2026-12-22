"""Comprehensive unittest suite for GoalWorld Site Unified CI Runner
(goalworld_site/tools/site_ci_runner.py).

Covers:
  - Positive end-to-end runs (--strict, --json, --build, --only subsets, human report)
  - Negative failure paths (Canon v7.1 / Kit / build placeholder corruption, failing
    unit tests, zero-test discovery, skipped tests under --strict)
  - --fail-fast short-circuiting (early and mid-pipeline)
  - Fail-closed guarantees (malformed JSON, contradictory exit codes, zero gates,
    failing build.mjs, recursion-depth safety ceiling)
  - Exit code 2 for unknown/empty --only gates, bad/missing paths, and bad CLI flags

Run: python3 -m unittest discover -s goalworld_site/tools/tests -v
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE_DIR = os.path.dirname(TOOLS_DIR)
DIST_DIR = os.path.join(SITE_DIR, "dist")
CLI_PATH = os.path.join(TOOLS_DIR, "site_ci_runner.py")

sys.path.insert(0, TOOLS_DIR)
import site_ci_runner as ci


def run_cli_subproc(args: list[str], *, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, CLI_PATH, *args],
        cwd=os.path.dirname(SITE_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def run_cli_inproc(args: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ci.main(args)
    return code, out.getvalue(), err.getvalue()


class TestSiteCiRunnerParsing(unittest.TestCase):
    def test_parse_only_gates_valid_canonical_order_and_dedup(self):
        self.assertEqual(list(ci.CANONICAL_GATES), ci.parse_only_gates(None))
        self.assertEqual(
            ["build", "reader_a11y_canon", "unittests"],
            ci.parse_only_gates(" unittests , build , reader_a11y_canon , build "),
        )
        self.assertEqual(["launch_readiness"], ci.parse_only_gates("launch_readiness"))

    def test_parse_only_gates_rejects_unknown_and_empty(self):
        for bad in ("", "   ", ",", "build,", ",build", "bogus", "build,bogus", "launch_readiness,foo"):
            with self.assertRaises(ci.UsageError, msg=f"Expected UsageError for {bad!r}"):
                ci.parse_only_gates(bad)

    def test_parse_unittest_output_variants(self):
        ok = ci._parse_unittest_output("test_a ... ok\n-----\nRan 12 tests in 0.145s\n\nOK\n", "")
        self.assertEqual(12, ok["tests_run"])
        self.assertEqual("OK", ok["status_token"])
        self.assertEqual(0, ok["failures"])
        self.assertEqual(0, ok["skipped"])

        sk = ci._parse_unittest_output("Ran 5 tests in 0.020s\n\nOK (skipped=2)\n", "")
        self.assertEqual(5, sk["tests_run"])
        self.assertEqual("OK", sk["status_token"])
        self.assertEqual(2, sk["skipped"])

        fl = ci._parse_unittest_output("Ran 9 tests in 0.400s\n\nFAILED (failures=2, errors=1)\n", "")
        self.assertEqual(9, fl["tests_run"])
        self.assertEqual("FAILED", fl["status_token"])
        self.assertEqual(2, fl["failures"])
        self.assertEqual(1, fl["errors"])

        zero = ci._parse_unittest_output("Ran 0 tests in 0.000s\n\nOK\n", "")
        self.assertEqual(0, zero["tests_run"])
        self.assertEqual("OK", zero["status_token"])

        zero_py312 = ci._parse_unittest_output("Ran 0 tests in 0.000s\n\nNO TESTS RAN\n", "")
        self.assertEqual(0, zero_py312["tests_run"])
        self.assertEqual("NO_TESTS_RAN", zero_py312["status_token"])

        bad = ci._parse_unittest_output("unexpected crash traceback", "")
        self.assertIsNone(bad["tests_run"])
        self.assertIsNone(bad["status_token"])


class TestSiteCiRunnerEndToEnd(unittest.TestCase):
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

    def _make_temp_tests_dir(self, code: str, filename: str = "test_sample.py") -> tempfile.TemporaryDirectory:
        td = tempfile.TemporaryDirectory()
        if code:
            with open(os.path.join(td.name, filename), "w", encoding="utf-8") as fh:
                fh.write(code)
        return td

    def _clone_full_dist(self) -> tempfile.TemporaryDirectory:
        td = tempfile.TemporaryDirectory()
        dst = os.path.join(td.name, "dist")
        shutil.copytree(DIST_DIR, dst)
        return td

    def _write_temp_script(self, directory: str, name: str, source: str) -> str:
        path = os.path.join(directory, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(source)
        return path

    # ---- Positive End-to-End Tests ----

    def test_e2e_strict_json_build_all_four_gates_pass(self):
        passing_tests = (
            "import unittest\n"
            "class SamplePassingTests(unittest.TestCase):\n"
            "    def test_one(self): self.assertEqual(2, 1 + 1)\n"
            "    def test_two(self): self.assertTrue('Neo-Citania'.startswith('Neo'))\n"
        )
        with self._make_temp_tests_dir(passing_tests) as tests_dir:
            proc = run_cli_subproc(["--strict", "--json", "--build", "--tests-dir", tests_dir])
            self.assertEqual(0, proc.returncode, f"Expected PASS:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["passed"])
            self.assertTrue(payload["strict"])
            self.assertTrue(payload["build_requested"])
            self.assertEqual("v7.1", payload["canon"])
            self.assertEqual(list(ci.CANONICAL_GATES), payload["selected_gates"])

            s = payload["summary"]
            self.assertEqual("PASS", s["status"])
            self.assertEqual(4, s["gates_total"])
            self.assertEqual(4, s["gates_executed"])
            self.assertEqual(4, s["gates_passed"])
            self.assertEqual(0, s["gates_failed"])
            self.assertEqual(0, s["gates_skipped"])
            self.assertEqual(0, s["errors"])
            self.assertEqual(0, s["warnings"])

            by_id = {g["id"]: g for g in payload["gates"]}
            self.assertEqual("PASS", by_id["build"]["status"])
            self.assertTrue(by_id["build"]["metrics"]["build_executed"])
            self.assertEqual(0, by_id["build"]["metrics"]["build_exit_code"])
            self.assertEqual(0, by_id["build"]["metrics"]["unresolved_placeholders"])

            self.assertEqual("PASS", by_id["launch_readiness"]["status"])
            self.assertEqual(7, by_id["launch_readiness"]["metrics"]["gates_total"])
            self.assertEqual(7, by_id["launch_readiness"]["metrics"]["gates_passed"])

            self.assertEqual("PASS", by_id["reader_a11y_canon"]["status"])
            self.assertGreaterEqual(by_id["reader_a11y_canon"]["metrics"]["contrast_pairs_checked"], 8)

            self.assertEqual("PASS", by_id["unittests"]["status"])
            self.assertEqual(2, by_id["unittests"]["metrics"]["tests_run"])

    def test_e2e_human_report_and_only_subset_and_real_tests_pattern(self):
        proc = run_cli_subproc(["--strict", "--only", "build,reader_a11y_canon"])
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("GoalWorld Site Unified CI Runner", proc.stdout)
        self.assertIn("VERDICT: PASS (2/2 gates passed, 0 errors, 0 warnings", proc.stdout)

        # Verify real tools/tests discovery using a non-recursive pattern
        proc_ut = run_cli_subproc(
            ["--strict", "--json", "--only", "unittests", "--tests-pattern", "test_check_banned_strings.py"]
        )
        self.assertEqual(0, proc_ut.returncode, proc_ut.stderr)
        rep = json.loads(proc_ut.stdout)
        self.assertTrue(rep["passed"])
        self.assertEqual(["unittests"], rep["selected_gates"])
        self.assertGreaterEqual(rep["gates"][0]["metrics"]["tests_run"], 5)

    def test_e2e_build_flag_works_when_only_launch_readiness_selected(self):
        proc = run_cli_subproc(["--strict", "--json", "--build", "--only", "launch_readiness"])
        self.assertEqual(0, proc.returncode, f"Failed:\n{proc.stdout}\n{proc.stderr}")
        rep = json.loads(proc.stdout)
        self.assertTrue(rep["passed"])
        self.assertEqual(["launch_readiness"], rep["selected_gates"])
        self.assertEqual(7, rep["gates"][0]["metrics"]["gates_passed"])

    # ---- Negative Failure-Path & --fail-fast Tests (Exit Code 1) ----

    def test_negative_corrupted_dist_fails_all_three_gates_without_fail_fast(self):
        with self._clone_full_dist() as td:
            dist = os.path.join(td, "dist")
            book = os.path.join(dist, "book.html")
            with open(book, encoding="utf-8") as fh:
                html_text = fh.read()
            mutated = (
                html_text.replace("his partner in the resistance", "his sister in the resistance")
                .replace('data-sv-form="10366763"', 'data-sv-form="00000000"')
                .replace("</body>", "<p>{{UNRESOLVED_CI_TOKEN}} Powered by GoalChain on Solana.</p></body>")
            )
            with open(book, "w", encoding="utf-8") as fh:
                fh.write(mutated)

            proc = run_cli_subproc(
                [dist, "--strict", "--json", "--only", "build,launch_readiness,reader_a11y_canon"]
            )
            self.assertEqual(1, proc.returncode)
            rep = json.loads(proc.stdout)
            self.assertFalse(rep["passed"])
            self.assertEqual(3, rep["summary"]["gates_executed"])
            self.assertEqual(3, rep["summary"]["gates_failed"])
            self.assertEqual(0, rep["summary"]["gates_skipped"])
            by_id = {g["id"]: g for g in rep["gates"]}
            self.assertEqual("FAIL", by_id["build"]["status"])
            self.assertEqual("FAIL", by_id["launch_readiness"]["status"])
            self.assertEqual("FAIL", by_id["reader_a11y_canon"]["status"])
            self.assertGreater(rep["summary"]["errors"], 0)

    def test_negative_fail_fast_stops_immediately_on_first_failure(self):
        passing_tests = (
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    def test_ok(self): self.assertTrue(True)\n"
        )
        with self._clone_full_dist() as td, self._make_temp_tests_dir(passing_tests) as tests_dir:
            dist = os.path.join(td, "dist")
            book = os.path.join(dist, "book.html")
            with open(book, encoding="utf-8") as fh:
                html_text = fh.read()
            with open(book, "w", encoding="utf-8") as fh:
                fh.write(html_text.replace("</body>", "<p>{{UNRESOLVED_PLACEHOLDER}}</p></body>"))

            proc = run_cli_subproc([dist, "--strict", "--json", "--fail-fast", "--tests-dir", tests_dir])
            self.assertEqual(1, proc.returncode)
            rep = json.loads(proc.stdout)
            self.assertFalse(rep["passed"])
            self.assertTrue(rep["fail_fast"])
            self.assertEqual(1, rep["summary"]["gates_executed"])
            self.assertEqual(1, rep["summary"]["gates_failed"])
            self.assertEqual(3, rep["summary"]["gates_skipped"])
            statuses = {g["id"]: g["status"] for g in rep["gates"]}
            self.assertEqual(
                {
                    "build": "FAIL",
                    "launch_readiness": "SKIPPED",
                    "reader_a11y_canon": "SKIPPED",
                    "unittests": "SKIPPED",
                },
                statuses,
            )

    def test_negative_fail_fast_mid_pipeline_after_build_passes(self):
        passing_tests = (
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    def test_ok(self): self.assertTrue(True)\n"
        )
        with self._clone_full_dist() as td, self._make_temp_tests_dir(passing_tests) as tests_dir:
            dist = os.path.join(td, "dist")
            book = os.path.join(dist, "book.html")
            with open(book, encoding="utf-8") as fh:
                html_text = fh.read()
            # Valid HTML without placeholders (so build passes), but breaks Canon v7.1
            with open(book, "w", encoding="utf-8") as fh:
                fh.write(html_text.replace("his partner in the resistance", "his sister in the resistance"))

            proc = run_cli_subproc([dist, "--strict", "--json", "--fail-fast", "--tests-dir", tests_dir])
            self.assertEqual(1, proc.returncode)
            rep = json.loads(proc.stdout)
            statuses = {g["id"]: g["status"] for g in rep["gates"]}
            self.assertEqual(
                {
                    "build": "PASS",
                    "launch_readiness": "FAIL",
                    "reader_a11y_canon": "SKIPPED",
                    "unittests": "SKIPPED",
                },
                statuses,
            )

    def test_negative_failing_unittest_and_zero_tests_and_strict_skip(self):
        # 1. Failing unit test -> exit 1
        failing_code = (
            "import unittest\n"
            "class FailingCase(unittest.TestCase):\n"
            "    def test_boom(self): self.assertEqual(1, 2)\n"
        )
        with self._make_temp_tests_dir(failing_code) as td:
            proc = run_cli_subproc(["--strict", "--json", "--only", "unittests", "--tests-dir", td])
            self.assertEqual(1, proc.returncode)
            rep = json.loads(proc.stdout)
            self.assertFalse(rep["passed"])
            self.assertEqual("FAIL", rep["gates"][0]["status"])
            self.assertEqual(1, rep["gates"][0]["metrics"]["failures"])

        # 2. Empty tests dir (unittest exits 0 with Ran 0 tests) -> NEVER false-green; must exit 1!
        with self._make_temp_tests_dir("") as empty_td:
            proc = run_cli_subproc(["--strict", "--json", "--only", "unittests", "--tests-dir", empty_td])
            self.assertEqual(1, proc.returncode)
            rep = json.loads(proc.stdout)
            self.assertFalse(rep["passed"])
            codes = {f["code"] for f in rep["findings"]}
            self.assertIn("zero-tests-discovered", codes)

        # 3. Skipped test: WARN (exit 0) in standard mode, FAIL (exit 1) under --strict
        skipped_code = (
            "import unittest\n"
            "class SkippedCase(unittest.TestCase):\n"
            "    def test_ok(self): self.assertTrue(True)\n"
            "    @unittest.skip('demo skip')\n"
            "    def test_sk(self): pass\n"
        )
        with self._make_temp_tests_dir(skipped_code) as skip_td:
            proc_std = run_cli_subproc(["--json", "--only", "unittests", "--tests-dir", skip_td])
            self.assertEqual(0, proc_std.returncode)
            rep_std = json.loads(proc_std.stdout)
            self.assertEqual("WARN", rep_std["gates"][0]["status"])

            proc_strict = run_cli_subproc(["--strict", "--json", "--only", "unittests", "--tests-dir", skip_td])
            self.assertEqual(1, proc_strict.returncode)
            rep_strict = json.loads(proc_strict.stdout)
            self.assertFalse(rep_strict["passed"])
            self.assertIn("unittest-skipped", {f["code"] for f in rep_strict["findings"]})

    # ---- Fail-Closed Subprocess / Malformed JSON / Zero-Gates Guard Tests ----

    def test_fail_closed_malformed_json_and_contradictory_child_outputs(self):
        with tempfile.TemporaryDirectory() as td:
            bad_json_tool = self._write_temp_script(
                td, "malformed.py", "import sys\nprint('{not-valid-json')\nsys.exit(0)\n"
            )
            rep_mal = ci.run_ci(
                DIST_DIR,
                strict=True,
                only_gates=["launch_readiness", "reader_a11y_canon"],
                tool_overrides={
                    "launch_readiness": bad_json_tool,
                    "reader_a11y_canon": bad_json_tool,
                },
            )
            self.assertFalse(rep_mal["passed"])
            self.assertEqual(2, rep_mal["summary"]["gates_failed"])
            self.assertEqual({"malformed-json"}, {f["code"] for f in rep_mal["findings"]})

            # Non-zero exit code EVEN WHEN JSON claims PASS -> MUST FAIL CLOSED
            fake_pass_launch = self._write_temp_script(
                td,
                "fake_launch.py",
                (
                    "import json, sys\n"
                    "print(json.dumps({'passed': True, 'summary': {'gates_total': 1, 'gates_passed': 1, "
                    "'gates_warned': 0, 'gates_failed': 0, 'errors': 0, 'warnings': 0}, "
                    "'gates': [{'id': 'build', 'status': 'PASS', 'errors': 0, 'warnings': 0}], 'findings': []}))\n"
                    "sys.exit(1)\n"
                ),
            )
            fake_pass_reader = self._write_temp_script(
                td,
                "fake_reader.py",
                (
                    "import json, sys\n"
                    "print(json.dumps({'audit_mode': 'book_surface', 'audited_pages': ['book.html'], "
                    "'summary': {'errors': 0, 'warnings': 0, 'contrast_pairs_checked': 8, "
                    "'contrast_aa_passed': 8, 'contrast_aaa_passed': 7, 'status': 'PASS'}, 'findings': []}))\n"
                    "sys.exit(2)\n"
                ),
            )
            rep_nz = ci.run_ci(
                DIST_DIR,
                strict=True,
                only_gates=["launch_readiness", "reader_a11y_canon"],
                tool_overrides={
                    "launch_readiness": fake_pass_launch,
                    "reader_a11y_canon": fake_pass_reader,
                },
            )
            self.assertFalse(rep_nz["passed"])
            self.assertEqual(2, rep_nz["summary"]["gates_failed"])
            self.assertEqual({"nonzero-exit"}, {f["code"] for f in rep_nz["findings"]})

            # Zero gates in launch_readiness JSON with exit 0 -> MUST FAIL CLOSED
            zero_gates_launch = self._write_temp_script(
                td,
                "zero_launch.py",
                (
                    "import json, sys\n"
                    "print(json.dumps({'passed': True, 'summary': {'gates_total': 0, 'gates_passed': 0, "
                    "'gates_warned': 0, 'gates_failed': 0, 'errors': 0, 'warnings': 0}, "
                    "'gates': [], 'findings': []}))\n"
                    "sys.exit(0)\n"
                ),
            )
            rep_zg = ci.run_ci(
                DIST_DIR,
                strict=True,
                only_gates=["launch_readiness"],
                tool_overrides={"launch_readiness": zero_gates_launch},
            )
            self.assertFalse(rep_zg["passed"])
            self.assertIn("zero-or-mismatched-gates", {f["code"] for f in rep_zg["findings"]})

            # Failing build.mjs -> MUST FAIL CLOSED
            failing_build = self._write_temp_script(
                td, "fail_build.mjs", "console.error('synthetic build failure'); process.exit(1);\n"
            )
            rep_bld = ci.run_ci(
                DIST_DIR,
                run_build=True,
                strict=True,
                only_gates=["build"],
                tool_overrides={"build_mjs": failing_build},
            )
            self.assertFalse(rep_bld["passed"])
            self.assertIn("build-nonzero-exit", {f["code"] for f in rep_bld["findings"]})

    def test_fail_closed_zero_gates_selected_and_recursion_depth_guard(self):
        # 0 gates selected programmatically -> NEVER false-green
        rep_empty = ci.run_ci(DIST_DIR, strict=True, only_gates=[])
        self.assertFalse(rep_empty["passed"])
        self.assertEqual(0, rep_empty["summary"]["gates_executed"])
        self.assertIn("zero-gates-selected", {f["code"] for f in rep_empty["findings"]})

        # Recursion depth ceiling -> fail closed cleanly
        prev = os.environ.get(ci.CI_DEPTH_ENV)
        try:
            os.environ[ci.CI_DEPTH_ENV] = str(ci.MAX_CI_DEPTH)
            rep_rec = ci.run_ci(DIST_DIR, strict=True, only_gates=["build"])
            self.assertFalse(rep_rec["passed"])
            self.assertIn("ci-recursion-depth-exceeded", {f["code"] for f in rep_rec["findings"]})
        finally:
            if prev is None:
                os.environ.pop(ci.CI_DEPTH_ENV, None)
            else:
                os.environ[ci.CI_DEPTH_ENV] = prev

    # ---- Exit Code 2: Usage / Unknown Gate / Bad Path Tests ----

    def test_unknown_and_empty_only_gate_exits_2(self):
        for bad_only in ("unknown_gate", "build,unknown_gate", "", "build,"):
            proc = run_cli_subproc(["--strict", "--only", bad_only])
            self.assertEqual(2, proc.returncode, f"Expected exit 2 for --only {bad_only!r}")
            self.assertIn("error:", proc.stderr.lower())

    def test_bad_paths_and_invalid_cli_flags_exit_2(self):
        # 1. Non-existent dist_dir
        code, _, err = run_cli_inproc(["/nonexistent/path/to/goalworld/dist", "--strict"])
        self.assertEqual(2, code)
        self.assertIn("dist directory not found", err)

        with tempfile.TemporaryDirectory() as td:
            # 2. dist_dir is a regular file, not a directory
            plain_file = os.path.join(td, "not_a_dir.html")
            with open(plain_file, "w", encoding="utf-8") as fh:
                fh.write("<html></html>")
            code_file, _, err_file = run_cli_inproc([plain_file, "--only", "build"])
            self.assertEqual(2, code_file)
            self.assertIn("not a directory", err_file)

            # 3. Missing --site-dir
            code_site, _, err_site = run_cli_inproc([DIST_DIR, "--site-dir", os.path.join(td, "no_site")])
            self.assertEqual(2, code_site)
            self.assertIn("site directory not found", err_site)

            # 4. --build with --site-dir lacking build.mjs
            code_bmjs, _, err_bmjs = run_cli_inproc([DIST_DIR, "--build", "--site-dir", td, "--only", "build"])
            self.assertEqual(2, code_bmjs)
            self.assertIn("build script not found", err_bmjs)

            # 5. Missing --tests-dir
            code_tests, _, err_tests = run_cli_inproc(
                ["--only", "unittests", "--tests-dir", os.path.join(td, "missing_tests")]
            )
            self.assertEqual(2, code_tests)
            self.assertIn("tests directory not found", err_tests)

            # 6. Missing --press-zip
            code_zip, _, err_zip = run_cli_inproc(
                [DIST_DIR, "--only", "launch_readiness", "--press-zip", os.path.join(td, "no.zip")]
            )
            self.assertEqual(2, code_zip)
            self.assertIn("--press-zip file not found", err_zip)

        # 7. Invalid --timeout
        code_to, _, err_to = run_cli_inproc(["--only", "build", "--timeout", "0"])
        self.assertEqual(2, code_to)
        self.assertIn("--timeout", err_to)

        # 8. Unknown CLI flag
        proc_flag = run_cli_subproc(["--nonexistent-flag-xyz"])
        self.assertEqual(2, proc_flag.returncode)


if __name__ == "__main__":
    unittest.main()
