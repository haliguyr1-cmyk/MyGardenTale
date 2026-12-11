/** A flower picture from the wiki, or a placeholder when the wiki has none yet. */
export function FlowerImage({ src, alt, className = "" }: { src: string | null; alt: string; className?: string }) {
  return (
    <div className={`flex items-center justify-center overflow-hidden rounded-lg bg-black/25 ${className}`}>
      {src ? (
        // Wiki images are served by wiki.gg; plain <img> keeps them out of Vercel's image quota.
        <img src={src} alt={alt} loading="lazy" referrerPolicy="no-referrer" className="h-full w-full object-contain" />
      ) : (
        <span className="text-4xl opacity-60" aria-hidden>🌸</span>
      )}
    </div>
  );
}
