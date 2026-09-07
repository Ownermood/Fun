#!/usr/bin/env python3
"""Entrypoint: `python onlinesim_bot/bot.py` or `python -m onlinesim_bot`."""

import sys
from pathlib import Path

if __package__ in (None, ""):
    # Appended, never prepended: the parent directory may hold modules that
    # would otherwise shadow the standard library (html.py, main.py, ...).
    sys.path.append(str(Path(__file__).resolve().parent.parent))

from onlinesim_bot.app import run  # noqa: E402

if __name__ == "__main__":
    run()
