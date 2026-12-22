"""The Neural Wars — Film, Canon & Visual Pipeline Tooling.

Zero-dependency (Python 3 stdlib) CLI and library suite for:
  - Canon & brand-separation linting (`canon_lint`)
  - Pre-spend visual canon & storyboard continuity QC (`canon_continuity_qc`)
  - Local visual QC & contact-sheet review generation (`qc_reviewer`)
  - 9:16 muted-first shortform video assembly & SRT tooling (`shortform_assembler`)
  - Automated visual-drift Pre-QC scanner & Chapter-to-Shot lineage graph (`visual_drift_preqc`)
"""

from __future__ import annotations

__version__ = "1.0.0"

CANON_VERSION = "v7.1"
DEFAULT_WORLD_TOKENS_RELPATH = (
    "docs/publishing/the_neural_wars_trilogy/FILM/WORLD_TOKENS.json"
)
