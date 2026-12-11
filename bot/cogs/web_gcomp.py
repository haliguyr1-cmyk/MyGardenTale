# cogs/web_gcomp.py
"""
G-Comp board screenshots and card names posted on the website's G-Comp page (admins and moderators).

Every 15 seconds the bot asks the website for:
- a batch of Quest-tab screenshots: it reads them together exactly like /gcomp_scan (cogs/gcomp_scan.py:
  analyse + save), which updates the website board and the board posted in Discord;
- cards a moderator named on the website: it learns each picture (so it recognises it next time) and names
  every other unknown slot on the board that shows the same picture, like naming a card in Discord does.
If this PC is off, everything waits on the website until it's back.
"""
import asyncio
import base64
import importlib.util
import io
import logging

from discord.ext import commands, tasks
from PIL import Image

from cogs.gcomp_scan import analyse, library
from utils.art_match import confident
from utils.site_api import SiteError, api, catalog

logger = logging.getLogger("gardentales.web_gcomp")


def scan_summary(scan, unreadable: int, recognised: int) -> dict:
    states = [c.state for c in scan.cards.values()]
    return {
        "slots": len(scan.cards), "open": states.count("available"), "ongoing": states.count("ongoing"),
        "cooldown": states.count("cooldown"), "recognised": recognised, "unknown": len(scan.pending),
        "unreadable": unreadable,
    }


def _picture(data_url: str) -> Image.Image:
    raw = base64.b64decode(data_url.split(",", 1)[-1])
    return Image.open(io.BytesIO(raw)).convert("RGB")


def _base(slot: dict):
    pts = slot.get("points")
    if pts is None:
        return None
    return pts // 2 if slot.get("gold") else pts


def same_picture_slots(label: dict, board: list[dict]) -> list[int]:
    """Other unknown board slots showing the picture a moderator just named (same points, confident match)."""
    named = next((s for s in board if s.get("slot") == label["slot"]), None)
    out = []
    for s in board:
        if s.get("slot") == label["slot"] or s.get("state") == "cooldown" or not s.get("image"):
            continue
        if (s.get("label") or "Unknown quest") != "Unknown quest":
            continue
        if named and _base(named) is not None and _base(s) is not None and _base(named) != _base(s):
            continue
        sugs = library.suggest(_picture(s["image"]), None, 2)
        if sugs and sugs[0][0] == label["name"] and confident(sugs):
            out.append(s["slot"])
    return out


class WebGcomp(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.enabled = importlib.util.find_spec("rapidocr_onnxruntime") is not None
        if not self.enabled:
            logger.warning("Screenshot reader not installed (requirements-screens.txt): website G-Comp posts will wait.")

    async def cog_load(self):
        if self.enabled:
            self.loop.start()

    async def cog_unload(self):
        self.loop.cancel()

    def _refresh_discord_board(self):
        board = self.bot.get_cog("GCompBoard")
        if board is not None:
            asyncio.create_task(board.refresh_all())

    async def read_batch(self, batch: dict) -> dict:
        """Reads one batch and saves the board; returns the body for gcomp-result."""
        scanner = self.bot.get_cog("GcompScan")
        if scanner is None:
            return {"id": batch["id"], "error": "The G-Comp scanner isn't loaded on the bot."}
        images = [base64.b64decode(b) for b in batch.get("images") or []]
        cat = await catalog.get()
        scan, unreadable, recognised = await asyncio.to_thread(analyse, images, cat.flowers, batch.get("by") or "website")
        if not scan.cards:
            return {"id": batch["id"], "error": "No quest cards found. Post screenshots of the G-Comp Quest tab, full screen."}
        await scanner.save(scan, replace=len(scan.cards) >= 60)  # also refreshes the Discord board
        return {"id": batch["id"], "result": scan_summary(scan, unreadable, recognised)}

    async def learn_labels(self, labels: list[dict]):
        board = (await api.get("gcomp-board")).get("slots", [])
        done = []
        for lab in labels:
            if lab.get("image"):
                try:
                    await asyncio.to_thread(library.add, _picture(lab["image"]), lab["name"], lab.get("flowerId"), "web")
                    copies = await asyncio.to_thread(same_picture_slots, lab, board)
                    if copies:
                        label = f"Harvest {lab['name']}" if lab.get("flowerId") else lab["name"]
                        await api.post("gcomp-name", {"slots": copies, "label": label, "flowerId": lab.get("flowerId")})
                        for s in board:
                            if s.get("slot") in copies:
                                s["label"] = label
                except Exception as e:
                    logger.warning(f"web G-Comp: couldn't learn '{lab.get('name')}': {e}")
            done.append(lab["id"])
        if done:
            await api.post("gcomp-labels-done", {"ids": [str(i) for i in done]})
            self._refresh_discord_board()

    @tasks.loop(seconds=15)
    async def loop(self):
        try:
            batch = (await api.get("next-gcomp")).get("batch")
            if batch:
                try:
                    body = await self.read_batch(batch)
                except Exception as e:
                    logger.exception("web G-Comp: reading a batch failed")
                    body = {"id": batch["id"], "error": f"The bot couldn't read it: {e}"[:300]}
                await api.post("gcomp-result", body)
                logger.info(f"web G-Comp batch {batch['id']}: {body.get('result') or body.get('error')}")
            labels = (await api.get("gcomp-labels")).get("labels", [])
            if labels:
                await self.learn_labels(labels)
        except SiteError as e:
            logger.debug(f"web G-Comp: {e}")

    @loop.before_loop
    async def before(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(WebGcomp(bot))
