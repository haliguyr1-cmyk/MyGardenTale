# cogs/web_uploads.py
"""
Reads gallery screenshots that members upload on the website's Me page (up to 50 at a time).

Every 15 seconds the bot asks the website for waiting screenshots, reads each one with the same free local
OCR and matching as /flower_update_myflowers (utils/flower_vision.py + cogs/flower_collection.py), and sends
back what it found: every card's name, the flower it matched, how sure the match is, and whether the card was
greyed out ("Not cultivated"). Nothing is saved to anyone's collection here: the member reviews the list on
the website and saves it there. If this PC is off, uploads simply wait on the website until it's back.
"""
import asyncio
import base64
import importlib.util
import logging

from discord.ext import commands, tasks

from cogs.flower_collection import SECONDARY_OCR_SCORE, build_sheet_index, match_against_sheet
from utils.site_api import SiteError, api, catalog

logger = logging.getLogger("gardentales.web_uploads")

PER_TICK = 10  # screenshots per 15-second check, so one big batch doesn't hold up the bot


async def read_screenshot(data: bytes, index: dict) -> list[dict]:
    """The cards on one gallery screenshot, matched against the website's flower names."""
    from utils.flower_vision import extract_flower_cards, extract_flower_name_alternates

    cards = await extract_flower_cards(data)
    out = []
    for i, card in enumerate(cards):
        if card["state"] == "empty":
            continue
        raw = card["name"]
        row, score = match_against_sheet(raw, index) if raw else (None, 0.0)
        if row is None and card["state"] == "owned":
            # The first reading matched nothing: try a few other contrast levels, as the Discord scan does.
            try:
                for alt in await extract_flower_name_alternates(data, i):
                    row, _ = match_against_sheet(alt, index)
                    if row:
                        score = SECONDARY_OCR_SCORE
                        break
            except Exception as e:
                logger.debug(f"alternate read failed: {e}")
        out.append({
            "state": card["state"], "raw": raw,
            "flowerId": row[0] if row else None, "name": row[1] if row else None, "score": round(float(score), 2),
        })
    return out


class WebUploads(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.enabled = importlib.util.find_spec("rapidocr_onnxruntime") is not None
        if not self.enabled:
            logger.warning("Screenshot reader not installed (requirements-screens.txt): website uploads will wait.")

    async def cog_load(self):
        if self.enabled:
            self.loop.start()

    async def cog_unload(self):
        self.loop.cancel()

    @tasks.loop(seconds=15)
    async def loop(self):
        for _ in range(PER_TICK):
            try:
                upload = (await api.get("next-upload")).get("upload")
            except SiteError as e:
                logger.debug(f"web uploads: {e}")
                return
            if not upload:
                return
            body: dict = {"id": upload["id"]}
            try:
                cat = await catalog.get()
                data = base64.b64decode(upload.get("image") or "")
                body["cards"] = await read_screenshot(data, build_sheet_index(cat.by_key))
            except Exception as e:
                logger.warning(f"web upload {upload['id']} couldn't be read: {e}")
                body["error"] = str(e)[:300] or "Couldn't read this screenshot."
            try:
                await api.post("upload-result", body)
            except SiteError as e:
                logger.warning(f"web upload {upload['id']}: couldn't send the result: {e}")
                return
            await asyncio.sleep(0)

    @loop.before_loop
    async def before_loop(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(WebUploads(bot))
