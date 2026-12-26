"""PyInstaller frozen entry point launching MediaForge v2."""

from __future__ import annotations

import sys

from mediaforge.app import main

if __name__ == "__main__":
    sys.exit(main())
