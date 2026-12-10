"""
cogs/fun/garden_oracle.py - The Garden Oracle
A garden-themed Magic 8-Ball for Curby bot.

Commands:
    !oracle <question>   — Ask the Garden Oracle anything
    !oracle help         — Show usage info
"""

import discord
from discord.ext import commands
from discord import app_commands
import random
import logging

logger = logging.getLogger("curby.garden_oracle")

# ---------------------------------------------------------------------------
# Response pools
# ---------------------------------------------------------------------------

POSITIVE = [
    ("🌱", "The soil spirits say **yes**. Plant with confidence."),
    ("🌻", "Your sunflowers are nodding. **Signs point to yes.**"),
    ("🍅", "Abundant harvest incoming. **Absolutely.**"),
    ("🐝", "The bees are buzzing with approval. **It is certain.**"),
    ("🌈", "Rain after drought — **without a doubt.**"),
    ("🌿", "The roots run deep on this one. **Yes, definitely.**"),
    ("🦋", "A butterfly just landed on it. **Outlook very good.**"),
    ("🍀", "You found the four-leaf clover. **Yes, as sure as spring.**"),
    ("🌾", "The harvest is golden. **Count on it.**"),
    ("🪴", "Every seed you plant shall grow. **The answer is yes.**"),
]

NEUTRAL = [
    ("🌫️", "The morning mist is thick... **Ask again after rain.**"),
    ("🐛", "A caterpillar is thinking it over. **Reply hazy — try again.**"),
    ("🌙", "Even the moon garden needs time. **Cannot predict now.**"),
    ("🍄", "The mushroom circle is indecisive. **Concentrate and ask again.**"),
    ("🌊", "The watering can is empty. **Better not tell you yet.**"),
    ("🦗", "Crickets. Literal crickets. **Don't count your tomatoes yet.**"),
    ("🌱", "Still germinating... **The sprouts are on the fence.**"),
    ("🪲", "The compost worms are deliberating. **Check back after next harvest.**"),
]

NEGATIVE = [
    ("🐛", "Aphids say **no**. And they are very confident about it."),
    ("🥀", "Your zucchini is wilting in shame. **Outlook not so good.**"),
    ("💀", "The compost heap is disappointed in this question. **Don't count on it.**"),
    ("🌵", "Even the cactus is dry on this one. **My sources say no.**"),
    ("🍂", "The leaves are falling. **Very doubtful.**"),
    ("🐌", "The garden snail has considered this and said **absolutely not.**"),
    ("🪱", "The earthworms have retreated deep underground. **Signs point to no.**"),
    ("🌧️", "It's raining on your parade — and your garden. **Don't bet the seeds on it.**"),
    ("🧅", "The onion has spoken and it made everyone cry. **No.**"),
    ("🦨", "Something smells wrong here. **The Oracle doubts it greatly.**"),
]

# Weighted pool: 5 positive, 3 neutral, 4 negative (roughly realistic 8-ball ratios)
RESPONSE_WEIGHTS = [
    (POSITIVE, 5),
    (NEUTRAL,  3),
    (NEGATIVE, 4),
]

ORACLE_COLOR = {
    "positive": 0x5DBB63,   # garden green
    "neutral":  0xC8A951,   # earthy gold
    "negative": 0xB85C5C,   # withered red
}

ORACLE_TITLES = [
    "🌿 The Garden Oracle has spoken...",
    "🌾 The Oracle consults the soil...",
    "🍃 Ancient garden wisdom reveals...",
    "🌻 The Oracle gazes into the compost...",
    "🌱 The spirits of the garden whisper...",
]

# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _pick_response() -> tuple[str, str, str]:
    """Return (category, emoji, text) randomly weighted."""
    pool_name, _ = random.choices(
        ["positive", "neutral", "negative"],
        weights=[w for _, w in RESPONSE_WEIGHTS],
        k=1
    )[0], None

    # Pick the actual pool
    category = random.choices(
        ["positive", "neutral", "negative"],
        weights=[w for _, w in RESPONSE_WEIGHTS],
        k=1
    )[0]

    pool = {"positive": POSITIVE, "neutral": NEUTRAL, "negative": NEGATIVE}[category]
    emoji, text = random.choice(pool)
    return category, emoji, text


# ---------------------------------------------------------------------------
# Cog
# ---------------------------------------------------------------------------

class GardenOracle(commands.Cog):
    """🌿 The Garden Oracle — a garden-themed Magic 8-Ball"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # --------------------------------------------------
    # Prefix command: !oracle
    # --------------------------------------------------
    @commands.command(name="oracle", aliases=["gardenball", "whatdo", "8ball"])
    @commands.cooldown(rate=3, per=10, type=commands.BucketType.user)
    async def oracle(self, ctx: commands.Context, *, question: str = ""):
        """Ask the Garden Oracle a yes/no question."""

        # Help sub-command
        if question.strip().lower() in ("help", "?", ""):
            embed = discord.Embed(
                title="🌿 Garden Oracle — Help",
                description=(
                    "Ask the ancient spirits of the garden any yes/no question "
                    "and receive their verdant wisdom.\n\n"
                    "**Usage:** `!oracle <your question>`\n"
                    "**Example:** `!oracle Will my tomatoes survive the week?`\n\n"
                    "Aliases: `!gardenball`, `!whatdo`, `!8ball`\n"
                    "Slash: `/oracle <question>`"
                ),
                color=0x5DBB63,
            )
            embed.set_footer(text="The Oracle sees all. The Oracle judges your garden.")
            await ctx.send(embed=embed)
            return

        await self._send_oracle(ctx, question)

    @oracle.error
    async def oracle_error(self, ctx: commands.Context, error):
        if isinstance(error, commands.CommandOnCooldown):
            await ctx.send(
                f"🌱 The Oracle needs a moment to commune with the soil. "
                f"Try again in **{error.retry_after:.1f}s**.",
                delete_after=8,
            )

    # --------------------------------------------------
    # Slash command: /oracle
    # --------------------------------------------------
    @app_commands.command(name="oracle", description="Ask the Garden Oracle a yes/no question")
    @app_commands.describe(question="Your yes/no question for the Oracle")
    async def oracle_slash(self, interaction: discord.Interaction, question: str):
        """Slash version of !oracle"""
        await self._send_oracle(interaction, question)

    # --------------------------------------------------
    # Core logic (shared by prefix + slash)
    # --------------------------------------------------
    async def _send_oracle(
        self,
        ctx_or_interaction: commands.Context | discord.Interaction,
        question: str,
    ):
        category, emoji, answer = _pick_response()
        color = ORACLE_COLOR[category]
        title = random.choice(ORACLE_TITLES)

        # Truncate extremely long questions gracefully
        display_q = question if len(question) <= 200 else question[:197] + "..."

        embed = discord.Embed(title=title, color=color)
        embed.add_field(name="❓ Question", value=f"*{display_q}*", inline=False)
        embed.add_field(name=f"{emoji} Oracle's Verdict", value=answer, inline=False)

        # Show who asked
        if isinstance(ctx_or_interaction, commands.Context):
            user = ctx_or_interaction.author
        else:
            user = ctx_or_interaction.user

        embed.set_footer(
            text=f"Asked by {user.display_name}",
            icon_url=user.display_avatar.url,
        )

        if isinstance(ctx_or_interaction, commands.Context):
            await ctx_or_interaction.send(embed=embed)
        else:
            await ctx_or_interaction.response.send_message(embed=embed)

        logger.debug(
            f"Oracle queried by {user} in guild "
            f"{getattr(ctx_or_interaction, 'guild', getattr(ctx_or_interaction, 'guild_id', 'DM'))}: "
            f"[{category}] {answer}"
        )


# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

async def setup(bot: commands.Bot):
    await bot.add_cog(GardenOracle(bot))
    logger.info("Garden Oracle cog loaded")
