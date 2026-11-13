import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

// HTTP Basic auth over the public tunnel. Deliberately the dumbest gate that
// works: the browser renders the prompt and then replays the credentials on
// every later request, including the client-side fetches to /api, so no
// session, cookie or login page is needed. The point is not to withstand a
// determined attacker -- it is to stop a stranger who stumbles onto the
// tunnel URL from spending real money on the live LLM calls behind /api.
const USER = process.env.SITE_USER ?? "tester";
const PASSWORD = process.env.SITE_PASSWORD ?? "";

function unauthorized() {
  return new NextResponse("Authentication required.", {
    status: 401,
    // Without this header the browser shows the bare 401 body instead of
    // prompting, and a tester has no way to enter the password at all.
    headers: { "WWW-Authenticate": 'Basic realm="STEM Is Fun", charset="UTF-8"' },
  });
}

export function proxy(request: NextRequest) {
  // No password configured means this is a plain local run, not a shared one.
  // Gating here would lock the owner out of their own dev server for no gain.
  if (!PASSWORD) return NextResponse.next();

  const header = request.headers.get("authorization") ?? "";
  if (header.startsWith("Basic ")) {
    // atob, not Buffer: keeps this file runtime-agnostic even though Next 16
    // runs proxy on Node by default.
    let decoded = "";
    try {
      decoded = atob(header.slice("Basic ".length));
    } catch {
      return unauthorized();
    }
    // Split on the first colon only -- a password may legitimately contain one.
    const separator = decoded.indexOf(":");
    const user = separator === -1 ? "" : decoded.slice(0, separator);
    const password = separator === -1 ? "" : decoded.slice(separator + 1);
    if (user === USER && password === PASSWORD) return NextResponse.next();
  }
  return unauthorized();
}

export const config = {
  // Everything except Next's own build assets and the favicon. Static chunks
  // are excluded because a 401 on those would break the page shell before the
  // tester ever sees it; nothing secret is served from there.
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
