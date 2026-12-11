"""
utils/flower_vision.py

Local OCR replacement for the old Gemini Vision pipeline. No external API,
no API keys, no quota, no rate limits — everything runs on the bot's own
CPU via RapidOCR (ONNX runtime, no PyTorch/CUDA dependency, ~100MB install).

WHY NOT TESSERACT: tested against real "My Garden Tale" gallery screenshots
— it returns pure garbage on this font (stylized, outlined, on a textured
banner background), even with heavy preprocessing. Not viable.

WHY NOT EASYOCR: also accurate, but pulls in PyTorch as a dependency. A
plain `pip install easyocr` resolves PyTorch's CUDA build by default, which
means several GB of NVIDIA libraries downloaded and installed even though
this bot only ever runs OCR on CPU. If you specifically want to try EasyOCR
instead, install the CPU-only torch wheel FIRST so easyocr doesn't pull the
CUDA one:
    pip install torch --index-url https://download.pytorch.org/whl/cpu --user
    pip install easyocr --user
RapidOCR (what this file actually uses) has no such trap — it's ONNX-based
and CPU-only from the start.

    pip install rapidocr-onnxruntime --user

HOW THIS WORKS — grid cropping, not whole-image OCR:
Gemini used to "understand" the whole screenshot (ignore the header, tabs,
progress bar, filter dots, page counter — only read the name banner under
each card). Plain OCR has no such understanding; pointed at the full
screenshot it will happily also transcribe "Gallery", "41/41", level
numbers, etc. So instead this crops the screenshot down to the known
card-grid layout (calibrated against real 1080x2400 screenshots — see
GRID config below) and OCRs only each card's individual name-banner strip.

CAVEAT — layout is calibrated, not detected: the grid position/size below
was measured directly against real "My Garden Tale" screenshots (1080x2400,
confirmed stable across two different screens including one with a promo
banner overlay). It's expressed as fractions of the image's own width/height
so it should scale correctly to other resolutions with the *same aspect
ratio* (most Android phones). Very different aspect ratios (tablets,
iPhones with different notch/status-bar proportions, split-screen, etc.)
may need the GRID numbers retuned — if a server has users on noticeably
different devices and scan quality drops, that's the first place to check.
"""
import asyncio
import io
import logging
import re
from dataclasses import dataclass
from typing import Optional

from PIL import Image

logger = logging.getLogger("gardentales.flower_vision")

# The gallery grid tops out at 9 cards (3x3) per screenshot.
MAX_CARDS_PER_SCREENSHOT = 9

# RapidOCR occasionally merges two adjacent Title-Case words into one
# detection box with no space between them (e.g. "SoftYellow"). Flower
# names here are always Title Case, so splitting on a lowercase->uppercase
# transition safely recovers the missing space without risking false splits
# on normal words (no letter-case transition mid-word in this font).
_CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z])(?=[A-Z])")

# Known UI chrome that can bleed into a padded/empty grid cell (e.g. the
# bottom "Search" bar showing up under a screenshot with fewer than 9
# cards). Anything matching this gets dropped rather than treated as a
# flower name.
_UI_CHROME_DENYLIST = {
    "search", "gallery", "flowers", "vase", "collection",
}


def _tidy(name: str) -> str:
    """Fixes OCR slips seen on real gallery screenshots: a hyphen split across two lines
    ("Forget-Me- Not", "Persimmon- red"), a zero read for a capital O ("0range"), and a lowercase
    L read for the capital I of "Ivory"."""
    name = re.sub(r"(\w)- (\w)", r"\1-\2", name)
    name = re.sub(r"\b0(?=[a-z])", "O", name)
    name = re.sub(r"\blvory\b", "Ivory", name)
    return name


class FlowerVisionError(Exception):
    pass


# ── Grid calibration (fractions of image width/height) ─────────────────────
# Measured against real 1080x2400 "My Garden Tale" gallery screenshots.
@dataclass(frozen=True)
class _Grid:
    col_starts: tuple  # fraction of width, left edge of each column
    col_ends: tuple    # fraction of width, right edge of each column
    row_starts: tuple  # fraction of height, top edge of each row
    card_h: float       # fraction of height, full card height
    banner_rel_top: float  # fraction of card_h, where the name banner starts


GRID = _Grid(
    col_starts=(55 / 1080, 380 / 1080, 715 / 1080),
    col_ends=(360 / 1080, 690 / 1080, 1025 / 1080),
    row_starts=(715 / 2400, 1150 / 2400, 1585 / 2400),
    card_h=395 / 2400,
    banner_rel_top=250 / 395,  # start a bit earlier than the measured 285/395
)

# Extra bottom margin (fraction of card_h) added past the nominal card
# bottom, to avoid clipping a banner's second/third text line when it sits
# slightly lower than the row this card was calibrated against. There's a
# ~40px gap between rows at reference resolution, so this stays well clear
# of the next row's artwork.
_BANNER_BOTTOM_PAD = 25 / 395


def _cell_boxes(w: int, h: int) -> list[tuple[int, int, int, int]]:
    """Returns up to 9 (left, top, right, bottom) pixel boxes, one per
    banner region, in reading order (row-major, left-to-right)."""
    boxes = []
    for row_start_frac in GRID.row_starts:
        y0 = round((row_start_frac + GRID.card_h * GRID.banner_rel_top) * h)
        y1 = round((row_start_frac + GRID.card_h + _BANNER_BOTTOM_PAD) * h)
        for x0_frac, x1_frac in zip(GRID.col_starts, GRID.col_ends):
            x0 = round(x0_frac * w)
            x1 = round(x1_frac * w)
            boxes.append((x0, y0, x1, y1))
    return boxes


# ── Finding the cards on any screen shape ─────────────────────────────────
# The fixed GRID above only fits 1080x2400-shaped screens. Other phones and tablets put the cards
# elsewhere, so we look for them: the gallery background between cards is one cream colour, so
# full-width cream lines are the gaps between card rows, and cream columns inside a row are the
# gaps between cards. Sizes are in fractions of the image width, so any resolution works.
_GAP_RGB = (245, 240, 222)
_GAP_TOLERANCE = 16


def _gap_runs(mask) -> list[tuple[int, int]]:
    out, start = [], None
    for i, v in enumerate(list(mask) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start, i))
            start = None
    return out


def _between(gaps, lo: float, hi: float) -> list[tuple[int, int]]:
    return [(a[1], b[0]) for a, b in zip(gaps, gaps[1:]) if lo <= b[0] - a[1] <= hi]


def _grid_in(cream, left: int, right: int):
    """Card rows and the 3 card columns inside the game area [left, right), or None."""
    gw = right - left
    row_frac = cream[:, left + int(gw * 0.06):right - int(gw * 0.06)].mean(axis=1)
    rows = _between(_gap_runs(row_frac > 0.8), gw * 0.30, gw * 0.45)
    for y0, y1 in rows:
        inset = (y1 - y0) // 8
        col_frac = cream[y0 + inset:y1 - inset, left:right].mean(axis=0)
        found = _between(_gap_runs(col_frac > 0.8), gw * 0.22, gw * 0.34)
        if len(found) == 3 and 1.15 <= (y1 - y0) / (found[0][1] - found[0][0]) <= 1.5:
            return rows, [(x0 + left, x1 + left) for x0, x1 in found]
    return None


def find_cards(img: Image.Image) -> Optional[list[tuple[int, int, int, int]]]:
    """The 9 card rectangles (left, top, right, bottom) in reading order, or None if the grid
    isn't recognisable (then the calibrated GRID is used). Rows the screen leaves empty (last
    page) are filled in at the same spacing."""
    import numpy as np

    a = np.asarray(img.convert("RGB")).astype(np.int16)
    h, w, _ = a.shape
    cream = np.abs(a - np.array(_GAP_RGB, dtype=np.int16)).max(axis=2) <= _GAP_TOLERANCE
    found = _grid_in(cream, 0, w)
    if not found:
        # Tablets show the game with bars down the sides: look only between the bars.
        cream_cols = np.where(cream.mean(axis=0) > 0.1)[0]
        if len(cream_cols) >= w * 0.3:
            found = _grid_in(cream, int(cream_cols[0]), int(cream_cols[-1]) + 1)
    if not found:
        return None
    rows, cols = found
    # Keep rows evenly spaced from the first card row; fill in missing ones.
    card_h = rows[0][1] - rows[0][0]
    pitch = rows[1][0] - rows[0][0] if len(rows) > 1 and rows[1][0] - rows[0][0] < card_h * 1.3 else round(card_h * 1.1)
    tops = [rows[0][0] + i * pitch for i in range(3)]
    if tops[-1] + card_h > h + card_h * 0.2:
        return None
    return [(x0, y, x1, y + card_h) for y in tops for x0, x1 in cols]


# Where the name banner and the picture sit inside a found card, as fractions of the card's size
# (from the same 1080x2400 screenshots the GRID was measured on; the banner crop runs a bit past
# the card's bottom so a third text line isn't clipped).
_BANNER_TOP, _BANNER_BOTTOM = 0.608, 1.345
_ART_TOP, _ART_BOTTOM, _ART_SIDE = 0.087, 0.608, 0.065


def _boxes_for(img: Image.Image) -> tuple[list, list]:
    """(banner boxes, picture boxes) for the 9 cards, found on the screenshot or from the GRID."""
    w, h = img.size
    cards = find_cards(img)
    if not cards:
        return _cell_boxes(w, h), _art_boxes(w, h)
    banners, arts = [], []
    for x0, y0, x1, y1 in cards:
        ch, cw = y1 - y0, x1 - x0
        banners.append((x0, round(y0 + _BANNER_TOP * ch), x1, min(h, round(y0 + _BANNER_BOTTOM * ch))))
        arts.append((round(x0 + _ART_SIDE * cw), round(y0 + _ART_TOP * ch), round(x1 - _ART_SIDE * cw), round(y0 + _ART_BOTTOM * ch)))
    return banners, arts


# ── OCR engine (lazy singleton — model load is expensive, do it once) ──────
_engine = None
_engine_lock = None


def _get_engine():
    global _engine
    if _engine is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as e:
            raise FlowerVisionError(
                "rapidocr-onnxruntime isn't installed. Run: "
                "pip install rapidocr-onnxruntime --user"
            ) from e
        logger.info("[flower_vision] loading RapidOCR engine (first call only)...")
        _engine = RapidOCR()
    return _engine


def _open_image_safe(image_bytes: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        img.load()
        return img
    except Exception as exc:
        raise FlowerVisionError(f"Could not open the image: {exc}") from exc


def _run_ocr_and_parse(engine, crop: Image.Image, min_confidence: Optional[float] = None) -> Optional[str]:
    """Runs OCR on a single crop and reassembles the detections into a name
    string (or None if nothing was found/usable). Shared by the normal pass
    and the contrast-boosted retry below.

    min_confidence: if set, any detection below this score is dropped
    entirely rather than included in the assembled name. Left unset (None)
    for the normal pass, which has proven reliable on its own; used on the
    contrast-retry pass, where the failure mode is different — instead of
    finding nothing, it sometimes confidently-looking-but-wrong garbles a
    word (e.g. 'enuedwen' for 'Campanula'). Reporting that as if it were a
    real (if unmatched) read is actively misleading — better to fall back
    to the honest "couldn't read this card" than a low-confidence guess."""
    import numpy as np

    result, _ = engine(np.array(crop))
    if not result:
        return None

    # result items: [ [ [x,y]*4 ], text, confidence ]. Sort by vertical
    # center first (line order), then horizontal position (word order).
    def sort_key(item):
        box_pts = item[0]
        y_center = sum(p[1] for p in box_pts) / 4
        x_left = min(p[0] for p in box_pts)
        return (round(y_center / 15), x_left)  # bucket into ~line rows

    ordered = sorted(result, key=sort_key)
    words = []
    for item in ordered:
        text = (item[1] or "").strip()
        try:
            confidence = float(item[2]) if len(item) > 2 else 1.0  # rapidocr 1.2 returns it as text
        except (TypeError, ValueError):
            confidence = 0.0
        if not text:
            continue
        if min_confidence is not None and confidence < min_confidence:
            continue
        # Recover missing spaces from merged Title-Case detections.
        for piece in _CAMEL_SPLIT_RE.split(text):
            piece = piece.strip()
            if not piece or piece.lower() in _UI_CHROME_DENYLIST:
                continue
            if piece.isdigit():
                # A level-number badge bleeding in from the corner of a
                # (Vase-tab-style) card, not part of the name.
                continue
            words.append(piece)
    if not words:
        return None

    name = _tidy(" ".join(words))
    # Reject noise (stray single letters/icons picked up from blank/empty
    # grid slots) rather than reporting a bogus 1-2 char "name".
    if len(re.sub(r"[^A-Za-z]", "", name)) < 3:
        return None
    return name


# Some card styles (seen so far on "special"/high-rarity cards with a
# rose/pink theme instead of the standard purple-tan) render the name
# banner text with much lower contrast against its background than usual —
# low enough that RapidOCR's detector finds nothing at all, not even
# garbled text. A flat contrast boost reliably recovers these without
# affecting normal high-contrast cards (verified: doesn't change the result
# on cards that already read correctly), so it's used as a second pass
# whenever the plain crop comes back empty, rather than unconditionally on
# every cell (keeps the common case fast).
_LOW_CONTRAST_RETRY_FACTOR = 2.5

# Minimum per-detection confidence to trust on the contrast-retry pass.
# Legitimate recoveries (e.g. the "Sophora Moon" pink-card case) score
# 0.9+; garbled misreads on cards that resist this technique (thin/wispy
# art styles bleeding into the banner) have scored as low as 0.51 in
# testing. Below this, treat it the same as finding nothing at all.
_RETRY_MIN_CONFIDENCE = 0.75


def _ocr_cell(engine, img: Image.Image, box: tuple[int, int, int, int]) -> Optional[str]:
    """OCRs one banner crop, retrying with a contrast boost if the first
    pass finds nothing. Returns None if nothing was detected either way —
    this doubles as "no card in this grid slot"."""
    from PIL import ImageEnhance

    crop = img.crop(box)
    name = _run_ocr_and_parse(engine, crop)
    if name is not None:
        return name

    boosted = ImageEnhance.Contrast(crop).enhance(_LOW_CONTRAST_RETRY_FACTOR)
    return _run_ocr_and_parse(engine, boosted, min_confidence=_RETRY_MIN_CONFIDENCE)


# A flower you haven't grown yet shows greyed out ("Not cultivated"): the card art is much darker.
# Measured on real 1080x2400 screenshots: owned cards average brightness 200-240, not-cultivated
# ones 100-127, and an empty slot (last page) is near-white with almost no colour.
_NOT_CULTIVATED_MAX_BRIGHTNESS = 160
_EMPTY_MIN_BRIGHTNESS = 235
_EMPTY_MAX_SATURATION = 40


def _art_boxes(w: int, h: int) -> list[tuple[int, int, int, int]]:
    """The picture part of each card (above the name banner), inset from the card edge."""
    boxes = []
    for row_start_frac in GRID.row_starts:
        y0 = round(row_start_frac * h + 40 * h / 2400)
        y1 = round((row_start_frac + GRID.card_h * GRID.banner_rel_top) * h)
        for x0_frac, x1_frac in zip(GRID.col_starts, GRID.col_ends):
            boxes.append((round(x0_frac * w + 20 * w / 1080), y0, round(x1_frac * w - 20 * w / 1080), y1))
    return boxes


def card_state(img: Image.Image, art_box: tuple[int, int, int, int]) -> str:
    """'owned', 'not_cultivated' or 'empty' for one card, from the brightness and colour of its picture."""
    from PIL import ImageStat

    hsv = img.crop(art_box).convert("HSV")
    sat, _, val = (ImageStat.Stat(hsv.getchannel(c)).mean[0] for c in ("S", "H", "V"))
    if val >= _EMPTY_MIN_BRIGHTNESS and sat <= _EMPTY_MAX_SATURATION:
        return "empty"
    if val < _NOT_CULTIVATED_MAX_BRIGHTNESS:
        return "not_cultivated"
    return "owned"


def _run_cards_sync(image_bytes: bytes) -> list[dict]:
    engine = _get_engine()
    img = _open_image_safe(image_bytes).convert("RGB")
    w, h = img.size

    cards: list[dict] = []
    banners, arts = _boxes_for(img)
    for box, art in zip(banners, arts):
        state = card_state(img, art)
        name = None
        if state != "empty":
            try:
                name = _ocr_cell(engine, img, box)
            except Exception as e:
                logger.warning(f"[flower_vision] OCR failed on cell {box}: {e}")
        cards.append({"name": name, "state": state})
    return cards[:MAX_CARDS_PER_SCREENSHOT]


def _run_ocr_sync(image_bytes: bytes) -> list[Optional[str]]:
    names = [c["name"] for c in _run_cards_sync(image_bytes)]

    if all(n is None for n in names):
        raise FlowerVisionError(
            "Couldn't find any flower cards in this screenshot. It needs to be a screenshot of "
            "Gallery → Flowers showing the cards. If it is and this keeps happening, ping an admin."
        )

    return names[:MAX_CARDS_PER_SCREENSHOT]


async def extract_flower_cards(image_bytes: bytes) -> list[dict]:
    """Like extract_flower_names, but each card also says whether you own it:
    [{"name": "Peach Moon" | None, "state": "owned" | "not_cultivated" | "empty"}, ...]."""
    cards = await asyncio.to_thread(_run_cards_sync, image_bytes)
    if all(c["name"] is None for c in cards):
        raise FlowerVisionError(
            "Couldn't find any flower cards in this screenshot. It needs to be a screenshot of "
            "Gallery → Flowers showing the cards. If it is and this keeps happening, ping an admin."
        )
    return cards


async def extract_flower_names(image_bytes: bytes) -> list[Optional[str]]:
    """
    Reads a single gallery screenshot and returns the list of flower/item
    names found, in reading order (top-to-bottom, left-to-right).
    Unreadable/empty slots come back as None. Raises FlowerVisionError on
    failure. This is a drop-in replacement for the old Gemini-based
    function — same signature, same behavior contract.
    """
    return await asyncio.to_thread(_run_ocr_sync, image_bytes)


# ── Secondary-opinion re-OCR for cards that failed to match anything ───────
# Deliberately NOT run automatically for every card — this is meant to be
# called by flower_collection.py only for the small fraction of cards whose
# primary reading didn't resolve to a real flower name, using the sheet's
# own catalog as a "dictionary" to validate each alternate against. Costs a
# few extra OCR calls, but only for the cards that already failed, not
# every card in every scan.
_ALTERNATE_CONTRAST_LEVELS = (1.8, 3.0, 4.0, 5.5)
_ALTERNATE_MIN_CONFIDENCE = 0.55  # looser than the primary retry — the
# caller is expected to validate the result against a known-name catalog
# before trusting it, so a lower floor here just means "worth trying",
# not "worth believing on its own".


def _ocr_cell_alternates_sync(
    image_bytes: bytes, cell_index: int
) -> list[str]:
    """Re-OCRs one specific card across several distinct contrast levels
    (plus a grayscale pass) and returns every distinct, non-trivial reading
    produced — in the order tried, so the caller can validate each against
    a known catalog and stop at the first hit. Deliberately does NOT try to
    pick a "best" one itself; without a dictionary to check against, there's
    no reliable way to know which reading (if any) is correct."""
    from PIL import ImageEnhance

    engine = _get_engine()
    img = _open_image_safe(image_bytes)
    boxes, _ = _boxes_for(img)
    if cell_index >= len(boxes):
        return []

    crop = img.crop(boxes[cell_index])
    candidates: list[str] = []
    seen: set[str] = set()

    def add(name: Optional[str]):
        if name and name.lower() not in seen:
            seen.add(name.lower())
            candidates.append(name)

    for level in _ALTERNATE_CONTRAST_LEVELS:
        boosted = ImageEnhance.Contrast(crop).enhance(level)
        add(_run_ocr_and_parse(engine, boosted, min_confidence=_ALTERNATE_MIN_CONFIDENCE))

    grayscale = crop.convert("L").convert("RGB")
    add(_run_ocr_and_parse(engine, grayscale, min_confidence=_ALTERNATE_MIN_CONFIDENCE))

    return candidates


async def extract_flower_name_alternates(image_bytes: bytes, cell_index: int) -> list[str]:
    """
    Public entry point for the secondary-opinion re-OCR described above.
    cell_index is 0-8, matching the position in extract_flower_names()'s
    returned list. Returns a list of distinct alternate readings (possibly
    empty) — none of these are validated against anything; the caller
    should check each against a known-names catalog and use the first
    one that actually matches something real.
    """
    return await asyncio.to_thread(_ocr_cell_alternates_sync, image_bytes, cell_index)