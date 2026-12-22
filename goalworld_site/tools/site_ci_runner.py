#!/usr/bin/env python3
"""GoalWorld Site Unified CI Runner (Canon v7.1 · Zero-Dependency Python 3 stdlib).

Single-command release & CI orchestrator for ``goalworld_site/`` combining all
four verification stages in canonical order:

  1. build              Fresh ``node goalworld_site/build.mjs`` (--build) or preflight sanity check
  2. launch_readiness   ``launch_readiness_gate.py`` (all 7 launch gates; --strict when set)
  3. reader_a11y_canon  ``reader_a11y_canon_audit.py`` (WCAG/a11y/typography/Canon v7.1/Kit 10366763)
  4. unittests          Full ``unittest`` discovery across ``goalworld_site/tools/tests``

Fail-closed guarantees:
  - Unknown or empty ``--only`` gate names exit 2 (never silently skipped).
  - Bad/missing paths or invalid CLI options exit 2.
  - 0 executed gates or 0 discovered unit tests ALWAYS fail (never false-green).
  - Non-zero subprocess exit codes, timeouts, or malformed/contradictory JSON
    from child tools fail closed (exit 1).

Usage:
  python3 goalworld_site/tools/site_ci_runner.py [dist_dir] [--strict] [--json]
                                                 [--build] [--fail-fast]
                                                 [--only build,launch_readiness,...]

Exit codes:
  0 = PASS (all selected gates passed; zero errors, and zero warnings under --strict)
  1 = FAIL (one or more gates failed, 0 gates run, or warning under --strict)
  2 = Usage / unknown gate / invalid option / missing or invalid path error
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import subprocess
import sys
import time
from typing import Any, Mapping, Sequence

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SITE_DIR = os.path.dirname(TOOLS_DIR)
DEFAULT_DIST_DIR = os.path.join(DEFAULT_SITE_DIR, "dist")
DEFAULT_TESTS_DIR = os.path.join(TOOLS_DIR, "tests")
DEFAULT_TESTS_PATTERN = "test_*.py"
DEFAULT_TIMEOUT_SECS = 180
MAX_TIMEOUT_SECS = 86400

CANONICAL_GATES: tuple[str, ...] = (
    "build",
    "launch_readiness",
    "reader_a11y_canon",
    "unittests",
)
VALID_GATE_SET = frozenset(CANONICAL_GATES)
DIST_DEPENDENT_GATES = frozenset({"build", "launch_readiness", "reader_a11y_canon"})

GATE_LABELS: dict[str, str] = {
    "build": "Site Build / Preflight Sanity",
    "launch_readiness": "Launch Readiness Gate (7 Gates)",
    "reader_a11y_canon": "Reader A11y, WCAG & Canon v7.1 Audit",
    "unittests": "Tools Unit Test Discovery Suite",
}

UNRESOLVED_PLACEHOLDER_RE = re.compile(r"\{\{[A-Z0-9_]+\}\}")
UNITTEST_RAN_RE = re.compile(r"^Ran\s+(\d+)\s+tests?\s+in\s+([0-9.]+)s\s*$", re.MULTILINE)
UNITTEST_OK_RE = re.compile(r"^OK(?:\s*\(([^)]*)\))?\s*$")
UNITTEST_FAILED_RE = re.compile(r"^FAILED\s*\(([^)]*)\)\s*$")
UNITTEST_NO_TESTS_RE = re.compile(r"^NO\s+TESTS\s+RAN(?:\s*\(([^)]*)\))?\s*$")
UNITTEST_METRIC_RE = re.compile(
    r"(failures|errors|skipped|expected failures|unexpected successes)=(\d+)",
    re.IGNORECASE,
)

CI_DEPTH_ENV = "GOALWORLD_SITE_CI_DEPTH"
MAX_CI_DEPTH = 3


class UsageError(Exception):
    """Raised for invalid CLI flags, unknown gate names, or invalid/missing paths (exit 2)."""


@dataclasses.dataclass
class CIFinding:
    gate: str
    code: str
    severity: str  # "error" | "warning"
    target: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "gate": self.gate,
            "code": self.code,
            "severity": self.severity,
            "target": self.target,
            "message": self.message,
        }


@dataclasses.dataclass
class CIGateResult:
    id: str
    name: str
    status: str  # "PASS" | "WARN" | "FAIL" | "SKIPPED"
    duration_ms: int
    summary: str
    exit_code: int | None = None
    errors: int = 0
    warnings: int = 0
    metrics: dict[str, Any] = dataclasses.field(default_factory=dict)
    findings: list[CIFinding] = dataclasses.field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "status": self.status,
            "exit_code": self.exit_code,
            "duration_ms": self.duration_ms,
            "summary": self.summary,
            "errors": self.errors,
            "warnings": self.warnings,
            "metrics": self.metrics,
            "findings": [f.to_dict() for f in self.findings],
        }


# ---------------------------------------------------------------------------
# Helpers & Validation
# ---------------------------------------------------------------------------


def parse_only_gates(raw: str | None) -> list[str]:
    """Parse ``--only`` comma-separated gate list.

    Returns canonical-ordered unique gate IDs. Raises ``UsageError`` on empty
    strings, empty segments without valid tokens, or any unknown gate name.
    """
    if raw is None:
        return list(CANONICAL_GATES)

    tokens = [part.strip() for part in raw.split(",")]
    if not tokens or any(tok == "" for tok in tokens):
        raise UsageError(
            f"invalid --only value {raw!r}: provide comma-separated gate names from "
            f"[{', '.join(CANONICAL_GATES)}]"
        )

    unknown = list(dict.fromkeys(tok for tok in tokens if tok not in VALID_GATE_SET))
    if unknown:
        raise UsageError(
            f"unknown gate name(s) in --only: {', '.join(unknown)}. "
            f"Valid gates: {', '.join(CANONICAL_GATES)}"
        )

    requested = set(tokens)
    return [g for g in CANONICAL_GATES if g in requested]


def _require_nonneg_int(obj: Mapping[str, Any], key: str, *, default: int | None = None) -> int:
    """Strictly extract a non-negative integer from a JSON mapping (rejects bool/float/str/<0)."""
    if key not in obj:
        if default is not None:
            return default
        raise KeyError(key)
    val = obj[key]
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise ValueError(f"field {key!r} must be a non-negative integer (got {val!r})")
    return val


def _decode_stream(raw: str | bytes | None) -> str:
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return raw


def _has_dedicated_reader_entry(dist_dir: str) -> tuple[bool, list[str]]:
    """Return whether a dedicated reader entry exists on disk (incl. clean-URL mirror or broken link)."""
    candidates = ("reader.html", "reader/index.html")
    found = [rel for rel in candidates if os.path.lexists(os.path.join(dist_dir, rel))]
    return bool(found), found


def _list_html_files(dist_dir: str) -> list[str]:
    found: list[str] = []
    if not os.path.isdir(dist_dir):
        return found
    for root, _, files in os.walk(dist_dir):
        for fn in files:
            if fn.endswith(".html"):
                found.append(os.path.relpath(os.path.join(root, fn), dist_dir).replace(os.sep, "/"))
    found.sort()
    return found


def _tail_snippet(text: str, max_chars: int = 400) -> str:
    cleaned = " ".join(text.strip().split())
    if len(cleaned) <= max_chars:
        return cleaned
    return "..." + cleaned[-(max_chars - 3):]


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    try:
        depth = int(env.get(CI_DEPTH_ENV, "0"))
    except ValueError:
        depth = 0
    env[CI_DEPTH_ENV] = str(depth + 1)
    return env


def _run_subprocess(
    cmd: Sequence[str],
    *,
    cwd: str,
    timeout_secs: int,
) -> tuple[int | None, str, str, str | None, bool]:
    """Execute subprocess safely, returning (exit_code, stdout, stderr, exec_error, timed_out)."""
    try:
        proc = subprocess.run(
            list(cmd),
            cwd=cwd,
            env=_child_env(),
            capture_output=True,
            text=True,
            timeout=timeout_secs,
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr, None, False
    except subprocess.TimeoutExpired as exc:
        out = _decode_stream(exc.stdout)
        err = _decode_stream(exc.stderr)
        return None, out, err, f"subprocess timed out after {timeout_secs}s: {' '.join(cmd)}", True
    except (OSError, OverflowError, ValueError) as exc:
        return None, "", "", f"failed to execute subprocess ({exc}): {' '.join(cmd)}", False


def _validate_paths(
    dist_abs: str,
    site_abs: str,
    tests_abs: str,
    *,
    selected_gates: Sequence[str],
    run_build: bool,
    press_zip: str | None,
    timeout_secs: int,
    tests_pattern: str = DEFAULT_TESTS_PATTERN,
) -> None:
    if (
        isinstance(timeout_secs, bool)
        or not isinstance(timeout_secs, int)
        or timeout_secs <= 0
        or timeout_secs > MAX_TIMEOUT_SECS
    ):
        raise UsageError(
            f"--timeout must be an integer between 1 and {MAX_TIMEOUT_SECS} (got {timeout_secs!r})"
        )

    if not os.path.isdir(site_abs):
        raise UsageError(f"site directory not found: {site_abs}")

    needs_dist = any(g in DIST_DEPENDENT_GATES for g in selected_gates)
    if run_build and needs_dist:
        build_mjs = os.path.join(site_abs, "build.mjs")
        if not os.path.isfile(build_mjs):
            raise UsageError(f"build script not found: {build_mjs}")
        if os.path.exists(dist_abs) and not os.path.isdir(dist_abs):
            raise UsageError(f"target dist path is not a directory: {dist_abs}")
    elif needs_dist:
        if not os.path.exists(dist_abs):
            raise UsageError(f"dist directory not found: {dist_abs}")
        if not os.path.isdir(dist_abs):
            raise UsageError(f"target dist path is not a directory: {dist_abs}")

    if "unittests" in selected_gates:
        if not os.path.exists(tests_abs):
            raise UsageError(f"tests directory not found: {tests_abs}")
        if not os.path.isdir(tests_abs):
            raise UsageError(f"tests path is not a directory: {tests_abs}")
        if not isinstance(tests_pattern, str) or not tests_pattern.strip():
            raise UsageError("--tests-pattern must be a non-empty glob pattern")

    if press_zip is not None and not os.path.isfile(os.path.abspath(press_zip)):
        raise UsageError(f"--press-zip file not found: {press_zip}")


# ---------------------------------------------------------------------------
# Gate 1: Build / Preflight
# ---------------------------------------------------------------------------


def run_gate_build(
    dist_dir: str,
    site_dir: str,
    *,
    run_build: bool,
    timeout_secs: int,
    build_script_override: str | None = None,
) -> CIGateResult:
    t0 = time.monotonic()
    findings: list[CIFinding] = []
    build_exit_code: int | None = None
    mode = "build" if run_build else "preflight"

    if run_build:
        build_script = build_script_override or os.path.join(site_dir, "build.mjs")
        rc, out, err, exec_err, timed_out = _run_subprocess(
            ["node", build_script],
            cwd=site_dir,
            timeout_secs=timeout_secs,
        )
        build_exit_code = rc
        if exec_err is not None:
            err_code = "subprocess-timeout" if timed_out else "build-exec-error"
            findings.append(CIFinding("build", err_code, "error", build_script, exec_err))
            dur = int((time.monotonic() - t0) * 1000)
            return CIGateResult(
                id="build",
                name=GATE_LABELS["build"],
                status="FAIL",
                exit_code=None,
                duration_ms=dur,
                summary=exec_err,
                errors=1,
                warnings=0,
                metrics={
                    "mode": mode,
                    "build_executed": True,
                    "build_exit_code": None,
                    "timed_out": timed_out,
                    "html_files": 0,
                    "unresolved_placeholders": 0,
                },
                findings=findings,
            )
        elif rc != 0:
            snippet = _tail_snippet(err or out) or "no output"
            findings.append(
                CIFinding(
                    "build",
                    "build-nonzero-exit",
                    "error",
                    build_script,
                    f"node build.mjs exited with code {rc}: {snippet}",
                )
            )

    html_files = _list_html_files(dist_dir)
    if not os.path.isdir(dist_dir):
        findings.append(
            CIFinding("build", "build-dist-missing", "error", dist_dir, f"dist directory missing: {dist_dir}")
        )
    elif not html_files:
        findings.append(
            CIFinding("build", "build-no-html", "error", dist_dir, f"No HTML files found in {dist_dir}")
        )

    for req_rel in ("index.html", "book.html", "assets/css/site.css"):
        req_path = os.path.join(dist_dir, req_rel)
        if os.path.isdir(dist_dir) and not os.path.isfile(req_path):
            findings.append(
                CIFinding("build", "build-missing-core-artifact", "error", req_rel, f"Missing required built artifact: {req_rel}")
            )
        elif os.path.isfile(req_path) and os.path.getsize(req_path) == 0:
            findings.append(
                CIFinding("build", "build-empty-core-artifact", "error", req_rel, f"Required built artifact is empty (0 bytes): {req_rel}")
            )

    unresolved_count = 0
    for rel in html_files:
        fpath = os.path.join(dist_dir, rel)
        try:
            with open(fpath, encoding="utf-8", errors="replace") as fh:
                content = fh.read()
        except OSError as exc:
            findings.append(CIFinding("build", "build-read-error", "error", rel, f"Unable to read {rel}: {exc}"))
            continue
        matches = sorted(set(UNRESOLVED_PLACEHOLDER_RE.findall(content)))
        if matches:
            unresolved_count += len(matches)
            findings.append(
                CIFinding(
                    "build",
                    "build-unresolved-placeholder",
                    "error",
                    rel,
                    f"Unresolved template placeholder(s): {', '.join(matches)}",
                )
            )

    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warning")
    status = "FAIL" if errors > 0 else "PASS"
    dur = int((time.monotonic() - t0) * 1000)
    summary = (
        f"mode={mode}, {len(html_files)} HTML files, {unresolved_count} unresolved placeholders"
        if status == "PASS"
        else f"mode={mode} failed ({errors} error(s))"
    )
    return CIGateResult(
        id="build",
        name=GATE_LABELS["build"],
        status=status,
        exit_code=build_exit_code if run_build else (0 if status == "PASS" else 1),
        duration_ms=dur,
        summary=summary,
        errors=errors,
        warnings=warnings,
        metrics={
            "mode": mode,
            "build_executed": run_build,
            "build_exit_code": build_exit_code,
            "html_files": len(html_files),
            "unresolved_placeholders": unresolved_count,
        },
        findings=findings,
    )


# ---------------------------------------------------------------------------
# Gate 2: Launch Readiness Gate (7 launch gates)
# ---------------------------------------------------------------------------


def run_gate_launch_readiness(
    dist_dir: str,
    site_dir: str,
    *,
    strict: bool,
    run_build: bool,
    press_zip: str | None,
    timeout_secs: int,
    script_override: str | None = None,
) -> CIGateResult:
    t0 = time.monotonic()
    script_path = script_override or os.path.join(TOOLS_DIR, "launch_readiness_gate.py")
    if not os.path.isfile(script_path):
        dur = int((time.monotonic() - t0) * 1000)
        return CIGateResult(
            id="launch_readiness",
            name=GATE_LABELS["launch_readiness"],
            status="FAIL",
            exit_code=None,
            duration_ms=dur,
            summary=f"Missing tool script: {script_path}",
            errors=1,
            findings=[
                CIFinding("launch_readiness", "tool-missing", "error", script_path, f"Tool script not found: {script_path}")
            ],
        )

    cmd = [sys.executable, script_path, dist_dir, "--json", "--site-dir", site_dir]
    if strict:
        cmd.append("--strict")
    if run_build:
        cmd.append("--build")
    if press_zip is not None:
        cmd.extend(["--press-zip", os.path.abspath(press_zip)])

    rc, out, err, exec_err, timed_out = _run_subprocess(cmd, cwd=site_dir, timeout_secs=timeout_secs)
    dur = int((time.monotonic() - t0) * 1000)
    findings: list[CIFinding] = []

    if exec_err is not None:
        err_code = "subprocess-timeout" if timed_out else "subprocess-error"
        findings.append(CIFinding("launch_readiness", err_code, "error", script_path, exec_err))
        return CIGateResult(
            id="launch_readiness",
            name=GATE_LABELS["launch_readiness"],
            status="FAIL",
            exit_code=rc,
            duration_ms=dur,
            summary=exec_err,
            errors=1,
            metrics={"timed_out": timed_out},
            findings=findings,
        )

    try:
        payload = json.loads(out)
    except (ValueError, TypeError) as exc:
        snippet = _tail_snippet(err or out) or "empty output"
        findings.append(
            CIFinding(
                "launch_readiness",
                "malformed-json",
                "error",
                os.path.basename(script_path),
                f"Malformed JSON from launch_readiness_gate.py (rc={rc}): {exc}; output={snippet}",
            )
        )
        return CIGateResult(
            id="launch_readiness",
            name=GATE_LABELS["launch_readiness"],
            status="FAIL",
            exit_code=rc,
            duration_ms=dur,
            summary=f"Malformed JSON output (rc={rc})",
            errors=1,
            findings=findings,
        )

    raw_findings = payload.get("findings", []) if isinstance(payload, dict) else None
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("summary"), dict)
        or not isinstance(payload.get("gates"), list)
        or not isinstance(raw_findings, list)
    ):
        findings.append(
            CIFinding(
                "launch_readiness",
                "invalid-json-schema",
                "error",
                os.path.basename(script_path),
                f"Unexpected JSON schema from launch_readiness_gate.py (rc={rc}).",
            )
        )
        return CIGateResult(
            id="launch_readiness",
            name=GATE_LABELS["launch_readiness"],
            status="FAIL",
            exit_code=rc,
            duration_ms=dur,
            summary=f"Invalid JSON schema (rc={rc})",
            errors=1,
            findings=findings,
        )

    s = payload["summary"]
    raw_gates = payload["gates"]
    passed_flag = payload.get("passed")
    try:
        gates_total = _require_nonneg_int(s, "gates_total")
        gates_passed = _require_nonneg_int(s, "gates_passed")
        gates_warned = _require_nonneg_int(s, "gates_warned", default=0)
        gates_failed = _require_nonneg_int(s, "gates_failed")
        child_errors = _require_nonneg_int(s, "errors")
        child_warnings = _require_nonneg_int(s, "warnings")
        sub_gates: list[dict[str, Any]] = []
        for g in raw_gates:
            if not isinstance(g, dict):
                raise ValueError(f"sub-gate entry must be a JSON object (got {type(g).__name__})")
            g_id = g.get("id")
            g_status = g.get("status")
            if not isinstance(g_id, str) or not g_id.strip():
                raise ValueError(f"sub-gate missing valid id: {g!r}")
            if not isinstance(g_status, str) or g_status not in ("PASS", "WARN", "FAIL", "SKIPPED"):
                raise ValueError(f"sub-gate '{g_id}' has invalid status: {g_status!r}")
            sub_gates.append(
                {
                    "id": g_id,
                    "status": g_status,
                    "errors": _require_nonneg_int(g, "errors", default=0),
                    "warnings": _require_nonneg_int(g, "warnings", default=0),
                }
            )
    except (KeyError, TypeError, ValueError) as exc:
        findings.append(
            CIFinding(
                "launch_readiness",
                "invalid-summary-fields",
                "error",
                os.path.basename(script_path),
                f"Missing/invalid summary or sub-gate fields in launch_readiness JSON: {exc}",
            )
        )
        return CIGateResult(
            id="launch_readiness",
            name=GATE_LABELS["launch_readiness"],
            status="FAIL",
            exit_code=rc,
            duration_ms=dur,
            summary="Invalid summary fields in JSON",
            errors=1,
            findings=findings,
        )

    if gates_total < 1 or len(sub_gates) != gates_total:
        findings.append(
            CIFinding(
                "launch_readiness",
                "zero-or-mismatched-gates",
                "error",
                os.path.basename(script_path),
                f"Launch readiness reported gates_total={gates_total}, len(gates)={len(sub_gates)} (fail-closed).",
            )
        )

    sub_passed = sum(1 for g in sub_gates if g["status"] == "PASS")
    sub_warned = sum(1 for g in sub_gates if g["status"] == "WARN")
    sub_failed = sum(1 for g in sub_gates if g["status"] == "FAIL")
    sub_skipped = sum(1 for g in sub_gates if g["status"] == "SKIPPED")
    sub_errors = sum(g["errors"] for g in sub_gates)
    sub_warnings = sum(g["warnings"] for g in sub_gates)
    if (
        gates_passed + gates_warned + gates_failed != gates_total
        or sub_passed != gates_passed
        or sub_warned != gates_warned
        or sub_failed != gates_failed
        or sub_skipped > 0
    ):
        findings.append(
            CIFinding(
                "launch_readiness",
                "inconsistent-subgates",
                "error",
                os.path.basename(script_path),
                f"Contradictory sub-gate summary: summary=({gates_passed}P/{gates_warned}W/{gates_failed}F of {gates_total}) "
                f"vs gates=({sub_passed}P/{sub_warned}W/{sub_failed}F/{sub_skipped}S).",
            )
        )

    for raw_f in raw_findings:
        if not isinstance(raw_f, dict):
            findings.append(
                CIFinding(
                    "launch_readiness",
                    "invalid-json-schema",
                    "error",
                    os.path.basename(script_path),
                    f"Malformed finding entry in launch_readiness JSON (expected object, got {type(raw_f).__name__}).",
                )
            )
            continue
        sev = "warning" if str(raw_f.get("severity", "")).lower().startswith("warn") else "error"
        findings.append(
            CIFinding(
                gate=f"launch_readiness:{raw_f.get('gate', 'unknown')}",
                code=str(raw_f.get("code", "finding")),
                severity=sev,
                target=str(raw_f.get("target", dist_dir)),
                message=str(raw_f.get("message", "")),
            )
        )

    effective_child_errors = max(child_errors, sub_errors)
    effective_child_warnings = max(child_warnings, sub_warnings)

    if rc != 0 and not any(f.severity == "error" for f in findings):
        findings.append(
            CIFinding(
                "launch_readiness",
                "nonzero-exit",
                "error",
                os.path.basename(script_path),
                f"launch_readiness_gate.py exited with non-zero code {rc}.",
            )
        )
    if rc == 0 and (
        passed_flag is not True
        or gates_failed > 0
        or sub_failed > 0
        or sub_skipped > 0
        or effective_child_errors > 0
        or (strict and (effective_child_warnings > 0 or gates_warned > 0))
    ):
        findings.append(
            CIFinding(
                "launch_readiness",
                "inconsistent-pass",
                "error",
                os.path.basename(script_path),
                f"Contradictory result: rc=0 but passed={passed_flag}, gates_failed={gates_failed}, "
                f"errors={effective_child_errors}, warnings={effective_child_warnings}, "
                f"gates_warned={gates_warned} (strict={strict}).",
            )
        )

    errors = max(effective_child_errors, sum(1 for f in findings if f.severity == "error"))
    warnings = max(effective_child_warnings, sum(1 for f in findings if f.severity == "warning"))

    failed = (
        rc != 0
        or passed_flag is not True
        or gates_total < 1
        or len(sub_gates) != gates_total
        or gates_failed > 0
        or sub_failed > 0
        or sub_skipped > 0
        or errors > 0
        or (strict and (warnings > 0 or gates_warned > 0))
    )
    status = "FAIL" if failed else ("WARN" if (warnings > 0 or gates_warned > 0) else "PASS")
    summary = f"{gates_passed}/{gates_total} launch gates passed, {errors} errors, {warnings} warnings"
    return CIGateResult(
        id="launch_readiness",
        name=GATE_LABELS["launch_readiness"],
        status=status,
        exit_code=rc,
        duration_ms=dur,
        summary=summary,
        errors=errors,
        warnings=warnings,
        metrics={
            "gates_total": gates_total,
            "gates_passed": gates_passed,
            "gates_warned": gates_warned,
            "gates_failed": gates_failed,
            "sub_gates": sub_gates,
        },
        findings=findings,
    )


# ---------------------------------------------------------------------------
# Gate 3: Reader Accessibility, WCAG & Canon v7.1 Audit
# ---------------------------------------------------------------------------


def run_gate_reader_a11y_canon(
    dist_dir: str,
    site_dir: str,
    *,
    strict: bool,
    timeout_secs: int,
    run_build: bool = False,
    script_override: str | None = None,
    build_script_override: str | None = None,
) -> CIGateResult:
    t0 = time.monotonic()
    findings: list[CIFinding] = []

    if run_build:
        build_script = build_script_override or os.path.join(site_dir, "build.mjs")
        b_rc, b_out, b_err, b_exec_err, b_timed_out = _run_subprocess(
            ["node", build_script],
            cwd=site_dir,
            timeout_secs=timeout_secs,
        )
        if b_exec_err is not None or b_rc != 0:
            dur = int((time.monotonic() - t0) * 1000)
            if b_exec_err is not None:
                err_code = "subprocess-timeout" if b_timed_out else "build-exec-error"
                msg = b_exec_err
            else:
                err_code = "build-nonzero-exit"
                msg = f"node build.mjs exited with code {b_rc}: {_tail_snippet(b_err or b_out) or 'no output'}"
            findings.append(CIFinding("reader_a11y_canon", err_code, "error", build_script, msg))
            return CIGateResult(
                id="reader_a11y_canon",
                name=GATE_LABELS["reader_a11y_canon"],
                status="FAIL",
                exit_code=b_rc,
                duration_ms=dur,
                summary=msg,
                errors=1,
                metrics={"build_executed": True, "build_exit_code": b_rc, "timed_out": b_timed_out},
                findings=findings,
            )

    script_path = script_override or os.path.join(TOOLS_DIR, "reader_a11y_canon_audit.py")
    if not os.path.isfile(script_path):
        dur = int((time.monotonic() - t0) * 1000)
        return CIGateResult(
            id="reader_a11y_canon",
            name=GATE_LABELS["reader_a11y_canon"],
            status="FAIL",
            exit_code=None,
            duration_ms=dur,
            summary=f"Missing tool script: {script_path}",
            errors=1,
            findings=[
                CIFinding("reader_a11y_canon", "tool-missing", "error", script_path, f"Tool script not found: {script_path}")
            ],
        )

    cmd = [sys.executable, script_path, dist_dir, "--json"]
    if strict:
        cmd.append("--strict")

    rc, out, err, exec_err, timed_out = _run_subprocess(cmd, cwd=site_dir, timeout_secs=timeout_secs)
    dur = int((time.monotonic() - t0) * 1000)

    if exec_err is not None:
        err_code = "subprocess-timeout" if timed_out else "subprocess-error"
        findings.append(CIFinding("reader_a11y_canon", err_code, "error", script_path, exec_err))
        return CIGateResult(
            id="reader_a11y_canon",
            name=GATE_LABELS["reader_a11y_canon"],
            status="FAIL",
            exit_code=rc,
            duration_ms=dur,
            summary=exec_err,
            errors=1,
            metrics={"timed_out": timed_out},
            findings=findings,
        )

    try:
        payload = json.loads(out)
    except (ValueError, TypeError) as exc:
        snippet = _tail_snippet(err or out) or "empty output"
        findings.append(
            CIFinding(
                "reader_a11y_canon",
                "malformed-json",
                "error",
                os.path.basename(script_path),
                f"Malformed JSON from reader_a11y_canon_audit.py (rc={rc}): {exc}; output={snippet}",
            )
        )
        return CIGateResult(
            id="reader_a11y_canon",
            name=GATE_LABELS["reader_a11y_canon"],
            status="FAIL",
            exit_code=rc,
            duration_ms=dur,
            summary=f"Malformed JSON output (rc={rc})",
            errors=1,
            findings=findings,
        )

    raw_findings = payload.get("findings", []) if isinstance(payload, dict) else None
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("summary"), dict)
        or not isinstance(payload.get("audited_pages"), list)
        or not isinstance(raw_findings, list)
    ):
        err_msg = payload.get("error") if isinstance(payload, dict) and payload.get("error") else f"Unexpected JSON schema (rc={rc})"
        findings.append(
            CIFinding("reader_a11y_canon", "invalid-json-schema", "error", os.path.basename(script_path), str(err_msg))
        )
        return CIGateResult(
            id="reader_a11y_canon",
            name=GATE_LABELS["reader_a11y_canon"],
            status="FAIL",
            exit_code=rc,
            duration_ms=dur,
            summary=str(err_msg),
            errors=1,
            findings=findings,
        )

    s = payload["summary"]
    raw_pages = payload["audited_pages"]
    audit_mode = payload.get("audit_mode")
    if not isinstance(audit_mode, str) or audit_mode not in ("book_surface", "dedicated_reader"):
        findings.append(
            CIFinding(
                "reader_a11y_canon",
                "invalid-json-schema",
                "error",
                os.path.basename(script_path),
                f"Invalid/missing audit_mode in reader_a11y_canon JSON: {audit_mode!r}",
            )
        )
        return CIGateResult(
            id="reader_a11y_canon",
            name=GATE_LABELS["reader_a11y_canon"],
            status="FAIL",
            exit_code=rc,
            duration_ms=dur,
            summary=f"Invalid audit_mode ({audit_mode!r})",
            errors=1,
            findings=findings,
        )

    if any(not isinstance(p, str) or not p.strip() for p in raw_pages):
        findings.append(
            CIFinding(
                "reader_a11y_canon",
                "invalid-json-schema",
                "error",
                os.path.basename(script_path),
                "audited_pages must contain only non-empty strings.",
            )
        )
        return CIGateResult(
            id="reader_a11y_canon",
            name=GATE_LABELS["reader_a11y_canon"],
            status="FAIL",
            exit_code=rc,
            duration_ms=dur,
            summary="Invalid audited_pages list in JSON",
            errors=1,
            findings=findings,
        )
    audited_pages = list(raw_pages)

    try:
        child_errors = _require_nonneg_int(s, "errors")
        child_warnings = _require_nonneg_int(s, "warnings")
        pairs_checked = _require_nonneg_int(s, "contrast_pairs_checked")
        aa_passed = _require_nonneg_int(s, "contrast_aa_passed")
        aaa_passed = _require_nonneg_int(s, "contrast_aaa_passed")
        child_status = s["status"]
        if not isinstance(child_status, str):
            raise ValueError(f"summary.status must be a string (got {child_status!r})")
    except (KeyError, TypeError, ValueError) as exc:
        findings.append(
            CIFinding(
                "reader_a11y_canon",
                "invalid-summary-fields",
                "error",
                os.path.basename(script_path),
                f"Missing/invalid summary fields in reader_a11y_canon JSON: {exc}",
            )
        )
        return CIGateResult(
            id="reader_a11y_canon",
            name=GATE_LABELS["reader_a11y_canon"],
            status="FAIL",
            exit_code=rc,
            duration_ms=dur,
            summary="Invalid summary fields in JSON",
            errors=1,
            findings=findings,
        )

    if len(audited_pages) < 1:
        findings.append(
            CIFinding("reader_a11y_canon", "zero-pages-audited", "error", dist_dir, "Audit reported 0 audited pages (fail-closed).")
        )
    if pairs_checked < 1:
        findings.append(
            CIFinding("reader_a11y_canon", "zero-contrast-pairs", "error", dist_dir, "Audit checked 0 WCAG contrast pairs (fail-closed).")
        )
    if aa_passed > pairs_checked or aaa_passed > aa_passed:
        findings.append(
            CIFinding(
                "reader_a11y_canon",
                "invalid-contrast-counts",
                "error",
                os.path.basename(script_path),
                f"Impossible contrast counts: checked={pairs_checked}, aa={aa_passed}, aaa={aaa_passed}.",
            )
        )
    elif pairs_checked >= 1 and aa_passed < pairs_checked and child_errors == 0:
        findings.append(
            CIFinding(
                "reader_a11y_canon",
                "inconsistent-contrast-pass",
                "error",
                os.path.basename(script_path),
                f"WCAG AA contrast mismatch ({aa_passed}/{pairs_checked} AA) with errors=0 (fail-closed).",
            )
        )

    has_reader_on_disk, reader_entries = _has_dedicated_reader_entry(dist_dir)
    if has_reader_on_disk:
        if audit_mode != "dedicated_reader":
            findings.append(
                CIFinding(
                    "reader_a11y_canon",
                    "reader-mode-downgrade",
                    "error",
                    dist_dir,
                    f"Dedicated reader entry present ({', '.join(reader_entries)}) but audit downgraded to '{audit_mode}' (fail-closed).",
                )
            )
        elif not any(entry in audited_pages for entry in reader_entries) and child_errors == 0:
            findings.append(
                CIFinding(
                    "reader_a11y_canon",
                    "reader-page-unaudited",
                    "error",
                    dist_dir,
                    f"Dedicated reader entry present ({', '.join(reader_entries)}) but missing from audited_pages={audited_pages}.",
                )
            )

    for raw_f in raw_findings:
        if not isinstance(raw_f, dict):
            findings.append(
                CIFinding(
                    "reader_a11y_canon",
                    "invalid-json-schema",
                    "error",
                    os.path.basename(script_path),
                    f"Malformed finding entry in reader_a11y_canon JSON (expected object, got {type(raw_f).__name__}).",
                )
            )
            continue
        sev = "warning" if str(raw_f.get("severity", "")).lower().startswith("warn") else "error"
        findings.append(
            CIFinding(
                gate=f"reader_a11y_canon:{raw_f.get('pillar', 'audit')}",
                code=str(raw_f.get("check_id", "finding")),
                severity=sev,
                target=str(raw_f.get("target", dist_dir)),
                message=str(raw_f.get("message", "")),
            )
        )

    if rc != 0 and not any(f.severity == "error" for f in findings):
        findings.append(
            CIFinding(
                "reader_a11y_canon",
                "nonzero-exit",
                "error",
                os.path.basename(script_path),
                f"reader_a11y_canon_audit.py exited with non-zero code {rc}.",
            )
        )
    if rc == 0 and (
        child_errors > 0
        or (strict and child_warnings > 0)
        or (strict and child_status != "PASS")
        or child_status not in ("PASS", "WARN")
    ):
        findings.append(
            CIFinding(
                "reader_a11y_canon",
                "inconsistent-pass",
                "error",
                os.path.basename(script_path),
                f"Contradictory result: rc=0 but status={child_status}, errors={child_errors}, warnings={child_warnings}.",
            )
        )

    errors = max(child_errors, sum(1 for f in findings if f.severity == "error"))
    warnings = max(child_warnings, sum(1 for f in findings if f.severity == "warning"))

    failed = (
        rc != 0
        or len(audited_pages) < 1
        or pairs_checked < 1
        or aa_passed < pairs_checked
        or errors > 0
        or (strict and warnings > 0)
        or (strict and child_status != "PASS")
        or child_status not in ("PASS", "WARN")
    )
    status = "FAIL" if failed else ("WARN" if (warnings > 0 or child_status == "WARN") else "PASS")
    summary = (
        f"mode={audit_mode}, {len(audited_pages)} pages, "
        f"{aa_passed}/{pairs_checked} AA ({aaa_passed} AAA), {errors} errors, {warnings} warnings"
    )
    return CIGateResult(
        id="reader_a11y_canon",
        name=GATE_LABELS["reader_a11y_canon"],
        status=status,
        exit_code=rc,
        duration_ms=dur,
        summary=summary,
        errors=errors,
        warnings=warnings,
        metrics={
            "audit_mode": audit_mode,
            "audited_pages": audited_pages,
            "contrast_pairs_checked": pairs_checked,
            "contrast_aa_passed": aa_passed,
            "contrast_aaa_passed": aaa_passed,
        },
        findings=findings,
    )


# ---------------------------------------------------------------------------
# Gate 4: Unit Test Discovery Suite
# ---------------------------------------------------------------------------


def _parse_unittest_output(stderr_text: str, stdout_text: str) -> dict[str, Any]:
    """Parse Python unittest TextTestRunner summary reliably (fail-closed)."""
    combined = stderr_text if UNITTEST_RAN_RE.search(stderr_text) else (stderr_text + "\n" + stdout_text)
    ran_matches = list(UNITTEST_RAN_RE.finditer(combined))
    tests_run: int | None = None
    runner_seconds: float | None = None
    tail = ""
    if ran_matches:
        last = ran_matches[-1]
        tests_run = int(last.group(1))
        runner_seconds = float(last.group(2))
        tail = combined[last.end():]

    status_token: str | None = None
    detail_str = ""
    for line in reversed(tail.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        m_ok = UNITTEST_OK_RE.match(stripped)
        if m_ok:
            status_token = "OK"
            detail_str = m_ok.group(1) or ""
            break
        m_fail = UNITTEST_FAILED_RE.match(stripped)
        if m_fail:
            status_token = "FAILED"
            detail_str = m_fail.group(1) or ""
            break
        m_no_tests = UNITTEST_NO_TESTS_RE.match(stripped)
        if m_no_tests:
            status_token = "NO_TESTS_RAN"
            detail_str = m_no_tests.group(1) or ""
            break

    counts: dict[str, int] = {
        "failures": 0,
        "errors": 0,
        "skipped": 0,
        "expected_failures": 0,
        "unexpected_successes": 0,
    }
    for key, val in UNITTEST_METRIC_RE.findall(detail_str):
        norm = key.lower().replace(" ", "_")
        counts[norm] = int(val)

    return {
        "tests_run": tests_run,
        "runner_seconds": runner_seconds,
        "status_token": status_token,
        **counts,
    }


def run_gate_unittests(
    tests_dir: str,
    site_dir: str,
    *,
    tests_pattern: str = DEFAULT_TESTS_PATTERN,
    strict: bool = False,
    timeout_secs: int = DEFAULT_TIMEOUT_SECS,
    cmd_override: Sequence[str] | None = None,
) -> CIGateResult:
    t0 = time.monotonic()
    repo_root = os.path.dirname(os.path.abspath(site_dir))
    cmd = (
        list(cmd_override)
        if cmd_override is not None
        else [sys.executable, "-m", "unittest", "discover", "-s", tests_dir, "-p", tests_pattern, "-v"]
    )

    rc, out, err, exec_err, timed_out = _run_subprocess(cmd, cwd=repo_root, timeout_secs=timeout_secs)
    dur = int((time.monotonic() - t0) * 1000)
    findings: list[CIFinding] = []

    if exec_err is not None:
        err_code = "subprocess-timeout" if timed_out else "subprocess-error"
        findings.append(CIFinding("unittests", err_code, "error", tests_dir, exec_err))
        return CIGateResult(
            id="unittests",
            name=GATE_LABELS["unittests"],
            status="FAIL",
            exit_code=rc,
            duration_ms=dur,
            summary=exec_err,
            errors=1,
            metrics={"timed_out": timed_out},
            findings=findings,
        )

    parsed = _parse_unittest_output(err, out)
    tests_run = parsed["tests_run"]
    status_token = parsed["status_token"]
    failures = parsed["failures"]
    ut_errors = parsed["errors"]
    skipped = parsed["skipped"]
    unexpected_successes = parsed["unexpected_successes"]

    if tests_run is None or status_token is None:
        snippet = _tail_snippet(err or out) or "no output"
        findings.append(
            CIFinding(
                "unittests",
                "unparseable-output",
                "error",
                tests_dir,
                f"Could not parse unittest summary (rc={rc}, tests_run={tests_run}, status={status_token}): {snippet}",
            )
        )
    elif tests_run == 0 or status_token == "NO_TESTS_RAN":
        findings.append(
            CIFinding(
                "unittests",
                "zero-tests-discovered",
                "error",
                tests_dir,
                f"unittest discover ran 0 tests in {tests_dir} (pattern={tests_pattern}); fail-closed.",
            )
        )

    is_py312_empty_exit = rc == 5 and tests_run == 0 and status_token == "NO_TESTS_RAN"
    if (
        (rc != 0 and not is_py312_empty_exit)
        or status_token == "FAILED"
        or failures > 0
        or ut_errors > 0
        or unexpected_successes > 0
    ):
        snippet = _tail_snippet(err or out) or "no output"
        findings.append(
            CIFinding(
                "unittests",
                "unittest-failures",
                "error",
                tests_dir,
                f"unittest suite failed (rc={rc}, ran={tests_run}, failures={failures}, errors={ut_errors}, "
                f"unexpected_successes={unexpected_successes}): {snippet}",
            )
        )

    if tests_run is not None and tests_run > 0 and skipped >= tests_run:
        findings.append(
            CIFinding(
                "unittests",
                "all-tests-skipped",
                "error",
                tests_dir,
                f"All {tests_run} discovered test(s) were skipped (0 executed); fail-closed.",
            )
        )
    elif skipped > 0:
        findings.append(
            CIFinding(
                "unittests",
                "unittest-skipped",
                "warning",
                tests_dir,
                f"{skipped} test(s) were skipped (disallowed under --strict).",
            )
        )

    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warning")
    failed = errors > 0 or status_token != "OK" or (strict and warnings > 0)
    status = "FAIL" if failed else ("WARN" if warnings > 0 else "PASS")

    summary = (
        f"{tests_run} tests OK"
        + (f" ({skipped} skipped)" if skipped else "")
        if status != "FAIL"
        else f"FAILED (rc={rc}, ran={tests_run}, failures={failures}, errors={ut_errors}, skipped={skipped})"
    )
    return CIGateResult(
        id="unittests",
        name=GATE_LABELS["unittests"],
        status=status,
        exit_code=rc,
        duration_ms=dur,
        summary=summary,
        errors=errors,
        warnings=warnings,
        metrics={
            "tests_dir": os.path.abspath(tests_dir),
            "tests_pattern": tests_pattern,
            "tests_run": tests_run if tests_run is not None else 0,
            "failures": failures,
            "test_errors": ut_errors,
            "skipped": skipped,
            "expected_failures": parsed["expected_failures"],
            "unexpected_successes": unexpected_successes,
            "runner_seconds": parsed["runner_seconds"],
        },
        findings=findings,
    )


# ---------------------------------------------------------------------------
# Orchestrator, Formatting & CLI
# ---------------------------------------------------------------------------


def run_ci(
    dist_dir: str = DEFAULT_DIST_DIR,
    *,
    site_dir: str = DEFAULT_SITE_DIR,
    tests_dir: str = DEFAULT_TESTS_DIR,
    tests_pattern: str = DEFAULT_TESTS_PATTERN,
    run_build: bool = False,
    strict: bool = False,
    fail_fast: bool = False,
    only_gates: Sequence[str] | None = None,
    press_zip: str | None = None,
    timeout_secs: int = DEFAULT_TIMEOUT_SECS,
    tool_overrides: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute the unified GoalWorld Site CI pipeline and return a structured report."""
    t0 = time.monotonic()

    if only_gates is None:
        selected = list(CANONICAL_GATES)
    elif isinstance(only_gates, str):
        selected = parse_only_gates(only_gates)
    else:
        raw_list = list(only_gates)
        unknown = list(dict.fromkeys(str(g) for g in raw_list if not isinstance(g, str) or g not in VALID_GATE_SET))
        if unknown:
            raise UsageError(
                f"unknown gate name(s): {', '.join(unknown)}. Valid gates: {', '.join(CANONICAL_GATES)}"
            )
        selected = [g for g in CANONICAL_GATES if g in set(raw_list)]

    dist_abs = os.path.abspath(dist_dir)
    site_abs = os.path.abspath(site_dir)
    tests_abs = os.path.abspath(tests_dir)

    _validate_paths(
        dist_abs,
        site_abs,
        tests_abs,
        selected_gates=selected,
        run_build=run_build,
        press_zip=press_zip,
        timeout_secs=timeout_secs,
        tests_pattern=tests_pattern,
    )

    overrides = dict(tool_overrides or {})
    gates: list[CIGateResult] = []
    extra_findings: list[CIFinding] = []

    # Guard against accidental infinite CI recursion
    try:
        current_depth = int(os.environ.get(CI_DEPTH_ENV, "0"))
    except ValueError:
        current_depth = 0
    if current_depth >= MAX_CI_DEPTH:
        extra_findings.append(
            CIFinding(
                "runner",
                "ci-recursion-depth-exceeded",
                "error",
                "site_ci_runner.py",
                f"CI nesting depth {current_depth} reached safety ceiling ({MAX_CI_DEPTH}); failing closed.",
            )
        )
        selected = []

    if not selected and not extra_findings:
        extra_findings.append(
            CIFinding(
                "runner",
                "zero-gates-selected",
                "error",
                "site_ci_runner.py",
                "Zero CI gates were selected/executed (fail-closed).",
            )
        )

    failed_trigger: str | None = None
    for gate_id in selected:
        if fail_fast and failed_trigger is not None:
            gates.append(
                CIGateResult(
                    id=gate_id,
                    name=GATE_LABELS[gate_id],
                    status="SKIPPED",
                    exit_code=None,
                    duration_ms=0,
                    summary=f"Skipped due to --fail-fast after '{failed_trigger}' failed",
                )
            )
            continue

        if gate_id == "build":
            res = run_gate_build(
                dist_abs,
                site_abs,
                run_build=run_build,
                timeout_secs=timeout_secs,
                build_script_override=overrides.get("build_mjs"),
            )
        elif gate_id == "launch_readiness":
            # Only ask launch_readiness_gate.py to run build.mjs if --build was requested
            # AND the dedicated 'build' gate was excluded via --only.
            delegate_build = run_build and ("build" not in selected)
            res = run_gate_launch_readiness(
                dist_abs,
                site_abs,
                strict=strict,
                run_build=delegate_build,
                press_zip=press_zip,
                timeout_secs=timeout_secs,
                script_override=overrides.get("launch_readiness"),
            )
        elif gate_id == "reader_a11y_canon":
            # If --build was requested and neither 'build' nor 'launch_readiness' ran it,
            # execute build.mjs before auditing so --build never silently checks stale dist/.
            delegate_reader_build = (
                run_build and ("build" not in selected) and ("launch_readiness" not in selected)
            )
            res = run_gate_reader_a11y_canon(
                dist_abs,
                site_abs,
                strict=strict,
                timeout_secs=timeout_secs,
                run_build=delegate_reader_build,
                script_override=overrides.get("reader_a11y_canon"),
                build_script_override=overrides.get("build_mjs"),
            )
        elif gate_id == "unittests":
            res = run_gate_unittests(
                tests_abs,
                site_abs,
                tests_pattern=tests_pattern,
                strict=strict,
                timeout_secs=timeout_secs,
                cmd_override=overrides.get("unittests_cmd"),
            )
        else:  # pragma: no cover - guarded above
            raise UsageError(f"unknown gate name: {gate_id}")

        gates.append(res)
        if res.status == "FAIL" and failed_trigger is None:
            failed_trigger = gate_id

    all_findings = extra_findings + [f for g in gates for f in g.findings]
    extra_errors = sum(1 for f in extra_findings if f.severity == "error")
    extra_warnings = sum(1 for f in extra_findings if f.severity == "warning")
    total_errors = extra_errors + sum(g.errors for g in gates)
    total_warnings = extra_warnings + sum(g.warnings for g in gates)
    gates_executed = sum(1 for g in gates if g.status != "SKIPPED")
    gates_passed = sum(1 for g in gates if g.status == "PASS")
    gates_warned = sum(1 for g in gates if g.status == "WARN")
    gates_failed = sum(1 for g in gates if g.status == "FAIL")
    gates_skipped = sum(1 for g in gates if g.status == "SKIPPED")

    # Never false-green: require >= 1 executed gate, 0 skipped gates, 0 failed gates,
    # 0 errors, and 0 warnings/warned gates in --strict
    passed = (
        gates_executed >= 1
        and gates_skipped == 0
        and gates_executed == len(gates)
        and gates_failed == 0
        and total_errors == 0
        and (not strict or (total_warnings == 0 and gates_warned == 0))
    )

    return {
        "version": "1.0",
        "canon": "v7.1",
        "dist_dir": dist_abs,
        "site_dir": site_abs,
        "tests_dir": tests_abs,
        "strict": strict,
        "build_requested": run_build,
        "fail_fast": fail_fast,
        "selected_gates": selected,
        "passed": passed,
        "duration_ms": int((time.monotonic() - t0) * 1000),
        "summary": {
            "gates_total": len(gates),
            "gates_executed": gates_executed,
            "gates_passed": gates_passed,
            "gates_warned": gates_warned,
            "gates_failed": gates_failed,
            "gates_skipped": gates_skipped,
            "errors": total_errors,
            "warnings": total_warnings,
            "status": "PASS" if passed else "FAIL",
        },
        "gates": [g.to_dict() for g in gates],
        "findings": [f.to_dict() for f in all_findings],
    }


def format_report(report: dict[str, Any]) -> str:
    s = report["summary"]
    flags: list[str] = ["strict" if report["strict"] else "standard"]
    if report["build_requested"]:
        flags.append("--build")
    if report["fail_fast"]:
        flags.append("--fail-fast")

    lines: list[str] = []
    lines.append("GoalWorld Site Unified CI Runner (Canon v7.1)")
    lines.append("=" * 98)
    lines.append(
        f"Target : {report['dist_dir']}\n"
        f"Mode   : {' '.join(flags)}  |  "
        f"Gates: {s['gates_passed']}/{s['gates_total']} PASS"
        + (f" ({s['gates_skipped']} skipped)" if s["gates_skipped"] else "")
        + f"  |  Errors: {s['errors']}  |  Warnings: {s['warnings']}  |  Time: {report['duration_ms']} ms"
    )
    lines.append("-" * 98)
    lines.append(f"{'#':<3} {'GATE':<20} {'STATUS':<8} {'ERR':>3} {'WRN':>3} {'TIME':>8}  SUMMARY")
    lines.append("-" * 98)

    for idx, g in enumerate(report["gates"], 1):
        lines.append(
            f"{idx:<3} {g['id']:<20} {g['status']:<8} {g['errors']:>3} {g['warnings']:>3} "
            f"{g['duration_ms']:>6}ms  {g['summary']}"
        )

    if report["findings"]:
        lines.append("-" * 98)
        lines.append("FINDINGS:")
        for f in report["findings"]:
            lines.append(
                f"  [{f['severity'].upper():<7}] [{f['gate']}:{f['code']}] {f['target']} — {f['message']}"
            )

    lines.append("=" * 98)
    verdict = "PASS" if report["passed"] else "FAIL"
    lines.append(
        f"VERDICT: {verdict} ({s['gates_passed']}/{s['gates_total']} gates passed, "
        f"{s['errors']} errors, {s['warnings']} warnings, {report['duration_ms']} ms)"
    )
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="site_ci_runner.py",
        description="Unified, zero-dependency GoalWorld Site CI Runner (Canon v7.1).",
    )
    ap.add_argument(
        "dist_dir",
        nargs="?",
        default=DEFAULT_DIST_DIR,
        help=f"Path to built dist/ directory (default: {DEFAULT_DIST_DIR})",
    )
    ap.add_argument(
        "--strict",
        action="store_true",
        help="Strict mode: fail on warnings as well as errors across all gates.",
    )
    ap.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit machine-readable JSON report to stdout.",
    )
    ap.add_argument(
        "--build",
        action="store_true",
        help="Run a fresh 'node goalworld_site/build.mjs' before/in the build gate (default: preflight).",
    )
    ap.add_argument(
        "--fail-fast",
        action="store_true",
        help="Stop executing remaining gates immediately after the first gate fails.",
    )
    ap.add_argument(
        "--only",
        default=None,
        help=f"Comma-separated subset of gates to run ({', '.join(CANONICAL_GATES)}).",
    )
    ap.add_argument(
        "--site-dir",
        default=DEFAULT_SITE_DIR,
        help=f"Path to goalworld_site directory (default: {DEFAULT_SITE_DIR}).",
    )
    ap.add_argument(
        "--tests-dir",
        default=DEFAULT_TESTS_DIR,
        help=f"Path to unittest discovery directory (default: {DEFAULT_TESTS_DIR}).",
    )
    ap.add_argument(
        "--tests-pattern",
        default=DEFAULT_TESTS_PATTERN,
        help=f"Filename pattern for unittest discovery (default: {DEFAULT_TESTS_PATTERN}).",
    )
    ap.add_argument(
        "--press-zip",
        default=None,
        help="Explicit path to press-kit.zip (forwarded to launch_readiness_gate.py).",
    )
    ap.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_SECS,
        help=f"Per-subprocess timeout in seconds (default: {DEFAULT_TIMEOUT_SECS}).",
    )
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    ap = build_arg_parser()
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return 0 if code == 0 else 2

    try:
        selected_gates = parse_only_gates(args.only)
        report = run_ci(
            args.dist_dir,
            site_dir=args.site_dir,
            tests_dir=args.tests_dir,
            tests_pattern=args.tests_pattern,
            run_build=args.build,
            strict=args.strict,
            fail_fast=args.fail_fast,
            only_gates=selected_gates,
            press_zip=args.press_zip,
            timeout_secs=args.timeout,
        )
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.as_json:
        print(json.dumps(report, indent=2, sort_keys=False))
    else:
        print(format_report(report))

    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
