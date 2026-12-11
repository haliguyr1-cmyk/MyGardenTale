"""
cogs/gcomp_board.py

Posts the Garden Tale guild competition quest board (the 66-slot board tracked
in the GardenTaleQuestTracker Google Sheet) into a Discord channel, formatted
as a numbered grid similar to ClanWarBot's results posts - a bold header line,
a wide monospace table (left/center/right justified columns), and an italic
footer with the slot count and timestamp.

DATA SOURCE
-----------
Reads from the same Google Apps Script webhook already deployed for the
Android scanning tool (quest_board_script.gs). That script now has a doGet()
handler alongside its existing doPost() - same deployed URL, a GET request
returns the current Board tab as JSON. No separate Google API credentials
needed here; if you can already submit scans from the Android app, this cog
can already read from the same URL.

IMPORTANT: the URL must be the Apps Script *deployment* URL, i.e.
    https://script.google.com/macros/s/AKfyc.../exec
and that deployment has to actually contain the doGet() code - editing the
.gs file alone does not update a live /exec URL, you have to redeploy
("Manage deployments" -> pencil icon -> Version: New version -> Deploy).

SETUP (per Discord server)
---------------------------
1. /gcomp webhook <url>   - paste the same Apps Script /exec URL the Android
                            app uses (needs Manage Server permission)
2. /gcomp channel <#chan> - pick which channel the board gets posted in
3. /gcomp post            - post it immediately
4. /gcomp autorefresh <minutes> - optional: 0 disables (default), any other
                            number re-posts automatically on that cadence,
                            editing the existing messages rather than
                            spamming new ones each time
5. /gcomp layout <columns> <rows> - optional: rows defaults to 0 (auto-fit -
                            pack as many rows into one message as will fit,
                            only splitting into more messages when the text
                            genuinely can't fit in one). Pass a positive
                            number of rows instead to cap it explicitly.

Extra diagnostics:
   /gcomp status  - show the current config and what the webhook returns

ADDING THIS COG TO THE BOT
---------------------------
Add "cogs.gcomp_board" to the `cogs` list in GardenTalesBot.load_cogs()
in main.py.

SETTINGS STORAGE
-----------------
Self-contained: settings live in data/gcomp_settings.json (created
automatically), keyed by guild ID. This intentionally doesn't touch the
bot's existing database, so it drops in without needing any schema changes.
"""

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timezone

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.admin import admin_only
from utils.site_api import SiteError, api

logger = logging.getLogger("gardentales")

SETTINGS_PATH = "data/gcomp_settings.json"
DEFAULT_COLUMNS = 6
# 0 = "auto": don't cap rows per message at all, just pack as many as fit
# before the character-length wrap in _build_pages kicks in. A specific
# positive number is an explicit user-set cap from /gcomp layout.
DEFAULT_ROWS_PER_PAGE = 0
MIN_LABEL_WIDTH = 10  # below this a column stops being readable - split instead of shrinking further
MAX_LABEL_WIDTH = 60  # absolute ceiling regardless of how much room math says is available
MAX_MESSAGE_LEN = 1850  # leaves room for the header/footer text + code fences under Discord's 2000-char cap
CELL_PREFIX_WIDTH = 4  # "NN. " - two-digit slot number + ". " (board tops out at 66 slots)
CELL_SEPARATOR_WIDTH = 2  # two spaces between columns

HEADER_TEXT = "\U0001F33A **Garden Tale Guild Quest Board** \U0001F33A"


class BoardFetchError(RuntimeError):
    """Raised when the webhook can't be read or doesn't look like our board."""


# ----------------------------------------------------------------------
# Settings file helpers
# ----------------------------------------------------------------------
def _load_all_settings() -> dict:
    if not os.path.exists(SETTINGS_PATH):
        return {}
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        logger.error("gcomp_board: settings file unreadable, starting fresh")
        return {}


def _save_all_settings(data: dict) -> None:
    directory = os.path.dirname(SETTINGS_PATH)
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp_path = SETTINGS_PATH + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp_path, SETTINGS_PATH)  # atomic-ish; avoids truncated settings


def _default_guild_settings() -> dict:
    return {
        "webhook_url": None,
        "channel_id": None,
        "message_ids": [],
        "columns": DEFAULT_COLUMNS,
        "rows_per_page": DEFAULT_ROWS_PER_PAGE,
        "autorefresh_minutes": 0,
    }


# ----------------------------------------------------------------------
# Row parsing
# ----------------------------------------------------------------------
def _slot_number(slot: dict) -> int:
    """Slot number as an int, or 0 if the cell is blank/garbage.

    Apps Script returns empty cells as "" rather than omitting the key, so
    dict.get("slot", 0) is not enough on its own - one blank row on the Board
    tab used to take the whole command down with int('').
    """
    raw = slot.get("slot")
    if isinstance(raw, bool):
        return 0
    if isinstance(raw, (int, float)):
        return int(raw)
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return 0


def _usable_slots(slots) -> list:
    """Drop anything that isn't a dict with a real slot number."""
    if not isinstance(slots, list):
        return []
    return [s for s in slots if isinstance(s, dict) and _slot_number(s) > 0]


QUEST_KEYWORDS = ("Harvest", "Purchase", "Complete")

# A "code" token is internal sheet bookkeeping, not part of the quest
# description: a bare number (280, 23), a fraction (0/280, 0/5), a
# location/tracking code (a letter followed by digits: O23, O15, S23), or
# an arrow-prefixed number (\u219213). Description words never match these.
_CODE_TOKEN_RE = re.compile(r"^(\d+/\d+|\d+|[A-Za-z]\d+|\u2192\d+)$")


def _is_code_token(token: str) -> bool:
    return bool(_CODE_TOKEN_RE.match(token))


def _parse_quest_text(raw: str) -> str:
    """Reduce a raw board cell - countdown timer, quest type, amount,
    target, then a tail of internal location/tracking codes - down to just
    the quest type and its target.

    "m00s 47 Purchase 5 items from the VIP Shop O15 48 0/5 15"
        -> "Purchase 5 items from the VIP Shop"
    "30m Harvest 280 Spring Dawn Rosa Banksiae O23 0/280 23"
        -> "Harvest Spring Dawn Rosa Banksiae"
    "15m Complete 13 customer orders 0/13 13 \u219213"
        -> "Complete 13 customer orders"
    "3d 23h 46 49 23 23 47 50" (no recognizable quest keyword)
        -> "Cooldown"
    """
    tokens = raw.split()

    kw_index = None
    kw_word = None
    for i, token in enumerate(tokens):
        for kw in QUEST_KEYWORDS:
            if token.lower() == kw.lower():
                kw_index, kw_word = i, kw
                break
        if kw_index is not None:
            break

    if kw_index is None:
        return "Cooldown"

    rest = tokens[kw_index + 1 :]
    if not rest:
        return kw_word

    amount = None
    start = 0
    if re.match(r"^\d+$", rest[0]):
        amount = rest[0]
        start = 1

    desc_tokens = []
    for token in rest[start:]:
        if _is_code_token(token):
            break
        desc_tokens.append(token)
    desc = " ".join(desc_tokens).strip()

    if kw_word.lower() == "harvest":
        # the amount is a resource total (280 flowers), not part of the
        # readable target name, so it's dropped rather than shown.
        return f"Harvest {desc}".strip() if desc else "Harvest"

    # Purchase / Complete: the amount IS meaningful ("5 items", "13 orders")
    if amount:
        return f"{kw_word} {amount} {desc}".strip()
    return f"{kw_word} {desc}".strip()


def _slot_label(slot: dict) -> str:
    """Full (untruncated), human-readable label for a slot.

    Parses the raw quest-board cell (which mixes a countdown timer, an
    amount, the actual quest, and internal location/tracking codes) down to
    just the quest type + target - e.g. "Harvest Pink Astilbe" or "Purchase
    5 items from the VIP Shop". Rows with no recognizable quest keyword
    (just a timer and tracking codes) read as "Cooldown".
    """
    flower = str(slot.get("flower") or "").strip()
    slot_type = str(slot.get("type") or "").strip()
    if slot_type.lower() == "cooldown" and not flower:
        return "Cooldown"
    if not flower:
        return "(empty)"
    return _parse_quest_text(flower)


def _max_width_for_page(row_count: int, columns: int) -> int:
    """The widest a label column can be while keeping one page's worth of
    rows inside a single Discord message."""
    if row_count <= 0:
        return MAX_LABEL_WIDTH
    fence_overhead = 8  # "```\n" + "\n```"
    newline_overhead = max(0, row_count - 1)
    budget = MAX_MESSAGE_LEN - fence_overhead - newline_overhead
    per_row_budget = budget / row_count
    per_row_budget -= CELL_SEPARATOR_WIDTH * (columns - 1)
    cell_width = per_row_budget / columns
    return int(cell_width) - CELL_PREFIX_WIDTH


def _label_width(slots: list, columns: int, target_rows: int) -> int:
    """Pick one column width for the whole board.

    Sized to the longest label present, but capped at whatever width still
    lets ONE PAGE (target_rows rows) fit in a single Discord message - not
    the whole board. Pass the board's full row count here to force
    everything into one message; pass an explicit, smaller row cap to trade
    "one message" for "wider, more readable columns" instead. Never pushed
    below MIN_LABEL_WIDTH, since a page that's technically compact but
    unreadable isn't better than a wider one that splits.
    """
    if not slots:
        return MIN_LABEL_WIDTH
    longest = max(len(_slot_label(s)) for s in slots)
    fit_cap = _max_width_for_page(target_rows, columns)
    cap = max(MIN_LABEL_WIDTH, min(fit_cap, MAX_LABEL_WIDTH))
    return max(MIN_LABEL_WIDTH, min(longest, cap))


def _format_cell(slot: dict, label_width: int) -> str:
    num = _slot_number(slot)
    label = _slot_label(slot)
    if len(label) > label_width:
        label = label[: label_width - 1] + "\u2026"
    return f"{num:>2}. {label:<{label_width}}"


def _justify(cell: str, width: int, position: int, total: int) -> str:
    """Left-justify the first column, right-justify the last, center
    anything in between - spreads the row across the full table width
    instead of leaving it ragged on one side."""
    if total == 1 or position == 0:
        return cell.ljust(width)
    if position == total - 1:
        return cell.rjust(width)
    return cell.center(width)


def _build_pages(slots: list, columns: int, rows_per_page: int) -> list:
    """Returns a list of code-block-ready table strings (no header/footer),
    one per Discord message."""
    columns = max(1, int(columns))
    rows_per_page = int(rows_per_page)

    slots_sorted = sorted(_usable_slots(slots), key=_slot_number)
    if not slots_sorted:
        return ["```\n(no slots found)\n```"]

    total_rows = -(-len(slots_sorted) // columns)  # ceiling division
    # rows_per_page <= 0 means "auto": no artificial cap on rows per message,
    # so width is sized to fit the WHOLE board in one message, and the ONLY
    # thing that can still force a split is _wrap_lines hitting the actual
    # character limit. A positive value is an explicit user cap from
    # /gcomp layout - honored even if more would technically fit - and lets
    # each page use a wider column, since only that page's rows need to fit.
    target_rows = min(rows_per_page, total_rows) if rows_per_page > 0 else total_rows
    label_width = _label_width(slots_sorted, columns, target_rows)
    cell_width = label_width + CELL_PREFIX_WIDTH

    per_page = columns * rows_per_page if rows_per_page > 0 else len(slots_sorted)
    pages = []

    for page_start in range(0, len(slots_sorted), per_page):
        page_slots = slots_sorted[page_start : page_start + per_page]
        lines = []
        for row_start in range(0, len(page_slots), columns):
            row = page_slots[row_start : row_start + columns]
            cells = [
                _justify(_format_cell(s, label_width), cell_width, i, len(row))
                for i, s in enumerate(row)
            ]
            lines.append("  ".join(cells).rstrip())
        pages.extend(_wrap_lines(lines))

    return pages


def _wrap_lines(lines: list) -> list:
    """Split a block of lines across as many code blocks as Discord needs."""
    pages, current, length = [], [], 0
    for line in lines:
        # +1 for the newline that will join it
        if current and length + len(line) + 1 > MAX_MESSAGE_LEN:
            pages.append("```\n" + "\n".join(current) + "\n```")
            current, length = [], 0
        current.append(line)
        length += len(line) + 1
    if current:
        pages.append("```\n" + "\n".join(current) + "\n```")
    return pages


def _compose_messages(tables: list, slot_count: int, timestamp: str) -> list:
    """Wrap the raw table code-blocks with a bold header (on the first
    message) and an italic footer (on the last)."""
    footer = f"_{slot_count} slot(s) \u2022 updated {timestamp}_"
    if not tables:
        tables = ["```\n(no slots found)\n```"]

    messages = []
    for i, table in enumerate(tables):
        parts = []
        if i == 0:
            parts.append(HEADER_TEXT)
        parts.append(table)
        if i == len(tables) - 1:
            parts.append(footer)
        messages.append("\n".join(parts))
    return messages


class GCompBoard(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._settings = _load_all_settings()
        self._session: aiohttp.ClientSession | None = None
        self._lock = asyncio.Lock()  # one post/edit pass at a time
        self.autorefresh_loop.start()

    async def cog_unload(self):
        self.autorefresh_loop.cancel()
        if self._session and not self._session.closed:
            await self._session.close()

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=30)
            )
        return self._session

    # ------------------------------------------------------------------
    # Settings helpers
    # ------------------------------------------------------------------
    def _get_settings(self, guild_id: int) -> dict:
        key = str(guild_id)
        if key not in self._settings:
            self._settings[key] = _default_guild_settings()
        else:
            # fill in any keys added by later versions of the cog
            for k, v in _default_guild_settings().items():
                self._settings[key].setdefault(k, v)
        return self._settings[key]

    def _save(self):
        try:
            _save_all_settings(self._settings)
        except OSError as e:
            logger.error(f"gcomp_board: couldn't write settings: {e}")

    # ------------------------------------------------------------------
    # Fetch
    # ------------------------------------------------------------------
    async def _fetch_slots(self, webhook_url: str) -> list:
        session = await self._get_session()
        try:
            async with session.get(webhook_url) as resp:
                text = await resp.text()
                status = resp.status
        except asyncio.TimeoutError:
            raise BoardFetchError("The webhook took longer than 30s to respond.")
        except aiohttp.ClientError as e:
            raise BoardFetchError(f"Couldn't reach the webhook: {e}")

        if status != 200:
            raise BoardFetchError(f"Webhook returned HTTP {status}: {text[:200]}")

        stripped = text.lstrip()
        if stripped[:1] in ("<",):
            raise BoardFetchError(
                "That URL returned an HTML page, not JSON. Make sure the Apps Script "
                "deployment actually contains the doGet() handler (redeploy with "
                "'New version' after editing the .gs file - saving alone doesn't "
                "update the live /exec URL), and that it's set to "
                "'Execute as: Me' + 'Who has access: Anyone'."
            )

        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            raise BoardFetchError(
                f"Webhook didn't return JSON. Raw response: {text[:200]}"
            )

        if not isinstance(data, dict):
            raise BoardFetchError("Webhook returned JSON, but not the expected object.")
        if data.get("status") != "ok":
            raise BoardFetchError(f"Sheet script error: {data.get('message', 'unknown')}")

        return data.get("slots", []) or []

    # ------------------------------------------------------------------
    # Post / update
    # ------------------------------------------------------------------
    async def _post_or_update(self, guild: discord.Guild) -> str:
        settings = self._get_settings(guild.id)

        if not settings["webhook_url"]:
            return "No webhook URL configured yet - run `/gcomp webhook <url>` first."
        if not settings["channel_id"]:
            return "No channel configured yet - run `/gcomp channel <#channel>` first."

        channel = guild.get_channel(settings["channel_id"])
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(settings["channel_id"])
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                channel = None
        if not isinstance(channel, discord.TextChannel):
            return (
                f"Configured channel (ID {settings['channel_id']}) isn't reachable - "
                "was it deleted, or did I lose access? Re-run `/gcomp channel`."
            )

        try:
            slots = await self._fetch_slots(settings["webhook_url"])
        except BoardFetchError as e:
            logger.warning(f"gcomp_board: fetch failed for guild {guild.id}: {e}")
            return f"Couldn't fetch the board: {e}"
        except Exception as e:  # anything unexpected still shouldn't nuke the command
            logger.error(
                f"gcomp_board: unexpected fetch error for guild {guild.id}: {e}",
                exc_info=True,
            )
            return f"Couldn't fetch the board: {e}"

        raw_count = len(slots) if isinstance(slots, list) else 0
        good = _usable_slots(slots)
        skipped = raw_count - len(good)

        tables = _build_pages(slots, settings["columns"], settings["rows_per_page"])
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        pages = _compose_messages(tables, len(good), now_str)

        old_ids = list(settings.get("message_ids", []))
        new_ids = []

        try:
            for i, page_content in enumerate(pages):
                if i < len(old_ids):
                    try:
                        msg = await channel.fetch_message(old_ids[i])
                        await msg.edit(content=page_content)
                        new_ids.append(msg.id)
                        continue
                    except (discord.NotFound, discord.HTTPException):
                        pass  # fall through and send a fresh message instead
                msg = await channel.send(page_content)
                new_ids.append(msg.id)
        except discord.Forbidden:
            return (
                f"I don't have permission to send/edit messages in {channel.mention} - "
                "check my role's permissions there."
            )
        except discord.HTTPException as e:
            # keep whatever we managed to post so the next run can reuse it
            settings["message_ids"] = new_ids
            self._save()
            return f"Discord rejected the message: {e}"

        # Clean up leftover messages if the board shrank (fewer pages than before)
        for stale_id in old_ids[len(pages):]:
            try:
                old_msg = await channel.fetch_message(stale_id)
                await old_msg.delete()
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass

        settings["message_ids"] = new_ids
        self._save()

        note = f" ({skipped} blank row(s) skipped)" if skipped else ""
        return (
            f"Board updated in {channel.mention} - {len(good)} slot(s){note} "
            f"across {len(pages)} message(s), as of {now_str}."
        )

    # ------------------------------------------------------------------
    # Slash commands
    # ------------------------------------------------------------------
    gcomp = app_commands.Group(
        name="gcomp", description="Guild competition quest board display"
    )

    @gcomp.command(
        name="webhook",
        description="Set the Google Apps Script webhook URL to read the board from",
    )
    @admin_only()
    async def set_webhook(self, interaction: discord.Interaction, url: str):
        url = url.strip()
        if not url.startswith("http"):
            await interaction.response.send_message(
                "That doesn't look like a URL.", ephemeral=True
            )
            return

        settings = self._get_settings(interaction.guild_id)
        settings["webhook_url"] = url
        self._save()
        # The website's G-Comp page reads the same board.
        try:
            await api.post("gcomp-webhook", {"url": url})
        except SiteError as e:
            logger.warning(f"gcomp_board: couldn't send the webhook to the website: {e}")

        warning = ""
        if not url.endswith("/exec"):
            warning = (
                "\n\nHeads up: Apps Script deployment URLs normally end in `/exec`. "
                "If you pasted a Sheets or Drive link, `/gcomp post` will fail with "
                "an HTML response instead of JSON."
            )
        await interaction.response.send_message(
            "Webhook URL saved." + warning, ephemeral=True
        )

    @gcomp.command(
        name="channel", description="Set which channel the quest board gets posted in"
    )
    @admin_only()
    async def set_channel(
        self, interaction: discord.Interaction, channel: discord.TextChannel
    ):
        settings = self._get_settings(interaction.guild_id)
        settings["channel_id"] = channel.id
        settings["message_ids"] = []  # posting fresh in the new channel
        self._save()
        await interaction.response.send_message(
            f"Quest board will post in {channel.mention}.", ephemeral=True
        )

    @gcomp.command(
        name="post", description="Fetch the latest quest board and post/update it now"
    )
    async def post_now(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            async with self._lock:
                result = await self._post_or_update(interaction.guild)
        except Exception as e:
            logger.error(
                f"gcomp_board: post command crashed for guild {interaction.guild_id}: {e}",
                exc_info=True,
            )
            result = f"Something went wrong posting the board: {e}"
        await interaction.followup.send(result, ephemeral=True)

    @gcomp.command(
        name="status", description="Show the current config and test the webhook"
    )
    @admin_only()
    async def status(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        settings = self._get_settings(interaction.guild_id)

        url = settings["webhook_url"]
        channel_id = settings["channel_id"]
        lines = [
            f"**Webhook:** {'set' if url else '*not set*'}"
            + (f" (`...{url[-24:]}`)" if url else ""),
            f"**Channel:** {f'<#{channel_id}>' if channel_id else '*not set*'}",
            f"**Layout:** {settings['columns']} col x "
            + (
                "auto-fit rows"
                if settings["rows_per_page"] <= 0
                else f"{settings['rows_per_page']} rows"
            ),
            f"**Auto-refresh:** "
            + (
                "disabled"
                if settings["autorefresh_minutes"] <= 0
                else f"every {settings['autorefresh_minutes']} min"
            ),
            f"**Tracked messages:** {len(settings.get('message_ids', []))}",
        ]

        if url:
            try:
                slots = await self._fetch_slots(url)
                good = _usable_slots(slots)
                lines.append(
                    f"**Webhook test:** OK - {len(good)} usable slot(s), "
                    f"{len(slots) - len(good)} blank/invalid row(s)."
                )
            except Exception as e:
                lines.append(f"**Webhook test:** FAILED - {e}")

        await interaction.followup.send("\n".join(lines), ephemeral=True)

    @gcomp.command(
        name="autorefresh",
        description="Auto-refresh the board every N minutes (0 to disable)",
    )
    @admin_only()
    async def set_autorefresh(self, interaction: discord.Interaction, minutes: int):
        if minutes < 0:
            await interaction.response.send_message(
                "Minutes can't be negative.", ephemeral=True
            )
            return
        settings = self._get_settings(interaction.guild_id)
        settings["autorefresh_minutes"] = minutes
        self._save()
        msg = (
            "Auto-refresh disabled."
            if minutes == 0
            else f"Auto-refresh set to every {minutes} minute(s)."
        )
        await interaction.response.send_message(msg, ephemeral=True)

    @gcomp.command(
        name="layout",
        description="Change the column count / row cap (rows: 0 = auto-fit, default)",
    )
    @admin_only()
    async def set_layout(
        self, interaction: discord.Interaction, columns: int, rows_per_message: int
    ):
        if columns < 1 or rows_per_message < 0:
            await interaction.response.send_message(
                "Columns must be at least 1; rows can be 0 (auto-fit) or higher.",
                ephemeral=True,
            )
            return
        if columns > 6 or rows_per_message > 40:
            await interaction.response.send_message(
                "That's wider/taller than Discord will render cleanly - "
                "keep columns at 6 or fewer and rows at 40 or fewer (or 0 for auto).",
                ephemeral=True,
            )
            return
        settings = self._get_settings(interaction.guild_id)
        settings["columns"] = columns
        settings["rows_per_page"] = rows_per_message
        self._save()
        layout_desc = "auto-fit" if rows_per_message == 0 else f"{rows_per_message} row(s) per message"
        await interaction.response.send_message(
            f"Layout set to {columns} column(s), {layout_desc}.",
            ephemeral=True,
        )

    # ------------------------------------------------------------------
    # Auto-refresh background loop
    # ------------------------------------------------------------------
    @tasks.loop(minutes=1)
    async def autorefresh_loop(self):
        now = datetime.now(timezone.utc)
        for guild_id_str, settings in list(self._settings.items()):
            try:
                minutes = int(settings.get("autorefresh_minutes", 0) or 0)
            except (TypeError, ValueError):
                continue
            if minutes <= 0:
                continue

            last_run = settings.get("_last_autorefresh")
            if last_run:
                try:
                    elapsed = (
                        now - datetime.fromisoformat(last_run)
                    ).total_seconds() / 60.0
                    if elapsed < minutes:
                        continue
                except ValueError:
                    pass  # unparseable timestamp - just run it

            try:
                guild = self.bot.get_guild(int(guild_id_str))
            except ValueError:
                continue
            if guild is None:
                continue

            settings["_last_autorefresh"] = now.isoformat()
            self._save()
            try:
                async with self._lock:
                    result = await self._post_or_update(guild)
                if result.startswith("Couldn't") or result.startswith("I don't"):
                    logger.warning(
                        f"gcomp_board: autorefresh for guild {guild_id_str}: {result}"
                    )
            except Exception as e:
                logger.error(
                    f"gcomp_board: autorefresh failed for guild {guild_id_str}: {e}",
                    exc_info=True,
                )

    @autorefresh_loop.before_loop
    async def before_autorefresh_loop(self):
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_ready(self):
        """Hand an already-configured webhook to the website once, so its G-Comp page works too."""
        if getattr(self, "_sent_to_site", False):
            return
        self._sent_to_site = True
        for settings in self._settings.values():
            url = settings.get("webhook_url")
            if url:
                try:
                    await api.post("gcomp-webhook", {"url": url})
                except SiteError as e:
                    logger.warning(f"gcomp_board: couldn't send the webhook to the website: {e}")
                break


async def setup(bot: commands.Bot):
    await bot.add_cog(GCompBoard(bot))