/**
 * Finds the Postgres connection string. Vercel's Neon integration names it DATABASE_URL,
 * or with a custom prefix (e.g. STORAGE_DATABASE_URL / NEON_POSTGRES_URL), so accept those too.
 */
export function databaseUrl(): string | undefined {
  const env = process.env;
  if (env.DATABASE_URL) return env.DATABASE_URL;
  if (env.POSTGRES_URL) return env.POSTGRES_URL;
  const key = Object.keys(env).find((k) => /(^|_)DATABASE_URL$/.test(k) && env[k])
    ?? Object.keys(env).find((k) => /(^|_)POSTGRES_URL$/.test(k) && env[k]);
  return key ? env[key] : undefined;
}
