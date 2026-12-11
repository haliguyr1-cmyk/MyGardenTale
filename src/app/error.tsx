"use client";

export default function Error({ reset }: { error: Error; reset: () => void }) {
  return (
    <div className="mx-auto max-w-md space-y-3 pt-10 text-center">
      <h1 className="text-xl font-bold">Something went wrong loading this page</h1>
      <p className="text-muted">If the site was just set up, open <a className="underline" href="/api/health">/api/health</a> to see which settings are missing.</p>
      <button onClick={reset} className="btn">Try again</button>
    </div>
  );
}
