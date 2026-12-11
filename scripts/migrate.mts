// Runs on every Vercel build: creates/updates database tables before the site is built.
import "dotenv/config";
import { drizzle } from "drizzle-orm/postgres-js";
import { migrate } from "drizzle-orm/postgres-js/migrator";
import postgres from "postgres";
import { databaseUrl } from "../src/db/url";

const url = databaseUrl();
if (!url) {
  console.warn("[migrate] DATABASE_URL not set, skipping table setup");
  process.exit(0);
}
const client = postgres(url, { prepare: false, max: 1, onnotice: () => {} });
await migrate(drizzle(client), { migrationsFolder: "drizzle" });
console.log("[migrate] database tables are up to date");
await client.end();
