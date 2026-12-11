"""Checks for the gallery reader that need no OCR model: card states and OCR tidy-ups.
Run: python tests/test_vision.py   (from the bot folder)"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw  # noqa: E402

from utils.flower_vision import _art_boxes, _tidy, card_state  # noqa: E402


def gallery(states: list[str]) -> Image.Image:
    """A fake 1080x2400 gallery page: bright colourful art for owned cards, dark for not cultivated, cream for empty."""
    img = Image.new("RGB", (1080, 2400), (250, 245, 235))
    d = ImageDraw.Draw(img)
    for box, state in zip(_art_boxes(1080, 2400), states):
        if state == "owned":
            d.rectangle(box, fill=(235, 120, 170))
        elif state == "not_cultivated":
            d.rectangle(box, fill=(95, 90, 110))
    return img


def test_card_states():
    want = ["owned", "owned", "not_cultivated", "owned", "not_cultivated", "not_cultivated", "empty", "empty", "empty"]
    img = gallery(want)
    got = [card_state(img, b) for b in _art_boxes(1080, 2400)]
    assert got == want, got


def test_tidy():
    assert _tidy("Forget-Me- Not") == "Forget-Me-Not"
    assert _tidy("Persimmon- red Kalanchoe") == "Persimmon-red Kalanchoe"
    assert _tidy("0range Garden Chrys") == "Orange Garden Chrys"
    assert _tidy("Pale lvory Cyrtanthus") == "Pale Ivory Cyrtanthus"
    assert _tidy("Blush Pink lace flower") == "Blush Pink lace flower"  # a real lowercase l stays





def test_gcomp_rules():
    from utils.art_match import confident
    from utils.gcomp_vision import Card, _fix_sequence
    from cogs.gcomp_scan import timer_minutes
    # Slots on one screen run in order: the readable ones fix the rest, and misreads are outvoted.
    cards = [Card(slot=s, state="available") for s in (None, None, 3, 4, None, 6, None, 8, None)]
    _fix_sequence(cards)
    assert [c.slot for c in cards] == list(range(1, 10))
    cards = [Card(slot=s, state="available") for s in (55, 56, None, 58, 59, 60, 6, 63, 63)]
    _fix_sequence(cards)
    assert [c.slot for c in cards] == list(range(55, 64))
    # Gold cards show double points.
    assert Card(slot=30, state="available", points=46, gold=True).base_points == 23
    assert timer_minutes("1h 10m 16s") == 71
    # Auto-fill only for a close match that is clearly ahead (same card: 0.07-0.46, other flowers: 0.54+).
    assert confident([("Jade Vase Spring", 1, 0.07), ("Other", 2, 0.5)])
    assert not confident([("Pink Orchid", 1, 0.45), ("Other", 2, 0.5)])
    assert not confident([("Far", 1, 0.7)])


if __name__ == "__main__":
    test_card_states()
    test_tidy()
    test_gcomp_rules()
    print("vision checks passed")
