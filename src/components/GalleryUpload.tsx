"use client";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

/** Shrinks a screenshot to at most 1080 px wide (the scanner's reference size) as a JPEG. */
export async function shrink(file: File): Promise<Blob> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, 1080 / bitmap.width);
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  return new Promise((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("Couldn't read that picture"))), "image/jpeg", 0.9));
}

/** Pick up to `room` gallery screenshots; they upload one at a time and wait for the bot to read them. */
export function GalleryUpload({ room, max }: { room: number; max: number }) {
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState("");
  const [error, setError] = useState("");

  async function upload(files: FileList | null) {
    if (!files?.length) return;
    setError("");
    const list = [...files].filter((f) => f.type.startsWith("image/"));
    if (list.length > room) {
      setError(`You can add ${room} more screenshot${room === 1 ? "" : "s"} right now (${max} at a time). Pick fewer, or save the ones waiting first.`);
      return;
    }
    setBusy(true);
    let done = 0;
    for (const f of list) {
      setProgress(`Uploading ${done + 1} of ${list.length}…`);
      try {
        const body = new FormData();
        body.append("file", await shrink(f), f.name.replace(/\.\w+$/, "") + ".jpg");
        const res = await fetch("/api/uploads", { method: "POST", body });
        if (!res.ok) {
          setError((await res.json().catch(() => ({}))).error ?? `Upload failed (${res.status}).`);
          break;
        }
        done++;
      } catch (e) {
        setError(e instanceof Error ? e.message : "Upload failed.");
        break;
      }
    }
    setBusy(false);
    setProgress(done ? `${done} uploaded.` : "");
    if (input.current) input.current.value = "";
    router.refresh();
  }

  return (
    <div className="space-y-2">
      <label className={`btn cursor-pointer ${busy || room <= 0 ? "pointer-events-none opacity-50" : ""}`}>
        📸 Choose screenshots ({room} left)
        <input ref={input} type="file" accept="image/*" multiple className="hidden" disabled={busy || room <= 0} onChange={(e) => upload(e.target.files)} />
      </label>
      {progress && <p className="text-sm text-muted">{progress}</p>}
      {error && <p className="text-sm text-red-300">{error}</p>}
    </div>
  );
}

/** Refreshes the page every few seconds while screenshots are waiting to be read. */
export function RefreshWhileWaiting({ waiting }: { waiting: number }) {
  const router = useRouter();
  useEffect(() => {
    if (!waiting) return;
    const id = setInterval(() => router.refresh(), 6000);
    return () => clearInterval(id);
  }, [waiting, router]);
  return null;
}
