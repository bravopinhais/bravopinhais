"""Conventional Vercel Python function entrypoint for Bravo Shadow.

Keep the actual application and fail-closed configuration in the repository
root's main.py. This adapter exists so Vercel's FastAPI discovery can find it.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from main import app  # noqa: E402
