# cogs/site.py
"""
The website connection and the commands around it.

  /site                     - link to the website
  /help                     - every command
  /link <server> <name>     - link your Discord account to your in-game name (S12.Rosie)
  /unlink                   - undo that
  /myflowers [member]       - the flowers credited to you (or someone else)

  President / Vice President:
  /flower_import <file>     - upload an Excel sheet: preview, then Merge or Replace
  /flower_export            - download every flower and owner as Excel (same layout, re-importable)
  /flower_wiki_sync         - re-read names and pictures from the wiki now (it also runs daily)

Also tells the website, every 15 minutes and whenever roles change, who holds the admin roles
(ADMIN_ROLE_NAMES, default President and Vice President) so the website's Admin page matches Discord.
"""
import base64
import io
import logging
import time
from datetime import datetime, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

from config import Config
from utils import admin as admin_utils
from utils.admin import admin_only, admin_roles_report, is_admin, is_moderator
from utils.site_api import SiteError, api, catalog

logger = logging.getLogger("gardentales.site")


def site_link(path: str = "") -> str:
    return f"{Config.SITE_URL}{path}" if Config.SITE_URL else "(SITE_URL isn't set in bot/.env)"


class ImportView(discord.ui.View):
    """Merge / Replace / Discard for an uploaded workbook. Replace needs a second click."""

    def __init__(self, author_id: int, import_id: int):
        super().__init__(timeout=600)
        self.author_id = author_id
        self.import_id = import_id
        self.confirm_replace = False
        self.message: Optional[discord.Message] = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("Only the person who uploaded this can choose.", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                await self.message.edit(content="⏰ Timed out. Nothing changed; you can still finish it on the website's Admin page.", view=self)
            except Exception:
                pass

    async def _apply(self, interaction: discord.Interaction, mode: str):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(view=self)
        try:
            status, body = await api.post("import-apply", {"admin": True, "id": self.import_id, "mode": mode, "discordId": str(interaction.user.id)})
        except SiteError as e:
            await interaction.followup.send(f"❌ {e}")
            return
        if status != 200:
            await interaction.followup.send(f"❌ {body.get('error', 'Import failed.')}")
            return
        catalog.invalidate()
        if mode == "discard":
            await interaction.followup.send("🗑️ Discarded. Nothing changed.")
            return
        s = body.get("summary", {})
        await interaction.followup.send(
            f"✅ **{mode.title()} done**: {s.get('flowers', 0)} flowers in the file, {s.get('ownersAdded', 0)} owners added, "
            f"{s.get('ownersRemoved', 0)} removed, {s.get('newPlayers', 0)} new players."
        )
        self.stop()

    @discord.ui.button(label="Merge (add only)", style=discord.ButtonStyle.success)
    async def merge(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._apply(interaction, "merge")

    @discord.ui.button(label="Replace…", style=discord.ButtonStyle.danger)
    async def replace(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.confirm_replace:
            self.confirm_replace = True
            button.label = "Yes, replace (removes owners not in the file)"
            await interaction.response.edit_message(view=self)
            return
        await self._apply(interaction, "replace")

    @discord.ui.button(label="Discard", style=discord.ButtonStyle.secondary)
    async def discard(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._apply(interaction, "discard")


class Site(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._players: list[dict] = []
        self._players_at = 0.0
        self._last_report: dict[int, float] = {}

    async def cog_load(self):
        self.report_loop.start()

    async def cog_unload(self):
        self.report_loop.cancel()

    # ------------------------------------------------------------------ admin roles -> website
    async def report_admins(self, guild: discord.Guild):
        try:
            await api.post("admin-roles", admin_roles_report(guild))
            self._last_report[guild.id] = time.time()
        except SiteError as e:
            logger.warning(f"Couldn't tell the website who the admins are: {e}")

    def _main_guilds(self) -> list[discord.Guild]:
        if Config.GUILD_ID:
            g = self.bot.get_guild(Config.GUILD_ID)
            return [g] if g else []
        return list(self.bot.guilds)[:1]

    async def load_extra_admins(self):
        try:
            admins = (await api.get("extra-admins")).get("admins", [])
        except SiteError as e:
            logger.warning(f"Couldn't read the extra admins from the website: {e}")
            return
        self._set_extra(admins)

    @staticmethod
    def _set_extra(admins: list[dict]):
        admin_utils.EXTRA_ADMIN_IDS.clear()
        admin_utils.EXTRA_ADMIN_IDS.update(str(a["id"]) for a in admins if a.get("id"))

    @tasks.loop(minutes=5)
    async def report_loop(self):
        await self.load_extra_admins()
        if self.report_loop.current_loop % 3 == 0:  # roles every 15 minutes (and on role changes)
            for g in self._main_guilds():
                await self.report_admins(g)

    @report_loop.before_loop
    async def before_report(self):
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        if before.roles != after.roles and after.guild in self._main_guilds():
            await self.report_admins(after.guild)

    # ------------------------------------------------------------------ helpers
    async def _player_names(self) -> list[dict]:
        if time.time() - self._players_at > 600:
            try:
                self._players = (await api.get("players")).get("players", [])
                self._players_at = time.time()
            except SiteError:
                pass
        return self._players

    async def name_autocomplete(self, interaction: discord.Interaction, current: str):
        server = getattr(interaction.namespace, "server", None)
        cur = current.lower().strip()
        out = []
        for p in await self._player_names():
            if server and p["server"] != server:
                continue
            if cur and cur not in p["name"].lower():
                continue
            out.append(app_commands.Choice(name=f"S{p['server']}.{p['name']}{' (linked)' if p.get('linked') else ''}"[:100], value=p["name"][:100]))
            if len(out) >= 25:
                break
        return out

    # ------------------------------------------------------------------ everyone
    @app_commands.command(name="site", description="Link to the guild website")
    async def site(self, interaction: discord.Interaction):
        await interaction.response.send_message(
            f"🌸 **{site_link()}**\nEvery flower and who owns it. Log in with Discord for requests, codes, G-Comp and your own flowers."
        )

    @app_commands.command(name="link", description="Link your Discord account to your in-game name (e.g. server 12, Rosie)")
    @app_commands.describe(server="Your in-game server number (12 for S12)", name="Your in-game name, as the flower sheet lists you")
    @app_commands.autocomplete(name=name_autocomplete)
    async def link(self, interaction: discord.Interaction, server: app_commands.Range[int, 1, 9999], name: str):
        await interaction.response.defer(ephemeral=True)
        try:
            status, body = await api.post("link", {
                "discordId": str(interaction.user.id), "server": server, "name": name.strip(),
                "discordName": interaction.user.display_name, "avatarUrl": interaction.user.display_avatar.url,
            })
        except SiteError as e:
            await interaction.followup.send(f"❌ {e}", ephemeral=True)
            return
        if status != 200:
            await interaction.followup.send(f"❌ {body.get('error', 'Could not link.')}", ephemeral=True)
            return
        self._players_at = 0
        p = body["player"]
        await interaction.followup.send(
            f"✅ You're **S{p['server']}.{p['name']}** ({body.get('flowers', 0)} flowers credited). "
            f"Add more with `/flower_update_myflowers` or on {site_link('/me')}.",
            ephemeral=True,
        )

    @app_commands.command(name="unlink", description="Unlink your Discord account from your in-game name")
    async def unlink(self, interaction: discord.Interaction):
        try:
            await api.post("unlink", {"discordId": str(interaction.user.id)})
        except SiteError as e:
            await interaction.response.send_message(f"❌ {e}", ephemeral=True)
            return
        await interaction.response.send_message("✅ Unlinked. Your flowers stay with your in-game name; `/link` again any time.", ephemeral=True)

    @app_commands.command(name="myflowers", description="The flowers credited to you (or another member)")
    @app_commands.describe(member="Someone else (optional)")
    async def myflowers(self, interaction: discord.Interaction, member: Optional[discord.Member] = None):
        target = member or interaction.user
        await interaction.response.defer(ephemeral=member is None)
        try:
            data = await api.get("me", discordId=str(target.id))
        except SiteError as e:
            await interaction.followup.send(f"❌ {e}")
            return
        p = data.get("player")
        if not p:
            who = "You haven't" if member is None else f"{target.display_name} hasn't"
            await interaction.followup.send(f"{who} linked an in-game name yet (`/link`).")
            return
        flowers = data.get("flowers", [])
        pts = sum(f.get("points") or 0 for f in flowers)
        embed = discord.Embed(title=f"🌸 S{p['server']}.{p['name']} — {len(flowers)} flowers · {pts} G-Comp pts", url=p.get("url"), color=0xD4748A)
        by_pts: dict = {}
        for f in flowers:
            by_pts.setdefault(f.get("points"), []).append(f["name"])
        for k in sorted(by_pts, key=lambda x: -(x or 0)):
            text = ", ".join(by_pts[k])
            embed.add_field(name=f"{k} pts" if k is not None else "Unknown pts", value=text[:1020] + ("…" if len(text) > 1020 else ""), inline=False)
            if len(embed) > 5500:
                break
        if not flowers:
            embed.description = "No flowers yet. `/flower_update_myflowers` reads them from gallery screenshots."
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="help", description="Everything this bot can do")
    async def help(self, interaction: discord.Interaction):
        admin = is_admin(interaction.user)
        e = discord.Embed(title="🌸 My Garden Tale bot", description=f"Website: {site_link()}", color=0xC9A227)
        e.add_field(name="Flowers", value=(
            "`/flower_search` who owns a flower · `/flower_request` ask for one · `/requests` open requests · "
            "`/request_done` close yours\n`/link` your in-game name · `/myflowers` · `/flower_update_myflowers` scan your gallery (or upload up to 50 screenshots on the website's Me page) · `/unlink`"
        ), inline=False)
        e.add_field(name="Guild", value=(
            "`/codes` active gift codes · `/code` post one from a screenshot · `/site`"
        ), inline=False)
        e.add_field(name="Fun", value="`/oracle` ask the Garden Oracle · `/getinthevan` · `/fairygodmother` · plant game in its channel · `!bannersubmit` (DM) banner contest", inline=False)
        if not admin and is_moderator(interaction.user):
            e.add_field(name="Moderators", value=f"`/gcomp_scan` rebuild the G-Comp board from Quest-tab screenshots (or post them on {site_link('/gcomp')})", inline=False)
        if admin:
            e.add_field(name="President / Vice President", value=(
                "`/flower_import` Excel → preview → Merge/Replace · `/flower_export` Excel download · `/flower_wiki_sync`\n"
                "`/gcomp_scan` G-Comp board from screenshots (moderators too) · `/gcomp channel|post|layout|status` · `/gcomp_learn_wiki`\n"
                "`/christmas_channel` where website Christmas trees get posted · `/removecode` · `/setcodechannel` · `!setplantchannel` · `!bannercontest`\n"
                "`/admin_add` / `/admin_remove` give or take admin · `/admins` who has it\n"
                "`/bot-reboot` restart the bot and install the latest update from GitHub\n"
                f"Website admin page: {site_link('/admin')}"
            ), inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)

    # ------------------------------------------------------------------ admins
    @app_commands.command(name="flower_import", description="(President/VP) Upload the flower sheet as Excel: preview, then Merge or Replace")
    @app_commands.describe(file="An .xlsx in the flower sheet's layout (FLOWER LIST … tabs, owners as S12.Name)")
    @admin_only()
    async def flower_import(self, interaction: discord.Interaction, file: discord.Attachment):
        if not file.filename.lower().endswith((".xlsx", ".xlsm")):
            await interaction.response.send_message("❌ That's not an .xlsx file.", ephemeral=True)
            return
        await interaction.response.defer()
        try:
            raw = await file.read()
            status, body = await api.post("import", {
                "admin": True, "discordId": str(interaction.user.id), "filename": file.filename,
                "file": base64.b64encode(raw).decode("ascii"),
            })
        except SiteError as e:
            await interaction.followup.send(f"❌ {e}")
            return
        if status != 200:
            await interaction.followup.send(f"❌ {body.get('error', 'Could not read the file.')}")
            return
        m, r = body["merge"], body["replace"]
        e = discord.Embed(title=f"📄 Import preview — {file.filename}", url=body.get("url"), color=0xC9A227,
                          description=f"{m['flowersInFile']} flowers in the file. **Nothing has changed yet.**")
        e.add_field(name="Merge (add only)", value=(
            f"+{m['ownersAdded']} owners ({m['newPlayers']} new players)\n{len(m['pointChanges'])} flowers get points"
            + (f"\n{len(m['pointConflicts'])} point differences kept as they are" if m['pointConflicts'] else "")
        ), inline=True)
        e.add_field(name="Replace (file is the truth)", value=(
            f"+{r['ownersAdded']} owners, **−{r['ownersRemoved']} removed**\n{len(r['pointChanges'])} point changes"
        ), inline=True)
        if m["newFlowers"]:
            names = ", ".join(m["newFlowers"][:40])
            e.add_field(name=f"{len(m['newFlowers'])} names match no flower yet (added as 'not on wiki')", value=names[:1020], inline=False)
        view = ImportView(interaction.user.id, body["id"])
        view.message = await interaction.followup.send(embed=e, view=view, wait=True)

    @app_commands.command(name="flower_export", description="(President/VP) Download every flower and owner as Excel")
    @admin_only()
    async def flower_export(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            data = await api.get_bytes("export")
        except SiteError as e:
            await interaction.followup.send(f"❌ {e}", ephemeral=True)
            return
        name = f"MGT flowers {datetime.now(timezone.utc).strftime('%Y-%m-%d')}.xlsx"
        await interaction.followup.send(
            "📥 Same layout as the old sheet (re-importable with `/flower_import`), plus a sortable TABLE tab.",
            file=discord.File(io.BytesIO(data), filename=name), ephemeral=True,
        )

    @app_commands.command(name="flower_wiki_sync", description="(President/VP) Re-read flower names and pictures from the wiki now")
    @app_commands.describe(preview="Only show what would change")
    @admin_only()
    async def flower_wiki_sync(self, interaction: discord.Interaction, preview: bool = False):
        await interaction.response.defer(ephemeral=True)
        try:
            status, body = await api.post("wiki-sync", {"admin": True, "dryRun": preview})
        except SiteError as e:
            await interaction.followup.send(f"❌ {e}", ephemeral=True)
            return
        r = body.get("result", {})
        if status != 200 or not r.get("ok"):
            await interaction.followup.send(f"❌ {r.get('error') or body.get('error', 'Sync failed.')}", ephemeral=True)
            return
        catalog.invalidate()
        lines = [f"{'🔎 Preview' if preview else '✅ Synced'}: {r['onWiki']} flowers on the wiki, {len(r['added'])} new, {len(r['renamed'])} renamed."]
        if r["added"]:
            lines.append("New: " + ", ".join(r["added"][:25]) + ("…" if len(r["added"]) > 25 else ""))
        if r["renamed"]:
            lines.append("Renamed: " + ", ".join(f"{a} → {b}" for a, b in r["renamed"][:15]))
        await interaction.followup.send("\n".join(lines)[:1900], ephemeral=True)


    # ------------------------------------------------------------------ admins added by name
    async def _change_admin(self, interaction: discord.Interaction, member: discord.Member, remove: bool):
        await interaction.response.defer(ephemeral=True)
        try:
            status, body = await api.post("extra-admin", {
                "admin": True, "targetId": str(member.id), "name": member.display_name,
                "by": interaction.user.display_name, "remove": remove,
            })
        except SiteError as e:
            await interaction.followup.send(f"❌ {e}", ephemeral=True)
            return
        if status != 200:
            await interaction.followup.send(f"❌ {body.get('error', 'The website refused that.')}", ephemeral=True)
            return
        self._set_extra(body.get("admins", []))
        if remove:
            still = " They still have admin through their Discord role." if is_admin(member) else ""
            await interaction.followup.send(f"✅ {member.mention} is no longer an admin by name.{still}", ephemeral=True)
        else:
            await interaction.followup.send(
                f"✅ {member.mention} is now an admin on the bot and the website ({site_link('/admin')}).", ephemeral=True)

    @app_commands.command(name="admin_add", description="(President/VP) Give a member admin on the bot and website")
    @app_commands.describe(member="Who gets admin")
    @admin_only()
    async def admin_add(self, interaction: discord.Interaction, member: discord.Member):
        await self._change_admin(interaction, member, remove=False)

    @app_commands.command(name="admin_remove", description="(President/VP) Take away admin given with /admin_add")
    @app_commands.describe(member="Whose admin to remove")
    @admin_only()
    async def admin_remove(self, interaction: discord.Interaction, member: discord.Member):
        await self._change_admin(interaction, member, remove=True)

    @app_commands.command(name="admins", description="Who has admin on the bot and website")
    async def admins(self, interaction: discord.Interaction):
        await self.load_extra_admins()
        g = interaction.guild
        role_holders = sorted({m.mention for r in (g.roles if g else []) if r.name.casefold() in {n.casefold() for n in Config.ADMIN_ROLE_NAMES} for m in r.members})
        by_name = [f"<@{i}>" for i in sorted(admin_utils.EXTRA_ADMIN_IDS)]
        e = discord.Embed(title="Admins", color=discord.Color.gold())
        e.add_field(name=" / ".join(Config.ADMIN_ROLE_NAMES), value=", ".join(role_holders)[:1020] or "nobody", inline=False)
        e.add_field(name="Added by name (/admin_add)", value=", ".join(by_name)[:1020] or "nobody", inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Site(bot))
