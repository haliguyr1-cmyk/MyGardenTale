# cogs/plant_game.py
"""
Blue Leaf Sago Palm — Growing Game
A channel-based game where members race to water a plant through 10 growth stages.
- A Water button appears randomly between 0–3 minutes after each stage
- First person to click it advances the plant to the next stage
- Top 3 waterers are crowned winners at stage 10
- 3-minute cooldown then the game restarts automatically
"""

import discord
from discord.ext import commands, tasks

from utils.admin import admin_only_prefix
import asyncio
import random
import logging
import os
from collections import defaultdict
from datetime import datetime, timezone

logger = logging.getLogger("gardentales.plant_game")

# Path to plant stage images (relative to the bot's root directory)
PLANT_IMAGES_DIR = os.path.join("assets", "plant", "Blue Leaf Sago Palm")

TOTAL_STAGES      = 10
MIN_WAIT_SECONDS  = 0
MAX_WAIT_SECONDS  = 60    # 1 minute
COOLDOWN_SECONDS  = 60   # 1 minute between games
BUTTON_TIMEOUT    = 60    # Water button stays active for 60 seconds before disappearing


def image_path(stage: int) -> str:
    """Return the file path for a given stage (1-indexed)."""
    return os.path.join(PLANT_IMAGES_DIR, f"{stage}.jpg")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


# ─────────────────────────────────────────────
# Water Button View
# ─────────────────────────────────────────────

class WaterButton(discord.ui.View):
    """A view containing a single Water Me! button. Disabled after first click."""

    def __init__(self, game: "PlantGame"):
        super().__init__(timeout=BUTTON_TIMEOUT)
        self.game = game
        self.clicked = False

    @discord.ui.button(label="💧 Water Me!", style=discord.ButtonStyle.primary)
    async def water(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.clicked:
            await interaction.response.send_message(
                "⚡ Someone already watered the plant!", ephemeral=True
            )
            return

        self.clicked = True
        button.disabled = True
        button.label = f"💧 Watered by {interaction.user.display_name}!"
        button.style = discord.ButtonStyle.success
        await interaction.response.edit_message(view=self)

        # Tell the game who clicked
        await self.game.on_watered(interaction.user)

    async def on_timeout(self):
        """If nobody clicks in time, disable the button and reschedule."""
        if not self.clicked:
            for child in self.children:
                child.disabled = True
                child.label = "💧 Too slow! Next chance coming…"
                child.style = discord.ButtonStyle.secondary
            try:
                await self.game.plant_message.edit(view=self)
            except Exception:
                pass
            # Reschedule the water button without advancing the stage
            await self.game.schedule_next_water()


# ─────────────────────────────────────────────
# Game State
# ─────────────────────────────────────────────

class PlantGame(commands.Cog):
    """Blue Leaf Sago Palm growing game."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.channel_id: int | None = None   # set via !setplantchannel
        self.running     = False
        self.stage       = 1
        self.waterers: dict[int, int] = {}   # user_id -> water count
        self.user_names:  dict[int, str] = {}
        self.plant_message: discord.Message | None = None
        self._water_task: asyncio.Task | None = None

    # ── Setup command ──────────────────────────────────────────────────────────

    @commands.hybrid_command(name="setplantchannel", description="(President/VP) Start the plant game in a channel")
    @admin_only_prefix()
    async def set_plant_channel(self, ctx: commands.Context, channel: discord.TextChannel = None):
        """Set the channel for the plant game and start it.
        Usage: !setplantchannel #channel
        """
        target = channel or ctx.channel
        self.channel_id = target.id
        try:
            await ctx.message.delete()
        except Exception:
            pass
        await ctx.send(f"🌱 Plant game channel set to {target.mention}! Starting first game…", delete_after=5)
        await self.start_game()

    # ── Game lifecycle ─────────────────────────────────────────────────────────

    async def start_game(self):
        """Reset state and post the stage 1 image."""
        if self.channel_id is None:
            logger.warning("Plant game: no channel set.")
            return

        channel = self.bot.get_channel(self.channel_id)
        if not channel:
            logger.warning(f"Plant game: channel {self.channel_id} not found.")
            return

        self.running   = True
        self.stage     = 1
        self.waterers  = {}
        self.user_names = {}

        logger.info("Plant game: starting new game.")

        embed = self._build_embed()
        file  = discord.File(image_path(self.stage), filename="plant.jpg")

        self.plant_message = await channel.send(embed=embed, file=file)
        await self.schedule_next_water()

    async def schedule_next_water(self):
        """Wait a random delay then show the Water button."""
        if self._water_task and not self._water_task.done():
            self._water_task.cancel()
        self._water_task = asyncio.create_task(self._water_timer())

    async def _water_timer(self):
        delay = random.randint(MIN_WAIT_SECONDS, MAX_WAIT_SECONDS)
        logger.info(f"Plant game: water button in {delay}s (stage {self.stage})")
        await asyncio.sleep(delay)

        if not self.running or not self.plant_message:
            return

        view = WaterButton(self)
        try:
            await self.plant_message.edit(view=view)
        except Exception as e:
            logger.warning(f"Plant game: failed to add water button: {e}")

    async def on_watered(self, user: discord.User | discord.Member):
        """Called when someone successfully clicks the water button."""
        uid = user.id
        self.waterers[uid]   = self.waterers.get(uid, 0) + 1
        self.user_names[uid] = user.display_name

        logger.info(f"Plant game: {user.display_name} watered (stage {self.stage} → {self.stage + 1})")

        self.stage += 1

        if self.stage > TOTAL_STAGES:
            await self.end_game()
        else:
            await self.advance_stage()

    async def advance_stage(self):
        """Update the embed image to the current stage."""
        if not self.plant_message:
            return

        embed = self._build_embed()
        file  = discord.File(image_path(self.stage), filename="plant.jpg")

        # Discord requires re-sending the file to update the image
        channel = self.plant_message.channel
        try:
            await self.plant_message.delete()
        except Exception:
            pass

        self.plant_message = await channel.send(embed=embed, file=file)
        await self.schedule_next_water()

    async def end_game(self):
        """Show the winners and schedule a new game after cooldown."""
        self.running = False
        if self._water_task and not self._water_task.done():
            self._water_task.cancel()

        channel = self.plant_message.channel if self.plant_message else self.bot.get_channel(self.channel_id)
        if not channel:
            return

        # Sort by water count descending
        sorted_waterers = sorted(self.waterers.items(), key=lambda x: x[1], reverse=True)

        medals = ["🥇", "🥈", "🥉"]
        titles = ["Champion Gardener", "Master Waterer", "Devoted Grower"]

        embed = discord.Embed(
            title="🌴 Blue Leaf Sago Palm — Fully Grown!",
            description="The plant has reached full maturity! Here are our gardeners:",
            color=0x57f287,
            timestamp=utc_now(),
        )

        for i, (uid, count) in enumerate(sorted_waterers):
            name = self.user_names.get(uid, "Unknown")
            prefix = f"{medals[i]} {titles[i]}" if i < 3 else f"{i+1}."
            embed.add_field(
                name=f"{prefix} — {name}",
                value=f"Watered **{count}** time{'s' if count != 1 else ''}",
                inline=False,
            )

        if not sorted_waterers:
            embed.description = "Nobody watered the plant… 😢"

        embed.set_footer(text=f"Next game starts in {COOLDOWN_SECONDS // 60} minutes")

        file = discord.File(image_path(TOTAL_STAGES), filename="plant.jpg")
        embed.set_image(url="attachment://plant.jpg")

        try:
            await self.plant_message.delete()
        except Exception:
            pass

        await channel.send(embed=embed, file=file)

        # Wait cooldown then restart
        await asyncio.sleep(COOLDOWN_SECONDS)
        await self.start_game()

    # ── Embed builder ──────────────────────────────────────────────────────────

    def _build_embed(self) -> discord.Embed:
        stage_names = {
            1:  "Seedling",
            2:  "Sprout",
            3:  "Young Shoot",
            4:  "Juvenile Blue-Teen",
            5:  "Growing Strong",
            6:  "Mid Growth",
            7:  "Established",
            8:  "Maturing",
            9:  "Near Full Growth",
            10: "Fully Grown",
        }
        name = stage_names.get(self.stage, f"Stage {self.stage}")

        embed = discord.Embed(
            title=f"🌱 Blue Leaf Sago Palm — Stage {self.stage}/10",
            description=f"**{name}**\nWater the plant to help it grow! A 💧 button will appear shortly…",
            color=0x2ecc71,
            timestamp=utc_now(),
        )

        # Full leaderboard of everyone who watered
        if self.waterers:
            sorted_w = sorted(self.waterers.items(), key=lambda x: x[1], reverse=True)
            lines = []
            medals = ["🥇", "🥈", "🥉"]
            for i, (uid, count) in enumerate(sorted_w):
                n = self.user_names.get(uid, "Unknown")
                prefix = medals[i] if i < 3 else f"{i+1}."
                lines.append(f"{prefix} {n} — {count}x")
            embed.add_field(name="Waterers", value="\n".join(lines), inline=False)

        embed.set_image(url="attachment://plant.jpg")
        embed.set_footer(text="First to click the button wins the water!")
        return embed

    @commands.Cog.listener()
    async def on_reaction_add(self, reaction: discord.Reaction, user: discord.User):
        """Remove any reactions added to the plant message."""
        if self.plant_message and reaction.message.id == self.plant_message.id:
            try:
                await reaction.remove(user)
            except discord.Forbidden:
                pass

    def cog_unload(self):
        if self._water_task and not self._water_task.done():
            self._water_task.cancel()


async def setup(bot: commands.Bot):
    await bot.add_cog(PlantGame(bot))
    logger.info("PlantGame cog loaded ✅")
