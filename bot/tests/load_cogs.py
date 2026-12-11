"""Loads every cog the way main.py does (no Discord connection) and lists the commands."""
import asyncio, os, sys, logging
bot_dir = sys.argv[1]
sys.path.insert(0, bot_dir)
os.environ.setdefault("SITE_URL", "http://localhost:3999")
os.environ.setdefault("BOT_API_KEY", "x" * 20)
logging.basicConfig(level=logging.WARNING)
import main as m  # noqa: E402

async def run():
    bot = m.GardenTalesBot()
    await bot.__aenter__()
    bot.db = m.Database(":memory:")
    await bot.db.connect()
    await bot.load_cogs()
    print("cogs:", sorted(bot.cogs))
    slash = sorted(c.qualified_name for c in bot.tree.walk_commands())
    print(f"slash ({len(slash)}):", ", ".join(slash))
    prefix = sorted(c.qualified_name for c in bot.walk_commands())
    print(f"prefix ({len(prefix)}):", ", ".join(prefix))
    for c in bot.tree.walk_commands():
        if len(c.description) > 100:
            print("DESCRIPTION TOO LONG:", c.qualified_name)
    await bot.db.disconnect()
    await m.api.close()

asyncio.run(run())
