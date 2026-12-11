"use client";
import { useFormStatus } from "react-dom";
import type { ReactNode } from "react";

/** A submit button that says what's happening while its form is being sent. */
export function SubmitButton({ children, pending, className = "btn", name, value }: { children: ReactNode; pending?: string; className?: string; name?: string; value?: string }) {
  const s = useFormStatus();
  return <button className={className} disabled={s.pending} name={name} value={value}>{s.pending ? pending ?? "Working…" : children}</button>;
}
