#!/usr/bin/env python3
"""Entry point for VoCoType independent real-time voice window."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vocotype_live.app import run_app


if __name__ == "__main__":
    raise SystemExit(run_app())
