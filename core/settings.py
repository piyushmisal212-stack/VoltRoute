import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
APP_DATA = Path(os.getenv("LOCALAPPDATA", Path.home())) / "MINOR"
WRITABLE = APP_DATA if getattr(sys, "frozen", False) else ROOT


def load_settings():
    # Existing process environment takes precedence. Never load bundled credentials.
    load_dotenv(APP_DATA / ".env")
    if not getattr(sys, "frozen", False):
        load_dotenv(ROOT / ".env")


def offline_mode():
    return os.getenv("MINOR_OFFLINE", "").lower() in {"1", "true", "yes"}

