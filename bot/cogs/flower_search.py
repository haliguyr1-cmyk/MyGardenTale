# cogs/flower_search.py
"""
Flower lookups and requests, read from the website (names and pictures come from the wiki).

  /flower_search <name>       - who owns a flower, its G-Comp points and wiki picture
  /flower_request             - post a public request (quantity + fields/stalls/either)
  /requests                   - open requests
  /request_done <id>          - close your request (President/VP: anyone's)

Old names (renamed on the wiki) and the sheet's spellings ("Moon, Peach") still work.
"""
import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from utils.admin import is_admin
from utils.site_api import SiteError, api, autocomplete_names, catalog

logger = logging.getLogger("gardentales.flower_search")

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

DELIVERY_LABELS = {"fields": "🌾 Fields", "stalls": "🏪 Stalls", "either": "🌾🏪 Either"}


def tier(points: Optional[int], trackable: bool = True):
    if not trackable:
        return 0x6F9A5F, "🌿", "Green (not point-tracked)"
    return TIER_STYLE.get(points, TIER_STYLE[None])


def points_text(f: dict) -> str:
    _, _, label = tier(f.get("points"), f.get("trackable", True))
    if not f.get("trackable", True):
        return label
    return f"{f['points']} GC PTS ({label})" if f.get("points") is not None else "Unknown"


async def flower_autocomplete(interaction: discord.Interaction, current: str):
    try:
        names = (await catalog.get()).names
    except SiteError:
        return []
    return [app_commands.Choice(name=n[:100], value=n[:100]) for n in autocomplete_names(names, current)]


class FlowerSearch(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="flower_search", description="Look up a My Garden Tale flower and who owns it")
    @app_commands.describe(name="Flower name (start typing to see suggestions)")
    @app_commands.autocomplete(name=flower_autocomplete)
    async def flower_search(self, interaction: discord.Interaction, name: str):
        await interaction.response.defer()
        try:
            f = (await api.get("flower", name=name)).get("flower")
        except SiteError as e:
            await interaction.followup.send(f"❌ {e}")
            return
        if not f:
            await interaction.followup.send(f"❌ No flower found matching **{name}**.")
            return

        color, dot, _ = tier(f.get("points"), f.get("trackable", True))
        embed = discord.Embed(title=f"{dot} {f['name']}", url=f.get("url"), color=color)
        embed.add_field(name="Point Value", value=points_text(f), inline=True)
        if f.get("rarity"):
            embed.add_field(name="Rarity", value=f["rarity"], inline=True)
        if f.get("seasons"):
            embed.add_field(name="Season", value=", ".join(f["seasons"]), inline=True)
        owners = f.get("owners", [])
        if owners:
            lines = [f"**S{o['server']}** — {o['name']}{' ⭐' if o.get('member') else ''}" for o in owners]
            text = "\n".join(lines)
            if len(text) > 1000:
                text = "\n".join(lines[:25]) + f"\n…and {len(lines) - 25} more on the website"
            embed.add_field(name=f"Owned by {len(owners)} player(s)", value=text, inline=False)
        else:
            embed.add_field(name="Ownership", value="Not currently owned by anyone we know of.", inline=False)
        if f.get("imageUrl"):
            embed.set_thumbnail(url=f["imageUrl"])
        embed.set_footer(text="⭐ = in our Discord · picture and details from the My Garden Tale Wiki")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="flower_request", description="Post a public request for a flower (quantity + fields/stalls/either)")
    @app_commands.describe(
        name="Flower name (start typing to see suggestions)",
        quantity="How many you'd like (1-1000)",
        delivery="Where you'd like to receive them",
        note="Anything else (optional)",
    )
    @app_commands.autocomplete(name=flower_autocomplete)
    @app_commands.choices(delivery=[
        app_commands.Choice(name="Fields", value="fields"),
        app_commands.Choice(name="Stalls", value="stalls"),
        app_commands.Choice(name="Either", value="either"),
    ])
    async def flower_request(self, interaction: discord.Interaction, name: str,
                             quantity: app_commands.Range[int, 1, 1000], delivery: app_commands.Choice[str],
                             note: Optional[str] = None):
        await interaction.response.defer()
        try:
            status, body = await api.post("request", {
                "discordId": str(interaction.user.id), "name": name, "quantity": quantity,
                "delivery": delivery.value, "note": note, "requesterName": interaction.user.display_name,
            })
        except SiteError as e:
            await interaction.followup.send(f"❌ {e}")
            return
        if status != 200:
            await interaction.followup.send(f"❌ {body.get('error', 'Could not post the request.')} Try `/flower_search` to check the name.")
            return

        f = body["flower"]
        color, dot, _ = tier(f.get("points"), f.get("trackable", True))
        embed = discord.Embed(title=f"🙋 Flower Request — {dot} {f['name']}", url=f.get("url"), color=color)
        embed.add_field(name="Requested by", value=interaction.user.mention, inline=True)
        embed.add_field(name="Quantity", value=str(quantity), inline=True)
        embed.add_field(name="Delivery", value=DELIVERY_LABELS[delivery.value], inline=True)
        embed.add_field(name="Point Value", value=points_text(f), inline=False)
        if note:
            embed.add_field(name="Note", value=note[:200], inline=False)
        members = [o for o in f.get("owners", []) if o.get("member")]
        if members:
            embed.add_field(name="Guild members who have it", value=", ".join(f"S{o['server']}.{o['name']}" for o in members[:15]), inline=False)
        if f.get("imageUrl"):
            embed.set_thumbnail(url=f["imageUrl"])
        embed.set_footer(text=f"Request #{body['id']} · close it with /request_done {body['id']}")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="requests", description="Show the open flower requests")
    async def requests(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            reqs = (await api.get("requests")).get("requests", [])
        except SiteError as e:
            await interaction.followup.send(f"❌ {e}")
            return
        embed = discord.Embed(title="🙋 Open flower requests", color=0xD4748A)
        if not reqs:
            embed.description = "No open requests. Post one with `/flower_request`."
        else:
            lines = [
                f"`#{r['id']}` **{r['flowerName']}** × {r['quantity']} · {DELIVERY_LABELS.get(r['delivery'], r['delivery'])} · {r['requesterName']}"
                for r in reqs[:30]
            ]
            embed.description = "\n".join(lines)
            if len(reqs) > 30:
                embed.set_footer(text=f"…and {len(reqs) - 30} more on the website")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="request_done", description="Close a flower request (filled or cancelled)")
    @app_commands.describe(request_id="The request number (#) from /requests", outcome="Was it filled?")
    @app_commands.choices(outcome=[
        app_commands.Choice(name="Filled", value="filled"),
        app_commands.Choice(name="Cancelled", value="cancelled"),
    ])
    async def request_done(self, interaction: discord.Interaction, request_id: int, outcome: app_commands.Choice[str]):
        try:
            status, body = await api.post("request-close", {
                "discordId": str(interaction.user.id), "id": request_id, "status": outcome.value, "admin": is_admin(interaction.user),
            })
        except SiteError as e:
            await interaction.response.send_message(f"❌ {e}", ephemeral=True)
            return
        if status == 200:
            await interaction.response.send_message(f"✅ Request #{request_id} marked {outcome.value}.")
        else:
            await interaction.response.send_message(f"❌ {body.get('error', 'Could not close it.')}", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(FlowerSearch(bot))
