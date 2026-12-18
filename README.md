# My Garden Tale — guild website and Discord bot

Website (installable on phones) and Discord bot for the MGT Queens guild in *My Garden Tale*.
Built the same way as the Plants on Fire site: a Next.js website on Vercel with a Postgres database,
and a Python bot on your PC that reads and writes everything through the website.

**Everyone (no login):** every flower in the game with its wiki picture and details, and who owns it.
Search by flower or owner, filter by rarity, season and colour.

**Guild members (Discord login):** G-Comp points and tiers, Players, Requests, Gift codes, the G-Comp quest
board (with who owns each flower to harvest), and **Me** to link your in-game name and tick your flowers.

**President / Vice President:** the Admin page (wiki sync, Excel import/export, fixing names, G-Comp link)
and the bot's admin commands. The role names are a setting (`ADMIN_ROLE_NAMES`).

## Where the data comes from

- **Flower names, pictures and details: the [My Garden Tale Wiki](https://mygardentale.wiki.gg/wiki/Flowers)**,
  re-read every day (and from Admin → *Sync from the wiki now* or `/flower_wiki_sync`).
  A flower renamed on the wiki keeps its owners and requests, and its old name keeps working in searches and scans.
  New wiki flowers appear by themselves. If the wiki is down or redesigned the sync stops and changes nothing.
- **G-Comp points and owners: this website.** Imported once from the old Google Sheet, then kept here.
  Members add their own flowers on the Me page: upload up to 50 gallery screenshots at once (the bot reads them and you tick what to keep), pick them by hand, or use `/flower_update_myflowers` in Discord.
  Website uploads are read by the bot on your PC, so it needs to be running (with `requirements-screens.txt` installed); uploads wait until it is.
- **Excel in and out:** Admin → *Upload and preview* (or `/flower_import`) reads a workbook in the old sheet's layout
  and shows what would change, then you pick **Merge** (adds only) or **Replace** (the file becomes the truth for owners
  and points; asks you to type REPLACE). *Download Excel* (or `/flower_export`) writes the same layout back, plus a
  sortable TABLE tab, so an export can be edited and re-imported.

## One-time setup

### 1. Discord: your existing bot application
1. https://discord.com/developers/applications → open the **same application your bot already uses**.
2. **OAuth2**: copy the **Client ID** (`AUTH_DISCORD_ID`) and **Reset Secret** → copy it (`AUTH_DISCORD_SECRET`).
   Add the redirect `https://my-garden-tale.vercel.app/api/auth/callback/discord`.
3. The bot token doesn't change. In Discord turn on **Settings → Advanced → Developer Mode**,
   then right-click your server → **Copy Server ID** (`DISCORD_GUILD_ID`).

### 2. Vercel: your existing `my-garden-tale` project
1. **Settings → Git**: connect it to the `MyGardenTale` GitHub repo (if it isn't already), production branch `main`.
2. **Settings → Build and Deployment → Framework Preset: Next.js** (it was a plain HTML page before).
3. **Storage → Create Database → Neon (Postgres)** and connect it to the project. Vercel adds `DATABASE_URL` itself.
   Tables are created automatically on every deploy.
4. **Settings → Environment Variables**, all from `.env.example`:
   `AUTH_SECRET` (run `npx auth secret`, or any 32+ random characters), `AUTH_DISCORD_ID`, `AUTH_DISCORD_SECRET`,
   `DISCORD_GUILD_ID`, `BOT_API_KEY` (any long random text), `CRON_SECRET` (another long random text),
   `SITE_URL=https://my-garden-tale.vercel.app`, optionally `SITE_NAME` and `ADMIN_DISCORD_IDS` (your own user id is a good safety net).
5. Redeploy. Open `https://my-garden-tale.vercel.app/api/health`: it lists any setting that's still missing.

The old site is kept in `legacy/old-site.html` for reference; Firebase isn't used any more.

### 3. The bot on your PC
1. Make a **new folder**, e.g. `C:\Bots\MyGardenTale`, and put this repo in it (GitHub → Code → Download ZIP and unzip,
   or `git clone`). Keep your old `C:\Bots\GardenTalesBot` until the new one works.
2. Copy into the new `bot` folder from the old one:
   - your `.env` → `bot\.env`, then add the new lines from `bot\.env.example`: `SITE_URL`, `BOT_API_KEY` (same as Vercel),
     `DISCORD_GUILD_ID`, `ADMIN_ROLE_NAMES`. Your `GOOGLE_API_KEY1`…`5` lines now all work for `/code`.
     `GOOGLE_SHEET_URL` and the Firebase lines aren't needed any more.
   - the `data` folder → `bot\data` (banner contest, plant game and the G-Comp board settings live there).
3. Double-click **`start-bot.bat`**. The first run makes the bot's own package folder (`bot\.venv`), installs everything,
   and sets up automatic updates from GitHub (sign in to GitHub if a window asks). Every later start pulls the latest
   version first. It restarts the bot if it stops; close the window to stop it.
4. In Discord run `/help`. The bot tells the website who has the President and Vice President roles within a few seconds.

### 4. Fill the website
1. Admin → **Sync from the wiki now** (about a minute). All the game's flowers appear, with pictures.
2. Google Sheet → **File → Download → Microsoft Excel (.xlsx)**, then Admin → **Upload and preview** → **Merge**.
   Sheet names are matched to wiki names regardless of word order or commas ("Moon, Peach" = "Peach Moon").
3. Admin → **Flowers not on the wiki**: any sheet name that matched nothing (a typo or an old name). Pick the wiki
   flower it really is and press Merge; its owners move over and the sheet spelling keeps working.
4. Members link their in-game name: website **Me** page, or `/link server:12 name:Rosie` in Discord.

## The G-Comp board from screenshots

Admins (President, Vice President) and moderators (`MOD_ROLE_NAMES` in `bot\.env`, default "Moderator")
rebuild the board from any phone: open G-Comp → **Quest**, take a screenshot, scroll down 9 cards, screenshot again
(8 screenshots cover all 66 slots), and post them with `/gcomp_scan` in Discord, or with **Post Quest-tab
screenshots** on the website's G-Comp page (pick them all at once; the bot reads them within about 15 seconds).

The bot reads every card's slot number, points, gold (double points), *Ongoing* and cooldown timers itself, and
saves the board to the website's database. The website's G-Comp page shows it with each card's picture and, for
harvest quests, which guild members own that flower. In Discord, `/gcomp channel` + `/gcomp post` (once) puts the
board in a channel, and it updates by itself after every scan.

The game doesn't print flower names on the cards, so the bot recognises the pictures. The first time it sees a
flower it asks: **Name the unknown cards** shows each picture with suggestions (only flowers worth the card's
points), or lets you type the name or a quest such as "Purchase VIP shop items". Naming one card fills in every
other copy of it on the board, and the bot remembers it for the next scans. On the website, moderators see a
name box under each unknown card that does the same. `/gcomp_learn_wiki` (President/VP)
also teaches it every flower's wiki picture. The memory lives in `bot\data\art_refs.*` on the bot's PC.

No Google Sheet or Android app is needed any more.

## Discord commands (`/help` lists them too)

| | |
|---|---|
| Flowers | `/flower_search`, `/flower_request`, `/requests`, `/request_done`, `/flower_update_myflowers` (screenshots), `/myflowers`, `/link`, `/unlink` |
| Guild | `/codes`, `/code` (screenshot → Gemini reads it), `/site` |
| Admins | `/admin_add @member` gives someone admin on the bot and website without the Discord role (also on the Admin page), `/admin_remove`, `/admins`, `/bot-reboot` (restarts the bot; `start-bot.bat` installs the latest version from GitHub as it starts) |
| Moderators | `/gcomp_scan` (Quest-tab screenshots → G-Comp board on the website and in Discord) |
| Christmas | Website **Xmas** tab (Dec 1 – Jan 6): an advent calendar that unlocks a new ornament each day, a tree to decorate, and **Post my tree**, which the bot puts in the tree channel with a 🎄 reaction for voting (posting again edits the same message). President/VP pick the channel once with `/christmas_channel #christmas-tree`. |
| Fun | `/oracle`, `/getinthevan`, `/fairygodmother`, the plant game, `!bannersubmit` (DM, banner contest) |
| President / VP | `/gcomp_scan`, `/gcomp channel/post/layout/status`, `/flower_import`, `/flower_export`, `/flower_wiki_sync`, `/gcomp_learn_wiki`, `/removecode`, `/setcodechannel`, `/setplantchannel`, `!bannercontest …` |

The old `!code`, `!codes` etc. still work. The banner contest stays on `!` commands because it uses images attached
to messages and DMs.

## Development
```
npm install
npm run dev        # website on http://localhost:3000 (needs AUTH_TRUST_HOST=true in .env)
npm test           # Excel, wiki and G-Comp parsers
TEST_DATABASE_URL=postgres://… npm run test:db   # import + wiki sync against a throwaway database (wipes it)
cd bot && python bot.py   # the bot
```
