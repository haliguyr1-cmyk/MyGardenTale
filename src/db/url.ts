/**
 * Finds the Postgres connection string. Vercel's Neon integration names it DATABASE_URL, or with a
 * prefix of your choice (STORAGE_DATABASE_URL, NEON_POSTGRES_URL, STORAGE_URL…), so accept any of those.
 * The pooled connection is preferred over the *_UNPOOLED / *_NON_POOLING ones.
 */
export function databaseUrl(): string | undefined {
  const env = process.env;
  if (env.DATABASE_URL) return env.DATABASE_URL;
  if (env.POSTGRES_URL) return env.POSTGRES_URL;
  const isPg = (v: string | undefined) => !!v && /^postgres(ql)?:\/\//.test(v);
  const keys = Object.keys(env).filter((k) => isPg(env[k]));
  const pooled = keys.filter((k) => !/UNPOOLED|NON_POOLING|DIRECT/.test(k));
  const pick = (list: string[]) =>
    list.find((k) => /(^|_)DATABASE_URL$/.test(k)) ?? list.find((k) => /(^|_)POSTGRES_URL$/.test(k)) ?? list.find((k) => /_URL$/.test(k));
  const key = pick(pooled) ?? pick(keys);
  return key ? env[key] : undefined;
}
