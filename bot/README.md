# My Garden Tales Bot

A standalone Discord bot for the *My Garden Tale* game community, split out
of the larger Curby bot. Includes:

- 🌸 `/flower_search` — look up a flower's point tier and current owners
- 🙋 `/flower_request` — publicly request a flower (quantity + fields/stalls/either)
- 🌱 Blue Leaf Sago Palm growing mini-game (`!setplantchannel`)
- 🎁 Garden Tales promo/gift code screenshot scanner (`!code`)
- 🌐 MGT Queens website integration via Firebase (`!MGT`, `!mgtcode`, ...)
- 🚐 "Get in the Van" / ✨ "Fairy Godmother" role commands

## Setup

1. **Install dependencies**
   ```
   pip install -r requirements.txt
   ```

2. **Copy your `.env`**
   ```
   cp .env.example .env
   ```
   Fill in `DISCORD_BOT_TOKEN` at minimum. `GOOGLE_SHEET_URL` and
   `GOOGLE_API_KEY` are optional depending on which features you use.

3. **⚠️ Bring over two utility files**
   Your uploads didn't include `utils/flower_sheet_parser.py` or
   `utils/google_drive_client.py` (they're imported by `flower_search.py`
   but weren't in the files you gave me). Placeholder versions are included
   here that raise a clear error — copy your originals from the Curby bot
   project into `utils/` to restore flower-sheet syncing.

   If you don't use the Google Sheet auto-sync at all, you can ignore this —
   `/sync_flowers_file` (manual .xlsx upload) still works without them, since
   the failure only happens if `GOOGLE_SHEET_URL` is set and a sync is
   attempted.

4. **Plant game images**
   Put your Blue Leaf Sago Palm stage images (`1.jpg` ... `10.jpg`) in:
   ```
   assets/plant/Blue Leaf Sago Palm/
   ```

5. **Firebase (optional, for MGT Queens website integration)**
   Place `firebase_credentials.json` in the bot's root folder and set
   `WEBSITE_URL` in `cogs/garden_tales_mgt.py`.

6. **Run**
   ```
   python main.py
   ```

## What changed from the original Curby cogs

- `/search_flower` renamed to **`/flower_search`**.
- New **`/flower_request`** slash command: pick a flower (autocomplete),
  a quantity (1–1000), and a delivery preference (Fields / Stalls / Either).
  Requests are stored in a new `garden_flower_requests` table and posted
  as a public embed so other players can see and fulfill them.
- Flower sheet sync now defaults to **once every 24 hours**
  (`FLOWER_SYNC_INTERVAL_MINUTES=1440`), instead of every 30 minutes.
  You can still force an instant re-sync with `/sync_flowers`.
- Fixed a bug in `plant_game.py` where the end-of-game embed referenced an
  undefined `top3` variable (now correctly uses the sorted waterers list).
- Database layer trimmed down to a minimal generic SQLite wrapper — this bot
  doesn't need the full Curby `servers`/`server_modules`/etc. schema, since
  each cog manages its own tables.
