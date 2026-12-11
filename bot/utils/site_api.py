"""
Talks to the website's /api/bot endpoints. The website keeps everything (flowers, owners,
players, requests, codes); the bot only needs SITE_URL and BOT_API_KEY, no database password.
"""
import time
from typing import Optional

import aiohttp

from config import Config
from utils.names import canonical_key


class SiteError(RuntimeError):
    """The website couldn't be reached or refused the bot's key."""


class SiteAPI:
    def __init__(self):
        self.session: Optional[aiohttp.ClientSession] = None

    def _session(self) -> aiohttp.ClientSession:
        if not Config.SITE_URL or not Config.BOT_API_KEY:
            raise SiteError("SITE_URL and BOT_API_KEY must be set in bot/.env (see .env.example).")
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(
                headers={"Authorization": f"Bearer {Config.BOT_API_KEY}"},
                timeout=aiohttp.ClientTimeout(total=60),
            )
        return self.session

    def _url(self, action: str) -> str:
        return f"{Config.SITE_URL.rstrip('/')}/api/bot/{action}"

    async def get(self, action: str, **params) -> dict:
        params = {k: str(v) for k, v in params.items() if v is not None}
        try:
            async with self._session().get(self._url(action), params=params) as r:
                if r.status == 401:
                    raise SiteError("The website rejected BOT_API_KEY: it must match the value in Vercel.")
                r.raise_for_status()
                return await r.json()
        except aiohttp.ClientError as e:
            raise SiteError(f"Couldn't reach the website ({e.__class__.__name__}).") from e

    async def get_bytes(self, action: str) -> bytes:
        try:
            async with self._session().get(self._url(action)) as r:
                if r.status == 401:
                    raise SiteError("The website rejected BOT_API_KEY: it must match the value in Vercel.")
                r.raise_for_status()
                return await r.read()
        except aiohttp.ClientError as e:
            raise SiteError(f"Couldn't reach the website ({e.__class__.__name__}).") from e

    async def post(self, action: str, body: dict) -> tuple[int, dict]:
        """Returns (status, json). 4xx answers carry {"error": "..."} written for the member."""
        try:
            async with self._session().post(self._url(action), json=body) as r:
                if r.status == 401:
                    raise SiteError("The website rejected BOT_API_KEY: it must match the value in Vercel.")
                if r.status >= 500:
                    raise SiteError(f"The website had an error ({r.status}). Try again in a minute.")
                try:
                    return r.status, await r.json()
                except Exception:
                    return r.status, {}
        except aiohttp.ClientError as e:
            raise SiteError(f"Couldn't reach the website ({e.__class__.__name__}).") from e

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()


api = SiteAPI()


class Catalog:
    """Every flower name the bot accepts (current names + old names + sheet spellings), cached 10 minutes."""

    def __init__(self):
        self.flowers: list[dict] = []          # [{id, name, points, trackable}]
        self.by_key: dict[str, dict] = {}       # canonical key -> flower (names and aliases)
        self.names: list[str] = []              # current names, sorted, for autocomplete
        self._at = 0.0

    async def get(self, force: bool = False) -> "Catalog":
        if force or not self.flowers or time.time() - self._at > 600:
            data = await api.get("catalog")
            flowers = data.get("flowers", [])
            by_id = {f["id"]: f for f in flowers}
            by_key: dict[str, dict] = {}
            for f in flowers:
                by_key.setdefault(canonical_key(f["name"]), f)
            for a in data.get("aliases", []):
                f = by_id.get(a["flowerId"])
                if f:
                    by_key.setdefault(canonical_key(a["name"]), f)
            self.flowers, self.by_key, self._at = flowers, by_key, time.time()
            self.names = sorted(f["name"] for f in flowers)
        return self

    def invalidate(self):
        self._at = 0.0


catalog = Catalog()


def autocomplete_names(names: list[str], current: str, limit: int = 25) -> list[str]:
    cur = current.lower().strip()
    if not cur:
        return names[:limit]
    starts = [n for n in names if n.lower().startswith(cur)]
    if len(starts) >= limit:
        return starts[:limit]
    words = cur.split()
    contains = [n for n in names if n not in starts and all(w in n.lower() for w in words)]
    return (starts + contains)[:limit]
