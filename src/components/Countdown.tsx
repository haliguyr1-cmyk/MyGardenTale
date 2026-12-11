"use client";
import { useEffect, useState } from "react";

/** "3h 12m", ticking once a minute. */
export function Countdown({ to }: { to: string }) {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    const tick = () => setNow(Date.now());
    tick();
    const id = setInterval(tick, 60_000);
    return () => clearInterval(id);
  }, []);
  if (now == null) return <span>…</span>;
  const ms = new Date(to).getTime() - now;
  if (ms <= 0) return <span>expired</span>;
  const m = Math.floor(ms / 60_000), d = Math.floor(m / 1440), h = Math.floor((m % 1440) / 60);
  return <span>{d ? `${d}d ` : ""}{h}h {m % 60}m</span>;
}
