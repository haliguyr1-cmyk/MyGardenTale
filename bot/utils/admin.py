"""
Who counts as a bot/website admin: members with one of ADMIN_ROLE_NAMES (default "President" and
"Vice President"), the server owner, anyone with Discord's Administrator permission, anyone listed in ADMIN_DISCORD_IDS, and accounts added with
/admin_add (kept on the website, refreshed by the site cog). One place for every cog.
"""
import discord
from discord import app_commands
from discord.ext import commands

from config import Config


# Discord ids given admin with /admin_add or on the website's Admin page (filled in by cogs/site.py).
EXTRA_ADMIN_IDS: set[str] = set()


def is_admin(user: discord.abc.User) -> bool:
    if str(user.id) in Config.ADMIN_DISCORD_IDS or str(user.id) in EXTRA_ADMIN_IDS:
        return True
    if not isinstance(user, discord.Member):
        return False
    if user.guild.owner_id == user.id or user.guild_permissions.administrator:
        return True
    wanted = {n.casefold() for n in Config.ADMIN_ROLE_NAMES}
    return any(r.name.casefold() in wanted for r in user.roles)


ADMIN_DENIED = "❌ Only the " + " / ".join(Config.ADMIN_ROLE_NAMES) + " (or a server Administrator) can do that."


def is_moderator(user: discord.abc.User) -> bool:
    """Admins plus MOD_ROLE_NAMES (default "Moderator"): who may post G-Comp board screenshots."""
    if is_admin(user):
        return True
    if not isinstance(user, discord.Member):
        return False
    wanted = {n.casefold() for n in Config.MOD_ROLE_NAMES}
    return any(r.name.casefold() in wanted for r in user.roles)


MOD_DENIED = "❌ Only the " + " / ".join(Config.ADMIN_ROLE_NAMES + Config.MOD_ROLE_NAMES) + " can do that."


def mod_only():
    """Slash-command check: admins and moderators (see is_moderator)."""
    async def predicate(interaction: discord.Interaction) -> bool:
        if is_moderator(interaction.user):
            return True
        raise NotAdmin(MOD_DENIED)
    return app_commands.check(predicate)


class NotAdmin(app_commands.CheckFailure):
    pass


def admin_only():
    """Slash-command check: President / Vice President (see is_admin)."""
    async def predicate(interaction: discord.Interaction) -> bool:
        if is_admin(interaction.user):
            return True
        raise NotAdmin(ADMIN_DENIED)
    return app_commands.check(predicate)


def admin_only_prefix():
    """Check for prefix and hybrid commands."""
    async def predicate(ctx: commands.Context) -> bool:
        if is_admin(ctx.author):
            return True
        raise commands.CheckFailure(ADMIN_DENIED)
    return commands.check(predicate)


def admin_roles_report(guild: discord.Guild) -> dict:
    """What the website needs to know: the admin roles' ids, who holds them, and every member's id."""
    wanted = {n.casefold(): n for n in Config.ADMIN_ROLE_NAMES}
    roles = [r for r in guild.roles if r.name.casefold() in wanted]
    found = {r.name.casefold() for r in roles}
    users = {str(m.id) for r in roles for m in r.members}
    if guild.owner_id:
        users.add(str(guild.owner_id))
    # Server Administrators count as admins on the website too.
    users.update(str(m.id) for m in guild.members if not m.bot and m.guild_permissions.administrator)
    return {
        "roleIds": [str(r.id) for r in roles],
        "userIds": sorted(users),
        "roleNames": list(Config.ADMIN_ROLE_NAMES),
        "missing": [n for k, n in wanted.items() if k not in found],
        "memberIds": [str(m.id) for m in guild.members if not m.bot],
        "modRoleIds": [str(r.id) for r in guild.roles if r.name.casefold() in {n.casefold() for n in Config.MOD_ROLE_NAMES}],
    }
