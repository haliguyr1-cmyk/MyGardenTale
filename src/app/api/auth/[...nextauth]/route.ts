import type { NextRequest } from "next/server";
import { handlers } from "@/auth";

// Discord now adds an `iss` parameter to the OAuth callback (RFC 9207). Auth.js compares it to a
// placeholder issuer for plain-OAuth providers and rejects the login, so drop it before Auth.js
// sees it. The login is still protected by the state and PKCE checks.
export function GET(req: NextRequest) {
  const url = new URL(req.url);
  if (url.pathname.endsWith("/callback/discord") && url.searchParams.has("iss")) {
    url.searchParams.delete("iss");
    return handlers.GET(new Request(url, req) as NextRequest);
  }
  return handlers.GET(req);
}

export const { POST } = handlers;
