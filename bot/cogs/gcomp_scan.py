# cogs/gcomp_scan.py
"""
/gcomp_scan — read the G-Comp board from screenshots of the Quest tab (9 cards each, any phone).

The bot reads every card's slot number, points, gold (double points), "Ongoing" and cooldown timers
itself (utils/gcomp_vision.py), recognises the flower pictures it has seen before (utils/art_match.py),
and saves the board to the website's G-Comp page right away. Pictures it isn't sure about can be named
with the "Name the unknown cards" button: one card at a time, with suggestions limited to flowers worth
the card's points. Every answer is remembered, so the next scan recognises that card by itself.

  /gcomp_scan <screenshot> [more screenshots…]   admins and moderators (MOD_ROLE_NAMES)
  /gcomp_learn_wiki                               (President/VP) learn every flower's wiki picture
"""
import asyncio
import io
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Optional

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from utils.admin import MOD_DENIED, admin_only, is_moderator, mod_only
from utils.art_match import ArtLibrary, confident
from utils.site_api import SiteError, api, catalog

logger = logging.getLogger("gardentales.gcomp_scan")

library = ArtLibrary()


def timer_minutes(timer: Optional[str]) -> Optional[int]:
    m = re.match(r"(\d+)h (\d+)m", timer or "")
    return int(m.group(1)) * 60 + int(m.group(2)) + 1 if m else None


@dataclass
class Pending:
    slot: int
    card: object
    suggestions: list
    label: Optional[str] = None


@dataclass
class Scan:
    by: str
    cards: dict                      # slot -> Card
    labels: dict = field(default_factory=dict)   # slot -> (label, flowerId)
    pending: list = field(default_factory=list)  # [Pending]
    at: float = field(default_factory=time.time)


def card_thumb(card) -> Optional[str]:
    """A small JPEG of the card's picture as a data URL, for the website board (about 4 KB)."""
    if card.art is None:
        return None
    import base64
    img = card.art.convert("RGB")
    img.thumbnail((112, 112))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=72)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def card_png(card) -> discord.File:
    buf = io.BytesIO()
    card.art.save(buf, "PNG")
    buf.seek(0)
    return discord.File(buf, filename="card.png")


class NameModal(discord.ui.Modal, title="Name this card"):
    name = discord.ui.TextInput(label="Flower name or quest", placeholder="e.g. Peach Moon, or Purchase VIP shop items", max_length=100)

    def __init__(self, view: "ReviewView"):
        super().__init__()
        self.view = view

    async def on_submit(self, interaction: discord.Interaction):
        await self.view.answer(interaction, self.name.value.strip(), typed=True)


class ReviewView(discord.ui.View):
    """Walks one member through the cards the scan couldn't name, one at a time."""

    def __init__(self, cog: "GcompScan", scan: Scan, user: discord.abc.User):
        super().__init__(timeout=900)
        self.cog, self.scan, self.user = cog, scan, user
        self.queue = [p for p in scan.pending if p.label is None]
        self.done = 0
        self._build()

    @property
    def current(self) -> Optional[Pending]:
        return self.queue[0] if self.queue else None

    def _build(self):
        self.clear_items()
        p = self.current
        if not p:
            return
        options = [discord.SelectOption(label=name[:100], value=str(i), description=f"match {max(0, 100 - int(d * 100))}%")
                   for i, (name, _fid, d) in enumerate(p.suggestions[:5])]
        if options:
            select = discord.ui.Select(placeholder="It's…", options=options)
            select.callback = self._picked
            self.add_item(select)
        type_btn = discord.ui.Button(label="Type it", style=discord.ButtonStyle.primary)
        type_btn.callback = lambda i: i.response.send_modal(NameModal(self))
        skip_btn = discord.ui.Button(label="Skip", style=discord.ButtonStyle.secondary)
        skip_btn.callback = self._skip
        self.add_item(type_btn)
        self.add_item(skip_btn)

    def embed(self) -> discord.Embed:
        p = self.current
        left = len(self.queue)
        if not p:
            return discord.Embed(title="✅ All done", description=f"Thanks! {self.done} card(s) named. The board on the website and in Discord is updated.", color=0x2ECC71)
        c = p.card
        pts = f"{c.points} pts" + (" (gold ×2)" if c.gold else "") if c.points else ("Ongoing" if c.state == "ongoing" else "")
        e = discord.Embed(title=f"Slot {p.slot} — what is this?", description=f"{pts}\n{left} card(s) left", color=0xC9A227)
        e.set_image(url="attachment://card.png")
        e.set_footer(text="Pick a suggestion, type the name, or skip. The bot remembers your answer.")
        return e

    async def show(self, interaction: discord.Interaction, first: bool = False):
        self._build()
        kwargs = {"embed": self.embed(), "view": self if self.current else None}
        files = [card_png(self.current.card)] if self.current else []
        if first:
            await interaction.response.send_message(**kwargs, files=files, ephemeral=True)
        elif interaction.response.is_done():
            await interaction.edit_original_response(**kwargs, attachments=files)
        else:
            await interaction.response.edit_message(**kwargs, attachments=files)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user.id

    async def _picked(self, interaction: discord.Interaction):
        p = self.current
        name, fid, _ = p.suggestions[int(interaction.data["values"][0])]
        await self.answer(interaction, name, flower_id=fid)

    async def _skip(self, interaction: discord.Interaction):
        self.queue.pop(0)
        await self.show(interaction)

    async def answer(self, interaction: discord.Interaction, name: str, flower_id: Optional[int] = None, typed: bool = False):
        p = self.current
        if not p or not name:
            return
        if typed and flower_id is None:
            # A typed flower name: use the website's spelling and id when it knows the flower.
            try:
                cat = await catalog.get()
                from utils.names import canonical_key
                f = cat.by_key.get(canonical_key(name))
                if f:
                    name, flower_id = f["name"], f["id"]
            except SiteError:
                pass
        named = await self.cog.label_card(self.scan, p, name, flower_id, str(interaction.user.display_name))
        self.done += len(named)
        # drop every card that just got named (the same picture elsewhere on the board)
        self.queue = [q for q in self.queue if q.label is None]
        await self.show(interaction)


class ScanView(discord.ui.View):
    def __init__(self, cog: "GcompScan", scan: Scan):
        super().__init__(timeout=3600)
        self.cog, self.scan = cog, scan

    @discord.ui.button(label="Name the unknown cards", style=discord.ButtonStyle.primary, emoji="🌸")
    async def review(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_moderator(interaction.user):
            await interaction.response.send_message(MOD_DENIED, ephemeral=True)
            return
        if not [p for p in self.scan.pending if p.label is None]:
            await interaction.response.send_message("Every card is named already. Thank you!", ephemeral=True)
            return
        await ReviewView(self.cog, self.scan, interaction.user).show(interaction, first=True)


def analyse(images: list[bytes], flowers: list[dict], by: str) -> tuple[Scan, int, int]:
    """Reads the screenshots and names what it can. Returns (scan, unreadable screenshots, recognised cards).
    No Discord or network here, so it can be tested on saved screenshots."""
    from utils.gcomp_vision import read_quest_screenshot

    cards: dict = {}
    unreadable = 0
    for data in images:
        try:
            found = read_quest_screenshot(data)
        except Exception as e:
            logger.warning(f"gcomp_scan: couldn't read a screenshot: {e}")
            found = []
        if not found or all(c.slot is None for c in found):
            unreadable += 1
        for c in found:
            if c.slot:
                cards[c.slot] = c  # later screenshots win

    # Which names a card can be: flowers worth the card's points, plus quests members have named before.
    by_points: dict = {}
    for f in flowers:
        by_points.setdefault(f.get("points"), set()).add(f["name"])
    quests = {lab["name"] for lab in library.labels if not lab.get("flowerId")}
    flower_ids = {f["name"]: f["id"] for f in flowers}

    scan = Scan(by=by, cards=cards)
    recognised = 0
    for slot, c in sorted(cards.items()):
        if c.state == "cooldown" or c.art is None:
            continue
        base = c.base_points
        # Never a flower whose known points differ from the card's: flowers worth exactly this much,
        # flowers whose points we don't know yet, and quests members typed in.
        allowed = (by_points.get(base, set()) | by_points.get(None, set()) | quests) if base else None
        sugs = library.suggest(c.art, allowed, 5)
        if allowed is not None and len(sugs) < 5:
            # fill up with flowers worth the right points that the library hasn't seen yet
            extra = sorted(by_points.get(base, set()) - {s[0] for s in sugs})[: 5 - len(sugs)]
            sugs += [(n, flower_ids.get(n), 9.0) for n in extra]
        sugs = [(n, fid if fid is not None else flower_ids.get(n), d) for n, fid, d in sugs]
        # "Ongoing" cards show no points and an avatar covers part of the picture: ask for a much closer match.
        if confident(sugs) and (c.state != "ongoing" or sugs[0][2] < 0.3):
            name, fid, _ = sugs[0]
            scan.labels[slot] = (f"Harvest {name}" if fid else name, fid)
            recognised += 1
        else:
            scan.pending.append(Pending(slot=slot, card=c, suggestions=sugs))
    return scan, unreadable, recognised


class GcompScan(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ------------------------------------------------------------------ saving
    def _slot_payload(self, scan: Scan, slot: int) -> dict:
        c = scan.cards[slot]
        label, fid = scan.labels.get(slot, (None, None))
        if c.state == "cooldown":
            label = label or "Cooldown"
        return {
            "slot": slot, "label": label or "Unknown quest", "flowerId": fid, "state": c.state,
            "points": c.points, "gold": c.gold, "readyInMinutes": timer_minutes(c.timer),
            "image": card_thumb(c) if c.state != "cooldown" else None,
        }

    async def save(self, scan: Scan, slots: Optional[list[int]] = None, replace: bool = False):
        slots = slots or sorted(scan.cards)
        await api.post("gcomp-board", {"by": scan.by, "replace": replace, "slots": [self._slot_payload(scan, s) for s in slots]})
        # The board posted in Discord (/gcomp channel) follows every change.
        board = self.bot.get_cog("GCompBoard") if self.bot else None
        if board is not None:
            asyncio.create_task(board.refresh_all())

    async def label_card(self, scan: Scan, p: Pending, name: str, flower_id: Optional[int], by: str) -> list[int]:
        """Names one card, then every other card of this scan that is clearly the same picture.
        Returns all the slots that got this name."""
        label = f"Harvest {name}" if flower_id else name
        await asyncio.to_thread(library.add, p.card.art, name, flower_id, "gcomp")
        named = []
        for other in scan.pending:
            if other.label is not None:
                continue
            if other is not p:
                if other.card.points is not None and p.card.points is not None and other.card.base_points != p.card.base_points:
                    continue
                sugs = await asyncio.to_thread(library.suggest, other.card.art, None, 2)
                if not (sugs and sugs[0][0] == name and confident(sugs)):
                    continue
            other.label = label
            scan.labels[other.slot] = (label, flower_id)
            named.append(other.slot)
        try:
            await self.save(scan, named)
        except SiteError as e:
            logger.warning(f"gcomp_scan: couldn't save slots {named}: {e}")
        return named

    # ------------------------------------------------------------------ commands
    @app_commands.command(name="gcomp_scan", description="(Admins/moderators) Rebuild the G-Comp board from Quest-tab screenshots")
    @app_commands.describe(
        screenshot1="Quest tab screenshot", screenshot2="More screenshots (scroll 9 cards each time)",
        screenshot3="…", screenshot4="…", screenshot5="…", screenshot6="…", screenshot7="…", screenshot8="…",
    )
    @mod_only()
    async def gcomp_scan(self, interaction: discord.Interaction, screenshot1: discord.Attachment,
                         screenshot2: Optional[discord.Attachment] = None, screenshot3: Optional[discord.Attachment] = None,
                         screenshot4: Optional[discord.Attachment] = None, screenshot5: Optional[discord.Attachment] = None,
                         screenshot6: Optional[discord.Attachment] = None, screenshot7: Optional[discord.Attachment] = None,
                         screenshot8: Optional[discord.Attachment] = None):
        shots = [a for a in (screenshot1, screenshot2, screenshot3, screenshot4, screenshot5, screenshot6, screenshot7, screenshot8) if a]
        if any(not (a.content_type or "").startswith("image/") for a in shots):
            await interaction.response.send_message("❌ Those need to be screenshots (images).", ephemeral=True)
            return
        await interaction.response.defer(thinking=True)
        import importlib.util
        if importlib.util.find_spec("rapidocr_onnxruntime") is None:
            await interaction.followup.send("❌ The screenshot reader isn't installed on the bot's PC (requirements-screens.txt).")
            return

        try:
            cat = await catalog.get()
        except SiteError as e:
            await interaction.followup.send(f"❌ {e}")
            return
        images = [await a.read() for a in shots]
        scan, unreadable, recognised = await asyncio.to_thread(analyse, images, cat.flowers, interaction.user.display_name)
        cards = scan.cards
        if not cards:
            await interaction.followup.send("❌ I couldn't find any quest cards. Send screenshots of the G-Comp **Quest** tab, full screen.")
            return

        try:
            await self.save(scan, replace=len(cards) >= 60)
        except SiteError as e:
            await interaction.followup.send(f"❌ Read the board but couldn't save it: {e}")
            return

        states = [c.state for c in cards.values()]
        missing = [s for s in range(1, max(cards) + 1) if s not in cards]
        e = discord.Embed(title="🏆 G-Comp board scanned", color=0xC9A227,
                          description=(f"**{len(cards)}** slots read: {states.count('available')} open, {states.count('ongoing')} ongoing, "
                                       f"{states.count('cooldown')} on cooldown.\n"
                                       f"🌸 {recognised} pictures recognised · ❓ {len(scan.pending)} need a name"))
        if missing:
            e.add_field(name="Not in these screenshots", value=", ".join(map(str, missing[:40])), inline=False)
        if unreadable:
            e.add_field(name="Skipped", value=f"{unreadable} screenshot(s) didn't look like the Quest tab.", inline=False)
        open_ = [s for s, c in sorted(cards.items()) if c.state == "available"]
        lines = [f"`{s:>2}` {scan.labels.get(s, ('❓', None))[0]} · {cards[s].points or '?'} pts{' 🟡' if cards[s].gold else ''}" for s in open_]
        if lines:
            text = "\n".join(lines)
            e.add_field(name="Open quests", value=text if len(text) <= 1024 else "\n".join(lines[:20]) + f"\n…and {len(lines) - 20} more on the website", inline=False)
        from config import Config
        if Config.SITE_URL:
            e.url = f"{Config.SITE_URL}/gcomp"
        e.set_footer(text="Naming a card teaches the bot: next time it recognises it by itself.")
        view = ScanView(self, scan) if scan.pending else None
        await interaction.followup.send(embed=e, view=view)

    @app_commands.command(name="gcomp_learn_wiki", description="(President/VP) Teach the G-Comp scanner every flower's wiki picture")
    @admin_only()
    async def gcomp_learn_wiki(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        from PIL import Image
        cat = await catalog.get(force=True)
        known = {lab["name"] for lab in library.labels if lab.get("source") == "wiki"}
        todo = [f for f in cat.flowers if f.get("imageUrl") and f["name"] not in known]
        added = failed = 0
        async with aiohttp.ClientSession(headers={"User-Agent": "MGTGuildBot/1.0 (G-Comp scanner; one-time picture download)"}) as session:
            for f in todo:
                url = f["imageUrl"]
                try:
                    async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as r:
                        r.raise_for_status()
                        data = await r.read()
                    img = Image.open(io.BytesIO(data))
                    img.thumbnail((256, 256))
                    await asyncio.to_thread(library.add, img, f["name"], f["id"], "wiki", False)
                    added += 1
                except Exception:
                    failed += 1
                await asyncio.sleep(0.2)  # be gentle with the wiki
        await asyncio.to_thread(library.save)
        await interaction.followup.send(f"✅ Learned {added} wiki pictures ({failed} couldn't be downloaded). The scanner now knows {len(library.labels)} pictures.", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(GcompScan(bot))
