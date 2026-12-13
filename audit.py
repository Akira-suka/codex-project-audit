"""Run the CLI from a checkout without installing any packages."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
    from codex_project_audit.cli import main

    raise SystemExit(main())
