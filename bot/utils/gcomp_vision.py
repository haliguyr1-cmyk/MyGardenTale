"""
Reads screenshots of the guild competition (G-Comp) Quest tab: 9 cards per screen, each with its slot
number, a picture, and either its points, "Ongoing" (someone took it) or a cooldown timer.

Free and local, like flower_vision.py: RapidOCR for the numbers and words, plain image maths for the rest.
Cards are found by the fixed colour of the gaps between them, so any scroll position works.
Calibrated on 1080-pixel-wide phone screenshots; other widths are scaled.

read_quest_screenshot(bytes) -> [Card, ...]   (only cards that are fully on screen)
"""
import io
import re
from dataclasses import dataclass, field
from typing import Optional

from PIL import Image

REF_W = 1080
# Card columns at 1080 px wide (left, right), measured on real screenshots.
COLUMNS = ((128, 377), (415, 664), (702, 951))
GAP_RGB = (246, 240, 224)      # the cream between cards
LIST_TOP, LIST_BOTTOM = 800, 1660  # the scrolling list area (1080x2340 reference)
MIN_CARD_H, MAX_CARD_H = 215, 250

_TIMER_RE = re.compile(r"(\d+)\s*h\s*(\d+)\s*m(?:\s*(\d+)\s*s)?", re.I)


@dataclass
class Card:
    slot: Optional[int]
    state: str                     # available | ongoing | cooldown
    points: Optional[int] = None   # as shown (gold cards show double)
    gold: bool = False             # gold border: double points
    timer: Optional[str] = None    # cooldown left, e.g. "1h 10m 16s"
    box: tuple = (0, 0, 0, 0)      # card position in the screenshot
    art: Optional[Image.Image] = field(default=None, repr=False)  # the picture, for matching

    @property
    def base_points(self) -> Optional[int]:
        if self.points is None:
            return None
        return self.points // 2 if self.gold else self.points


def _is_gap(px) -> bool:
    return all(abs(a - b) <= 4 for a, b in zip(px, GAP_RGB))


def _card_rows(img: Image.Image, scale: float) -> list[tuple[int, int]]:
    """(top, bottom) of every full card row, from the gap colour down the left edge of each column."""
    h = img.height
    top_lim, bot_lim = int(LIST_TOP * scale), min(h - 1, int(LIST_BOTTOM * scale))
    xs = [int((left + 8) * scale) for left, _ in COLUMNS]
    gap_rows = []
    for y in range(top_lim, bot_lim):
        # a gap row: the gap colour at the left edge of at least two columns
        if sum(_is_gap(img.getpixel((x, y))) for x in xs) >= 2:
            gap_rows.append(y)
    rows, start = [], None
    prev_gap = True
    gap_set = set(gap_rows)
    for y in range(top_lim, bot_lim + 1):
        gap = y in gap_set or y == bot_lim
        if prev_gap and not gap:
            start = y
        elif not prev_gap and gap and start is not None:
            if MIN_CARD_H * scale <= y - start <= MAX_CARD_H * scale:
                rows.append((start, y))
            start = None
        prev_gap = gap
    return rows


_engine = None


def _ocr(img: Image.Image, **kwargs) -> list[tuple[tuple, str, float]]:
    global _engine
    import numpy as np
    if _engine is None:
        from rapidocr_onnxruntime import RapidOCR
        _engine = RapidOCR()
    res, _ = _engine(np.array(img.convert("RGB")), **kwargs)
    out = []
    for box, text, conf in res or []:
        try:
            conf = float(conf)
        except (TypeError, ValueError):
            conf = 0.0
        out.append((box, (text or "").strip(), conf))
    return out


def _badge_digits(img: Image.Image, x0: int, y0: int, scale: float) -> Optional[Image.Image]:
    """The slot badge's number as solid black on white (the digits are cream with a thin dark outline,
    sitting in an orange circle), or None if the badge is empty."""
    import numpy as np
    cx, cy, r = x0 + int(44 * scale), y0 + int(41 * scale), int(25 * scale)
    a = np.asarray(img.crop((cx - r, cy - r, cx + r, cy + r)).convert("HSV")).astype(int)
    yy, xx = np.mgrid[0:2 * r, 0:2 * r]
    inside = (xx - r) ** 2 + (yy - r) ** 2 <= (r - 3) ** 2
    m = (a[..., 2] > 215) & (a[..., 1] < 90) & inside
    ys, xs = np.where(m)
    if len(xs) < 10:
        return None
    sub = m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return Image.fromarray(np.where(sub, 0, 255).astype(np.uint8)).convert("RGB")


def _digits_only(text: str) -> str:
    return re.sub(r"\D", "", text.translate(str.maketrans("OoIlＩ３", "001113")))


def _read_slot(img: Image.Image, x0: int, y0: int, scale: float) -> Optional[int]:
    """The slot number in the round badge at the card's top left. Two-digit numbers read reliably at a
    large size; a lone digit is too small for the text finder, so it is read directly from a short strip
    (RapidOCR skips text-finding for images 30 px tall or less)."""
    from PIL import ImageOps
    glyphs = _badge_digits(img, x0, y0, scale)
    if glyphs is None:
        return None
    big = ImageOps.expand(glyphs, border=12, fill=(255, 255, 255))
    big = big.resize((big.width * 4, big.height * 4), Image.LANCZOS)
    for _, text, _ in _ocr(big):
        d = _digits_only(text)
        if d and 1 <= int(d) <= 99:
            return int(d)
    h = 22
    short = glyphs.resize((max(8, round(glyphs.width * h / glyphs.height)), h), Image.LANCZOS)
    short = ImageOps.expand(short, border=(10, 4), fill=(255, 255, 255))
    for _, text, _ in _ocr(short, text_score=0.05):
        d = _digits_only(text)
        if d and 1 <= int(d) <= 99:
            return int(d)
    return None


def _read_points_direct(img: Image.Image, x0: int, y1: int, scale: float) -> Optional[int]:
    """Points when the normal read finds nothing (a lone digit such as 9): read the number next to the
    compass icon directly. The icon's edge can come out as a leading 1 or 3, so keep the last digit."""
    from PIL import ImageOps
    crop = img.crop((x0 + int(72 * scale), y1 - int(66 * scale), x0 + int(128 * scale), y1 - int(18 * scale)))
    h = 26
    crop = crop.resize((max(8, round(crop.width * h / crop.height)), h), Image.LANCZOS)
    crop = ImageOps.expand(crop, border=(8, 2), fill=(255, 247, 231))
    for _, text, _ in _ocr(crop, text_score=0.05):
        d = _digits_only(text)
        if d:
            # Two-digit points are already read by the normal pass, so only a lone digit gets here.
            return int(d[-1])
    return None


def _is_gold(img: Image.Image, x0: int, y0: int, y1: int, scale: float) -> bool:
    """Gold cards (double points) have a yellow inner edge: about (255, 238, 175) against the plain
    card's (255, 247, 231). Sampled just inside the left edge at several heights."""
    x = x0 + int(8 * scale)
    ys = [y0 + (y1 - y0) * k // 10 for k in range(3, 8)]
    yellow = sum(1 for y in ys if (lambda p: p[2] < 205 and p[0] - p[2] > 50)(img.getpixel((x, y))))
    return yellow >= 3


def read_quest_screenshot(data: bytes) -> list[Card]:
    img = Image.open(io.BytesIO(data)).convert("RGB")
    scale = img.width / REF_W
    cards: list[Card] = []
    for y0, y1 in _card_rows(img, scale):
        for left, right in COLUMNS:
            x0, x1 = int(left * scale), int(right * scale)
            slot = _read_slot(img, x0, y0, scale)
            strip = img.crop((x0, y1 - int(75 * scale), x1, y1))
            texts = [t for _, t, c in _ocr(strip.resize((strip.width * 2, strip.height * 2), Image.LANCZOS)) if t]
            joined = " ".join(texts)
            gold = _is_gold(img, x0, y0, y1, scale)
            card = Card(slot=slot, state="available", gold=gold, box=(x0, y0, x1, y1))
            timer = _TIMER_RE.search(joined.replace(" ", "")) or _TIMER_RE.search(joined)
            if "ngoing" in joined.lower():
                card.state = "ongoing"
            elif timer:
                card.state = "cooldown"
                card.timer = f"{timer.group(1)}h {timer.group(2)}m" + (f" {timer.group(3)}s" if timer.group(3) else "")
            else:
                nums = [int(n) for n in re.findall(r"\d+", joined) if 0 < int(n) <= 200]
                card.points = max(nums, key=nums.count) if nums else _read_points_direct(img, x0, y1, scale)
            if card.state != "cooldown":
                # The picture: the middle of the card, clear of the badge and the bottom strip.
                card.art = img.crop((x0 + int(30 * scale), y0 + int(55 * scale), x1 - int(30 * scale), y1 - int(78 * scale)))
            cards.append(card)
    _fix_sequence(cards)
    return cards


def _fix_sequence(cards: list[Card]):
    """Cards on one screen are consecutive slots (left to right, top to bottom). Every number that was
    read votes for where the sequence starts; the majority wins, filling gaps and overruling misreads."""
    votes: dict[int, int] = {}
    for i, c in enumerate(cards):
        if c.slot is not None:
            votes[c.slot - i] = votes.get(c.slot - i, 0) + 1
    if not votes:
        return
    start = max(votes, key=lambda k: (votes[k], -k))
    if start < 1:
        return
    for i, c in enumerate(cards):
        c.slot = start + i
