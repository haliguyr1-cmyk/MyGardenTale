"use client";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { shrink } from "./GalleryUpload";

/** Admins/moderators: pick the Quest-tab screenshots of one board (up to `max`); they go to the bot as one scan. */
export function GcompUpload({ max }: { max: number }) {
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState("");
  const [error, setError] = useState("");

  async function send(body: FormData) {
    const res = await fetch("/api/gcomp-uploads", { method: "POST", body });
    const json = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(json.error ?? `Upload failed (${res.status}).`);
    return json as { batch: number };
  }

  async function upload(files: FileList | null) {
    if (!files?.length) return;
    setError("");
    const list = [...files].filter((f) => f.type.startsWith("image/"));
    if (list.length > max) {
      setError(`Pick at most ${max} screenshots (8 cover the whole board).`);
      return;
    }
    setBusy(true);
    let batch: number | null = null;
    try {
      for (const [i, f] of list.entries()) {
        setProgress(`Uploading ${i + 1} of ${list.length}…`);
        const body = new FormData();
        body.append("file", await shrink(f), `quest${i + 1}.jpg`);
        if (batch) body.append("batch", String(batch));
        batch = (await send(body)).batch;
      }
      const fin = new FormData();
      fin.append("batch", String(batch));
      fin.append("finish", "1");
      await send(fin);
      setProgress(`${list.length} screenshot${list.length === 1 ? "" : "s"} sent to the bot.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed.");
      setProgress("");
    }
    setBusy(false);
    if (input.current) input.current.value = "";
    router.refresh();
  }

  return (
    <div className="space-y-2">
      <label className={`btn cursor-pointer ${busy ? "pointer-events-none opacity-50" : ""}`}>
        📸 Post Quest-tab screenshots
        <input ref={input} type="file" accept="image/*" multiple className="hidden" disabled={busy} onChange={(e) => upload(e.target.files)} />
      </label>
      {progress && <p className="text-sm text-muted">{progress}</p>}
      {error && <p className="text-sm text-red-300">{error}</p>}
    </div>
  );
}
