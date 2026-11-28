"""Vercel entrypoint for the Bravo Shadow FastAPI application.

The backend remains in backend/ and the static frontend remains in frontend/.
Add backend/ to the import path so the existing app package resolves without
moving or duplicating application code.
"""
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402
