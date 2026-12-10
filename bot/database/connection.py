# database/connection.py
"""
Lightweight async SQLite wrapper for the My Garden Tales bot.

This is intentionally minimal — this bot only needs generic execute /
fetch helpers. Each cog (currently just flower_search.py) is responsible
for creating whatever tables it needs in its own cog_load(), so there's
no shared DATABASE_SCHEMA to maintain here.
"""

import asyncio
import logging
from typing import Optional, List
from contextlib import asynccontextmanager

import aiosqlite

logger = logging.getLogger("gardentales.database")


class Database:
    """Async SQLite database handler"""

    def __init__(self, db_path: str = "data/garden_tales.db"):
        self.db_path = db_path.replace("sqlite+aiosqlite:///", "").replace("sqlite:///", "")
        self.connection: Optional[aiosqlite.Connection] = None
        self._lock = asyncio.Lock()

    async def connect(self):
        if self.connection:
            return
        logger.info(f"Connecting to database at {self.db_path}...")
        try:
            self.connection = await aiosqlite.connect(self.db_path)
            self.connection.row_factory = aiosqlite.Row
            await self.connection.execute("PRAGMA foreign_keys = ON")
            logger.info("Database connected!")
        except Exception as e:
            logger.error(f"Failed to connect to database: {e}")
            raise

    async def disconnect(self):
        if self.connection:
            await self.connection.close()
            self.connection = None
            logger.info("Database disconnected")

    async def ensure_connection(self):
        if not self.connection:
            logger.warning("Database not connected, attempting to connect...")
            await self.connect()

    # =============================
    # GENERIC QUERY METHODS
    # =============================

    async def execute(self, query: str, *args) -> aiosqlite.Cursor:
        await self.ensure_connection()
        async with self._lock:
            cursor = await self.connection.execute(query, args)
            await self.connection.commit()
            return cursor

    async def fetch_one(self, query: str, *args) -> Optional[tuple]:
        await self.ensure_connection()
        async with self._lock:
            cursor = await self.connection.execute(query, args)
            row = await cursor.fetchone()
            return tuple(row) if row else None

    async def fetch_all(self, query: str, *args) -> List[tuple]:
        await self.ensure_connection()
        async with self._lock:
            cursor = await self.connection.execute(query, args)
            rows = await cursor.fetchall()
            return [tuple(row) for row in rows]

    @asynccontextmanager
    async def get_session(self):
        await self.ensure_connection()
        try:
            yield self.connection
        except Exception as e:
            logger.error(f"Session error: {e}")
            raise
