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


if __name__ == "__main__":
    test_card_states()
    test_tidy()
    print("vision checks passed")
