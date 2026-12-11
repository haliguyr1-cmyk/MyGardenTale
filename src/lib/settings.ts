import "server-only";
import { eq } from "drizzle-orm";
import { db, t } from "@/db";

export async function getSetting<T>(key: string): Promise<T | null> {
  try {
    const [row] = await db.select().from(t.settings).where(eq(t.settings.key, key));
    return (row?.value as T) ?? null;
  } catch {
    return null; // table not created yet
  }
}

export async function setSetting(key: string, value: unknown) {
  await db.insert(t.settings).values({ key, value })
    .onConflictDoUpdate({ target: t.settings.key, set: { value, updatedAt: new Date() } });
}
