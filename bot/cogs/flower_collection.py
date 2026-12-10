# cogs/flower_collection.py
"""
Scan your in-game Flower Gallery screenshots and sync them against the
My Garden Tale flower sheet (utils/flower_sheet_parser.py + the
garden_flowers table, populated by cogs/flower_search.py).

  /flower_update_myflowers  - starts a collector: send your gallery
                               screenshots as regular messages (Discord
                               allows up to 10 attachments per message, and
                               you can send as many messages as you like, up
                               to MAX_SCREENSHOTS_TOTAL overall). Type `done`
                               when finished, or it auto-finishes after a
                               couple minutes of inactivity.

                               Each screenshot is read with Gemini Vision
                               (up to 9 cards each) and matched against the
                               flower sheet:
                                 ✅ already in your collection
                                 🆕 matched but not saved yet
                                 ❓ no match found in the sheet at all
                               Results are paginated (one screenshot per
                               page) with Prev/Next buttons, plus buttons to
                               save the 🆕 ones and/or file the ❓ ones as a
                               missing-flower report for an admin.

  /flower_my_collection      - list everything you've saved.
  /flower_compare_myflowers  - match your Discord name against the sheet's
                               owner_name column (confirming or asking you
                               to pick between close candidates) and diff
                               what the sheet says you own against what
                               you've saved with /flower_update_myflowers.
  /flower_missing_report     - (admin) view pending missing-flower reports.
  /flower_missing_clear      - (admin) clear the missing-flower report queue.

Requires cogs.flower_search to be loaded first so the garden_flowers table
exists — add "cogs.flower_collection" *after* "cogs.flower_search" in
main.py's cog list. Drop utils/flower_vision.py in alongside your other
utils/ modules.
"""
import asyncio
import difflib
import logging
import re
import unicodedata
from collections import Counter
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from utils.flower_vision import (
    extract_flower_names, extract_flower_name_alternates,
    FlowerVisionError, MAX_CARDS_PER_SCREENSHOT,
)
from utils.flower_sheet_parser import tokenize, canonical_key
from utils.google_sheets_writer import add_owner_to_flower

logger = logging.getLogger("gardentales.flower_collection")

# How close a fuzzy match needs to be (0-1) before we accept it as a match
# rather than reporting it as "not found in the sheet". Vision reads are
# usually near-exact, so this only needs to absorb small things like
# "Blue-leaf Sago Palm" vs the sheet's "Blue Leaf Sago Palm".
FUZZY_MATCH_CUTOFF = 0.80
# Sentinel score for matches found via the token-subset fallback (OCR only
# read part of a two-line banner). Deliberately below FUZZY_MATCH_CUTOFF so
# it's easy to tell "confident" matches apart from "probably right, but
# verify" ones wherever .score is inspected.
PARTIAL_MATCH_SCORE = 0.65
# Sentinel score for matches recovered via the secondary re-OCR pass (only
# attempted after the primary reading failed to match anything at all).
SECONDARY_OCR_SCORE = 0.55

# Matching a Discord display name against the sheet's owner_name column
# (for /flower_compare_myflowers). Above AUTO cutoff we just go with it;
# below that but above SUGGEST cutoff we show candidates and ask the user
# to confirm rather than guessing.
NAME_MATCH_AUTO_CUTOFF = 0.92
NAME_MATCH_SUGGEST_CUTOFF = 0.55

# Discord allows up to 10 attachments per message; people can send several
# messages back to back during the collection window, so this is the overall
# cap across the whole session, not a per-message cap.
MAX_SCREENSHOTS_TOTAL = 50

# How long to wait for the *next* batch of screenshots before auto-finishing.
COLLECTION_IDLE_TIMEOUT = 120  # seconds

# How many screenshots to scan concurrently (keeps us polite to the Gemini API).
SCAN_CONCURRENCY = 4

CREATE_TABLES_SQL = [
    """
    CREATE TABLE IF NOT EXISTS garden_user_collection (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        discord_id BIGINT NOT NULL,
        flower_id INTEGER NOT NULL REFERENCES garden_flowers(id) ON DELETE CASCADE,
        added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(discord_id, flower_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_garden_user_collection_user ON garden_user_collection(discord_id)",
    """
    CREATE TABLE IF NOT EXISTS garden_user_settings (
        discord_id BIGINT PRIMARY KEY,
        owner_name TEXT NOT NULL,
        server_number INTEGER NOT NULL,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS garden_missing_flower_reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        raw_name TEXT NOT NULL,
        reported_by BIGINT NOT NULL,
        reported_by_name TEXT NOT NULL,
        guild_id BIGINT,
        reported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
]


def display_name(flower_name: str) -> str:
    """Show 'Moon, Peach' as 'Peach Moon' for output — matching itself is
    order-independent, but results should read the way the game shows it."""
    if "," in flower_name:
        parts = [p.strip() for p in flower_name.split(",", 1)]
        if len(parts) == 2 and parts[0] and parts[1]:
            return f"{parts[1]} {parts[0]}"
    return flower_name


_LEADING_SERVER_PREFIX_RE = re.compile(r"^s\d+[.\s]+", re.IGNORECASE)


def normalize_username(name: str) -> str:
    """Lowercase, strip everything but letters/digits, for comparing a Discord
    display name against a sheet owner_name regardless of spacing/punctuation
    (e.g. "Curb Stomp X" vs "CurbStompX" vs "curb-stompx" all match).

    Two extra things handled here, both discovered from real mismatches:
      - Some players prefix their OWN Discord nickname with "S<server>."
        mimicking the sheet's own convention (e.g. nickname "S4.FooBar").
        That self-added prefix has to be stripped before comparing, or it
        never matches the sheet's plain "FooBar" owner entry.
      - Accented/stylized Unicode (ü, È, é...) was previously just dropped
        by the ASCII-only regex below, silently mangling names instead of
        matching them. NFKD-decomposing first transliterates these to their
        plain-ASCII base letter (ü -> u, È -> E) instead of vanishing.
        This doesn't cover every "fancy font" Unicode trick (e.g. fullwidth
        or mathematical-alphanumeric styling) — just standard accents.
    """
    name = _LEADING_SERVER_PREFIX_RE.sub("", name)
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]", "", name.lower())


def match_owner_name(display_name_: str, owner_names: list[str]) -> tuple[Optional[str], list[tuple[str, float]]]:
    """
    Matches a Discord display name against the distinct owner_name values
    pulled from garden_flower_owners (already stripped of the "S<server>."
    prefix by flower_sheet_parser — that prefix is stored separately as
    server_number).

    Returns (confident_match_or_None, candidates). If a confident match is
    found, candidates is []. Otherwise candidates holds up to 3 (name, score)
    pairs above NAME_MATCH_SUGGEST_CUTOFF, best first, for the caller to ask
    the user to confirm — or [] if nothing was even close.
    """
    norm_target = normalize_username(display_name_)
    if not norm_target:
        return None, []

    exact = [n for n in owner_names if normalize_username(n) == norm_target]
    if len(exact) == 1:
        return exact[0], []
    if len(exact) > 1:
        # Two different rows normalized to the same thing (rare) — let the
        # user pick rather than silently choosing one.
        return None, [(n, 1.0) for n in exact[:3]]

    scored = [
        (n, difflib.SequenceMatcher(None, norm_target, normalize_username(n)).ratio())
        for n in owner_names
    ]
    scored = [s for s in scored if s[1] >= NAME_MATCH_SUGGEST_CUTOFF]
    scored.sort(key=lambda s: -s[1])
    top = scored[:3]

    if top and top[0][1] >= NAME_MATCH_AUTO_CUTOFF and (len(top) == 1 or top[0][1] - top[1][1] > 0.08):
        return top[0][0], []

    return None, top


def build_sheet_index(sheet_rows: list[tuple]) -> dict[str, tuple]:
    """
    sheet_rows: list of (id, flower_name, point_value, normalized_name)
    Maps each flower's canonical (word-order-independent) key -> its row,
    built once per scan so we're not retokenizing per card.
    """
    index: dict[str, tuple] = {}
    for row in sheet_rows:
        index.setdefault(canonical_key(row[1]), row)
    return index


class MatchResult:
    __slots__ = ("raw_name", "flower_id", "flower_name", "points", "score", "status")

    def __init__(self, raw_name: Optional[str]):
        self.raw_name = raw_name
        self.flower_id: Optional[int] = None
        self.flower_name: Optional[str] = None
        self.points: Optional[int] = None
        self.score: float = 0.0
        # 'already_owned' | 'new_match' | 'recognized_untracked' | 'unmatched' | 'unreadable'
        # 'recognized_untracked' = matched a GREENS placeholder entry: a
        # known species name with no point value and no owner tracking yet.
        self.status = "unreadable" if not raw_name else "unmatched"


def match_against_sheet(raw_name: str, sheet_index: dict[str, tuple]) -> tuple[Optional[tuple], float]:
    """
    sheet_index: output of build_sheet_index() — canonical key -> row.
    Returns (best_row_or_None, score). Exact match on the word set (any
    order) wins outright; otherwise falls back to fuzzy matching on the
    canonical keys to absorb small vision-read typos.
    """
    key = canonical_key(raw_name)

    if key in sheet_index:
        return sheet_index[key], 1.0

    candidates = list(sheet_index.keys())
    close = difflib.get_close_matches(key, candidates, n=1, cutoff=FUZZY_MATCH_CUTOFF)
    if close:
        matched_variant = close[0]
        score = difflib.SequenceMatcher(None, key, matched_variant).ratio()
        return sheet_index[matched_variant], score

    # Fallback for OCR under-reads: names on the card wrap across two lines
    # (e.g. "Silver White" / "Spirea"), and OCR occasionally only picks up
    # one line. If every word we DID read shows up in exactly one sheet
    # entry's name, that's almost certainly a truncated read of that entry
    # — but only when it's unambiguous. If more than one entry qualifies
    # (e.g. "Dusky Purple" fits both Bauhinia and Magnolia varieties), we
    # genuinely can't tell which without the missing word, so this is left
    # unmatched rather than guessed.
    def unambiguous_subset(tokens: set) -> Optional[tuple]:
        if not tokens:
            return None
        matches = [
            row for variant_key, row in sheet_index.items()
            if tokens.issubset(set(variant_key.split()))
        ]
        return matches[0] if len(matches) == 1 else None

    # Drop single/double-character tokens first — these are almost always
    # OCR noise (e.g. a stray punctuation mark like "!" splitting a garbled
    # word into fragments such as "s" + "sdouoraw"), never a real word in a
    # flower name here. Use tokenize() here (reading order), NOT the
    # canonical_key above (alphabetically sorted) — "drop the first/last
    # word" below only makes sense against the order it was actually read.
    ocr_tokens_list = [t for t in tokenize(raw_name) if len(t) > 2]
    ocr_tokens = set(ocr_tokens_list)
    row = unambiguous_subset(ocr_tokens)
    if row:
        return row, PARTIAL_MATCH_SCORE

    # Fallback for OCR garbling (not just dropping) part of a two-line name
    # — e.g. reading "Cinnabar snyuewso" instead of "Cinnabar Osmanthus".
    # A nonsense trailing/leading token blocks the subset check above even
    # though the rest of the read is fine, so retry once with the first
    # word dropped and once with the last word dropped. Still only accepted
    # if exactly one sheet entry fits — same safety rule as above.
    if len(ocr_tokens_list) >= 2:
        row = unambiguous_subset(set(ocr_tokens_list[:-1])) or unambiguous_subset(set(ocr_tokens_list[1:]))
        if row:
            return row, PARTIAL_MATCH_SCORE

    return None, 0.0


# ─────────────────────────────────────────────
# Paginated results view
# ─────────────────────────────────────────────

class ScanResultsView(discord.ui.View):
    """
    Prev/Next paging through one screenshot's results per page, plus
    persistent buttons to save new matches / file a missing-flower report.
    The summary embed is always shown alongside whichever page is active.
    """

    def __init__(self, cog: "FlowerCollection", author_id: int, guild_id: Optional[int],
                 summary_embed: discord.Embed, page_embeds: list[discord.Embed],
                 new_matches: list[MatchResult], unmatched: list[MatchResult],
                 owner_name: str, server_number: int):
        super().__init__(timeout=300)
        self.cog = cog
        self.author_id = author_id
        self.guild_id = guild_id
        self.summary_embed = summary_embed
        self.page_embeds = page_embeds
        self.page_index = 0
        self.new_matches = new_matches
        self.unmatched = unmatched
        self.owner_name = owner_name
        self.server_number = server_number
        # Set by the caller right after the message carrying this view is
        # sent/edited, so on_timeout has something to disable the buttons on.
        self.message: Optional[discord.Message] = None

        if len(page_embeds) <= 1:
            self.remove_item(self.prev_button)
            self.remove_item(self.next_button)
        else:
            self._sync_nav_buttons()

        if not new_matches:
            self.save_button.disabled = True
        if not unmatched:
            self.report_button.disabled = True

    def _sync_nav_buttons(self):
        self.prev_button.disabled = self.page_index == 0
        self.next_button.disabled = self.page_index >= len(self.page_embeds) - 1
        self.next_button.label = f"Next ▶ ({self.page_index + 1}/{len(self.page_embeds)})"

    def _current_embeds(self) -> list[discord.Embed]:
        return [self.summary_embed, self.page_embeds[self.page_index]]

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "This isn't your scan result to confirm.", ephemeral=True
            )
            return False
        return True

    async def on_timeout(self):
        """Without this, the view stops listening after `timeout` seconds but
        the buttons stay visible and look clickable — clicking one then gets
        the generic 'app didn't respond' error instead of a clear message,
        and any pending 'Add new flowers' click silently does nothing."""
        for item in self.children:
            item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass

    @discord.ui.button(label="◀ Prev", style=discord.ButtonStyle.secondary, row=0)
    async def prev_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page_index = max(0, self.page_index - 1)
        self._sync_nav_buttons()
        await interaction.response.edit_message(embeds=self._current_embeds(), view=self)

    @discord.ui.button(label="Next ▶", style=discord.ButtonStyle.secondary, row=0)
    async def next_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page_index = min(len(self.page_embeds) - 1, self.page_index + 1)
        self._sync_nav_buttons()
        await interaction.response.edit_message(embeds=self._current_embeds(), view=self)

    @discord.ui.button(label="✅ Add new flowers to my collection", style=discord.ButtonStyle.success, row=1)
    async def save_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        button.disabled = True
        await interaction.response.edit_message(view=self)

        lines = "\n".join(
            f"• **{m.flower_name}** ({m.points if m.points is not None else '?'} pts) "
            f"→ will add `S{self.server_number}.{self.owner_name}`"
            for m in self.new_matches
        )
        review_embed = discord.Embed(
            title="📝 Review before writing to the sheet",
            description=(
                f"This will edit the **live Google Sheet** — adding you as an owner for "
                f"**{len(self.new_matches)}** flower(s):\n\n{lines}"
            ),
            color=0xf39c12,
        )
        review_view = ReviewWriteView(self.cog, self.author_id, self.new_matches, self.owner_name, self.server_number)
        review_msg = await interaction.followup.send(embed=review_embed, view=review_view, ephemeral=True, wait=True)
        review_view.message = review_msg

    @discord.ui.button(label="📋 Report missing flowers to admins", style=discord.ButtonStyle.secondary, row=1)
    async def report_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        button.disabled = True
        await interaction.response.edit_message(view=self)

        for m in self.unmatched:
            if not m.raw_name:
                continue
            await self.cog.db.execute(
                """
                INSERT INTO garden_missing_flower_reports
                    (raw_name, reported_by, reported_by_name, guild_id)
                VALUES (?, ?, ?, ?)
                """,
                m.raw_name, self.author_id, str(interaction.user), self.guild_id,
            )

        names = "\n".join(f"• {m.raw_name}" for m in self.unmatched if m.raw_name)
        # Discord messages cap at 2000 chars — trim defensively for huge batches.
        if len(names) > 1800:
            names = names[:1800] + f"\n…and {len(self.unmatched)} total"
        await interaction.followup.send(
            "📋 Filed these for admins to review (see `/flower_missing_report`):\n" + names,
            ephemeral=True,
        )


# ─────────────────────────────────────────────
# Review-and-confirm before writing to the live sheet
# ─────────────────────────────────────────────

class ReviewWriteView(discord.ui.View):
    """Only fires real writes to the Google Sheet after an explicit confirm
    click — nothing gets written to the sheet from anywhere else."""

    def __init__(self, cog: "FlowerCollection", author_id: int,
                 new_matches: list["MatchResult"], owner_name: str, server_number: int):
        super().__init__(timeout=180)
        self.cog = cog
        self.author_id = author_id
        self.new_matches = new_matches
        self.owner_name = owner_name
        self.server_number = server_number
        self.message: Optional[discord.Message] = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("This isn't your review to confirm.", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass

    @discord.ui.button(label="✅ Confirm — write to sheet", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(view=self)

        succeeded, failed = [], []
        for m in self.new_matches:
            ok, msg = await add_owner_to_flower(m.flower_name, self.server_number, self.owner_name)
            (succeeded if ok else failed).append((m.flower_name, msg))

        # Refresh the local cache so the next scan immediately reflects these writes.
        flower_search_cog = self.cog.bot.get_cog("FlowerSearch")
        if flower_search_cog is not None:
            try:
                await flower_search_cog.sync_now()
            except Exception as e:
                logger.warning(f"Post-write cache resync failed: {e}")

        lines = [f"✅ **{len(succeeded)}** written to the sheet."]
        if succeeded:
            lines.append("\n".join(f"  • {name}" for name, _ in succeeded[:15]))
        if failed:
            lines.append(f"\n❌ **{len(failed)}** failed:")
            lines.append("\n".join(f"  • {name} — {msg}" for name, msg in failed[:10]))

        await interaction.followup.send("\n".join(lines), ephemeral=True)

    @discord.ui.button(label="❌ Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(view=self)
        await interaction.followup.send("Cancelled — nothing was written.", ephemeral=True)


# ─────────────────────────────────────────────
# Owner-name confirmation (for /flower_compare_myflowers)
# ─────────────────────────────────────────────

class OwnerNameConfirmView(discord.ui.View):
    """
    Shown when a Discord display name doesn't confidently match exactly one
    owner_name in the sheet. Presents up to 3 close candidates as buttons,
    plus a "none of these" fallback, and only the person who ran the
    command (author_id) can respond.
    """

    def __init__(self, cog: "FlowerCollection", author_id: int, target_member: discord.abc.User,
                 display_name_: str, candidates: list[tuple[str, float]]):
        super().__init__(timeout=120)
        self.cog = cog
        self.author_id = author_id
        self.target_member = target_member
        self.display_name_ = display_name_
        self.message: Optional[discord.Message] = None

        for name, score in candidates:
            self.add_item(OwnerNameButton(name, score))
        self.add_item(NotMeButton())

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "This isn't your name match to confirm.", ephemeral=True
            )
            return False
        return True

    async def _disable_all(self, interaction: discord.Interaction):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(view=self)

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass


class OwnerNameButton(discord.ui.Button):
    def __init__(self, owner_name: str, score: float):
        super().__init__(label=f"{owner_name} ({score:.0%})", style=discord.ButtonStyle.primary)
        self.owner_name = owner_name

    async def callback(self, interaction: discord.Interaction):
        view: OwnerNameConfirmView = self.view
        await view._disable_all(interaction)
        await view.cog.send_flower_comparison(
            interaction, view.target_member, self.owner_name,
            confirmed_note=f"✅ Confirmed **{view.display_name_}** = **{self.owner_name}** in the sheet.",
        )


class NotMeButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="None of these are me", style=discord.ButtonStyle.secondary)

    async def callback(self, interaction: discord.Interaction):
        view: OwnerNameConfirmView = self.view
        await view._disable_all(interaction)
        await interaction.followup.send(
            f"❓ No problem — I couldn't confidently match **{view.display_name_}** to anyone in the "
            f"sheet. Make sure your Discord nickname matches your in-game name, or ask an admin to "
            f"check how you're listed on the sheet.",
            ephemeral=True,
        )


# ─────────────────────────────────────────────
# Cog
# ─────────────────────────────────────────────

class FlowerCollection(commands.Cog):
    """Scan gallery screenshots and track your personal flower collection."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.db = bot.db

    async def cog_load(self):
        for stmt in CREATE_TABLES_SQL:
            await self.db.execute(stmt)

    async def _sheet_rows(self) -> list[tuple]:
        return await self.db.fetch_all(
            "SELECT id, flower_name, point_value, normalized_name, trackable FROM garden_flowers"
        )

    async def _owned_flower_ids(self, discord_id: int) -> set[int]:
        rows = await self.db.fetch_all(
            "SELECT flower_id FROM garden_user_collection WHERE discord_id = ?", discord_id
        )
        return {r[0] for r in rows}

    async def _owner_names(self) -> list[str]:
        rows = await self.db.fetch_all("SELECT DISTINCT owner_name FROM garden_flower_owners")
        return [r[0] for r in rows]

    async def owner_name_autocomplete(self, interaction: discord.Interaction, current: str):
        names = await self._owner_names()
        current_lower = current.lower().strip()
        if not current_lower:
            return [app_commands.Choice(name=n, value=n) for n in sorted(names)[:25]]
        starts_with = [n for n in names if n.lower().startswith(current_lower)]
        if len(starts_with) >= 25:
            return [app_commands.Choice(name=n, value=n) for n in starts_with[:25]]
        contains = [n for n in names if current_lower in n.lower() and n not in starts_with]
        combined = sorted(starts_with) + sorted(contains)
        return [app_commands.Choice(name=n, value=n) for n in combined[:25]]

    async def _get_settings(self, discord_id: int) -> Optional[tuple[str, int]]:
        row = await self.db.fetch_one(
            "SELECT owner_name, server_number FROM garden_user_settings WHERE discord_id = ?",
            discord_id,
        )
        return (row[0], row[1]) if row else None

    async def _save_settings(self, discord_id: int, owner_name: str, server_number: int):
        await self.db.execute(
            """
            INSERT INTO garden_user_settings (discord_id, owner_name, server_number, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(discord_id) DO UPDATE SET
                owner_name = excluded.owner_name,
                server_number = excluded.server_number,
                updated_at = excluded.updated_at
            """,
            discord_id, owner_name, server_number,
        )

    async def _owned_flower_ids_for_owner(self, owner_name: str, server_number: int) -> set[int]:
        """What the SHEET currently credits to this owner_name on this server —
        this is the real "already owned" check for /flower_update_myflowers."""
        rows = await self.db.fetch_all(
            "SELECT flower_id FROM garden_flower_owners WHERE owner_name = ? AND server_number = ?",
            owner_name, server_number,
        )
        return {r[0] for r in rows}

    async def _prompt_server_number(self, interaction: discord.Interaction, status_msg: discord.Message) -> Optional[int]:
        """Text-prompts the invoking user for their in-game server number."""
        def check(m: discord.Message) -> bool:
            return m.author.id == interaction.user.id and m.channel.id == interaction.channel.id

        await status_msg.edit(content=(
            f"🔢 What **server number** are you on in-game? (e.g. `44` for S44)\n"
            f"Reply with just the number — *(60 seconds)*"
        ))
        try:
            msg = await self.bot.wait_for("message", check=check, timeout=60)
        except asyncio.TimeoutError:
            await status_msg.edit(content="⏰ Timed out waiting for your server number. Run the command again.")
            return None

        raw = msg.content.strip().lstrip("Ss")
        try:
            await msg.delete()
        except Exception:
            pass

        if not raw.isdigit():
            await status_msg.edit(content=f"❌ '{msg.content}' doesn't look like a server number. Run the command again.")
            return None
        return int(raw)

    async def _resolve_identity(
        self, interaction: discord.Interaction, status_msg: discord.Message
    ) -> Optional[tuple[str, int]]:
        """
        Figures out (owner_name, server_number) for the invoking user before
        any screenshots are collected. Uses a cached value from
        garden_user_settings if one exists (cleared via /flower_forget_me),
        otherwise fuzzy-matches their Discord display name against the
        sheet's owner_name column and asks for confirmation + server number.
        Returns None if the flow was cancelled or timed out.
        """
        cached = await self._get_settings(interaction.user.id)
        if cached:
            return cached

        owner_names = await self._owner_names()
        display_name_ = interaction.user.display_name

        matched_name, candidates = match_owner_name(display_name_, owner_names) if owner_names else (None, [])

        if matched_name is None and candidates:
            await status_msg.edit(content=(
                f"🤔 I couldn't confidently match your Discord name **{display_name_}** to an owner "
                f"on the sheet. Closest candidates:\n"
                + "\n".join(f"• **{n}** — {s:.0%} match" for n, s in candidates)
                + "\n\nReply with the exact name to use (copy one above), or your in-game name if "
                  "none of these are you — *(60 seconds)*"
            ))

            def check(m: discord.Message) -> bool:
                return m.author.id == interaction.user.id and m.channel.id == interaction.channel.id

            try:
                msg = await self.bot.wait_for("message", check=check, timeout=60)
            except asyncio.TimeoutError:
                await status_msg.edit(content="⏰ Timed out. Run the command again.")
                return None
            matched_name = msg.content.strip()
            try:
                await msg.delete()
            except Exception:
                pass
        elif matched_name is None:
            # No existing owner rows matched at all — brand new player, or the
            # sheet doesn't credit them anything yet. Use their Discord name
            # as-is (minus any self-added "S<server>." prefix — some players
            # mimic the sheet's own convention in their nickname, which would
            # otherwise get baked into future sheet writes as a duplicated
            # "S4.S4.Name"-style prefix once server_number is added back on).
            matched_name = _LEADING_SERVER_PREFIX_RE.sub("", display_name_).strip() or display_name_

        server_number = await self._prompt_server_number(interaction, status_msg)
        if server_number is None:
            return None

        await self._save_settings(interaction.user.id, matched_name, server_number)
        return matched_name, server_number

    def _build_screenshot_embed(self, index: int, total: int, results: list[MatchResult]) -> discord.Embed:
        embed = discord.Embed(
            title=f"🖼️ Screenshot {index}/{total} — {len(results)} card(s) read",
            color=0x8e6bb0,
        )
        if not results:
            embed.description = "No cards detected in this screenshot."
            return embed

        def verify_flag(m: "MatchResult") -> str:
            if m.score == PARTIAL_MATCH_SCORE:
                return " ⚠️ *(partial read — verify)*"
            if m.score == SECONDARY_OCR_SCORE:
                return " ⚠️ *(recovered via re-scan — verify)*"
            return ""

        lines = []
        for i, m in enumerate(results, start=1):
            if m.status == "unreadable":
                lines.append(f"`{i}.` ⬜ *(couldn't read this card)*")
            elif m.status == "already_owned":
                tier = f" ({m.points} pts)" if m.points is not None else ""
                lines.append(f"`{i}.` ✅ **{display_name(m.flower_name)}**{tier} — already in your collection{verify_flag(m)}")
            elif m.status == "new_match":
                tier = f" ({m.points} pts)" if m.points is not None else ""
                lines.append(f"`{i}.` 🆕 **{display_name(m.flower_name)}**{tier} — matched, not saved yet{verify_flag(m)}")
            elif m.status == "recognized_untracked":
                lines.append(
                    f"`{i}.` 🌱 **{display_name(m.flower_name)}** — recognized, but not point-tracked yet "
                    f"(won't be added to the sheet)"
                )
            else:
                lines.append(f"`{i}.` ❓ **{m.raw_name}** — no match in the flower sheet")

        embed.description = "\n".join(lines)
        return embed

    # ------------------------------------------------------------------
    # Collection phase: gather screenshots across multiple messages
    # ------------------------------------------------------------------
    async def _collect_screenshots(
        self, interaction: discord.Interaction, status_msg: discord.Message
    ) -> list[tuple[str, bytes]]:
        """
        Listens for messages from the invoking user in this channel and pulls
        out image attachments, downloading bytes immediately (CDN links can
        expire, so we never hold onto bare Attachment objects). Stops on
        `done`, on hitting MAX_SCREENSHOTS_TOTAL, or after an idle timeout.
        Returns a list of (filename, image_bytes).
        """
        channel = interaction.channel
        author = interaction.user
        collected: list[tuple[str, bytes]] = []

        def check(m: discord.Message) -> bool:
            return (
                m.author.id == author.id
                and m.channel.id == channel.id
                and (m.attachments or m.content.strip().lower() == "done")
            )

        while True:
            try:
                msg = await self.bot.wait_for("message", check=check, timeout=COLLECTION_IDLE_TIMEOUT)
            except asyncio.TimeoutError:
                break

            if not msg.attachments and msg.content.strip().lower() == "done":
                try:
                    await msg.delete()
                except Exception:
                    pass
                break

            image_atts = [a for a in msg.attachments if a.content_type and a.content_type.startswith("image/")]
            room_left = MAX_SCREENSHOTS_TOTAL - len(collected)

            if room_left <= 0:
                try:
                    await msg.delete()
                except Exception:
                    pass
                await channel.send(
                    f"⚠️ Already at the {MAX_SCREENSHOTS_TOTAL}-screenshot limit — "
                    f"ignoring further uploads. Type `done` to start scanning.",
                    delete_after=10,
                )
                continue

            accepted = image_atts[:room_left]
            for att in accepted:
                try:
                    data = await att.read()
                    collected.append((att.filename, data))
                except Exception as e:
                    logger.warning(f"Failed to download {att.filename}: {e}")

            try:
                await msg.delete()
            except Exception:
                pass

            note = ""
            if len(accepted) < len(image_atts):
                note = f" ({len(image_atts) - len(accepted)} skipped — limit reached)"
            elif not image_atts:
                note = " (that message had no images — ignored)"

            try:
                await status_msg.edit(content=(
                    f"📸 **Flower Collection Scanner**\n"
                    f"Collected **{len(collected)}/{MAX_SCREENSHOTS_TOTAL}** screenshot(s){note}.\n"
                    f"Send more (up to 10 per message), or type `done` to start scanning."
                ))
            except Exception:
                pass

            if len(collected) >= MAX_SCREENSHOTS_TOTAL:
                await channel.send(
                    f"✅ Reached {MAX_SCREENSHOTS_TOTAL} screenshots — starting scan automatically.",
                    delete_after=8,
                )
                break

        return collected

    # ------------------------------------------------------------------
    # Command
    # ------------------------------------------------------------------
    @app_commands.command(
        name="flower_update_myflowers",
        description="Scan gallery screenshots to update your saved flower collection",
    )
    async def flower_update_myflowers(self, interaction: discord.Interaction):
        sheet_rows = await self._sheet_rows()
        if not sheet_rows:
            await interaction.response.send_message(
                "❌ The flower sheet cache is empty — ask an admin to run `/sync_flowers` first.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message("📸 Starting the flower scanner below…", ephemeral=True)
        status_msg = await interaction.channel.send("🔎 Figuring out who you are on the sheet…")

        identity = await self._resolve_identity(interaction, status_msg)
        if identity is None:
            return
        owner_name, server_number = identity

        await status_msg.edit(content=(
            f"✅ You're **{owner_name}** on **S{server_number}**. "
            f"(Wrong? Run `/flower_forget_me` and try again.)\n\n"
            f"📸 **Flower Collection Scanner**\n"
            f"Send your gallery screenshots now — Discord lets you attach up to **10 per message**, "
            f"and you can send as many messages as you need (up to **{MAX_SCREENSHOTS_TOTAL} total**).\n"
            f"Type `done` when you're finished, or I'll auto-start after "
            f"{COLLECTION_IDLE_TIMEOUT // 60} minute(s) of inactivity."
        ))

        collected = await self._collect_screenshots(interaction, status_msg)

        if not collected:
            await status_msg.edit(content="❌ No screenshots received — cancelled.")
            return

        await status_msg.edit(content=f"🔍 Scanning {len(collected)} screenshot(s)… 0/{len(collected)} done.")

        # ── Scan phase (bounded concurrency, periodic progress updates) ──
        sem = asyncio.Semaphore(SCAN_CONCURRENCY)
        progress = {"done": 0}

        async def scan_one(idx: int, filename: str, image_bytes: bytes):
            async with sem:
                try:
                    names = await extract_flower_names(image_bytes)
                    error = None
                except FlowerVisionError as e:
                    names, error = None, str(e)
                except Exception as e:
                    logger.error(f"Screenshot scan failed ({filename}): {e}")
                    names, error = None, f"Unexpected error: {e}"

                progress["done"] += 1
                if progress["done"] % 3 == 0 or progress["done"] == len(collected):
                    try:
                        await status_msg.edit(
                            content=f"🔍 Scanning {len(collected)} screenshot(s)… "
                                    f"{progress['done']}/{len(collected)} done."
                        )
                    except Exception:
                        pass

                return idx, names, error

        scan_results = await asyncio.gather(
            *(scan_one(i, fname, data) for i, (fname, data) in enumerate(collected))
        )
        scan_results.sort(key=lambda x: x[0])

        # ── Match phase ──
        owned_ids = await self._owned_flower_ids_for_owner(owner_name, server_number)
        sheet_index = build_sheet_index(sheet_rows)

        page_embeds: list[discord.Embed] = []
        all_new_matches: list[MatchResult] = []
        all_unmatched: list[MatchResult] = []
        seen_new_ids: set[int] = set()
        seen_unmatched_names: set[str] = set()
        total_already = 0
        total_untracked = 0
        total = len(scan_results)

        for idx, raw_names, error in scan_results:
            page_num = idx + 1
            if error is not None:
                page_embeds.append(discord.Embed(
                    title=f"🖼️ Screenshot {page_num}/{total} — failed to read",
                    description=f"❌ {error}",
                    color=0xe74c3c,
                ))
                continue

            results: list[MatchResult] = []
            for card_idx, raw in enumerate((raw_names or [])[:MAX_CARDS_PER_SCREENSHOT]):
                m = MatchResult(raw)
                if raw:
                    row, score = match_against_sheet(raw, sheet_index)
                    if row:
                        m.flower_id, m.flower_name, m.points = row[0], row[1], row[2]
                        m.score = score
                        is_trackable = bool(row[4]) if len(row) > 4 else True
                        if not is_trackable:
                            m.status = "recognized_untracked"
                        else:
                            m.status = "already_owned" if m.flower_id in owned_ids else "new_match"
                    else:
                        # Primary reading didn't match anything at all — try
                        # a few alternate crops/contrast levels and see if
                        # any of THEM match something real in the sheet.
                        # Only fires for cards that already failed, so this
                        # doesn't slow down the common case.
                        try:
                            alternates = await extract_flower_name_alternates(
                                collected[idx][1], card_idx
                            )
                        except Exception as e:
                            logger.warning(f"Secondary OCR retry failed for card {card_idx}: {e}")
                            alternates = []
                        for alt_raw in alternates:
                            alt_row, _ = match_against_sheet(alt_raw, sheet_index)
                            if alt_row:
                                m.flower_id, m.flower_name, m.points = alt_row[0], alt_row[1], alt_row[2]
                                m.score = SECONDARY_OCR_SCORE
                                is_trackable = bool(alt_row[4]) if len(alt_row) > 4 else True
                                if not is_trackable:
                                    m.status = "recognized_untracked"
                                else:
                                    m.status = "already_owned" if m.flower_id in owned_ids else "new_match"
                                break
                results.append(m)

            for m in results:
                if m.status == "already_owned":
                    total_already += 1
                elif m.status == "recognized_untracked":
                    total_untracked += 1
                elif m.status == "new_match":
                    if m.flower_id not in seen_new_ids:
                        seen_new_ids.add(m.flower_id)
                        all_new_matches.append(m)
                elif m.status == "unmatched":
                    key = canonical_key(m.raw_name)
                    if key not in seen_unmatched_names:
                        seen_unmatched_names.add(key)
                        all_unmatched.append(m)

            page_embeds.append(self._build_screenshot_embed(page_num, total, results))

        summary_embed = discord.Embed(
            description=(
                f"**Summary — {total} screenshot(s) scanned (as {owner_name} / S{server_number}):**\n"
                f"✅ {total_already} already credited to you on the sheet · "
                f"🆕 {len(all_new_matches)} new match(es) · "
                f"🌱 {total_untracked} recognized but not point-tracked · "
                f"❓ {len(all_unmatched)} not found in the sheet"
            ),
            color=0x667eea,
        )

        view = ScanResultsView(
            self, interaction.user.id, interaction.guild_id,
            summary_embed, page_embeds, all_new_matches, all_unmatched,
            owner_name, server_number,
        )
        view.message = status_msg
        await status_msg.edit(content=None, embeds=view._current_embeds(), view=view)

    # ------------------------------------------------------------------
    # Other commands
    # ------------------------------------------------------------------
    @app_commands.command(
        name="flower_forget_me",
        description="Reset your saved sheet identity (name + server) so /flower_update_myflowers re-asks",
    )
    async def flower_forget_me(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.db.execute("DELETE FROM garden_user_settings WHERE discord_id = ?", interaction.user.id)
        await interaction.followup.send(
            "🔄 Forgotten. Next time you run `/flower_update_myflowers` I'll re-match your name "
            "and ask for your server number again.",
            ephemeral=True,
        )

    @app_commands.command(
        name="flower_link_identity",
        description="Manually set your exact sheet identity (owner name + server) if auto-matching gets it wrong",
    )
    @app_commands.describe(
        owner_name="Your EXACT name as it appears in the sheet's owner column (e.g. S41.Mars -> 'Mars')",
        server_number="Your in-game server number (e.g. 41 for S41)",
        member="(admin only) Link this for someone else instead of yourself",
    )
    @app_commands.autocomplete(owner_name=owner_name_autocomplete)
    async def flower_link_identity(
        self,
        interaction: discord.Interaction,
        owner_name: str,
        server_number: app_commands.Range[int, 1, 999],
        member: Optional[discord.Member] = None,
    ):
        """
        Bypasses the automatic name-matching in /flower_update_myflowers
        entirely. Useful when someone's Discord nickname is too different
        from their sheet name for fuzzy matching to work reliably (unusual
        styling, nicknames unrelated to their in-game name, etc.) — an
        admin can look up their real sheet name and link it directly here.
        """
        target = member or interaction.user

        if member is not None and member.id != interaction.user.id:
            if not interaction.user.guild_permissions.manage_guild:
                await interaction.response.send_message(
                    "❌ You need Manage Server to link someone else's identity.", ephemeral=True
                )
                return

        await interaction.response.defer(ephemeral=True)

        owner_name = owner_name.strip()
        if not owner_name:
            await interaction.followup.send("❌ Owner name can't be empty.", ephemeral=True)
            return

        await self._save_settings(target.id, owner_name, server_number)

        owned_count = len(await self._owned_flower_ids_for_owner(owner_name, server_number))
        if owned_count > 0:
            note = f"✅ Found **{owned_count}** flower(s) already credited to this name on S{server_number} — looks right!"
        else:
            note = (
                "ℹ️ No flowers currently credited to this exact name+server combo on the sheet yet. "
                "That's normal for a brand-new owner, but double-check the spelling if you expected some to show up "
                "(it must match the sheet's owner column exactly, including capitalization)."
            )

        who = "You're" if target.id == interaction.user.id else f"{target.mention} is"
        await interaction.followup.send(
            f"🔗 {who} now linked to **{owner_name}** on **S{server_number}**.\n{note}\n\n"
            f"Run `/flower_update_myflowers` any time — it'll use this from now on. "
            f"`/flower_forget_me` clears it if it needs to change again.",
            ephemeral=True,
        )

    @app_commands.command(name="flower_my_collection", description="See the flowers you've saved to your collection (legacy, pre-sheet-write scans)")
    async def flower_my_collection(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        rows = await self.db.fetch_all(
            """
            SELECT gf.flower_name, gf.point_value
            FROM garden_user_collection guc
            JOIN garden_flowers gf ON gf.id = guc.flower_id
            WHERE guc.discord_id = ?
            ORDER BY gf.point_value DESC, gf.flower_name ASC
            """,
            interaction.user.id,
        )
        if not rows:
            await interaction.followup.send(
                "You haven't saved any flowers yet — try `/flower_update_myflowers`!", ephemeral=True
            )
            return

        lines = [f"• {display_name(name)}" + (f" ({pts} pts)" if pts is not None else "") for name, pts in rows]
        embed = discord.Embed(
            title=f"🌷 Your Collection ({len(rows)})",
            description="\n".join(lines[:50]),
            color=0x667eea,
        )
        if len(rows) > 50:
            embed.set_footer(text=f"...and {len(rows) - 50} more")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(
        name="flower_compare_myflowers",
        description="Match your Discord name to the ownership sheet and compare it against your saved collection",
    )
    @app_commands.describe(member="(admin) check someone else's name instead of your own")
    async def flower_compare_myflowers(self, interaction: discord.Interaction, member: Optional[discord.Member] = None):
        await interaction.response.defer(ephemeral=True)

        target_member = member or interaction.user
        if member is not None and member.id != interaction.user.id:
            perms = interaction.user.guild_permissions if interaction.guild else None
            if not perms or not perms.manage_guild:
                await interaction.followup.send(
                    "❌ You need Manage Server to check someone else's name.", ephemeral=True
                )
                return

        target_display_name = target_member.display_name

        owner_rows = await self.db.fetch_all("SELECT DISTINCT owner_name FROM garden_flower_owners")
        owner_names = [r[0] for r in owner_rows]

        if not owner_names:
            await interaction.followup.send(
                "❌ The ownership sheet cache is empty — ask an admin to run `/sync_flowers`.", ephemeral=True
            )
            return

        matched_name, candidates = match_owner_name(target_display_name, owner_names)

        if matched_name is None and not candidates:
            await interaction.followup.send(
                f"❓ Couldn't find **{target_display_name}** anywhere in the flower sheet's owner list.\n"
                f"Double-check your Discord nickname matches your in-game name, or ask an admin to "
                f"check how you're listed on the sheet.",
                ephemeral=True,
            )
            return

        if matched_name is None:
            names_list = "\n".join(f"• **{name}** — {score:.0%} match" for name, score in candidates)
            view = OwnerNameConfirmView(self, interaction.user.id, target_member, target_display_name, candidates)
            sent_msg = await interaction.followup.send(
                f"🤔 Couldn't confidently match **{target_display_name}** — closest name(s) on the sheet:\n"
                f"{names_list}\n\nPick the right one below, or **None of these are me**.",
                view=view,
                ephemeral=True,
                wait=True,
            )
            view.message = sent_msg
            return

        await self.send_flower_comparison(
            interaction, target_member, matched_name,
            confirmed_note=f"✅ Matched **{target_display_name}** to **{matched_name}** in the sheet.",
        )

    async def send_flower_comparison(
        self, interaction: discord.Interaction, target_member: discord.abc.User,
        matched_owner_name: str, confirmed_note: str,
    ):
        """Sends the comparison embed: sheet ownership (for matched_owner_name) vs the
        target's saved /flower_my_collection entries. Called both from the direct-match
        path and from the OwnerNameConfirmView buttons."""
        sheet_rows = await self.db.fetch_all(
            """
            SELECT gf.id, gf.flower_name, gf.point_value, gfo.server_number
            FROM garden_flower_owners gfo
            JOIN garden_flowers gf ON gf.id = gfo.flower_id
            WHERE gfo.owner_name = ?
            ORDER BY gf.point_value DESC, gf.flower_name ASC
            """,
            matched_owner_name,
        )
        my_rows = await self.db.fetch_all(
            """
            SELECT gf.id, gf.flower_name, gf.point_value
            FROM garden_user_collection guc
            JOIN garden_flowers gf ON gf.id = guc.flower_id
            WHERE guc.discord_id = ?
            """,
            target_member.id,
        )

        sheet_ids = {r[0] for r in sheet_rows}
        my_ids = {r[0] for r in my_rows}

        matched_count = len(sheet_ids & my_ids)
        sheet_only = [r for r in sheet_rows if r[0] not in my_ids]
        mine_only = [r for r in my_rows if r[0] not in sheet_ids]

        embed = discord.Embed(
            title=f"🔍 Collection Comparison — {matched_owner_name}",
            description=confirmed_note,
            color=0x667eea,
        )
        embed.add_field(name="✅ Match", value=str(matched_count), inline=True)
        embed.add_field(name="📋 Sheet only", value=str(len(sheet_only)), inline=True)
        embed.add_field(name="🌸 Saved only", value=str(len(mine_only)), inline=True)

        if sheet_only:
            lines = [
                f"• {display_name(name)}" + (f" ({pts} pts)" if pts is not None else "")
                for _, name, pts, _ in sheet_only[:20]
            ]
            extra = f"\n…and {len(sheet_only) - 20} more" if len(sheet_only) > 20 else ""
            embed.add_field(
                name="📋 Sheet says owned, but not in /flower_my_collection",
                value="\n".join(lines) + extra,
                inline=False,
            )
        if mine_only:
            lines = [
                f"• {display_name(name)}" + (f" ({pts} pts)" if pts is not None else "")
                for _, name, pts in mine_only[:20]
            ]
            extra = f"\n…and {len(mine_only) - 20} more" if len(mine_only) > 20 else ""
            embed.add_field(
                name="🌸 In your saved collection, but the sheet doesn't credit this name",
                value="\n".join(lines) + extra,
                inline=False,
            )
        if not sheet_only and not mine_only and sheet_rows:
            embed.add_field(name="🎉 Perfect match", value="Your saved collection matches the sheet exactly.", inline=False)
        if not sheet_rows:
            embed.add_field(name="ℹ️ No sheet ownership", value="The sheet doesn't list this name as owning any flowers yet.", inline=False)

        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="flower_missing_report", description="(admin) View pending missing-flower reports")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def flower_missing_report(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        rows = await self.db.fetch_all(
            "SELECT raw_name, reported_by_name FROM garden_missing_flower_reports ORDER BY raw_name"
        )
        if not rows:
            await interaction.followup.send("✅ No pending missing-flower reports.", ephemeral=True)
            return

        counts = Counter(name for name, _ in rows)
        reporters: dict[str, set] = {}
        for name, reporter in rows:
            reporters.setdefault(name, set()).add(reporter)

        lines = []
        for name, count in counts.most_common():
            who = ", ".join(sorted(reporters[name]))
            lines.append(f"• **{name}** — reported {count}x (by {who})")

        embed = discord.Embed(
            title=f"📋 Missing Flower Reports ({len(counts)} unique)",
            description="\n".join(lines[:40]),
            color=0xf39c12,
        )
        embed.set_footer(text="Add these to the sheet, then run /flower_missing_clear")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="flower_missing_clear", description="(admin) Clear all pending missing-flower reports")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def flower_missing_clear(self, interaction: discord.Interaction):
        await self.db.execute("DELETE FROM garden_missing_flower_reports")
        await interaction.response.send_message("🧹 Cleared all missing-flower reports.", ephemeral=True)

    @flower_missing_report.error
    @flower_missing_clear.error
    async def admin_error(self, interaction: discord.Interaction, error):
        if isinstance(error, app_commands.MissingPermissions):
            await interaction.response.send_message("❌ You need Manage Server to do that.", ephemeral=True)
        else:
            logger.error(f"flower_collection admin command error: {error}")


async def setup(bot: commands.Bot):
    await bot.add_cog(FlowerCollection(bot))
    logger.info("FlowerCollection cog loaded ✅")