import type { NextConfig } from "next";

// The FastAPI backend (../app.py) runs as a separate process. Testers reach
// this app through one public tunnel URL, and their browsers cannot see our
// localhost, so the API cannot be fetched cross-origin the way it is in local
// dev. Rewriting /api/* here puts both halves behind a single origin: the
// browser asks this server, this server asks FastAPI. That also means
// NEXT_PUBLIC_API_BASE must stay empty so the client fetches relative paths.
const BACKEND = process.env.BACKEND_ORIGIN ?? "http://127.0.0.1:8001";

const nextConfig: NextConfig = {
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND}/api/:path*` }];
  },
};

export default nextConfig;
