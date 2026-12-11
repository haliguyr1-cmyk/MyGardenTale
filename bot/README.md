# My Garden Tale bot

Started by `start-bot.bat` (one folder up), which updates it from GitHub, installs packages and restarts it if it stops.
Setup is in the main README. Settings go in `bot\.env` (copy `.env.example`); don't edit tracked files on the bot's PC,
because updates overwrite them.

```
bot/
  bot.py              start here
  main.py             loads the cogs, syncs slash commands, shared error messages
  config.py           reads bot/.env
  cogs/
    site.py           /site /help /link /unlink /myflowers, /flower_import /flower_export /flower_wiki_sync,
                      tells the website who the Presidents / Vice Presidents are
    flower_search.py  /flower_search /flower_request /requests /request_done
    flower_collection.py  /flower_update_myflowers (gallery screenshots → local OCR → website)
    reboot.py         /bot-reboot: closes the bot; start-bot.bat updates from GitHub and starts it again
    web_gcomp.py      reads G-Comp screenshots posted on the website and learns cards named there
    web_uploads.py    reads gallery screenshots members upload on the website's Me page (every 15 s, up to 10 per pass)
    garden_tales.py   /code /codes /removecode /setcodechannel (Gemini reads code screenshots; codes live on the website)
    gcomp_scan.py     /gcomp_scan (admins/moderators): G-Comp board from Quest-tab screenshots → website; /gcomp_learn_wiki
    gcomp_board.py    /gcomp channel|post|layout|status: posts that board in a channel and keeps it updated
    banner_contest.py !bannercontest … !bannersubmit (local database)
    plant_game.py     plant game (local)        garden_oracle.py  /oracle        roles.py  /getinthevan /fairygodmother
  utils/
    site_api.py       the website's /api/bot endpoints + the cached flower name list
    admin.py          who is an admin (ADMIN_ROLE_NAMES, default President and Vice President)
    names.py          flower name matching (same rules as the website)
    flower_vision.py  free local screenshot reader for the gallery (RapidOCR, from requirements-screens.txt)
    gcomp_vision.py   reads Quest-tab screenshots: slots, points, gold, ongoing, cooldowns, card pictures
    art_match.py      recognises flower pictures it has been taught (data/art_refs.*)
  database/           small local SQLite for the banner contest and plant game
  tests/              checks you can run on any computer (see below)
```

Checks: `python tests/load_cogs.py .` loads every cog without connecting to Discord; `python tests/test_vision.py` checks the gallery reader's card states and the G-Comp reading rules.
`python tests/e2e_site.py .` drives a running website (local or test) through the same calls the commands make;
it needs `pip install openpyxl` and writes test data, so never point it at the real site.
