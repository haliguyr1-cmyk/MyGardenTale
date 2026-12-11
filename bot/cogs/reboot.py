"""
/bot-reboot (President/VP and admins): restart the bot and pick up the latest version from GitHub.

The bot doesn't update itself: start-bot.bat (or start-bot.sh) gets the latest files from GitHub
every time the bot starts, installs any new packages, and restarts the bot whenever it stops.
So this command shows what's new, closes the bot cleanly, and says "back online" (with what
changed) in the same channel once it's running again.
"""
import asyncio
import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from utils.admin import admin_only

logger = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parents[2]       # the folder with start-bot.bat
MARKER = Path("data/reboot.json")                # config.py makes the bot folder the working folder
GIT_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}


def git(*args: str, timeout: int = 30) -> Optional[str]:
    """Run git in the bot's folder; None if git is missing, it isn't a GitHub copy, or it fails."""
    try:
        r = subprocess.run(["git", *args], cwd=REPO, env=GIT_ENV, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def changes(since: str, until: str) -> list[str]:
    out = git("log", "--format=%s", f"{since}..{until}") or ""
    return [line for line in out.splitlines() if line and not line.startswith("Merge ")]


def short_list(items: list[str], limit: int = 8) -> str:
    lines = [f"• {s[:120]}" for s in items[:limit]]
    if len(items) > limit:
        lines.append(f"…and {len(items) - limit} more")
    return "\n".join(lines)


class Reboot(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._announced = False

    @app_commands.command(name="bot-reboot", description="(President/VP) Restart the bot and install the latest update from GitHub")
    @admin_only()
    async def reboot_cmd(self, interaction: discord.Interaction):
        if not os.environ.get("MGT_SUPERVISED"):
            await interaction.response.send_message(
                "❌ The bot wasn't started with `start-bot.bat`, so nothing would start it again. "
                "Restart it by hand on the PC (and use `start-bot.bat` next time).", ephemeral=True)
            return
        await interaction.response.defer(thinking=True)

        head = await asyncio.to_thread(git, "rev-parse", "HEAD")
        if head is None:
            note = "This copy isn't linked to GitHub yet, so it restarts without updating (`start-bot.bat` sets that up)."
        elif await asyncio.to_thread(git, "fetch", "-q", "origin", "main") is None:
            note = "Couldn't reach GitHub right now, so it restarts with the version it has."
        else:
            new = await asyncio.to_thread(changes, "HEAD", "origin/main")
            note = (f"**{len(new)} update(s) will be installed:**\n{short_list(new)}" if new
                    else "Already up to date: just restarting.")

        try:
            MARKER.write_text(json.dumps({"channel": interaction.channel_id, "before": head, "by": interaction.user.id}))
        except OSError as e:
            logger.warning(f"Couldn't save the reboot note: {e}")
        await interaction.followup.send(f"🔄 Restarting the bot (back in about a minute).\n{note}"[:1900])
        logger.info(f"/bot-reboot by {interaction.user} ({interaction.user.id})")
        await asyncio.sleep(1)
        await self.bot.close()  # start-bot.bat updates from GitHub and starts it again

    @commands.Cog.listener()
    async def on_ready(self):
        if self._announced or not MARKER.exists():
            return
        self._announced = True
        try:
            note = json.loads(MARKER.read_text())
        except (OSError, ValueError):
            note = {}
        MARKER.unlink(missing_ok=True)
        channel = self.bot.get_channel(int(note.get("channel") or 0))
        if channel is None:
            return
        head, before = git("rev-parse", "HEAD"), note.get("before")
        if head and before and head != before:
            done = changes(before, head)
            text = f"✅ Back online with the latest update ({len(done)} change(s)):\n{short_list(done)}"
        else:
            text = "✅ Back online (no new updates)."
        try:
            await channel.send(text[:1900])
        except discord.HTTPException as e:
            logger.warning(f"Couldn't post the back-online message: {e}")


async def setup(bot: commands.Bot):
    await bot.add_cog(Reboot(bot))
