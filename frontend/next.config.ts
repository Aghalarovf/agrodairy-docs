import fs from "node:fs";
import path from "node:path";
import createNextIntlPlugin from "next-intl/plugin";
import type { NextConfig } from "next";

const withNextIntl = createNextIntlPlugin("./src/i18n/request.ts");

function readRootEnv(): Record<string, string> {
  const envPath = path.resolve(process.cwd(), "..", ".env");
  const out: Record<string, string> = {};
  try {
    if (!fs.existsSync(envPath)) return out;
    const raw = fs.readFileSync(envPath, "utf-8");
    for (const line of raw.split(/\r?\n/)) {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith("#") || !trimmed.includes("=")) continue;
      const idx = trimmed.indexOf("=");
      out[trimmed.slice(0, idx).trim()] = trimmed.slice(idx + 1).trim();
    }
  } catch {
    // ignore unreadable root .env
  }
  return out;
}

function resolveBackendInternalUrl(): string {
  if (process.env.BACKEND_INTERNAL_URL) {
    return process.env.BACKEND_INTERNAL_URL;
  }
  const rootEnv = readRootEnv();
  const rawHost = process.env.HOST || rootEnv.HOST || rootEnv.BIND_HOST || "127.0.0.1";
  const connectHost = rawHost === "0.0.0.0" || rawHost === "::" ? "127.0.0.1" : rawHost;
  const port = process.env.PORT || rootEnv.PORT || "8000";
  return `http://${connectHost}:${port}`;
}

const backendInternalUrl = resolveBackendInternalUrl();

const nextConfig: NextConfig = {
  output: "standalone",
  compress: true,
  poweredByHeader: false,
  experimental: {
    optimizePackageImports: ["lucide-react"],
  },
  async rewrites() {
    if (process.env.NODE_ENV === "development" || process.env.ENABLE_NEXT_API_PROXY === "true") {
      return [
        {
          source: "/api/:path*",
          destination: `${backendInternalUrl}/api/:path*`,
        },
      ];
    }
    return [];
  },
};

export default withNextIntl(nextConfig);
