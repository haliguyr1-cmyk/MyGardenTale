"""
utils/flower_vision.py

Shared Gemini Vision helper for reading flower names off "My Garden Tale"
gallery/collection screenshots (see cogs/flower_collection.py).

Mirrors the image-cleaning approach already used for promo-code screenshots
in cogs/garden_tales.py (open -> flatten alpha -> resize -> re-encode JPEG)
so Gemini gets a consistent, well-behaved image regardless of what format
Discord's CDN actually served the attachment as.

Supports multiple Gemini API keys for automatic rotation when one hits a
rate limit / quota error (HTTP 429 or a RESOURCE_EXHAUSTED response). Set:
    GOOGLE_API_KEY=...      (primary — GOOGLE_API_KEY1 also accepted)
    GOOGLE_API_KEY2=...     (optional extra key)
    GOOGLE_API_KEY3=...     (optional extra key)
    ...up to GOOGLE_API_KEY10
in your .env. Any number of extra keys can be added; only ones that are
actually set are used.
"""
import asyncio
import base64
import io
import json
import logging
import os
import re
import time
from typing import Optional

import aiohttp
from PIL import Image

logger = logging.getLogger("gardentales.flower_vision")


def _load_api_keys() -> list[str]:
    """
    Reads GOOGLE_API_KEY (or GOOGLE_API_KEY1) as the primary key, plus any
    GOOGLE_API_KEY2..GOOGLE_API_KEY10 that are set, in order, de-duplicated.
    """
    keys: list[str] = []
    seen: set[str] = set()

    primary = os.getenv("GOOGLE_API_KEY") or os.getenv("GOOGLE_API_KEY1")
    if primary and primary not in seen:
        keys.append(primary)
        seen.add(primary)

    for i in range(1, 11):
        key = os.getenv(f"GOOGLE_API_KEY{i}")
        if key and key not in seen:
            keys.append(key)
            seen.add(key)

    return keys


GOOGLE_API_KEYS = _load_api_keys()
GEMINI_MODEL = "gemini-flash-latest"  # auto-points to Google's current flash model; ~2wk notice before it changes
GEMINI_API_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"

# ── Loud startup fingerprint ────────────────────────────────────────────
# If you DON'T see this block in your console at bot startup, the bot is
# loading a different flower_vision.py than the one you think it is (stale
# copy elsewhere on the path, __pycache__, wrong working directory, etc).
print("=" * 70, flush=True)
print(f"[flower_vision] MODULE LOADED — build 2026-07-15b-model-latest-alias", flush=True)
print(f"[flower_vision] using Gemini model: {GEMINI_MODEL}", flush=True)
print(f"[flower_vision] file path: {__file__}", flush=True)
if GOOGLE_API_KEYS:
    print(f"[flower_vision] {len(GOOGLE_API_KEYS)} key(s) loaded: "
          + ", ".join(f"#{i+1} ...{k[-4:]}" for i, k in enumerate(GOOGLE_API_KEYS)), flush=True)
else:
    print("[flower_vision] NO API KEYS FOUND IN ENVIRONMENT", flush=True)
print("=" * 70, flush=True)

if GOOGLE_API_KEYS:
    masked = ", ".join(f"#{i + 1} ...{k[-4:]}" for i, k in enumerate(GOOGLE_API_KEYS))
    logger.info(f"[gemini] loaded {len(GOOGLE_API_KEYS)} API key(s): {masked}")
else:
    logger.warning("[gemini] no GOOGLE_API_KEY(s) found in environment")

# The gallery grid tops out at 9 cards (3x3) per screenshot.
MAX_CARDS_PER_SCREENSHOT = 9

# How long to wait after a quota/rate-limit hit before trying the next key,
# so we don't instantly hammer key #2 the moment key #1 gets 429'd (which
# just burns through key #2's quota too). Google sometimes sends a
# Retry-After header on 429s — if so we use whichever is longer.
QUOTA_BACKOFF_SECONDS = 4.0

# Shared across concurrent scans so once one screenshot discovers a key is
# out of quota, the rest start from the next key instead of re-discovering
# the same dead key over and over.
_current_key_index = 0
_key_index_lock = asyncio.Lock()


class FlowerVisionError(Exception):
    pass


def _mask_key(key: str) -> str:
    """Last 4 chars only, for safe-to-log identification (matches the AI Studio UI style)."""
    return f"...{key[-4:]}" if len(key) > 4 else "...?"


def _is_quota_error(status: int, body_text: str) -> bool:
    if status == 429:
        return True
    lowered = body_text.lower()
    return "resource_exhausted" in lowered or "quota" in lowered


def _is_invalid_key_error(status: int, body_text: str) -> bool:
    lowered = body_text.lower()
    if status == 400 and ("api_key_invalid" in lowered or "api key not valid" in lowered):
        return True
    if status == 401 and ("access_token_type_unsupported" in lowered or "unauthenticated" in lowered):
        return True
    return False


# Keys that come back API_KEY_INVALID are broken and will never start working —
# skip them permanently instead of re-trying them on every future call.
_dead_key_indices: set[int] = set()

# Keys that are temporarily unusable (quota/rate-limit or a transient 503)
# get a cooldown timestamp instead of a blocking sleep. This lets concurrent
# scans immediately hop to a *different* live key instead of all piling up
# on the same sleep(), which is what turned a handful of screenshots into a
# multi-minute scan.
_key_cooldown_until: dict[int, float] = {}

# How long a 503 ("model busy") cools a key down for before it's tried again.
# Much shorter than the quota backoff since 503s are usually transient.
UNAVAILABLE_BACKOFF_SECONDS = 2.0


def _next_live_index(start: int) -> Optional[int]:
    """Finds the next index (starting at `start`, wrapping around) that isn't
    permanently dead and isn't currently cooling down. Returns None if every
    key is dead. If every live key is cooling down, returns the one whose
    cooldown ends soonest so the caller can wait for just that long."""
    n = len(GOOGLE_API_KEYS)
    now = time.monotonic()

    for offset in range(n):
        idx = (start + offset) % n
        if idx in _dead_key_indices:
            continue
        if _key_cooldown_until.get(idx, 0.0) <= now:
            return idx

    live = [idx for idx in range(n) if idx not in _dead_key_indices]
    if not live:
        return None
    return min(live, key=lambda idx: _key_cooldown_until.get(idx, 0.0))


async def _call_gemini(payload: dict) -> dict:
    """
    POSTs to Gemini using the shared current key. If that key comes back
    rate-limited/out of quota, rotates to the next configured key and
    retries. If a key comes back invalid, it's permanently marked dead and
    skipped from then on. Raises FlowerVisionError once every key has been
    tried and none worked.
    """
    global _current_key_index

    if not GOOGLE_API_KEYS:
        raise FlowerVisionError(
            "No Gemini API key is set. Add GOOGLE_API_KEY to your .env — "
            "get one free at https://aistudio.google.com"
        )

    tried: set[int] = set()
    MAX_ATTEMPTS = len(GOOGLE_API_KEYS) * 3  # generous, but finite, retry budget for 503s
    attempts = 0

    async with aiohttp.ClientSession() as session:
        while True:
            attempts += 1
            if attempts > MAX_ATTEMPTS:
                raise FlowerVisionError(
                    "Gemini kept returning 'model busy' (503) across every key. Try again shortly."
                )
            async with _key_index_lock:
                key_index = _next_live_index(_current_key_index)

            if key_index is None:
                raise FlowerVisionError(
                    f"All {len(GOOGLE_API_KEYS)} configured Gemini API key(s) are invalid. "
                    f"Check them at https://aistudio.google.com/apikey"
                )

            # If the only "live" key right now is still cooling down, wait
            # just long enough for it (not a fixed sleep) — this only ever
            # blocks a task when literally nothing else is usable.
            now = time.monotonic()
            cooldown_remaining = _key_cooldown_until.get(key_index, 0.0) - now
            if cooldown_remaining > 0:
                print(f"[flower_vision] all live keys cooling down — waiting {cooldown_remaining:.1f}s "
                      f"for key #{key_index + 1}", flush=True)
                await asyncio.sleep(cooldown_remaining)

            key = GOOGLE_API_KEYS[key_index]
            print(f"[flower_vision] >>> calling Gemini with key #{key_index + 1}/{len(GOOGLE_API_KEYS)} "
                  f"({_mask_key(key)})", flush=True)
            logger.info(f"[gemini] using key #{key_index + 1}/{len(GOOGLE_API_KEYS)} ({_mask_key(key)})")
            url = GEMINI_API_URL
            headers = {"x-goog-api-key": key, "Content-Type": "application/json"}

            retry_after = None
            async with session.post(url, json=payload, headers=headers) as resp:
                if resp.status == 200:
                    print(f"[flower_vision] <<< key #{key_index + 1} SUCCESS (200)", flush=True)
                    return await resp.json()
                body_text = await resp.text()
                retry_after = resp.headers.get("Retry-After")
                print(f"[flower_vision] <<< key #{key_index + 1} FAILED — status {resp.status}: "
                      f"{body_text[:300]}", flush=True)

            is_unavailable = resp.status == 503

            if _is_invalid_key_error(resp.status, body_text):
                _dead_key_indices.add(key_index)
                print(f"[flower_vision] key #{key_index + 1} ({_mask_key(key)}) judged INVALID "
                      f"— marking dead, will not retry it again.", flush=True)
                logger.warning(
                    f"[gemini] key #{key_index + 1}/{len(GOOGLE_API_KEYS)} ({_mask_key(key)}) is INVALID "
                    f"— marking it permanently dead and skipping it from now on."
                )
                tried.add(key_index)
            elif _is_quota_error(resp.status, body_text) or is_unavailable:
                tried.add(key_index)
                delay = UNAVAILABLE_BACKOFF_SECONDS if is_unavailable else QUOTA_BACKOFF_SECONDS
                if retry_after:
                    try:
                        delay = max(delay, float(retry_after))
                    except ValueError:
                        pass
                _key_cooldown_until[key_index] = time.monotonic() + delay
                reason = "UNAVAILABLE (503, model busy)" if is_unavailable else "QUOTA/RATE-LIMITED"
                print(f"[flower_vision] key #{key_index + 1} ({_mask_key(key)}) judged {reason} "
                      f"— cooling it down for {delay:.1f}s and rotating to another key now.", flush=True)
                logger.warning(
                    f"[gemini] key #{key_index + 1}/{len(GOOGLE_API_KEYS)} ({_mask_key(key)}) is "
                    f"{reason.lower()} — cooling down for {delay:.1f}s, rotating."
                )
            else:
                print(f"[flower_vision] key #{key_index + 1} FAILED with an UNRECOGNIZED error type "
                      f"— raising immediately, no rotation.", flush=True)
                raise FlowerVisionError(f"Gemini API error {resp.status}: {body_text}")

            async with _key_index_lock:
                next_index = _next_live_index(key_index + 1)
                if next_index is not None and _current_key_index == key_index:
                    logger.info(
                        f"[gemini] switching key #{key_index + 1} → "
                        f"#{next_index + 1} ({_mask_key(GOOGLE_API_KEYS[next_index])})"
                    )
                    _current_key_index = next_index

            live_remaining = len(GOOGLE_API_KEYS) - len(_dead_key_indices)
            if live_remaining == 0:
                raise FlowerVisionError(
                    f"All {len(GOOGLE_API_KEYS)} Gemini API key(s) are invalid. "
                    f"Check them at https://aistudio.google.com/apikey"
                )
            if len(tried - _dead_key_indices) >= live_remaining and not is_unavailable:
                # Every live key has failed at least once with a non-transient
                # error in this call. For 503s we keep retrying (they're
                # expected to clear up on their own) up to the caller's patience;
                # for quota errors there's nothing left to try right now.
                raise FlowerVisionError(
                    f"All {len(GOOGLE_API_KEYS)} Gemini API key(s) are rate-limited or out of "
                    f"quota right now. Try again later."
                )
            continue


def _open_image_safe(image_bytes: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(image_bytes))
        img.load()  # force decode now so errors surface here, not later
        return img
    except Exception as exc:
        raise FlowerVisionError(f"Could not open the image: {exc}") from exc


def _reencode_for_gemini(img: Image.Image, max_dim: int = 1400, quality: int = 88) -> bytes:
    """Flatten transparency, downscale, and save as a clean baseline JPEG."""
    if img.mode in ("RGBA", "LA", "PA"):
        if img.mode == "PA":
            img = img.convert("RGBA")
        background = Image.new("RGB", img.size, (255, 255, 255))
        background.paste(img, mask=img.split()[-1])
        img = background
    elif img.mode != "RGB":
        img = img.convert("RGB")

    if img.width > max_dim or img.height > max_dim:
        img.thumbnail((max_dim, max_dim), Image.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, subsampling=0, progressive=False)
    return buf.getvalue()


PROMPT = f"""You are reading a screenshot from the mobile game "My Garden Tale",
specifically the Flower Gallery / collection screen. It shows a grid of up to
{MAX_CARDS_PER_SCREENSHOT} cards (usually 3 columns x 3 rows, but the last row
may be partial). Each card has:
  - a level number badge in the top-left corner
  - 1-3 star icons in the top-right corner
  - a flower/decoration illustration
  - the item's NAME printed in a solid off-white / cream banner directly
    UNDERNEATH the illustration

Read ONLY the name text in that off-white banner under each card, in
reading order: left-to-right, then top-to-bottom, row by row.

Ignore: the "Gallery" header, the "Flowers"/"Vase" tabs, the level/collection
progress bar at the top, the color-dot filter row and search bar at the
bottom, and the page indicator (e.g. "1/45").

Return ONLY valid JSON, no markdown, no extra commentary:
{{
  "card_count": <number of cards visible in the grid, 0-{MAX_CARDS_PER_SCREENSHOT}>,
  "names": ["Name 1", "Name 2", null, ...]
}}

Rules:
- "names" must have exactly "card_count" entries, in reading order.
- If a name is present but you genuinely cannot read it, use null for that
  slot rather than guessing.
- Preserve the name text as printed (capitalization, hyphens, spaces).
- Do not invent cards that aren't there.
"""


async def extract_flower_names(image_bytes: bytes) -> list[Optional[str]]:
    """
    Reads a single gallery screenshot and returns the list of flower/item
    names found, in reading order (top-to-bottom, left-to-right).
    Unreadable slots come back as None. Raises FlowerVisionError on failure.
    """
    img = _open_image_safe(image_bytes)
    clean_bytes = _reencode_for_gemini(img)
    b64_image = base64.standard_b64encode(clean_bytes).decode("utf-8")

    payload = {
        "contents": [
            {
                "parts": [
                    {"inline_data": {"mime_type": "image/jpeg", "data": b64_image}},
                    {"text": PROMPT},
                ]
            }
        ]
    }

    data = await _call_gemini(payload)

    try:
        raw_text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except (KeyError, IndexError) as e:
        raise FlowerVisionError(f"Unexpected Gemini response shape: {e}") from e

    raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
    raw_text = re.sub(r"\s*```$", "", raw_text)

    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as e:
        raise FlowerVisionError(f"Gemini didn't return valid JSON: {e}") from e

    names = parsed.get("names", [])
    cleaned = [n.strip() if isinstance(n, str) and n.strip() else None for n in names]
    return cleaned[:MAX_CARDS_PER_SCREENSHOT]