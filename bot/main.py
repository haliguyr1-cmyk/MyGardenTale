"""
My Garden Tale bot - started by bot.py (or start-bot.bat, which also keeps it up to date).

Flowers, owners, players, requests and codes live on the website (SITE_URL); the bot talks to it with
BOT_API_KEY. The banner contest and plant game keep their own small local database (data/).
"""

import asyncio
import logging
import os
import sys
import io
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from config import Config
from database.connection import Database
from utils.admin import ADMIN_DENIED
from utils.site_api import SiteError, api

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

        self.tree.on_error = self.on_app_command_error

        # Slash commands: straight into the guild's server when DISCORD_GUILD_ID is set (instant),
        # otherwise globally (Discord can take up to an hour to show new ones).
        logger.info("⚡ Syncing slash commands...")
        try:
            if Config.GUILD_ID:
                guild = discord.Object(id=Config.GUILD_ID)
                self.tree.copy_global_to(guild=guild)
                self.tree.clear_commands(guild=None)
                await self.tree.sync()  # removes old global copies so commands don't show twice
                synced = await self.tree.sync(guild=guild)
            else:
                synced = await self.tree.sync()
            logger.info(f"   ✅ Synced {len(synced)} command(s)")
        except Exception as e:
            logger.error(f"   ❌ Slash sync failed: {e}")
        if not Config.SITE_URL or not Config.BOT_API_KEY:
            logger.warning("   ⚠️ SITE_URL / BOT_API_KEY not set in bot/.env: flower commands won't work until they are.")

        logger.info("🚀 STARTUP COMPLETE")
        logger.info("=" * 60)

    async def load_cogs(self):
        cogs = [
            "cogs.site",
            "cogs.roles",
            "cogs.flower_search",
            "cogs.flower_collection",
            "cogs.web_uploads",
            "cogs.plant_game",
            "cogs.garden_oracle",
            "cogs.garden_tales",
            "cogs.banner_contest",
            "cogs.gcomp_board",
            "cogs.gcomp_scan",
            "cogs.web_gcomp",
            "cogs.web_christmas",
            "cogs.reboot",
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
                name="the garden grow 🌸 | /help",
            )
        )

    async def on_message(self, message: discord.Message):
        await self.process_commands(message)

    async def on_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        """One place for slash-command errors: admin checks, missing permissions, website trouble."""
        original = getattr(error, "original", error)
        if isinstance(error, app_commands.CheckFailure):
            msg = str(error) or ADMIN_DENIED
        elif isinstance(original, SiteError):
            msg = f"❌ {original}"
        else:
            logger.error(f"Slash command error in /{interaction.command.name if interaction.command else '?'}", exc_info=error)
            msg = "⚠️ Something went wrong. Try again, and tell a President/VP if it keeps happening."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except Exception:
            pass

    async def on_command_error(self, ctx, error):
        if isinstance(error, commands.CommandNotFound):
            return
        if getattr(ctx.command, "on_error", None) or (ctx.cog and ctx.cog.has_error_handler()):
            return  # the command or its cog answers its own errors
        if isinstance(error, (commands.MissingPermissions, commands.CheckFailure)):
            await ctx.send(str(error) if str(error).startswith("❌") else ADMIN_DENIED)
            return
        if isinstance(getattr(error, "original", None), SiteError):
            await ctx.send(f"❌ {error.original}")
            return
        if isinstance(error, commands.MissingRequiredArgument):
            await ctx.send(f"❌ Missing argument: `{error.param.name}`")
            return

        logger.error(f"Command error: {error}", exc_info=error)
        await ctx.send("⚠️ An unexpected error occurred.")

    async def close(self):
        if getattr(self, "_closing", False):
            return  # /bot-reboot closes first, then main()'s finally calls this again
        self._closing = True
        logger.info("Shutting down Garden Tales bot...")
        if self.db:
            await self.db.disconnect()
        await api.close()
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
