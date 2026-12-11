import type { MetadataRoute } from "next";
import { SITE_NAME } from "@/lib/site";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: `${SITE_NAME} · My Garden Tale`,
    short_name: SITE_NAME,
    description: "Every My Garden Tale flower and who owns it.",
    start_url: "/",
    display: "standalone",
    background_color: "#1a1008",
    theme_color: "#1a1008",
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icon.svg", sizes: "any", type: "image/svg+xml" },
    ],
  };
}
