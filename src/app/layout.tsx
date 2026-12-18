import type { Metadata, Viewport } from "next";
import Link from "next/link";
import { getViewer } from "@/lib/session";
import { SITE_NAME } from "@/lib/site";
import { isChristmasSeason } from "@/lib/christmas";
import { loginWithDiscord, logout } from "./actions";
import { RegisterSW } from "./register-sw";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: `${SITE_NAME} · My Garden Tale`, template: `%s · ${SITE_NAME}` },
  description: "Every My Garden Tale flower, who owns it, and the guild's tools.",
  appleWebApp: { capable: true, title: SITE_NAME, statusBarStyle: "black-translucent" },
};

export const viewport: Viewport = { themeColor: "#1a1008", width: "device-width", initialScale: 1, viewportFit: "cover" };

const publicNav = [{ href: "/", label: "Flowers", icon: "🌸" }];
const memberNav = [
  { href: "/", label: "Flowers", icon: "🌸" },
  { href: "/guild", label: "Guild", icon: "👑" },
  { href: "/requests", label: "Requests", icon: "🙋" },
  { href: "/codes", label: "Codes", icon: "🎁" },
  { href: "/gcomp", label: "G-Comp", icon: "🏆" },
  { href: "/me", label: "Me", icon: "🌱" },
];

export default async function RootLayout({ children }: LayoutProps<"/">) {
  const viewer = await getViewer();
  // The Christmas tab joins the menu from December 1 to January 6 (the page itself is at /christmas all year).
  const nav = viewer
    ? (isChristmasSeason() ? [...memberNav.slice(0, 1), { href: "/christmas", label: "Xmas", icon: "🎄" }, ...memberNav.slice(1)] : memberNav)
    : publicNav;
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col">
        <header className="sticky top-0 z-10 border-b border-gold/25 bg-background/90 pt-[env(safe-area-inset-top)] backdrop-blur">
          <div className="mx-auto flex max-w-6xl items-center gap-3 px-4 py-3">
            <Link href="/" className="flex items-center gap-2">
              <img src="/icon.svg" alt="" className="h-7 w-7" />
              <span className="display text-sm text-gold sm:text-base">{SITE_NAME}</span>
            </Link>
            <nav className="ml-4 hidden gap-1 md:flex">
              {nav.map((n) => (
                <Link key={n.href} href={n.href} className="rounded-md px-3 py-1.5 text-sm text-parchment/85 hover:bg-white/5">{n.label}</Link>
              ))}
            </nav>
            <div className="ml-auto flex items-center gap-2 text-sm">
              {viewer ? (
                <>
                  {viewer.isAdmin && <Link href="/admin" className="btn-ghost">⚙ Admin</Link>}
                  <form action={logout}><button className="btn-ghost">Log out</button></form>
                </>
              ) : (
                <form action={loginWithDiscord}><button className="btn">Guild login</button></form>
              )}
            </div>
          </div>
        </header>
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 pb-28 md:pb-10">{children}</main>
        <footer className="mx-auto w-full max-w-6xl px-4 pb-24 text-xs text-muted md:pb-6">
          Flower names, details and pictures from the{" "}
          <a href="https://mygardentale.wiki.gg/" className="link" target="_blank" rel="noreferrer">My Garden Tale Wiki</a>.
          Fan site, not affiliated with the game.
        </footer>
        {nav.length > 1 && (
          <nav className={`fixed inset-x-0 bottom-0 z-10 grid ${nav.length > 6 ? "grid-cols-7" : "grid-cols-6"} border-t border-line bg-background/95 pb-[env(safe-area-inset-bottom)] md:hidden`}>
            {nav.map((n) => (
              <Link key={n.href} href={n.href} className="flex flex-col items-center py-2 text-[11px] text-parchment/85">
                <span className="text-lg leading-none">{n.icon}</span>{n.label}
              </Link>
            ))}
          </nav>
        )}
        <RegisterSW />
      </body>
    </html>
  );
}
