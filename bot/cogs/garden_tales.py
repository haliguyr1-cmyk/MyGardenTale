# cogs/garden_tales.py
"""
Garden Tales Promo Code Cog
Extracts promo codes from screenshots using Google Gemini Vision (free),
posts them in a formatted table with live countdowns.
"""

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.admin import admin_only_prefix
from utils.site_api import SiteError, api
import logging
import base64
import aiohttp
import json
import re
import os
import io
from PIL import Image
from datetime import datetime, timezone, timedelta
from typing import Optional

logger = logging.getLogger("gardentales.garden_tales")

# ─────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────

# Uses Google Gemini Vision (free tier). Put GOOGLE_API_KEY (or GOOGLE_API_KEY1, GOOGLE_API_KEY2, ...)
# in bot/.env. With several keys, the next one is tried when one hits its daily limit.
# Get a free key at: https://aistudio.google.com
GOOGLE_API_KEYS = [k for k in [os.getenv("GOOGLE_API_KEY")] + [os.getenv(f"GOOGLE_API_KEY{i}") for i in range(1, 10)] if k]
GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"

EST_OFFSET = timedelta(hours=-4)
EST_TZ = timezone(EST_OFFSET)
GIFT_CODE_EXPIRE_HOUR_EST = 0  # midnight


# ─────────────────────────────────────────────
# Utilities
# ─────────────────────────────────────────────

def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def format_countdown(expire_utc: datetime) -> str:
    delta = expire_utc - utc_now()
    if delta.total_seconds() <= 0:
        return "**EXPIRED**"
    total_seconds = int(delta.total_seconds())
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours > 0:
        return f"{hours}h {minutes}m"
    return f"{minutes}m {seconds}s"


def parse_est_time(time_str: str) -> Optional[datetime]:
    time_str = time_str.strip()
    match = re.match(r"(\d{1,2}):(\d{2})", time_str)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2))
    now_est = utc_now().astimezone(EST_TZ)
    candidate = now_est.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate < now_est:
        candidate += timedelta(days=1)
    return candidate.astimezone(timezone.utc)


def _detect_format(image_bytes: bytes) -> str:
    """Return a human-readable format name from magic bytes, for logging."""
    sig = image_bytes[:12]
    if sig[:4] == b'\x89PNG':
        return "PNG"
    if sig[:3] == b'\xff\xd8\xff':
        return "JPEG"
    if sig[:4] in (b'RIFF',) and sig[8:12] == b'WEBP':
        return "WebP"
    if sig[:6] in (b'GIF87a', b'GIF89a'):
        return "GIF"
    if sig[:2] in (b'BM',):
        return "BMP"
    return f"unknown ({sig[:8].hex()})"


def _open_image_safe(image_bytes: bytes) -> Image.Image:
    """
    Open image bytes with Pillow, with a clear error for unrecognised formats.
    Discord CDN can serve WebP even for PNG uploads — this surfaces that clearly.
    """
    fmt = _detect_format(image_bytes)
    logger.info(f"Opening image: {len(image_bytes) / 1024:.1f} KB, detected format: {fmt}")
    try:
        img = Image.open(io.BytesIO(image_bytes))
        img.load()          # force decode now so errors surface here, not later
        return img
    except Exception as exc:
        raise ValueError(
            f"Pillow cannot open this image (detected: {fmt}). "
            f"If this is a WebP, ensure Pillow is installed with WebP support "
            f"(pip install pillow[webp] or apt-get install libwebp-dev). "
            f"Original error: {exc}"
        ) from exc


def reencode_for_gemini(
    source: "bytes | Image.Image",
    max_dim: int = 1280,
    quality: int = 85,
) -> tuple[bytes, str]:
    """
    Convert any image to a clean JPEG that Gemini Vision will accept.

    Accepts either raw image bytes or an already-opened PIL Image so that
    the retry path can reuse the decoded pixels without re-parsing broken bytes.

    Steps:
      • Opens and fully decodes the image (catches corrupt/unsupported formats early)
      • Strips all metadata / EXIF by round-tripping through pixel data
      • Flattens transparency onto a white background
      • Converts to plain sRGB
      • Resizes to fit within max_dim × max_dim
      • Saves as a baseline (non-progressive) JPEG

    Returns (jpeg_bytes, "image/jpeg").
    """
    if isinstance(source, (bytes, bytearray)):
        img = _open_image_safe(source)
    else:
        img = source  # already a PIL Image

    # Flatten alpha / palette channels onto white
    if img.mode in ("RGBA", "LA", "PA"):
        if img.mode == "PA":
            img = img.convert("RGBA")
        background = Image.new("RGB", img.size, (255, 255, 255))
        background.paste(img, mask=img.split()[-1])  # alpha as mask
        img = background
    elif img.mode != "RGB":
        img = img.convert("RGB")

    # Downscale if needed
    if img.width > max_dim or img.height > max_dim:
        img.thumbnail((max_dim, max_dim), Image.LANCZOS)
        logger.info(f"Image resized to {img.width}x{img.height}")

    buf = io.BytesIO()
    # subsampling=0 and progressive=False produce the most compatible JPEG output
    img.save(buf, format="JPEG", quality=quality, subsampling=0, progressive=False)
    result = buf.getvalue()
    logger.info(f"Image re-encoded: {len(result) / 1024:.1f} KB as JPEG ({img.width}x{img.height})")
    return result, "image/jpeg"


# ─────────────────────────────────────────────
# Gemini Vision API
# ─────────────────────────────────────────────

async def _post_gemini(payload: dict) -> dict:
    """Sends the request with each key in turn until one isn't rate-limited or rejected."""
    last = ""
    async with aiohttp.ClientSession() as session:
        for key in GOOGLE_API_KEYS:
            async with session.post(f"{GEMINI_API_URL}?key={key}", json=payload) as resp:
                if resp.status == 200:
                    return await resp.json()
                last = f"Gemini API error {resp.status}: {(await resp.text())[:300]}"
                if resp.status not in (400, 403, 429):
                    break
                logger.warning(f"Gemini key ending ...{key[-4:]} failed ({resp.status}), trying the next one")
    raise RuntimeError(last or "No Gemini API key configured")


async def extract_code_data_from_image(image_bytes: bytes) -> dict:
    if not GOOGLE_API_KEYS:
        raise ValueError("GOOGLE_API_KEY is not set in your .env. Get one free at https://aistudio.google.com")

    # Open the image once so both the first attempt and any retry share the
    # same decoded pixels — avoids re-parsing bytes that may be partially corrupt.
    try:
        pil_image = _open_image_safe(image_bytes)
    except Exception as e:
        raise RuntimeError(
            f"Cannot open the uploaded image: {e}\n"
            "Make sure you are uploading a PNG, JPEG, or WebP screenshot directly."
        ) from e

    try:
        clean_bytes, mime_type = reencode_for_gemini(pil_image, max_dim=1280)
    except Exception as e:
        raise RuntimeError(f"Image re-encode failed: {e}") from e

    async def _call_gemini(img_bytes: bytes, mt: str) -> dict:
        b64_image = base64.standard_b64encode(img_bytes).decode("utf-8")

        payload = {
            "contents": [
                {
                    "parts": [
                        {"inline_data": {"mime_type": mt, "data": b64_image}},
                        {"text": prompt},
                    ]
                }
            ]
        }

        data = await _post_gemini(payload)

        raw_text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
        raw_text = re.sub(r"\s*```$", "", raw_text)
        return json.loads(raw_text)

    prompt = """You are analyzing a screenshot from My Garden Tale.

Extract ALL promo/gift codes visible. Three possible formats:

FORMAT 1 - "Limited-time CDKEY" (TikTok stream overlay):
  - Labeled "Limited-time CDKEY" or "Limited-time - CDKEY"
  - Has a time window like "22:00-22:30 EST(UTC-4)"
  - Has a code like "golden2 oxalis" or "yellow white1 oxalis"
  - Has rewards: Ingots, Coins, Floral Tokens, Speed-Up Cards, etc.

FORMAT 2 - "Gift Code" (TikTok stream overlay):
  - Labeled "Gift Code:"
  - Code is directly below, e.g. "4merry pumpkin"
  - No explicit time (expires midnight EST)

FORMAT 3 - "Redeem screen" (in-game redeem popup):
  - Shows a box labeled "Redeem" or "Enter redeem code to claim your reward"
  - The code is typed into the input field, e.g. "fragrant blossom pastry5"
  - Treat it as type "gift" with no time window

Return ONLY valid JSON, no markdown, no extra text:
{
  "codes": [
    {
      "type": "cdkey",
      "code": "golden2 oxalis",
      "window_start": "22:00",
      "window_end": "22:30",
      "ingots": 50,
      "coins": 15000,
      "floral_tokens": 30,
      "speed_up_cards": 0,
      "other_rewards": ""
    },
    {
      "type": "gift",
      "code": "4merry pumpkin",
      "window_start": null,
      "window_end": null,
      "ingots": 0,
      "coins": 0,
      "floral_tokens": 0,
      "speed_up_cards": 0,
      "other_rewards": ""
    }
  ]
}

Rules:
- Extract EVERY code visible, not just one.
- Use 0 for missing numbers, null for missing times.
- Preserve code exactly as shown (spaces, lowercase).
- window_start/end are HH:MM 24-hour EST times.
- Do not invent data."""

    # First attempt at full resolution
    try:
        return await _call_gemini(clean_bytes, mime_type)
    except RuntimeError as e:
        # Gemini sometimes rejects images even after re-encoding (e.g. very
        # large TikTok screenshots).  Retry at half resolution before giving up.
        if "400" in str(e):
            logger.warning(f"Gemini 400 on first attempt, retrying at 640px: {e}")
            try:
                # Reuse the already-decoded pil_image — don't touch the raw bytes again
                small_bytes, small_mime = reencode_for_gemini(pil_image, max_dim=640, quality=80)
                return await _call_gemini(small_bytes, small_mime)
            except Exception as retry_err:
                raise RuntimeError(f"Gemini rejected image at both resolutions: {retry_err}") from retry_err
        raise


async def extract_rewards_from_image(image_bytes: bytes) -> dict:
    """Read a rewards/congratulations screenshot and return reward amounts."""
    if not GOOGLE_API_KEYS:
        raise ValueError("GOOGLE_API_KEY is not set.")

    try:
        pil_image = _open_image_safe(image_bytes)
    except Exception as e:
        raise RuntimeError(f"Cannot open rewards image: {e}") from e

    clean_bytes, mime_type = reencode_for_gemini(pil_image, max_dim=1280)
    b64_image = base64.standard_b64encode(clean_bytes).decode("utf-8")

    prompt = """You are reading a My Garden Tale reward/congratulations screen.
Extract the reward amounts shown. Return ONLY valid JSON, no markdown:
{
  "ingots": 0,
  "coins": 0,
  "floral_tokens": 0,
  "speed_up_cards": 0,
  "other_rewards": ""
}
Rules:
- Use 0 for anything not shown.
- other_rewards is a short string for anything else (e.g. "5 Fertilizer").
- Do not invent data."""

    payload = {
        "contents": [
            {
                "parts": [
                    {"inline_data": {"mime_type": mime_type, "data": b64_image}},
                    {"text": prompt},
                ]
            }
        ]
    }

    data = await _post_gemini(payload)

    raw_text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
    raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
    raw_text = re.sub(r"\s*```$", "", raw_text)
    return json.loads(raw_text)


# ─────────────────────────────────────────────
# Code helpers
# ─────────────────────────────────────────────

def build_expire_utc(code_data: dict) -> datetime:
    now_est = utc_now().astimezone(EST_TZ)
    if code_data["type"] == "cdkey" and code_data.get("window_end"):
        expire_utc = parse_est_time(code_data["window_end"])
        if expire_utc:
            return expire_utc
    midnight_est = now_est.replace(hour=GIFT_CODE_EXPIRE_HOUR_EST, minute=0, second=0, microsecond=0)
    if midnight_est <= now_est:
        midnight_est += timedelta(days=1)
    return midnight_est.astimezone(timezone.utc)


def fmt_num(n: int) -> str:
    """Format large numbers with K suffix: 15000 → 15K, 500 → 500."""
    if n >= 1000 and n % 1000 == 0:
        return f"{n // 1000}K"
    if n >= 1000:
        return f"{n / 1000:.1f}K".rstrip("0").rstrip(".")
    return str(n)


def build_rewards_str(code_data: dict) -> str:
    parts = []
    if code_data.get("ingots"):
        parts.append(f"{fmt_num(code_data['ingots'])} Ingots")
    if code_data.get("coins"):
        parts.append(f"{fmt_num(code_data['coins'])} Coins")
    if code_data.get("floral_tokens"):
        parts.append(f"{fmt_num(code_data['floral_tokens'])} Florals")
    if code_data.get("speed_up_cards"):
        parts.append(f"{fmt_num(code_data['speed_up_cards'])} Speeds")
    if code_data.get("other_rewards"):
        parts.append(code_data["other_rewards"])
    return " • ".join(parts) if parts else "—"


def build_code_embed(stored_codes: list) -> discord.Embed:
    embed = discord.Embed(
        title="🌸 My Garden Tale — Active Promo Codes",
        color=0xFF69B4,
        timestamp=utc_now(),
    )
    embed.set_footer(text="Countdowns update every 60s • Times are EST (UTC-4)")

    if not stored_codes:
        embed.description = "*No active codes right now.*\n\nType `!code` to post a code!"
        return embed

    for entry in stored_codes:
        code_str  = entry["code"]
        rewards   = entry.get("rewards_str", "—")
        expire_dt = datetime.fromisoformat(entry["expire_utc"])
        countdown = format_countdown(expire_dt)

        if entry.get("type") == "cdkey":
            label = "🔑 Limited CDKEY"
            if entry.get("window_start") and entry.get("window_end"):
                label += f"  ·  {entry['window_start']}–{entry['window_end']} EST"
        else:
            label = "🎁 Gift Code  ·  expires midnight EST"

        embed.add_field(
            name=label,
            value=f"**Expires:** {countdown}\n**Rewards:** {rewards}",
            inline=False,
        )
        embed.add_field(
            name="🍎 **iPhone**",
            value=f"`{code_str}`",
            inline=False,
        )
        embed.add_field(
            name="📱 **Android**",
            value=code_str,
            inline=False,
        )
        embed.add_field(
            name="🖥️ **PC**",
            value=f"```\n{code_str}\n```",
            inline=False,
        )

    # Unique contributors in order of first appearance
    seen = set()
    contributors = []
    for entry in stored_codes:
        poster = entry.get("posted_by", "Unknown").split("#")[0]
        if poster not in seen:
            seen.add(poster)
            contributors.append(poster)

    if contributors:
        thanks = ", ".join(contributors)
        embed.add_field(
            name="\u200b",
            value=f"💐 Thanks to {thanks} for posting!",
            inline=False,
        )

    return embed


# ─────────────────────────────────────────────
# Attachment download helper
# ─────────────────────────────────────────────

async def _download_attachment(attachment: discord.Attachment) -> Optional[bytes]:
    """
    Download a Discord attachment and return its raw bytes, or None on failure.

    Discord CDN links expire after a short time (typically a few minutes).
    This function must be called as early as possible after the message arrives —
    before any other awaits that could let the link age out.

    Strategy:
      1. attachment.read()  — discord.py's method; uses the proxy URL which
         is slightly more stable than the raw CDN URL.
      2. Raw aiohttp GET on attachment.url — last resort.
    """
    # Attempt 1: discord.py built-in
    try:
        data = await attachment.read()
        if data:
            logger.info(f"attachment.read() OK: {len(data) / 1024:.1f} KB")
            return data
        logger.warning("attachment.read() returned empty bytes")
    except Exception as e:
        logger.warning(f"attachment.read() failed: {e}")

    # Attempt 2: raw GET on the CDN URL
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(attachment.url) as r:
                if r.status == 200:
                    data = await r.read()
                    if data:
                        logger.info(f"Fallback GET OK: {len(data) / 1024:.1f} KB  status={r.status}")
                        return data
                    logger.warning(f"Fallback GET returned empty body  status={r.status}")
                else:
                    logger.warning(f"Fallback GET failed  status={r.status}  url={attachment.url}")
    except Exception as e:
        logger.warning(f"Fallback GET exception: {e}")

    return None


# ─────────────────────────────────────────────
# Code Store
# ─────────────────────────────────────────────

class CodeStore:
    """Active codes live on the website (Codes page), so they survive restarts and show there too."""

    async def add_codes(self, new_codes: list[dict]):
        for c in new_codes:
            window = f"{c['window_start']}–{c['window_end']} EST" if c.get("window_start") and c.get("window_end") else None
            await api.post("code-add", {
                "trusted": True, "code": c["code"], "rewards": c.get("rewards_str"), "expiresAt": c["expire_utc"],
                "postedBy": c.get("posted_by"), "kind": c.get("type", "gift"), "window": window,
            })

    async def get_active(self) -> list[dict]:
        data = await api.get("codes")
        out = []
        for c in data.get("codes", []):
            if not c.get("expiresAt"):
                continue
            start, _, end = (c.get("window") or "").replace(" EST", "").partition("–")
            out.append({
                "type": c.get("kind") or "gift", "code": c["code"], "rewards_str": c.get("rewards") or "—",
                "expire_utc": datetime.fromisoformat(c["expiresAt"].replace("Z", "+00:00")).isoformat(),
                "posted_by": c.get("postedBy") or "Unknown", "window_start": start or None, "window_end": end or None,
            })
        return out

    async def remove_by_code(self, code_str: str) -> bool:
        status, body = await api.post("code-remove", {"admin": True, "code": code_str})
        return status == 200 and body.get("removed", 0) > 0


async def _delete_invocation(ctx: commands.Context):
    """Deletes the !command message (slash commands have none)."""
    if ctx.interaction is None:
        try:
            await ctx.message.delete()
        except Exception:
            pass


# ─────────────────────────────────────────────
# Cog
# ─────────────────────────────────────────────

class GardenTales(commands.Cog):
    """My Garden Tale promo code tracker."""

    def __init__(self, bot):
        self.bot = bot
        self.store = CodeStore()
        self._board_messages: dict[int, tuple[int, int]] = {}
        self.refresh_boards.start()

    def cog_unload(self):
        self.refresh_boards.cancel()

    @tasks.loop(seconds=60)
    async def refresh_boards(self):
        for guild_id, (channel_id, msg_id) in list(self._board_messages.items()):
            try:
                channel = self.bot.get_channel(channel_id)
                if not channel:
                    continue
                active = await self.store.get_active()
                msg = await channel.fetch_message(msg_id)
                await msg.edit(embed=build_code_embed(active))
            except discord.NotFound:
                del self._board_messages[guild_id]
            except Exception as e:
                logger.warning(f"Board refresh failed for guild {guild_id}: {e}")

    @refresh_boards.before_loop
    async def before_refresh(self):
        await self.bot.wait_until_ready()

    @commands.hybrid_command(name="code", aliases=["gardencode", "gtcode"], description="Post a gift code from a screenshot")
    @app_commands.describe(screenshot="Screenshot showing the code (or send it after the prompt)")
    async def submit_code(self, ctx: commands.Context, screenshot: Optional[discord.Attachment] = None):
        """Submit a Garden Tale promo code screenshot.
        Usage: !code            → bot prompts you to send the image
               !code <image>    → attach the image directly to the !code message
        """
        # ── Fast path: image attached directly to the !code message ──────────
        # Download immediately — CDN links expire within minutes, so we grab
        # the bytes before doing anything else (delete, prompt, confirm, etc.)
        if ctx.interaction is not None:
            await ctx.defer()
        direct = screenshot or (ctx.message.attachments[0] if ctx.interaction is None and ctx.message.attachments else None)
        if direct:
            attachment = direct
            image_bytes = await _download_attachment(attachment)
            await _delete_invocation(ctx)
            if image_bytes is None:
                await ctx.send(
                    "❌ Could not download the attached image. Please try again.",
                    delete_after=10,
                )
                return
            prompt_msg = await ctx.send("🔍 **Scanning screenshot…** This will take a moment.")

        # ── Slow path: prompt the user to send the image ──────────────────────
        else:
            await _delete_invocation(ctx)

            prompt_msg = await ctx.send(
                "📸 **Garden Tale Code Scanner**\n"
                "Send a screenshot of the stream showing the promo code(s).\n"
                "*(60 seconds — type `cancel` to abort)*"
            )

            def check(m: discord.Message):
                return (
                    m.author == ctx.author
                    and m.channel == ctx.channel
                    and (m.attachments or m.content.lower() == "cancel")
                )

            try:
                response = await self.bot.wait_for("message", check=check, timeout=60)
            except TimeoutError:
                await prompt_msg.edit(content="⏰ Timed out. Use `!code` again when ready.")
                return

            if response.content.lower() == "cancel":
                await prompt_msg.delete()
                try:
                    await response.delete()
                except Exception:
                    pass
                return

            if not response.attachments:
                await prompt_msg.edit(content="❌ No image attached. Please try again.")
                return

            attachment = response.attachments[0]

            # ── Download IMMEDIATELY before deleting the message or anything else.
            # Discord CDN links expire in minutes; every await after this point
            # is a race. Grab the bytes first, clean up second.
            image_bytes = await _download_attachment(attachment)

            try:
                await response.delete()
            except discord.Forbidden:
                pass

            if image_bytes is None:
                await prompt_msg.edit(
                    content="❌ Could not download the image — the CDN link expired before "
                            "the bot could fetch it. Please run `!code` again and upload "
                            "the screenshot immediately after the prompt appears."
                )
                return

            if not attachment.content_type or not attachment.content_type.startswith("image/"):
                await prompt_msg.edit(content="❌ That doesn't look like an image. Please try again.")
                return

            await prompt_msg.edit(content="🔍 **Scanning screenshot…** This will take a moment.")

        logger.info(f"Image ready: {len(image_bytes) / 1024:.1f} KB")

        try:
            result = await extract_code_data_from_image(image_bytes)
        except Exception as e:
            logger.error(f"Vision API error: {e}")
            await prompt_msg.edit(content=f"❌ Failed to scan image: `{e}`")
            return

        codes_found = result.get("codes", [])
        if not codes_found:
            await prompt_msg.edit(content="🤷 No promo codes detected in that screenshot.")
            return

        # ── Ask for optional rewards screenshot ───────────────────────────────
        await prompt_msg.edit(
            content="✅ Code(s) found! Do you have a **rewards screenshot**? "
                    "Send it now or type `skip`.\n*(30 seconds)*"
        )

        extra_rewards: dict = {}

        def rewards_check(m):
            return (
                m.author == ctx.author
                and m.channel == ctx.channel
                and (m.attachments or m.content.lower() == "skip")
            )

        try:
            rew_msg = await self.bot.wait_for("message", check=rewards_check, timeout=30)
            if rew_msg.content.lower() == "skip":
                try:
                    await rew_msg.delete()
                except Exception:
                    pass
            elif rew_msg.attachments:
                for att in rew_msg.attachments:
                    rew_bytes = await _download_attachment(att)
                    if rew_bytes:
                        try:
                            await prompt_msg.edit(content="🔍 Scanning rewards screenshot…")
                            rew_data = await extract_rewards_from_image(rew_bytes)
                            for key in ("ingots", "coins", "floral_tokens", "speed_up_cards"):
                                if rew_data.get(key, 0) > extra_rewards.get(key, 0):
                                    extra_rewards[key] = rew_data[key]
                            if rew_data.get("other_rewards"):
                                extra_rewards["other_rewards"] = rew_data["other_rewards"]
                        except Exception as e:
                            logger.warning(f"Rewards scan failed: {e}")
                try:
                    await rew_msg.delete()
                except Exception:
                    pass
        except TimeoutError:
            pass  # no response — treat as skip

        confirm_embed = discord.Embed(
            title="🔍 Codes Detected — Please Confirm",
            description="React ✅ to confirm and post, or ❌ to cancel.",
            color=0xFFD700,
        )

        parsed_entries = []
        for cd in codes_found:
            expire_utc = build_expire_utc(cd)
            # Merge rewards screenshot data into code data if not already present
            if extra_rewards:
                for key in ("ingots", "coins", "floral_tokens", "speed_up_cards", "other_rewards"):
                    if extra_rewards.get(key) and not cd.get(key):
                        cd[key] = extra_rewards[key]
            rewards_str = build_rewards_str(cd)
            entry = {
                "type": cd["type"],
                "code": cd["code"],
                "window_start": cd.get("window_start"),
                "window_end": cd.get("window_end"),
                "rewards_str": rewards_str,
                "expire_utc": expire_utc.isoformat(),
                "posted_by": str(ctx.author),
            }
            parsed_entries.append(entry)

            code_label = "🔑 Limited CDKEY" if cd["type"] == "cdkey" else "🎁 Gift Code"
            window_info = ""
            if cd.get("window_start") and cd.get("window_end"):
                window_info = f"\n⏰ {cd['window_start']}–{cd['window_end']} EST"

            confirm_embed.add_field(
                name=f"{code_label} — `{cd['code']}`",
                value=f"**Rewards:** {rewards_str}{window_info}\n**Expires:** {format_countdown(expire_utc)}",
                inline=False,
            )

        await prompt_msg.edit(content=None, embed=confirm_embed)
        await prompt_msg.add_reaction("✅")
        await prompt_msg.add_reaction("❌")

        def reaction_check(reaction, user):
            return (
                user == ctx.author
                and str(reaction.emoji) in ("✅", "❌")
                and reaction.message.id == prompt_msg.id
            )

        try:
            reaction, _ = await self.bot.wait_for("reaction_add", check=reaction_check, timeout=60)
        except TimeoutError:
            await prompt_msg.edit(content="⏰ Confirmation timed out.", embed=None)
            try:
                await prompt_msg.clear_reactions()
            except Exception:
                pass
            return

        try:
            await prompt_msg.clear_reactions()
        except Exception:
            pass

        if str(reaction.emoji) == "❌":
            await prompt_msg.edit(content="❌ Cancelled.", embed=None)
            return

        try:
            await self.store.add_codes(parsed_entries)
            active = await self.store.get_active()
        except SiteError as e:
            await prompt_msg.edit(content=f"❌ Couldn't save the code(s) to the website: {e}", embed=None)
            return
        board_embed = build_code_embed(active)

        existing = self._board_messages.get(ctx.guild.id)
        board_msg = None
        if existing:
            ch_id, msg_id = existing
            if ch_id == ctx.channel.id:
                try:
                    board_msg = await ctx.channel.fetch_message(msg_id)
                    await board_msg.edit(embed=board_embed)
                except discord.NotFound:
                    board_msg = None

        if not board_msg:
            board_msg = await ctx.channel.send(embed=board_embed)
            self._board_messages[ctx.guild.id] = (ctx.channel.id, board_msg.id)

        try:
            await prompt_msg.delete()
        except Exception:
            pass

        await ctx.channel.send(
            f"✅ **{len(parsed_entries)} code(s) added** by {ctx.author.mention}!",
            delete_after=5,
        )

    @commands.hybrid_command(name="codes", aliases=["activecodes", "gtcodes"], description="Show the active gift codes")
    async def show_codes(self, ctx: commands.Context):
        """Show active Garden Tale promo codes."""
        await _delete_invocation(ctx)
        active = await self.store.get_active()
        embed = build_code_embed(active)
        msg = await ctx.send(embed=embed)
        self._board_messages[ctx.guild.id] = (ctx.channel.id, msg.id)

    @commands.hybrid_command(name="removecode", aliases=["expirecode"], description="(President/VP) Remove a gift code")
    @admin_only_prefix()
    async def remove_code(self, ctx: commands.Context, *, code: str):
        """Remove a code manually. Usage: !removecode golden2 oxalis"""
        await _delete_invocation(ctx)
        removed = await self.store.remove_by_code(code.strip())
        if removed:
            await ctx.send(f"🗑️ Removed `{code}`.", delete_after=5)
            existing = self._board_messages.get(ctx.guild.id)
            if existing:
                ch_id, msg_id = existing
                try:
                    active = await self.store.get_active()
                    ch = self.bot.get_channel(ch_id)
                    msg = await ch.fetch_message(msg_id)
                    await msg.edit(embed=build_code_embed(active))
                except Exception:
                    pass
        else:
            await ctx.send(f"❓ `{code}` not found.", delete_after=5)

    @commands.hybrid_command(name="setcodechannel", description="(President/VP) Post the live code board in a channel")
    @admin_only_prefix()
    async def set_code_channel(self, ctx: commands.Context, channel: Optional[discord.TextChannel] = None):
        """Pin the code board to a channel. Usage: !setcodechannel #garden-codes"""
        target = channel or ctx.channel
        await _delete_invocation(ctx)
        active = await self.store.get_active()
        embed = build_code_embed(active)
        msg = await target.send(embed=embed)
        self._board_messages[ctx.guild.id] = (target.id, msg.id)
        await ctx.send(f"✅ Code board set to {target.mention}!", delete_after=5)


async def setup(bot):
    await bot.add_cog(GardenTales(bot))
    logger.info("GardenTales cog loaded ✅")