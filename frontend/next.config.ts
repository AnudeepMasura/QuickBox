import type { NextConfig } from "next";

import { contentSecurityPolicy } from "./src/lib/security/csp";

const nextConfig: NextConfig = {
  // Self-contained server bundle in .next/standalone, so the Docker image
  // ships without the full node_modules tree.
  output: "standalone",
  // Don't advertise the framework/version in an X-Powered-By header.
  poweredByHeader: false,
  cacheComponents: true,
  partialPrefetching: true,
  reactCompiler: true,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
          // Browsers ignore it over plain http, so local development is unaffected;
          // over https it keeps the session cookie off any http request.
          { key: "Strict-Transport-Security", value: "max-age=31536000" },
          {
            key: "Content-Security-Policy",
            value: contentSecurityPolicy({ development: process.env.NODE_ENV === "development" }),
          },
        ],
      },
      // The customer chat: its link is a password for one conversation. The token
      // sits in the URL fragment (never sent anywhere), and nothing else of the
      // page should leave it either. Listed last so this Referrer-Policy wins.
      {
        source: "/chat",
        headers: [
          { key: "Referrer-Policy", value: "no-referrer" },
          { key: "X-Robots-Tag", value: "noindex, nofollow" },
        ],
      },
    ];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
