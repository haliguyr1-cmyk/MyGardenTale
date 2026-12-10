"""
My Garden Tales Bot - Main Entry Point

A standalone Discord bot for the "My Garden Tale" game community:
  - Flower search / request lookup (Google Sheet backed)
  - Blue Leaf Sago Palm growing mini-game
  - Garden Tales promo/gift code scanner
  - MGT Queens website integration (Firebase)
  - "Get in the Van" / "Fairy Godmother" role commands
"""

import asyncio
import logging
import os
import sys
import io
from datetime import datetime, timezone

import discord
from discord.ext import commands

from config import Config
from database.connection import Database

# --------------------------------------------------
# Logging (UTF-8 safe for Windows)
# --------------------------------------------------

class ConsoleFormatter(logging.Formatter):
    def format(self, record):
        return record.getMessage()


os.makedirs("data/logs", exist_ok=True)

file_handler = logging.FileHandler(
    f"data/logs/gardentales_{datetime.now().strftime('%Y%m%d')}.log",
    encoding="utf-8",
)
file_handler.setLevel(logging.INFO)
file_handler.setFormatter(
    logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
)

console_handler = logging.StreamHandler(
    io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
)
console_handler.setLevel(logging.INFO)
console_handler.setFormatter(ConsoleFormatter())

logging.basicConfig(level=logging.INFO, handlers=[file_handler, console_handler])
logger = logging.getLogger("gardentales")


# --------------------------------------------------
# Bot Class
# --------------------------------------------------
class GardenTalesBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        intents.guilds = True

        super().__init__(
            command_prefix=commands.when_mentioned_or(Config.PREFIX),
            intents=intents,
            help_command=None,
            description="My Garden Tales - Discord Bot",
        )

        self.config = Config()
        self.db: Database | None = None
        self.start_time = datetime.now(timezone.utc)

    async def setup_hook(self):
        logger.info("=" * 60)
        logger.info("🌸 MY GARDEN TALES BOT - STARTUP")
        logger.info("=" * 60)

        # Database
        logger.info("💾 Connecting to database...")
        self.db = Database(Config.DATABASE_PATH)
        await self.db.connect()
        logger.info("   ✅ Database ready")

        # Cogs
        logger.info("📦 Loading cogs...")
        await self.load_cogs()

        # Slash commands
        logger.info("⚡ Syncing slash commands...")
        try:
            synced = await self.tree.sync()
            logger.info(f"   ✅ Synced {len(synced)} command(s)")
        except Exception as e:
            logger.error(f"   ❌ Slash sync failed: {e}")

        logger.info("🚀 STARTUP COMPLETE")
        logger.info("=" * 60)

    async def load_cogs(self):
        cogs = [
            "cogs.roles",
            "cogs.flower_search",
            "cogs.flower_collection",
            "cogs.plant_game",
            "cogs.garden_oracle",
            "cogs.garden_tales",
            "cogs.garden_tales_mgt",
            "cogs.banner_contest",
            "cogs.gcomp_board",
        ]

        loaded, failed = 0, 0
        for cog in cogs:
            try:
                await self.load_extension(cog)
                logger.info(f"   ✅ {cog}")
                loaded += 1
            except Exception:
                import traceback
                logger.error(f"   ❌ {cog}:\n{traceback.format_exc()}")
                failed += 1

        logger.info(f"📦 TOTAL: {loaded} loaded, {failed} failed")

    # --------------------------------------------------
    # Events
    # --------------------------------------------------
    async def on_ready(self):
        logger.info("=" * 60)
        logger.info("✅ GARDEN TALES BOT IS ONLINE")
        logger.info(f"   User: {self.user} ({self.user.id})")
        logger.info(f"   Guilds: {len(self.guilds)}")
        logger.info("=" * 60)

        await self.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.watching,
                name="the garden grow 🌸 | /flower_search",
            )
        )

    async def on_message(self, message: discord.Message):
        await self.process_commands(message)

    async def on_command_error(self, ctx, error):
        if isinstance(error, commands.CommandNotFound):
            return
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("❌ You don't have permission for that.")
            return
        if isinstance(error, commands.MissingRequiredArgument):
            await ctx.send(f"❌ Missing argument: `{error.param.name}`")
            return

        logger.error(f"Command error: {error}", exc_info=error)
        await ctx.send("⚠️ An unexpected error occurred.")

    async def close(self):
        logger.info("Shutting down Garden Tales bot...")
        if self.db:
            await self.db.disconnect()
        await super().close()


# --------------------------------------------------
# Entrypoint
# --------------------------------------------------
async def main():
    if not Config.TOKEN:
        logger.error("DISCORD_BOT_TOKEN missing in .env")
        sys.exit(1)

    bot = GardenTalesBot()

    try:
        await bot.start(Config.TOKEN)
    except KeyboardInterrupt:
        logger.info("Keyboard interrupt received")
    finally:
        await bot.close()


if __name__ == "__main__":
    asyncio.run(main())
