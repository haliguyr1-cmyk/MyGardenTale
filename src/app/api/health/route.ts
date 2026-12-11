import { sql } from "drizzle-orm";
import { db } from "@/db";
import { databaseUrl } from "@/db/url";

// Setup check: lists which settings are missing (names only, never values) and whether the database answers.
export async function GET() {
  const required = ["DATABASE_URL", "AUTH_SECRET", "AUTH_DISCORD_ID", "AUTH_DISCORD_SECRET", "DISCORD_GUILD_ID", "BOT_API_KEY"];
  const missing = required.filter((k) => (k === "DATABASE_URL" ? !databaseUrl() : !process.env[k]));
  let database = "ok";
  try {
    await db.execute(sql`select count(*) from flowers`);
  } catch (e) {
    database = e instanceof Error ? e.message.slice(0, 200) : "error";
  }
  return Response.json({ ok: missing.length === 0 && database === "ok", missing, database });
}
