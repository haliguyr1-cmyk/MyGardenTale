import { drizzle } from "drizzle-orm/postgres-js";
import postgres from "postgres";
import * as schema from "./schema";
import { databaseUrl } from "./url";

// Connections are opened lazily, so builds work without a database; queries fail clearly instead.
const url = databaseUrl() ?? "postgres://missing-DATABASE_URL@localhost:1/none";

// Poolers (Neon, Supabase) need prepare:false.
const globalForDb = globalThis as unknown as { pg?: ReturnType<typeof postgres> };
const client = globalForDb.pg ?? postgres(url, { prepare: false, max: 5 });
if (process.env.NODE_ENV !== "production") globalForDb.pg = client;

export const db = drizzle(client, { schema });
export * as t from "./schema";
