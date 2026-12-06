"""SpecLink application package."""

import sys
from pathlib import Path

workspace = Path(__file__).resolve().parents[2]
if (workspace / "diagnostic_catalog").is_dir() and str(workspace) not in sys.path:
    sys.path.append(str(workspace))
