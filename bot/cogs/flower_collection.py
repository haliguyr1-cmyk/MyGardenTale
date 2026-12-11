# cogs/flower_collection.py
"""
Scan your in-game Flower Gallery screenshots and add what you own to the website.

  /flower_update_myflowers  - starts a collector: send your gallery screenshots as regular
                              messages (up to 10 per message, MAX_SCREENSHOTS_TOTAL overall),
                              type `done` when finished. Each screenshot is read with free local
                              OCR (utils/flower_vision.py) and matched against every flower name
                              the website knows, including old (renamed) names and sheet spellings:
                                ✅ already credited to you
                                🆕 matched but not saved yet
                                🌱 recognised "green" (not point-tracked)
                                ❓ no match at all
                              Buttons save the 🆕 ones to the website or report the ❓ ones to admins.

Link your in-game name first with /link (cogs/site.py); /myflowers lists what you have.
"""
import asyncio
import difflib
import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from utils.flower_vision import (
    extract_flower_cards, extract_flower_name_alternates,
    FlowerVisionError, MAX_CARDS_PER_SCREENSHOT,
)
from utils.names import tokenize, canonical_key
from utils.site_api import SiteError, api, catalog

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

# Discord allows up to 10 attachments per message; people can send several
# messages back to back during the collection window, so this is the overall
# cap across the whole session, not a per-message cap.
MAX_SCREENSHOTS_TOTAL = 50

# How long to wait for the *next* batch of screenshots before auto-finishing.
COLLECTION_IDLE_TIMEOUT = 120  # seconds

# How many screenshots to scan concurrently (keeps us polite to the Gemini API).
SCAN_CONCURRENCY = 4



def display_name(flower_name: str) -> str:
    """Show 'Moon, Peach' as 'Peach Moon' for output — matching itself is
    order-independent, but results should read the way the game shows it."""
    if "," in flower_name:
        parts = [p.strip() for p in flower_name.split(",", 1)]
        if len(parts) == 2 and parts[0] and parts[1]:
            return f"{parts[1]} {parts[0]}"
    return flower_name


def build_sheet_index(by_key: dict[str, dict]) -> dict[str, tuple]:
    """
    by_key: the website catalog's canonical key -> flower (names, old names and sheet spellings).
    Returns canonical key -> (id, name, points, name, trackable), the row shape the matcher uses.
    """
    return {k: (f["id"], f["name"], f.get("points"), f["name"], f.get("trackable", True)) for k, f in by_key.items()}


class MatchResult:
    __slots__ = ("raw_name", "flower_id", "flower_name", "points", "score", "status")

    def __init__(self, raw_name: Optional[str]):
        self.raw_name = raw_name
        self.flower_id: Optional[int] = None
        self.flower_name: Optional[str] = None
        self.points: Optional[int] = None
        self.score: float = 0.0
        # 'already_owned' | 'new_match' | 'recognized_untracked' | 'unmatched' | 'unreadable' | 'not_cultivated'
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
        # One flower can sit under several keys (current name, old wiki names, sheet spellings),
        # so count distinct flowers, not keys.
        matches = {
            row[0]: row for variant_key, row in sheet_index.items()
            if tokens.issubset(set(variant_key.split()))
        }
        return next(iter(matches.values())) if len(matches) == 1 else None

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
            title="📝 Review before saving",
            description=(
                f"This adds you as an owner on the website for "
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

        try:
            await api.post("missing-report", {
                "discordId": str(self.author_id), "name": str(interaction.user),
                "names": [m.raw_name for m in self.unmatched if m.raw_name],
            })
        except SiteError as e:
            await interaction.followup.send(f"❌ {e}", ephemeral=True)
            return

        names = "\n".join(f"• {m.raw_name}" for m in self.unmatched if m.raw_name)
        # Discord messages cap at 2000 chars — trim defensively for huge batches.
        if len(names) > 1800:
            names = names[:1800] + f"\n…and {len(self.unmatched)} total"
        await interaction.followup.send(
            "📋 Sent to the admins (website Admin page → Missing-flower reports):\n" + names,
            ephemeral=True,
        )


# ─────────────────────────────────────────────
# Review-and-confirm before writing to the live sheet
# ─────────────────────────────────────────────

class ReviewWriteView(discord.ui.View):
    """Saves to the website only after an explicit confirm click."""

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

    @discord.ui.button(label="✅ Confirm — save", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(view=self)

        try:
            status, body = await api.post("own", {
                "discordId": str(self.author_id), "flowerIds": [m.flower_id for m in self.new_matches], "source": "scan",
            })
        except SiteError as e:
            await interaction.followup.send(f"❌ {e}", ephemeral=True)
            return
        if status != 200:
            await interaction.followup.send(f"❌ {body.get('error', 'Could not save.')}", ephemeral=True)
            return
        lines = [f"✅ **{len(self.new_matches)}** flower(s) added to your collection."]
        lines.append("\n".join(f"  • {m.flower_name}" for m in self.new_matches[:15]))
        await interaction.followup.send("\n".join(lines), ephemeral=True)

    @discord.ui.button(label="❌ Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(view=self)
        await interaction.followup.send("Cancelled — nothing was saved.", ephemeral=True)


class FlowerCollection(commands.Cog):
    """Scan gallery screenshots and track your personal flower collection."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def _resolve_identity(self, interaction: discord.Interaction, status_msg: discord.Message):
        """(owner_name, server_number, owned flower ids) from the website, or None if not linked."""
        data = await api.get("me", discordId=str(interaction.user.id))
        p = data.get("player")
        if not p:
            await status_msg.edit(content=(
                "🔗 First link your in-game name: `/link server:<number> name:<in-game name>` "
                "(e.g. server 12, Rosie, as the flower sheet lists you). Then run this again."
            ))
            return None
        return p["name"], p["server"], {f["id"] for f in data.get("flowers", [])}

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
            elif m.status == "not_cultivated":
                lines.append(f"`{i}.` ⬛ ~~{display_name(m.flower_name) if m.flower_name else (m.raw_name or 'card')}~~ — not cultivated yet (skipped)")
            elif m.status == "recognized_untracked":
                lines.append(
                    f"`{i}.` 🌱 **{display_name(m.flower_name)}** — recognized, but not point-tracked yet "
                    f"(not saved)"
                )
            else:
                lines.append(f"`{i}.` ❓ **{m.raw_name}** — not a flower name we know")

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
        try:
            cat = await catalog.get(force=True)
        except SiteError as e:
            await interaction.response.send_message(f"❌ {e}", ephemeral=True)
            return
        if not cat.flowers:
            await interaction.response.send_message("❌ The website has no flowers yet — a President/VP needs to run the wiki sync first.", ephemeral=True)
            return

        await interaction.response.send_message("📸 Starting the flower scanner below…", ephemeral=True)
        status_msg = await interaction.channel.send("🔎 Checking who you are…")

        try:
            identity = await self._resolve_identity(interaction, status_msg)
        except SiteError as e:
            await status_msg.edit(content=f"❌ {e}")
            return
        if identity is None:
            return
        owner_name, server_number, owned_ids = identity

        await status_msg.edit(content=(
            f"✅ You're **{owner_name}** on **S{server_number}**. "
            f"(Wrong? Use `/link` to change it.)\n\n"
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
                    names = await extract_flower_cards(image_bytes)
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
        sheet_index = build_sheet_index(cat.by_key)

        page_embeds: list[discord.Embed] = []
        all_new_matches: list[MatchResult] = []
        all_unmatched: list[MatchResult] = []
        seen_new_ids: set[int] = set()
        seen_unmatched_names: set[str] = set()
        total_already = 0
        total_untracked = 0
        total_not_grown = 0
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
            for card_idx, card in enumerate((raw_names or [])[:MAX_CARDS_PER_SCREENSHOT]):
                if card["state"] == "empty":
                    continue
                raw = card["name"]
                m = MatchResult(raw)
                if card["state"] == "not_cultivated":
                    # Greyed out in the gallery: you haven't grown it yet, so never offer to save it.
                    m.status = "not_cultivated"
                    row, _ = match_against_sheet(raw, sheet_index) if raw else (None, 0.0)
                    if row:
                        m.flower_id, m.flower_name, m.points = row[0], row[1], row[2]
                    results.append(m)
                    continue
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
                elif m.status == "not_cultivated":
                    total_not_grown += 1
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
                f"✅ {total_already} already credited to you · "
                f"🆕 {len(all_new_matches)} new match(es) · "
                f"🌱 {total_untracked} recognized but not point-tracked · "
                f"❓ {len(all_unmatched)} not recognised"
                + (f" · ⬛ {total_not_grown} not cultivated yet (skipped)" if total_not_grown else "")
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


async def setup(bot: commands.Bot):
    await bot.add_cog(FlowerCollection(bot))
    logger.info("FlowerCollection cog loaded ✅")