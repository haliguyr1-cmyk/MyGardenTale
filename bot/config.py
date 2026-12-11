"""
config.py — My Garden Tale bot. Every setting comes from bot/.env (copy .env.example).
"""
import os
from pathlib import Path

from dotenv import load_dotenv

# Always read bot/.env, whatever folder the bot was started from.
BOT_DIR = Path(__file__).resolve().parent
load_dotenv(BOT_DIR / ".env")
os.chdir(BOT_DIR)


def _list(name: str, default: str = "") -> list[str]:
    return [x.strip() for x in os.getenv(name, default).split(",") if x.strip()]


class Config:
    TOKEN = os.getenv("DISCORD_BOT_TOKEN")
    PREFIX = os.getenv("BOT_PREFIX", "!")
    BOT_VERSION = "2.0.0"

    # The website (flowers, owners, players, requests, codes all live there)
    SITE_URL = os.getenv("SITE_URL", "").rstrip("/")
    BOT_API_KEY = os.getenv("BOT_API_KEY", "")

    # Who is an admin on the bot and the website: these Discord roles (by name)...
    ADMIN_ROLE_NAMES = _list("ADMIN_ROLE_NAMES", "President,Vice President")
    # ...plus these Discord user ids (optional), plus the server owner.
    ADMIN_DISCORD_IDS = set(_list("ADMIN_DISCORD_IDS"))
    # Roles that may post G-Comp board screenshots (/gcomp_scan) besides the admins.
    MOD_ROLE_NAMES = _list("MOD_ROLE_NAMES", "Moderator")

    # Your Discord server id: slash commands appear there instantly (optional; without it they
    # are registered globally, which can take up to an hour the first time).
    GUILD_ID = int(os.getenv("DISCORD_GUILD_ID", "0") or 0)

    # Local database for the Discord-only features (banner contest, plant game)
    DATABASE_PATH = os.getenv("DATABASE_PATH", "data/garden_tales.db")

    COLOR_PRIMARY = 0xD4748A
    COLOR_SUCCESS = 0x2ECC71
    COLOR_ERROR = 0xE74C3C
    COLOR_WARNING = 0xF39C12
    COLOR_INFO = 0xC9A227


Path("data").mkdir(exist_ok=True)
Path("data/logs").mkdir(exist_ok=True)
