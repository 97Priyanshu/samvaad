"""Pytest configuration for the LiveKit voice agent tests."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure the agent directory is in Python module search path
AGENT_DIR = Path(__file__).resolve().parent.parent
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))
