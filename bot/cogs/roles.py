"""
Garden Tales - Role Management Cog
Handles the "Get in the Van" notification role and "Fairy Godmother" approval role.
"""

import discord
from discord.ext import commands

from utils.admin import is_admin

GET_IN_THE_VAN_ROLE_ID = 1515189844614316162
FAIRY_GODMOTHER_ROLE_ID = 1513197584255025212

# How long an approval request stays valid (seconds)
APPROVAL_TIMEOUT = 300


class GardenTalesRoles(commands.Cog, name="Garden Tales Roles"):
    """Role commands for the Garden Tales module."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # --------------------------------------------------
    # !getinthevan - self-assign notification role
    # --------------------------------------------------
    @commands.hybrid_command(name="getinthevan", aliases=["van"], description="Get in the van 🚐")
    @commands.guild_only()
    async def get_in_the_van(self, ctx: commands.Context):
        """Toggle the 'Get in the Van' fairy-running notification role."""
        guild = ctx.guild
        role = guild.get_role(GET_IN_THE_VAN_ROLE_ID)

        if role is None:
            await ctx.send("❌ The 'Get in the Van' role doesn't exist on this server.")
            return

        member = ctx.author

        if role in member.roles:
            try:
                await member.remove_roles(role, reason="Self-removed via !getinthevan")
            except discord.Forbidden:
                await ctx.send("❌ I don't have permission to remove that role.")
                return
            await ctx.send(f"🚐 {member.mention} You've been removed from **{role.name}**. No more fairy-running notifications.")
        else:
            try:
                await member.add_roles(role, reason="Self-assigned via !getinthevan")
            except discord.Forbidden:
                await ctx.send("❌ I don't have permission to assign that role.")
                return
            await ctx.send(f"🚐 {member.mention} You've got the **{role.name}** role! You'll be notified when people are running fairies.")

    # --------------------------------------------------
    # !fairygodmother @user - request the FG role for someone
    # --------------------------------------------------
    @commands.hybrid_command(name="fairygodmother", aliases=["fgm", "godmother"], description="Ask for the Fairy Godmother role (or nominate someone)")
    @commands.guild_only()
    async def request_fairy_godmother(self, ctx: commands.Context, member: discord.Member = None):
        """Request the Fairy Godmother role for yourself or another member.

        Requires approval (reaction) from an existing Fairy Godmother or a
        server admin.
        """
        guild = ctx.guild
        fg_role = guild.get_role(FAIRY_GODMOTHER_ROLE_ID)

        if fg_role is None:
            await ctx.send("❌ The Fairy Godmother role doesn't exist on this server.")
            return

        target = member or ctx.author

        if fg_role in target.roles:
            await ctx.send(f"✨ {target.mention} is already a **{fg_role.name}**.")
            return

        embed = discord.Embed(
            title="✨ Fairy Godmother Approval Request",
            description=(
                f"{ctx.author.mention} is requesting the **{fg_role.name}** role "
                f"for {target.mention}.\n\n"
                f"An existing **{fg_role.name}** or server admin can react with ✅ "
                f"to approve, or ❌ to deny.\n\n"
                f"This request expires in {APPROVAL_TIMEOUT // 60} minutes."
            ),
            color=discord.Color.purple()
        )
        embed.set_footer(text=f"Requested by {ctx.author.display_name}")

        request_msg = await ctx.send(embed=embed)
        await request_msg.add_reaction("✅")
        await request_msg.add_reaction("❌")

        def check(reaction: discord.Reaction, user: discord.User):
            if reaction.message.id != request_msg.id:
                return False
            if str(reaction.emoji) not in ("✅", "❌"):
                return False
            if user.bot:
                return False

            reactor = guild.get_member(user.id)
            if reactor is None:
                return False

            is_fairy_godmother = fg_role in reactor.roles
            return is_fairy_godmother or is_admin(reactor)

        try:
            reaction, approver = await self.bot.wait_for(
                "reaction_add", timeout=APPROVAL_TIMEOUT, check=check
            )
        except TimeoutError:
            embed.description += "\n\n⌛ **This request has expired.**"
            embed.color = discord.Color.dark_gray()
            await request_msg.edit(embed=embed)
            return

        if str(reaction.emoji) == "✅":
            try:
                await target.add_roles(fg_role, reason=f"Approved by {approver}")
            except discord.Forbidden:
                await ctx.send("❌ I don't have permission to assign that role.")
                return

            embed.description += f"\n\n✅ **Approved by {approver.mention}.** {target.mention} is now a {fg_role.name}!"
            embed.color = discord.Color.green()
        else:
            embed.description += f"\n\n❌ **Denied by {approver.mention}.**"
            embed.color = discord.Color.red()

        await request_msg.edit(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(GardenTalesRoles(bot))
