#!/usr/bin/env python3
"""Unified CLI entrypoint for `python3 -m tools.neural_wars_pipeline`."""

from __future__ import annotations

import sys
from typing import Sequence

from . import (
    __version__,
    canon_continuity_qc,
    canon_lint,
    qc_reviewer,
    shortform_assembler,
    visual_drift_preqc,
)

USAGE = f"""The Neural Wars Film, Canon & Visual Pipeline Tooling (v{__version__})

Usage:
  python3 -m tools.neural_wars_pipeline <command> [args...]

Commands:
  lint        Canon & brand-separation linter (book-public, film-prompt, all)
  continuity  Pre-spend visual canon, storyboard continuity & audio sync QC
  qc          Local self-contained Visual QC & contact-sheet HTML generator
  shortform   9:16 vertical shortform assembler & SRT subtitle validator/generator
  preqc       Automated visual-drift Pre-QC scanner, lineage, festival-bundle, trailer-pack, caption-sync, audio-spec, storyboard-pack & color-luts
  --version   Print package version
"""


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print(USAGE.strip())
        return 0
    if args[0] in ("-V", "--version"):
        print(f"neural-wars-pipeline {__version__}")
        return 0

    cmd, rest = args[0], args[1:]
    if cmd == "lint":
        return canon_lint.main(rest)
    if cmd == "continuity":
        return canon_continuity_qc.main(rest)
    if cmd == "qc":
        return qc_reviewer.main(rest)
    if cmd == "shortform":
        return shortform_assembler.main(rest)
    if cmd == "preqc":
        return visual_drift_preqc.main(rest)

    print(f"Error: unknown command {cmd!r}.\n\n{USAGE.strip()}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
