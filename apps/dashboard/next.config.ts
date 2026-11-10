import type { NextConfig } from "next";
import path from "node:path";
import { readFileSync } from "node:fs";
import { PHASE_PRODUCTION_BUILD, PHASE_PRODUCTION_SERVER } from "next/constants";

function apiOrigin(value: string): string {
  const url = new URL(value);
  if (!["http:", "https:"].includes(url.protocol) || url.username || url.password || url.search || url.hash || url.pathname !== "/") throw new Error("API target must be an HTTP(S) origin without credentials, path or query");
  return url.origin;
}

export default function configure(phase: string): NextConfig {
  const explicit = process.env.NEXT_PUBLIC_API_BASE_URL;
  if (phase === PHASE_PRODUCTION_BUILD && !explicit) throw new Error("Set NEXT_PUBLIC_API_BASE_URL before building; CUSTOMER_API_BASE_URL alone does not configure browser authentication");
  let target = apiOrigin(explicit ?? "http://localhost:8000");
  if (phase === PHASE_PRODUCTION_SERVER) {
    const built = JSON.parse(readFileSync(path.join(__dirname, ".next/required-server-files.json"), "utf8")).config.env.NEXT_PUBLIC_API_BASE_URL;
    if (typeof built !== "string" || (explicit && target !== apiOrigin(built))) throw new Error("Dashboard API target differs from the compiled build; rebuild with the intended NEXT_PUBLIC_API_BASE_URL");
    target = apiOrigin(built);
  }
  if (process.env.CUSTOMER_API_BASE_URL && apiOrigin(process.env.CUSTOMER_API_BASE_URL) !== target) throw new Error("Customer proxy and browser API targets differ; configure both for the same backend and rebuild if needed");
  // Containers reach the same API by its private service address. Never expose
  // that address in client configuration or relax the public-origin checks.
  if (process.env.CUSTOMER_API_INTERNAL_BASE_URL) apiOrigin(process.env.CUSTOMER_API_INTERNAL_BASE_URL);
  return {
  output: "standalone",
  outputFileTracingRoot: path.resolve(__dirname, "../.."),
  env: { NEXT_PUBLIC_API_BASE_URL: target },
  turbopack: { root: path.resolve(__dirname, "../..") },
  async headers() {
    return [{ source: "/claims/:path*", headers: [{ key: "Referrer-Policy", value: "no-referrer" }, { key: "Cache-Control", value: "no-store" }, { key: "X-Content-Type-Options", value: "nosniff" }] }];
  },
  };
}
