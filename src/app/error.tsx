"use client";
import { useEffect } from "react";

/** A newer version of the site was published while this page was open: its old files are gone. */
const STALE = /ChunkLoadError|Loading chunk|Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module/i;

export default function Error({ error }: { error: Error & { digest?: string }; reset: () => void }) {
  const stale = STALE.test(`${error.name} ${error.message}`);

  useEffect(() => {
    // Tell the admins (Admin page → Recent page errors). Server crashes are recorded on the server already.
    if (!error.digest) {
      const body = JSON.stringify({ path: location.pathname, message: `${error.name}: ${error.message}`.slice(0, 500) });
      try {
        navigator.sendBeacon?.("/api/client-error", new Blob([body], { type: "application/json" }));
      } catch {}
    }
    // An old copy of the page after an update: reload once, automatically.
    if (stale) {
      try {
        if (!sessionStorage.getItem("mgt-reloaded")) {
          sessionStorage.setItem("mgt-reloaded", "1");
          location.reload();
        }
      } catch {}
    }
  }, [error, stale]);

  return (
    <div className="mx-auto max-w-md space-y-3 pt-10 text-center">
      <h1 className="text-xl font-bold">{stale ? "Loading the new version…" : "Something went wrong loading this page"}</h1>
      <p className="text-muted">Reloading usually fixes it. If it keeps happening, tell an admin: the reason is saved for them.</p>
      {error.digest && <p className="text-xs text-muted">Error code {error.digest}</p>}
      <div className="flex justify-center gap-2">
        <button onClick={() => location.reload()} className="btn">Reload the page</button>
        <button onClick={() => location.assign("/")} className="btn-ghost">Go to the start page</button>
      </div>
    </div>
  );
}
