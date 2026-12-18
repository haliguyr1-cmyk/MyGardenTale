# cogs/web_christmas.py
"""
Members' Christmas trees from the website's Christmas page, posted in the tree channel.

On the website a member decorates their tree and presses "Post my tree". Every 15 seconds the bot asks the
website for trees waiting to be posted and puts each one in the channel set with /christmas_channel, with a
🎄 reaction for voting. When the same member posts again, the bot edits its earlier message with the new
picture instead of posting a second one, so the channel always shows each member's latest tree once.
If this PC is off, trees simply wait on the website until it's back.
"""
import base64
import io
import logging
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.admin import admin_only
from utils.site_api import SiteError, api

logger = logging.getLogger("gardentales.web_christmas")

VOTE = "🎄"


def tree_embed(tree: dict, page_url: str | None) -> discord.Embed:
    name = tree.get("name") or "A Queen"
    e = discord.Embed(title=f"🎄 {name}'s Christmas tree", color=0x1D7A3A)
    lines = []
    if tree.get("note"):
        lines.append(f"*“{tree['note']}”*")
    others = [d for d in tree.get("decorators") or [] if d != name]
    if others:
        lines.append(f"Decorated with {', '.join(others)}")
    lines.append(f"React with {VOTE} to vote for the official guild Christmas tree!")
    if page_url:
        lines.append(f"[Decorate your own tree]({page_url})")
    e.description = "\n".join(lines)
    e.set_image(url="attachment://tree.jpg")
    e.set_footer(text="Updated")
    e.timestamp = datetime.now(timezone.utc)
    return e


class WebChristmas(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.loop.start()

    async def cog_unload(self):
        self.loop.cancel()

    async def _channel(self, channel_id: str) -> discord.abc.Messageable:
        ch = self.bot.get_channel(int(channel_id))
        return ch or await self.bot.fetch_channel(int(channel_id))

    async def post_tree(self, tree: dict, channel_id: str, page_url: str | None) -> dict:
        """Posts (or updates) one tree; returns the body for christmas-tree-posted."""
        data = base64.b64decode(tree.get("image") or "")
        if not data:
            return {"id": tree["id"], "error": "The picture was empty. Post it again from the website."}
        channel = await self._channel(channel_id)
        embed = tree_embed(tree, page_url)
        file = discord.File(io.BytesIO(data), filename="tree.jpg")
        mention = f"<@{tree['discordId']}>" if str(tree.get("discordId", "")).isdigit() else ""
        if tree.get("messageId") and str(tree.get("channelId")) == str(channel_id):
            try:
                msg = await channel.fetch_message(int(tree["messageId"]))
                await msg.edit(content=f"{mention} updated their tree!".strip(), embed=embed, attachments=[file], allowed_mentions=discord.AllowedMentions(users=False))
                return {"id": tree["id"], "messageId": str(msg.id), "channelId": str(channel_id)}
            except discord.NotFound:
                file = discord.File(io.BytesIO(data), filename="tree.jpg")  # the old post was deleted: post a new one
        msg = await channel.send(
            content=f"{mention} decorated their tree!".strip(), embed=embed, file=file,
            allowed_mentions=discord.AllowedMentions(users=False),
        )
        try:
            await msg.add_reaction(VOTE)
        except discord.HTTPException:
            pass
        return {"id": tree["id"], "messageId": str(msg.id), "channelId": str(channel_id)}

    @tasks.loop(seconds=15)
    async def loop(self):
        for _ in range(5):  # a few per check, so a rush of trees doesn't hold up the bot
            try:
                got = await api.get("next-christmas-tree")
            except SiteError as e:
                logger.debug(f"christmas trees: {e}")
                return
            tree, channel_id = got.get("tree"), got.get("channelId")
            if not tree or not channel_id:
                return
            try:
                body = await self.post_tree(tree, channel_id, got.get("pageUrl"))
                logger.info(f"🎄 posted {tree.get('name')}'s tree")
            except discord.Forbidden:
                body = {"id": tree["id"], "error": "The bot isn't allowed to post (or attach pictures) in the tree channel."}
            except Exception as e:
                logger.exception("christmas tree: posting failed")
                body = {"id": tree["id"], "error": f"The bot couldn't post it: {e}"[:300]}
            try:
                await api.post("christmas-tree-posted", body)
            except SiteError as e:
                logger.warning(f"christmas tree {tree['id']}: couldn't report back: {e}")
                return

    @loop.before_loop
    async def before(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="christmas_channel", description="(President/VP) Set the channel where members' Christmas trees get posted")
    @app_commands.describe(channel="e.g. #christmas-tree")
    @admin_only()
    async def christmas_channel(self, interaction: discord.Interaction, channel: discord.TextChannel):
        perms = channel.permissions_for(channel.guild.me)
        missing = [n for n, ok in (("Send Messages", perms.send_messages), ("Attach Files", perms.attach_files),
                                   ("Embed Links", perms.embed_links), ("Add Reactions", perms.add_reactions)) if not ok]
        try:
            status, body = await api.post("christmas-channel", {
                "admin": True, "discordId": str(interaction.user.id), "channelId": str(channel.id), "channelName": channel.name,
            })
        except SiteError as e:
            await interaction.response.send_message(f"❌ {e}", ephemeral=True)
            return
        if status >= 400:
            await interaction.response.send_message(f"❌ {body.get('error', 'The website said no.')}", ephemeral=True)
            return
        msg = f"🎄 Members' trees from the website's Christmas page will be posted in {channel.mention}."
        if missing:
            msg += f"\n⚠️ I'm missing these permissions there: {', '.join(missing)}."
        await interaction.response.send_message(msg, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(WebChristmas(bot))
