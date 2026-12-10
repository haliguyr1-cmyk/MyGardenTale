"""
MGT Queens - Garden Tales Cog for Curby Bot
============================================
Integrates the Discord server with the MGT Queens website via Firebase.

Commands:
  !MGT              - Posts the website link
  !mgtcode <code> [expiry]  - Posts a gift code to the website
  !mgtexpire <code>         - Admin: manually removes a code
  !mgtlogin                 - DMs you a one-time login link for the website
  !mgtcodes                 - Lists all currently active codes in Discord

Setup:
  1. Place firebase_credentials.json in your bot's root folder
     (downloaded from Firebase Console → Project Settings → Service Accounts)
  2. pip install firebase-admin --user
  3. Set WEBSITE_URL in the config below
"""

import discord
from discord.ext import commands, tasks
import asyncio
import logging
import secrets
import time
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger("gardentales.garden_tales")

# ── CONFIG ────────────────────────────────────────────────────────────────────
WEBSITE_URL = "https://YOUR_GITHUB_USERNAME.github.io/YOUR_REPO_NAME/"  # ← update this
FIREBASE_CREDS_PATH = "firebase_credentials.json"
FIREBASE_DB_URL = "https://mygardentale-cdc31-default-rtdb.firebaseio.com"

# Role names that count as "admin" on the website
# Users with ANY of these roles get admin access
ADMIN_ROLE_NAMES = [
    "Admin",
    "Administrator", 
    "Moderator",
    "Owner",
    "Co-Owner",
    "Server Admin",
]

# How long login tokens stay valid (seconds)
LOGIN_TOKEN_EXPIRY = 600  # 10 minutes

# Max code lifetime (seconds) — Firebase auto-cleanup
MAX_CODE_LIFETIME = 86400  # 24 hours

# ─────────────────────────────────────────────────────────────────────────────


def is_user_admin(member: discord.Member) -> bool:
    """Check if a Discord member has admin status (role-based or server admin)."""
    if member.guild_permissions.administrator:
        return True
    for role in member.roles:
        if role.name in ADMIN_ROLE_NAMES:
            return True
    return False


class GardenTalesMGT(commands.Cog, name="Garden Tales MGT"):
    """MGT Queens website integration for Garden Tale players."""

    def __init__(self, bot):
        self.bot = bot
        self.db = None  # Firebase database reference
        self._firebase_ready = False
        self._init_firebase()
        self.cleanup_expired_codes.start()

    # ── Firebase Init ──────────────────────────────────────────────────────

    def _init_firebase(self):
        """Initialize Firebase Admin SDK."""
        try:
            import firebase_admin
            from firebase_admin import credentials, db as firebase_db

            # Check if already initialized
            try:
                firebase_admin.get_app()
                self.db = firebase_db
                self._firebase_ready = True
                logger.info("✅ Firebase already initialized, reusing app")
                return
            except ValueError:
                pass  # Not initialized yet

            cred = credentials.Certificate(FIREBASE_CREDS_PATH)
            firebase_admin.initialize_app(cred, {
                'databaseURL': FIREBASE_DB_URL
            })
            self.db = firebase_db
            self._firebase_ready = True
            logger.info("✅ Firebase initialized successfully")

        except FileNotFoundError:
            logger.error(
                f"❌ Firebase credentials not found at '{FIREBASE_CREDS_PATH}'\n"
                f"   Download from Firebase Console → Project Settings → Service Accounts"
            )
        except ImportError:
            logger.error(
                "❌ firebase-admin not installed\n"
                "   Run: pip install firebase-admin --user"
            )
        except Exception as e:
            logger.error(f"❌ Firebase init failed: {e}")

    def _ensure_firebase(self) -> bool:
        """Return True if Firebase is ready, False otherwise."""
        if not self._firebase_ready:
            self._init_firebase()
        return self._firebase_ready

    # ── Helpers ────────────────────────────────────────────────────────────

    def _get_codes_ref(self):
        return self.db.reference("codes")

    def _get_tokens_ref(self):
        return self.db.reference("login_tokens")

    def _make_embed(self, title: str, description: str = "", color: int = 0xc9a227) -> discord.Embed:
        embed = discord.Embed(title=title, description=description, color=color)
        embed.set_footer(text="MGT Queens · Garden Tale", icon_url="https://cdn.discordapp.com/emojis/🌸")
        return embed

    # ── Commands ───────────────────────────────────────────────────────────

    @commands.command(name="MGT", aliases=["mgt"])
    async def mgt_link(self, ctx):
        """Posts the MGT Queens website link."""
        embed = self._make_embed(
            title="🌸 MGT Queens Portal",
            description=(
                f"**[Open the MGT Queens Website]({WEBSITE_URL})**\n\n"
                "Track flowers, scan gallery screenshots, view gift codes and more!\n\n"
                f"💡 Use `!mgtlogin` to link your Discord account to the website."
            )
        )
        embed.add_field(
            name="📋 Quick Commands",
            value=(
                "`!mgtcode <code>` — Share a gift code\n"
                "`!mgtcodes` — See active codes\n"
                "`!mgtlogin` — Get website login link"
            ),
            inline=False
        )
        await ctx.send(embed=embed)

    # ──────────────────────────────────────────────────────────────────────

    @commands.command(name="mgtcode")
    async def post_code(self, ctx, code: str = None, *, expiry: str = None):
        """
        Post a gift code to the MGT Queens website.
        
        Usage:
          !mgtcode GARDEN2026
          !mgtcode GARDEN2026 6h
          !mgtcode GARDEN2026 30m
          !mgtcode GARDEN2026 2026-06-01 22:00
        
        Default expiry: 24 hours
        Max expiry: 24 hours
        """
        if not code:
            embed = self._make_embed(
                title="🎁 Post a Gift Code",
                description=(
                    "Share a Garden Tale gift code with the community!\n\n"
                    "**Usage:** `!mgtcode <CODE> [expiry]`\n\n"
                    "**Examples:**\n"
                    "`!mgtcode GARDEN2026` — expires in 24h\n"
                    "`!mgtcode GARDEN2026 6h` — expires in 6 hours\n"
                    "`!mgtcode GARDEN2026 30m` — expires in 30 minutes\n"
                ),
                color=0x5865F2
            )
            await ctx.send(embed=embed)
            return

        if not self._ensure_firebase():
            await ctx.send("⚠️ Database not connected. Please contact an admin.")
            return

        code = code.upper().strip()

        if len(code) < 3:
            await ctx.send("❌ Code is too short.")
            return
        if len(code) > 50:
            await ctx.send("❌ Code is too long (max 50 characters).")
            return

        # Parse expiry
        expires_at_ms = self._parse_expiry(expiry)
        expires_dt = datetime.fromtimestamp(expires_at_ms / 1000, tz=timezone.utc)
        expires_str = expires_dt.strftime("%b %d at %I:%M %p UTC")

        # Check for duplicates
        try:
            existing = self._get_codes_ref().get()
            if existing:
                for key, val in existing.items():
                    if val and val.get('code', '').upper() == code:
                        if val.get('expires_at', 0) > time.time() * 1000:
                            await ctx.send(f"⚠️ Code `{code}` is already posted and still active!")
                            return
        except Exception as e:
            logger.warning(f"Could not check duplicates: {e}")

        # Post to Firebase
        try:
            member = ctx.author
            code_data = {
                "code": code,
                "posted_by": member.display_name,
                "discord_id": str(member.id),
                "discord_username": str(member),
                "posted_at": int(time.time() * 1000),
                "expires_at": expires_at_ms,
                "active": True,
                "guild_id": str(ctx.guild.id) if ctx.guild else None,
            }
            self._get_codes_ref().push(code_data)

            embed = self._make_embed(
                title="🎁 Gift Code Posted!",
                description=f"```\n{code}\n```",
                color=0x2ecc71
            )
            embed.add_field(name="Posted by", value=member.mention, inline=True)
            embed.add_field(name="Expires", value=expires_str, inline=True)
            embed.add_field(
                name="🌐 View on website",
                value=f"[MGT Queens Portal]({WEBSITE_URL})",
                inline=False
            )
            await ctx.send(embed=embed)
            logger.info(f"Code '{code}' posted by {member} (expires {expires_str})")

        except Exception as e:
            logger.error(f"Failed to post code: {e}")
            await ctx.send(f"❌ Failed to post code: {e}")

    def _parse_expiry(self, expiry_str: Optional[str]) -> int:
        """
        Parse an expiry string into a Unix timestamp (milliseconds).
        Supports: '30m', '6h', '2h30m', '24h', or None (defaults to 24h).
        Max is always 24 hours from now.
        """
        max_ms = int(time.time() * 1000) + MAX_CODE_LIFETIME * 1000
        default_ms = max_ms  # Default: 24h

        if not expiry_str:
            return default_ms

        expiry_str = expiry_str.lower().strip()
        total_seconds = 0

        try:
            # Try parsing "Xh Ym" format
            import re
            hours = re.search(r'(\d+)\s*h', expiry_str)
            mins  = re.search(r'(\d+)\s*m', expiry_str)

            if hours:
                total_seconds += int(hours.group(1)) * 3600
            if mins:
                total_seconds += int(mins.group(1)) * 60

            if total_seconds == 0:
                # Try plain number as hours
                try:
                    total_seconds = int(expiry_str) * 3600
                except ValueError:
                    return default_ms

        except Exception:
            return default_ms

        result_ms = int(time.time() * 1000) + total_seconds * 1000
        return min(result_ms, max_ms)  # Never exceed 24h

    # ──────────────────────────────────────────────────────────────────────

    @commands.command(name="mgtexpire")
    @commands.has_permissions(manage_messages=True)
    async def expire_code(self, ctx, code: str = None):
        """Admin: Manually remove an active code from the website."""
        if not code:
            await ctx.send("Usage: `!mgtexpire <CODE>`")
            return

        if not self._ensure_firebase():
            await ctx.send("⚠️ Database not connected.")
            return

        code = code.upper().strip()

        try:
            existing = self._get_codes_ref().get()
            if not existing:
                await ctx.send(f"❌ No active codes found.")
                return

            removed = False
            for key, val in existing.items():
                if val and val.get('code', '').upper() == code:
                    self._get_codes_ref().child(key).delete()
                    removed = True
                    break

            if removed:
                embed = self._make_embed(
                    title="✅ Code Removed",
                    description=f"Code `{code}` has been removed from the website.",
                    color=0x2ecc71
                )
                await ctx.send(embed=embed)
                logger.info(f"Code '{code}' removed by {ctx.author}")
            else:
                await ctx.send(f"❌ Code `{code}` not found in active codes.")

        except Exception as e:
            logger.error(f"Failed to remove code: {e}")
            await ctx.send(f"❌ Failed to remove code: {e}")

    # ──────────────────────────────────────────────────────────────────────

    @commands.command(name="mgtcodes")
    async def list_codes(self, ctx):
        """Lists all currently active gift codes."""
        if not self._ensure_firebase():
            await ctx.send("⚠️ Database not connected.")
            return

        try:
            existing = self._get_codes_ref().get()
            now_ms = int(time.time() * 1000)

            active_codes = []
            if existing:
                for key, val in existing.items():
                    if val and val.get('expires_at', 0) > now_ms:
                        active_codes.append(val)

            active_codes.sort(key=lambda x: x.get('posted_at', 0), reverse=True)

            if not active_codes:
                embed = self._make_embed(
                    title="🎁 Active Gift Codes",
                    description="No active codes right now. Check back soon!",
                    color=0x7a5c3a
                )
                await ctx.send(embed=embed)
                return

            embed = self._make_embed(
                title=f"🎁 Active Gift Codes ({len(active_codes)})",
                description=f"All codes also visible at: {WEBSITE_URL}",
            )

            for c in active_codes[:10]:  # Discord embed field limit
                expires_at = c.get('expires_at', 0)
                remaining_s = max(0, (expires_at - now_ms) // 1000)
                h = remaining_s // 3600
                m = (remaining_s % 3600) // 60

                if h > 0:
                    time_str = f"{h}h {m}m remaining"
                elif m > 0:
                    time_str = f"{m}m remaining"
                else:
                    time_str = f"{remaining_s}s remaining"

                embed.add_field(
                    name=f"```{c.get('code','?')}```",
                    value=f"by **{c.get('posted_by','?')}** · ⏰ {time_str}",
                    inline=False
                )

            await ctx.send(embed=embed)

        except Exception as e:
            logger.error(f"Failed to list codes: {e}")
            await ctx.send(f"❌ Failed to fetch codes: {e}")

    # ──────────────────────────────────────────────────────────────────────

    @commands.command(name="mgtlogin")
    async def website_login(self, ctx):
        """DMs you a one-time login link for the MGT Queens website."""
        if not self._ensure_firebase():
            await ctx.send("⚠️ Database not connected. Please contact an admin.")
            return

        member = ctx.author
        guild = ctx.guild
        is_admin = is_user_admin(member) if guild else False

        # Generate secure token
        token = secrets.token_urlsafe(24)
        expires_at = int(time.time() * 1000) + LOGIN_TOKEN_EXPIRY * 1000

        token_data = {
            "discord_id": str(member.id),
            "username": str(member),
            "display_name": member.display_name,
            "avatar": str(member.display_avatar.url) if member.display_avatar else None,
            "is_admin": is_admin,
            "created_at": int(time.time() * 1000),
            "expires_at": expires_at,
            "guild_id": str(guild.id) if guild else None,
        }

        try:
            self._get_tokens_ref().child(token).set(token_data)
        except Exception as e:
            await ctx.send(f"❌ Could not generate login token: {e}")
            return

        # Build login URL
        login_url = f"{WEBSITE_URL}#codes"

        try:
            embed = self._make_embed(
                title="🌸 MGT Queens Login",
                description=(
                    f"**Your one-time login token:**\n"
                    f"```\n{token}\n```\n"
                    f"1. Go to the **[Codes page]({login_url})**\n"
                    f"2. Click **Login with Discord**\n"
                    f"3. Paste this token when prompted\n\n"
                    f"⏰ Token expires in **10 minutes**\n"
                    f"🔒 Do not share this token with anyone!"
                ),
                color=0x5865F2
            )

            if is_admin:
                embed.add_field(
                    name="👑 Admin Access",
                    value="You have admin role — you'll get admin features on the website!",
                    inline=False
                )

            await member.send(embed=embed)

            # Confirm in channel
            confirm = self._make_embed(
                title="📬 Login Link Sent",
                description=f"{member.mention} Check your DMs for your login token!",
                color=0x2ecc71
            )
            await ctx.send(embed=confirm)

        except discord.Forbidden:
            # DMs closed — send token differently
            await ctx.send(
                f"⚠️ Couldn't DM you. Please enable DMs from server members.\n"
                f"Your token (delete this message after copying!): ||`{token}`||",
                delete_after=60
            )

    # ── Background Tasks ───────────────────────────────────────────────────

    @tasks.loop(minutes=30)
    async def cleanup_expired_codes(self):
        """Remove expired codes and tokens from Firebase every 30 minutes."""
        if not self._firebase_ready:
            return

        try:
            now_ms = int(time.time() * 1000)
            removed_codes = 0
            removed_tokens = 0

            # Clean codes
            codes = self._get_codes_ref().get()
            if codes:
                for key, val in codes.items():
                    if val and val.get('expires_at', 0) < now_ms:
                        self._get_codes_ref().child(key).delete()
                        removed_codes += 1

            # Clean tokens
            tokens = self._get_tokens_ref().get()
            if tokens:
                for key, val in tokens.items():
                    if val and val.get('expires_at', 0) < now_ms:
                        self._get_tokens_ref().child(key).delete()
                        removed_tokens += 1

            if removed_codes or removed_tokens:
                logger.info(f"Firebase cleanup: {removed_codes} codes, {removed_tokens} tokens removed")

        except Exception as e:
            logger.warning(f"Firebase cleanup error: {e}")

    @cleanup_expired_codes.before_loop
    async def before_cleanup(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(60)  # Wait 1 minute after startup

    # ── Error Handlers ─────────────────────────────────────────────────────

    @expire_code.error
    async def expire_code_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("❌ You need **Manage Messages** permission to remove codes.")

    # ── Cog Lifecycle ──────────────────────────────────────────────────────

    def cog_unload(self):
        self.cleanup_expired_codes.cancel()
        logger.info("GardenTalesMGT cog unloaded")


# ── Setup ──────────────────────────────────────────────────────────────────

async def setup(bot):
    await bot.add_cog(GardenTalesMGT(bot))
