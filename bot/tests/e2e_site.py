"""Drives the website through the bot's own SiteAPI client, like the Discord commands do."""
import asyncio, base64, io, os, sys
bot_dir = sys.argv[1]
sys.path.insert(0, bot_dir)
# A local or test website only: this writes test players, flowers, requests and codes.
os.environ["SITE_URL"] = os.environ.get("TEST_SITE_URL", "http://localhost:3999")
os.environ["BOT_API_KEY"] = os.environ.get("TEST_BOT_API_KEY", "testkey-1234567890abcdef")
if "vercel.app" in os.environ["SITE_URL"]:
    sys.exit("Refusing to write test data to a live site.")
from openpyxl import Workbook, load_workbook  # test-only dependency
from config import Config  # noqa: E402
Config.SITE_URL, Config.BOT_API_KEY = os.environ["SITE_URL"], os.environ["BOT_API_KEY"]
from utils.site_api import api, catalog, SiteError  # noqa: E402
from cogs.flower_collection import build_sheet_index, match_against_sheet  # noqa: E402

def sheet() -> bytes:
    wb = Workbook(); ws = wb.active; ws.title = "FLOWER LIST 28|30"
    rows = ["FLOWER + OWNER [30 GC PTS]", "Moon, Peach", "S12.Rosie", "S4.Curb Stomp X", None,
            "Silver White Spirea", "S12.Rosie", None, "FLOWER NO OWNER [28 GC PTS]", "Cinnabar Osmanthus", "Dusky Purple Bauhinia", "Dusky Purple Magnolia"]
    for i, v in enumerate(rows, 1):
        if v: ws.cell(i, 2, v)
    wb.create_sheet("GREENS").cell(1, 1, "Blue Leaf Sago Palm")
    b = io.BytesIO(); wb.save(b); return b.getvalue()

ok = lambda cond, msg: print(("PASS " if cond else "FAIL ") + msg) or cond
async def run():
    results = []
    s, b = await api.post("import", {"admin": False, "file": base64.b64encode(sheet()).decode(), "filename": "x.xlsx"})
    results.append(ok(s == 403, "non-admin import refused"))
    s, b = await api.post("import", {"admin": True, "discordId": "999", "file": base64.b64encode(sheet()).decode(), "filename": "QUEENS.xlsx"})
    results.append(ok(s == 200 and b["merge"]["flowersInFile"] == 6 and b["merge"]["ownersAdded"] == 3, f"import preview: {b.get('merge', b)}"))
    s, b2 = await api.post("import-apply", {"admin": True, "id": b["id"], "mode": "merge"})
    results.append(ok(s == 200 and b2["summary"]["ownersAdded"] == 3, f"merge applied: {b2}"))
    s, b3 = await api.post("import-apply", {"admin": True, "id": b["id"], "mode": "merge"})
    results.append(ok(s == 404, "same upload can't be applied twice"))

    cat = await catalog.get(force=True)
    results.append(ok(len(cat.flowers) == 6 and "Peach Moon" in cat.names, f"catalog names: {cat.names}"))
    f = (await api.get("flower", name="moon, peach"))["flower"]
    results.append(ok(f and f["points"] == 30 and len(f["owners"]) == 2, f"search by sheet spelling finds Peach Moon with 2 owners"))
    f = (await api.get("flower", name="cinnabar"))["flower"]
    results.append(ok(f and f["name"] == "Cinnabar Osmanthus", "unique partial name works"))
    f = (await api.get("flower", name="dusky purple"))["flower"]
    results.append(ok(f is None, "ambiguous partial name finds nothing (no guessing)"))

    s, b = await api.post("link", {"discordId": "111", "server": 12, "name": "rosie", "discordName": "Rosie"})
    results.append(ok(s == 200 and b["player"]["name"] == "Rosie" and b["flowers"] == 2, f"/link claims S12.Rosie with her 2 flowers: {b}"))
    s, b = await api.post("link", {"discordId": "222", "server": 12, "name": "Rosie"})
    results.append(ok(s == 409, "someone else can't take a linked name"))
    me = await api.get("me", discordId="111")
    owned = {x["id"] for x in me["flowers"]}

    # The scanner's matcher against the website catalog: exact, reordered, fuzzy, partial and ambiguous reads.
    idx = build_sheet_index(cat.by_key)
    row, score = match_against_sheet("Peach Moon", idx); results.append(ok(row and row[1] == "Peach Moon" and score == 1.0, "scan: exact"))
    row, score = match_against_sheet("Moon Peach", idx); results.append(ok(row and row[1] == "Peach Moon", "scan: word order"))
    row, score = match_against_sheet("Cinnabar Osmanthos", idx); results.append(ok(row and row[1] == "Cinnabar Osmanthus", "scan: OCR typo"))
    row, score = match_against_sheet("Silver White", idx); results.append(ok(row and row[1] == "Silver White Spirea", "scan: half a two-line name"))
    row, score = match_against_sheet("Dusky Purple", idx); results.append(ok(row is None, "scan: ambiguous half-name not guessed"))
    row, score = match_against_sheet("Blue Leaf Sago Palm", idx); results.append(ok(row and row[4] is False, "scan: greens recognised as not tracked"))

    cin = (await api.get("flower", name="Cinnabar Osmanthus"))["flower"]
    s, b = await api.post("own", {"discordId": "111", "flowerIds": [cin["id"]], "source": "scan"})
    me2 = await api.get("me", discordId="111")
    results.append(ok(s == 200 and len(me2["flowers"]) == len(owned) + 1, "scan save adds the flower"))
    s, b = await api.post("own", {"discordId": "333", "names": ["Peach Moon"]})
    results.append(ok(s == 403, "unlinked member is told to /link first"))

    s, b = await api.post("request", {"discordId": "111", "name": "Peach Moon", "quantity": 5, "delivery": "stalls"})
    rid = b.get("id")
    results.append(ok(s == 200 and b["flower"]["name"] == "Peach Moon", "request posted"))
    reqs = (await api.get("requests"))["requests"]
    results.append(ok(any(r["id"] == rid and r["requesterName"] == "S12.Rosie" for r in reqs), "request listed under the in-game name"))
    s, _ = await api.post("request-close", {"discordId": "222", "id": rid, "status": "filled"})
    results.append(ok(s == 404, "others can't close it"))
    s, _ = await api.post("request-close", {"discordId": "222", "id": rid, "status": "filled", "admin": True})
    results.append(ok(s == 200, "President/VP can close it"))

    s, _ = await api.post("code-add", {"trusted": True, "code": "golden2 oxalis", "rewards": "500 Ingots", "expiresAt": "2099-01-01T04:00:00+00:00", "kind": "cdkey", "window": "22:00–22:30 EST", "postedBy": "Rosie"})
    codes = (await api.get("codes"))["codes"]
    results.append(ok(s == 200 and codes[0]["kind"] == "cdkey" and codes[0]["window"].startswith("22:00"), "code saved with type and window"))
    from cogs.garden_tales import CodeStore, build_code_embed
    active = await CodeStore().get_active()
    emb = build_code_embed(active)
    results.append(ok(active[0]["window_start"] == "22:00" and active[0]["window_end"] == "22:30" and "golden2 oxalis" in str(emb.to_dict()), "Discord code board reads codes back from the website"))
    removed = await CodeStore().remove_by_code("golden2 oxalis")
    results.append(ok(removed and not (await api.get("codes"))["codes"], "/removecode removes it"))

    s, _ = await api.post("admin-roles", {"roleIds": ["5"], "userIds": ["111"], "roleNames": ["President", "Vice President"], "missing": [], "memberIds": ["111"]})
    results.append(ok(s == 200, "admin roles reported"))
    s, b = await api.post("missing-report", {"discordId": "111", "name": "Rosie", "names": ["Glowing Mystery Flower"]})
    results.append(ok(s == 200 and b["saved"] == 1, "missing-flower report saved"))

    data = await api.get_bytes("export")
    wb = load_workbook(io.BytesIO(data))
    results.append(ok("TABLE" in wb.sheetnames and "FLOWER LIST 30" in wb.sheetnames and "GREENS" in wb.sheetnames, f"export tabs: {wb.sheetnames}"))
    col_b = [c.value for c in wb["FLOWER LIST 30"]["B"] if c.value]
    results.append(ok("S12.Rosie" in col_b and "Peach Moon" in col_b, "export uses the sheet layout (names + S12.Owner)"))

    s, b = await api.post("gcomp-webhook", {"url": "https://example.com/x"})
    results.append(ok(s == 400, "G-Comp webhook must be an Apps Script link"))

    os.environ["BOT_API_KEY"] = "wrong"
    await api.close()
    Config.BOT_API_KEY = "wrong-key-xxxxxxxxxxxx"
    try:
        await api.get("catalog"); results.append(ok(False, "wrong key refused"))
    except SiteError as e:
        results.append(ok("BOT_API_KEY" in str(e), "wrong key refused with a clear message"))
    await api.close()
    print(f"\n{sum(results)}/{len(results)} passed")

asyncio.run(run())
