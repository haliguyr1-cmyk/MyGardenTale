"""
My Garden Tale - Flower Search & Requests

/flower_search <name>     - look up a flower, see its point tier and which
                             server/owner (if any) currently holds it.
                             Autocompletes as you type (prefix match first,
                             falls back to "contains" if nothing starts with it).
/flower_request <name> <quantity> <delivery>
                           - post a public request for a flower: how many you
                             want (1-1000) and whether you'd like it from
                             fields, stalls, or either.
/sync_flowers              - (admin) force an immediate re-sync from the live
                             Google-hosted sheet.
/sync_flowers_file         - (admin) manual override: upload an exported .xlsx.

Data flow:
  Google Sheets/Drive (live .xlsx) --anonymous export--> parsed --> SQLite cache
  A background loop re-syncs every FLOWER_SYNC_INTERVAL_MINUTES (default 1440,
  i.e. once a day). If a search comes in and the cache is older than that same
  interval, we sync inline before answering so results are never far stale
  even between loop ticks.
"""
import io
import logging
import os
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.flower_sheet_parser import parse_workbook
from utils.google_drive_client import download_workbook_bytes, GoogleDriveError

logger = logging.getLogger("gardentales.flower_search")

# Once a day by default. Override with FLOWER_SYNC_INTERVAL_MINUTES in .env if needed.
SYNC_INTERVAL_MINUTES = int(os.getenv("FLOWER_SYNC_INTERVAL_MINUTES", "1440"))

# points -> (embed color, dot emoji, display label)
TIER_STYLE = {
    30: (0xC2185B, "🩷", "Dark Pink"),
    28: (0xFF99CC, "🌸", "Light Pink"),
    25: (0xD4AF37, "🟡", "Gold"),
    23: (0x4B0082, "🟣", "Dark Purple"),
    21: (0xB19CD9, "🟪", "Light Purple"),
    14: (0x1E90FF, "🔵", "Blue"),
    None: (0x808080, "⚪", "Unknown"),
}

DELIVERY_LABELS = {
    "fields": "🌾 Fields",
    "stalls": "🏪 Stalls",
    "either": "🌾🏪 Either",
}

CREATE_TABLES_SQL = [
    """
    CREATE TABLE IF NOT EXISTS garden_flowers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        flower_name TEXT NOT NULL,
        normalized_name TEXT NOT NULL,
        point_value INTEGER,
        trackable BOOLEAN NOT NULL DEFAULT 1,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(normalized_name, point_value)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS garden_flower_owners (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        flower_id INTEGER NOT NULL REFERENCES garden_flowers(id) ON DELETE CASCADE,
        server_number INTEGER NOT NULL,
        owner_name TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_garden_flowers_norm ON garden_flowers(normalized_name)",
    "CREATE INDEX IF NOT EXISTS idx_garden_flower_owners_flower ON garden_flower_owners(flower_id)",
    """
    CREATE TABLE IF NOT EXISTS garden_sync_meta (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        last_synced_at TIMESTAMP,
        last_sync_status TEXT,
        flower_count INTEGER DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS garden_flower_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        flower_id INTEGER NOT NULL REFERENCES garden_flowers(id) ON DELETE CASCADE,
        requester_id BIGINT NOT NULL,
        requester_name TEXT NOT NULL,
        quantity INTEGER NOT NULL,
        delivery TEXT NOT NULL CHECK (delivery IN ('fields', 'stalls', 'either')),
        guild_id BIGINT,
        channel_id BIGINT,
        status TEXT DEFAULT 'open',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_garden_flower_requests_flower ON garden_flower_requests(flower_id)",
    "CREATE INDEX IF NOT EXISTS idx_garden_flower_requests_status ON garden_flower_requests(status)",
]


class FlowerSearch(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.db = bot.db
        self.sheet_url = os.getenv("GOOGLE_SHEET_URL")
        self._name_cache: list[str] = []  # for fast autocomplete
        self._last_synced_at: datetime | None = None

    async def cog_load(self):
        for stmt in CREATE_TABLES_SQL:
            await self.db.execute(stmt)
        await self._migrate_trackable_column()
        await self._load_name_cache()
        row = await self.db.fetch_one("SELECT last_synced_at FROM garden_sync_meta WHERE id = 1")
        if row and row[0]:
            self._last_synced_at = datetime.fromisoformat(row[0])

        if self.sheet_url:
            self.sync_loop.change_interval(minutes=SYNC_INTERVAL_MINUTES)
            self.sync_loop.start()
        else:
            logger.info(
                "GOOGLE_SHEET_URL not set — "
                "flower data will only update via /sync_flowers_file uploads."
            )

    async def cog_unload(self):
        self.sync_loop.cancel()

    async def _migrate_trackable_column(self):
        """CREATE TABLE IF NOT EXISTS won't add a new column to a table that
        already existed pre-upgrade — add it here, ignoring the error if a
        prior run already added it."""
        try:
            await self.db.execute("ALTER TABLE garden_flowers ADD COLUMN trackable BOOLEAN NOT NULL DEFAULT 1")
            logger.info("Migrated garden_flowers: added 'trackable' column.")
        except Exception as e:
            if "duplicate column" not in str(e).lower():
                logger.warning(f"trackable column migration check: {e}")

    async def _load_name_cache(self):
        rows = await self.db.fetch_all("SELECT DISTINCT flower_name FROM garden_flowers ORDER BY flower_name")
        self._name_cache = [r[0] for r in rows]

    # ------------------------------------------------------------------
    # Sync
    # ------------------------------------------------------------------
    def _is_stale(self) -> bool:
        if not self._last_synced_at:
            return True
        return datetime.now(timezone.utc) - self._last_synced_at > timedelta(minutes=SYNC_INTERVAL_MINUTES)

    async def sync_now(self) -> tuple[bool, str]:
        """Downloads + parses the live sheet and replaces the local cache. Returns (ok, message)."""
        if not self.sheet_url:
            return False, "GOOGLE_SHEET_URL is not set in .env."

        try:
            raw = await download_workbook_bytes(self.sheet_url)
        except GoogleDriveError as e:
            logger.error(f"Google Drive download error: {e}")
            return False, str(e)
        except Exception as e:
            logger.error(f"Google Drive download failed: {e}")
            return False, f"Download failed: {e}"

        try:
            entries = parse_workbook(io.BytesIO(raw))
        except Exception as e:
            logger.error(f"Workbook parse failed: {e}")
            return False, f"Parsing the workbook failed: {e}"

        await self.db.execute("DELETE FROM garden_flower_owners")
        await self.db.execute("DELETE FROM garden_flowers")

        for entry in entries:
            cursor = await self.db.execute(
                "INSERT INTO garden_flowers (flower_name, normalized_name, point_value, trackable) VALUES (?, ?, ?, ?)",
                entry.name, entry.name.lower(), entry.points, entry.trackable,
            )
            flower_id = cursor.lastrowid
            for server_num, owner_name in entry.owners:
                await self.db.execute(
                    "INSERT INTO garden_flower_owners (flower_id, server_number, owner_name) VALUES (?, ?, ?)",
                    flower_id, server_num, owner_name,
                )

        now = datetime.now(timezone.utc)
        await self.db.execute(
            """
            INSERT INTO garden_sync_meta (id, last_synced_at, last_sync_status, flower_count)
            VALUES (1, ?, 'ok', ?)
            ON CONFLICT(id) DO UPDATE SET
                last_synced_at = excluded.last_synced_at,
                last_sync_status = excluded.last_sync_status,
                flower_count = excluded.flower_count
            """,
            now.isoformat(), len(entries),
        )
        self._last_synced_at = now
        await self._load_name_cache()

        logger.info(f"Flower sync complete: {len(entries)} flowers loaded.")
        return True, f"Synced {len(entries)} flowers."

    @tasks.loop(minutes=SYNC_INTERVAL_MINUTES)
    async def sync_loop(self):
        ok, msg = await self.sync_now()
        if not ok:
            logger.warning(f"Scheduled flower sync failed: {msg}")

    @sync_loop.before_loop
    async def before_sync_loop(self):
        await self.bot.wait_until_ready()

    # ------------------------------------------------------------------
    # Autocomplete
    # ------------------------------------------------------------------
    async def flower_autocomplete(self, interaction: discord.Interaction, current: str):
        current_lower = current.lower().strip()
        if not current_lower:
            return [app_commands.Choice(name=n, value=n) for n in self._name_cache[:25]]

        starts_with = [n for n in self._name_cache if n.lower().startswith(current_lower)]
        if len(starts_with) >= 25:
            return [app_commands.Choice(name=n, value=n) for n in starts_with[:25]]

        contains = [n for n in self._name_cache if current_lower in n.lower() and n not in starts_with]
        combined = (starts_with + contains)[:25]
        return [app_commands.Choice(name=n, value=n) for n in combined]

    # ------------------------------------------------------------------
    # Shared lookup helper
    # ------------------------------------------------------------------
    async def _find_flower(self, name: str):
        """Returns (flower_id, flower_name, points) or None."""
        row = await self.db.fetch_one(
            "SELECT id, flower_name, point_value FROM garden_flowers WHERE normalized_name = ?",
            name.lower(),
        )
        if not row:
            row = await self.db.fetch_one(
                "SELECT id, flower_name, point_value FROM garden_flowers WHERE normalized_name LIKE ? LIMIT 1",
                f"%{name.lower()}%",
            )
        return row

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------
    @app_commands.command(name="flower_search", description="Look up a My Garden Tale flower and who owns it")
    @app_commands.describe(name="Flower name (start typing to see suggestions)")
    @app_commands.autocomplete(name=flower_autocomplete)
    async def flower_search(self, interaction: discord.Interaction, name: str):
        await interaction.response.defer()

        if self.sheet_url and self._is_stale():
            ok, msg = await self.sync_now()
            if not ok:
                logger.warning(f"Inline flower sync before search failed: {msg}")

        row = await self._find_flower(name)

        if not row:
            await interaction.followup.send(f"❌ No flower found matching **{name}**.")
            return

        flower_id, flower_name, points = row
        owners = await self.db.fetch_all(
            "SELECT server_number, owner_name FROM garden_flower_owners WHERE flower_id = ? ORDER BY server_number",
            flower_id,
        )

        color, dot, label = TIER_STYLE.get(points, TIER_STYLE[None])
        points_text = f"{points} GC PTS ({label})" if points is not None else "Unknown"

        embed = discord.Embed(
            title=f"{dot} {flower_name}",
            color=color,
        )
        embed.add_field(name="Point Value", value=points_text, inline=False)

        if owners:
            owner_lines = "\n".join(f"**S{srv}** — {owner}" for srv, owner in owners)
            embed.add_field(name=f"Owned on {len(owners)} server(s)", value=owner_lines, inline=False)
        else:
            embed.add_field(name="Ownership", value="Not currently owned on any server.", inline=False)

        if self._last_synced_at:
            embed.set_footer(text=f"Synced {self._last_synced_at.strftime('%Y-%m-%d %H:%M UTC')}")

        await interaction.followup.send(embed=embed)

    @app_commands.command(
        name="flower_request",
        description="Post a public request for a flower (quantity + fields/stalls/either)",
    )
    @app_commands.describe(
        name="Flower name (start typing to see suggestions)",
        quantity="How many you'd like (1-1000)",
        delivery="Where you'd like to receive them",
    )
    @app_commands.autocomplete(name=flower_autocomplete)
    @app_commands.choices(
        delivery=[
            app_commands.Choice(name="Fields", value="fields"),
            app_commands.Choice(name="Stalls", value="stalls"),
            app_commands.Choice(name="Either", value="either"),
        ]
    )
    async def flower_request(
        self,
        interaction: discord.Interaction,
        name: str,
        quantity: app_commands.Range[int, 1, 1000],
        delivery: app_commands.Choice[str],
    ):
        await interaction.response.defer()

        row = await self._find_flower(name)
        if not row:
            await interaction.followup.send(f"❌ No flower found matching **{name}**. Try `/flower_search` to check the name first.")
            return

        flower_id, flower_name, points = row

        await self.db.execute(
            """
            INSERT INTO garden_flower_requests
                (flower_id, requester_id, requester_name, quantity, delivery, guild_id, channel_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            flower_id,
            interaction.user.id,
            str(interaction.user),
            quantity,
            delivery.value,
            interaction.guild_id,
            interaction.channel_id,
        )

        color, dot, label = TIER_STYLE.get(points, TIER_STYLE[None])
        points_text = f"{points} GC PTS ({label})" if points is not None else "Unknown"

        embed = discord.Embed(
            title=f"🙋 Flower Request — {dot} {flower_name}",
            color=color,
        )
        embed.add_field(name="Requested by", value=interaction.user.mention, inline=True)
        embed.add_field(name="Quantity", value=str(quantity), inline=True)
        embed.add_field(name="Delivery", value=DELIVERY_LABELS[delivery.value], inline=True)
        embed.add_field(name="Point Value", value=points_text, inline=False)
        embed.set_footer(text="Have this flower to spare? Reach out to the requester!")

        await interaction.followup.send(embed=embed)

    @app_commands.command(name="sync_flowers", description="Force an immediate re-sync from the live flower sheet (Google)")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def sync_flowers(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        ok, msg = await self.sync_now()
        prefix = "✅" if ok else "❌"
        await interaction.followup.send(f"{prefix} {msg}", ephemeral=True)

    @sync_flowers.error
    async def sync_flowers_error(self, interaction: discord.Interaction, error):
        if isinstance(error, app_commands.MissingPermissions):
            await interaction.response.send_message("❌ You need Manage Server to do that.", ephemeral=True)
        else:
            logger.error(f"sync_flowers error: {error}")

    @app_commands.command(
        name="sync_flowers_file",
        description="Update flower data by uploading an exported .xlsx (manual override)",
    )
    @app_commands.describe(file="The exported QUEENS_GUILD_INFO.xlsx file")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def sync_flowers_file(self, interaction: discord.Interaction, file: discord.Attachment):
        await interaction.response.defer(ephemeral=True)

        if not file.filename.lower().endswith((".xlsx", ".xlsm")):
            await interaction.followup.send("❌ That's not an .xlsx/.xlsm file.", ephemeral=True)
            return

        try:
            raw = await file.read()
            entries = parse_workbook(io.BytesIO(raw))
        except Exception as e:
            logger.error(f"sync_flowers_file parse failed: {e}")
            await interaction.followup.send(f"❌ Couldn't parse that file: {e}", ephemeral=True)
            return

        await self.db.execute("DELETE FROM garden_flower_owners")
        await self.db.execute("DELETE FROM garden_flowers")

        for entry in entries:
            cursor = await self.db.execute(
                "INSERT INTO garden_flowers (flower_name, normalized_name, point_value, trackable) VALUES (?, ?, ?, ?)",
                entry.name, entry.name.lower(), entry.points, entry.trackable,
            )
            flower_id = cursor.lastrowid
            for server_num, owner_name in entry.owners:
                await self.db.execute(
                    "INSERT INTO garden_flower_owners (flower_id, server_number, owner_name) VALUES (?, ?, ?)",
                    flower_id, server_num, owner_name,
                )

        now = datetime.now(timezone.utc)
        await self.db.execute(
            """
            INSERT INTO garden_sync_meta (id, last_synced_at, last_sync_status, flower_count)
            VALUES (1, ?, 'ok (manual upload)', ?)
            ON CONFLICT(id) DO UPDATE SET
                last_synced_at = excluded.last_synced_at,
                last_sync_status = excluded.last_sync_status,
                flower_count = excluded.flower_count
            """,
            now.isoformat(), len(entries),
        )
        self._last_synced_at = now
        await self._load_name_cache()

        await interaction.followup.send(f"✅ Synced {len(entries)} flowers from your upload.", ephemeral=True)

    @sync_flowers_file.error
    async def sync_flowers_file_error(self, interaction: discord.Interaction, error):
        if isinstance(error, app_commands.MissingPermissions):
            await interaction.response.send_message("❌ You need Manage Server to do that.", ephemeral=True)
        else:
            logger.error(f"sync_flowers_file error: {error}")


async def setup(bot: commands.Bot):
    await bot.add_cog(FlowerSearch(bot))
