"""
config.py — My Garden Tales Bot
"""
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()


class Config:
    """Bot configuration"""

    # Bot Settings
    TOKEN = os.getenv("DISCORD_BOT_TOKEN")
    PREFIX = os.getenv("BOT_PREFIX", "!")
    BOT_VERSION = "1.0.0"

    # Database (flat sqlite file, no server needed)
    DATABASE_PATH = os.getenv("DATABASE_PATH", "data/garden_tales.db")

    # Google Sheet flower sync
    GOOGLE_SHEET_URL = os.getenv("GOOGLE_SHEET_URL")
    # How often the background sync loop runs, in minutes.
    # Default: once every 24 hours (1440 minutes).
    FLOWER_SYNC_INTERVAL_MINUTES = int(os.getenv("FLOWER_SYNC_INTERVAL_MINUTES", "1440"))

    # Google Sheets WRITE access (for /flower_update_myflowers writing new
    # owners back into the live sheet). Separate from GOOGLE_SHEET_URL above,
    # which is only used for anonymous read-only exports.
    # See utils/google_sheets_writer.py for one-time setup instructions.
    GOOGLE_SHEET_ID = os.getenv("GOOGLE_SHEET_ID")
    GOOGLE_SERVICE_ACCOUNT_JSON = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")

    # Colors
    COLOR_PRIMARY = 0x667eea
    COLOR_SUCCESS = 0x2ecc71
    COLOR_ERROR = 0xe74c3c
    COLOR_WARNING = 0xf39c12
    COLOR_INFO = 0x3498db


Path("data").mkdir(exist_ok=True)
Path("data/logs").mkdir(exist_ok=True)
