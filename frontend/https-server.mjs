/**
 * AgroDairy Docs — Built-in HTTPS (Port 443) Reverse Proxy for Standalone / Windows Mode.
 * Uses official CA certificates from ../tls/fullchain.pem and ../tls/privkey.pem.
 * Zero external dependencies — pure Node.js streaming proxy (supports 2 GB+ transfers & WebSockets).
 */

import fs from "node:fs";
import http from "node:http";
import https from "node:https";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PROJECT_ROOT = path.resolve(__dirname, "..");

const BIND_HOST = process.env.HTTPS_BIND_HOST || process.env.HOST || "0.0.0.0";
const HTTPS_PORT = Number(process.env.HTTPS_PORT || "443");
const HTTP_PORT = Number(process.env.HTTP_PORT || "80");
const FRONTEND_PORT = Number(process.env.FRONTEND_PORT || "3000");
const BACKEND_PORT = Number(process.env.PORT || "8000");
const INTERNAL_HOST = "127.0.0.1";
const FRONTEND_HOST = "localhost";

const backendAgent = new http.Agent({
  keepAlive: true,
  keepAliveMsecs: 30000,
  maxSockets: 64,
  maxFreeSockets: 16,
});

const frontendAgent = new http.Agent({
  keepAlive: true,
  keepAliveMsecs: 30000,
  maxSockets: 64,
  maxFreeSockets: 16,
});

const CERT_PATH = process.env.TLS_CERT_PATH || path.join(PROJECT_ROOT, "tls", "fullchain.pem");
const KEY_PATH = process.env.TLS_KEY_PATH || path.join(PROJECT_ROOT, "tls", "privkey.pem");

if (!fs.existsSync(CERT_PATH) || !fs.existsSync(KEY_PATH)) {
  console.error(`[HTTPS] Certificate not found: ${CERT_PATH} or ${KEY_PATH}`);
  process.exit(1);
}

const tlsOptions = {
  cert: fs.readFileSync(CERT_PATH),
  key: fs.readFileSync(KEY_PATH),
  minVersion: "TLSv1.2",
};

function getTargetPort(urlPath) {
  return urlPath && urlPath.startsWith("/api/") ? BACKEND_PORT : FRONTEND_PORT;
}

function getClientIp(req) {
  const addr = req.socket?.remoteAddress || "127.0.0.1";
  return addr.startsWith("::ffff:") ? addr.slice(7) : addr;
}

const httpsServer = https.createServer(tlsOptions, (req, res) => {
  const isApi = Boolean(req.url && req.url.startsWith("/api/"));
  const targetPort = isApi ? BACKEND_PORT : FRONTEND_PORT;
  const clientIp = getClientIp(req);
  const publicHost = req.headers.host || (HTTPS_PORT === 443 ? BIND_HOST : `${BIND_HOST}:${HTTPS_PORT}`);
  const headers = isApi
    ? {
        ...req.headers,
        host: publicHost,
        "x-real-ip": clientIp,
        "x-forwarded-for": clientIp,
        "x-forwarded-proto": "https",
        "x-forwarded-host": publicHost,
        "x-forwarded-port": String(HTTPS_PORT),
      }
    : {
        ...req.headers,
        host: `localhost:${FRONTEND_PORT}`,
      };
  if (!isApi) {
    delete headers["x-forwarded-proto"];
    delete headers["x-forwarded-host"];
    delete headers["x-forwarded-port"];
  }

  const proxyReq = http.request(
    {
      hostname: isApi ? INTERNAL_HOST : FRONTEND_HOST,
      port: targetPort,
      path: req.url,
      method: req.method,
      headers,
      agent: isApi ? backendAgent : frontendAgent,
    },
    (proxyRes) => {
      const outHeaders = {
        ...proxyRes.headers,
        "strict-transport-security": "max-age=31536000; includeSubDomains",
      };
      if (req.url && req.url.startsWith("/_next/static/") && !outHeaders["cache-control"]) {
        outHeaders["cache-control"] = "public, max-age=31536000, immutable";
      }
      // Rewrite internal Next.js / FastAPI redirect Location headers back to public HTTPS host
      if (typeof outHeaders.location === "string") {
        outHeaders.location = outHeaders.location.replace(
          /^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?/i,
          `https://${publicHost}`
        );
      }
      res.writeHead(proxyRes.statusCode || 502, outHeaders);
      proxyRes.pipe(res, { end: true });
    }
  );

  proxyReq.on("error", (err) => {
    if (!res.headersSent) {
      res.writeHead(502, { "Content-Type": "text/plain; charset=utf-8" });
    }
    res.end(`Upstream error (${targetPort}): ${err.message}`);
  });

  req.pipe(proxyReq, { end: true });
});

// Support WebSocket upgrades (Next.js dev HMR)
httpsServer.on("upgrade", (req, socket, head) => {
  const isApi = Boolean(req.url && req.url.startsWith("/api/"));
  const targetPort = getTargetPort(req.url || "/");
  const targetHost = isApi ? INTERNAL_HOST : FRONTEND_HOST;
  const upstream = net.connect(targetPort, targetHost, () => {
    const rawHeaders = Object.entries(req.headers)
      .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : v}`)
      .join("\r\n");
    upstream.write(`${req.method} ${req.url} HTTP/${req.httpVersion}\r\n${rawHeaders}\r\n\r\n`);
    if (head && head.length) upstream.write(head);
    upstream.pipe(socket);
    socket.pipe(upstream);
  });
  upstream.on("error", () => socket.destroy());
  socket.on("error", () => upstream.destroy());
});

httpsServer.on("error", (err) => {
  console.error(`[HTTPS] Port ${HTTPS_PORT} error: ${err.message}`);
  process.exit(1);
});

httpsServer.listen(HTTPS_PORT, BIND_HOST, () => {
  const displayPort = HTTPS_PORT === 443 ? "" : `:${HTTPS_PORT}`;
  console.log(`[HTTPS] AgroDairy Docs ready -> https://${BIND_HOST}${displayPort}`);
});

// HTTP (port 80) -> Permanent redirect to HTTPS (port 443); HSTS is enforced on port 443 responses (RFC 6797)
if (HTTP_PORT > 0 && HTTP_PORT !== HTTPS_PORT) {
  const redirectServer = http.createServer((req, res) => {
    const fallbackHost = BIND_HOST === "0.0.0.0" || BIND_HOST === "::" ? "localhost" : BIND_HOST;
    const hostOnly = (req.headers.host || fallbackHost).split(":")[0];
    const portSuffix = HTTPS_PORT === 443 ? "" : `:${HTTPS_PORT}`;
    res.writeHead(301, {
      Location: `https://${hostOnly}${portSuffix}${req.url || "/"}`,
    });
    res.end();
  });
  redirectServer.on("error", (err) => {
    console.warn(`[HTTP->HTTPS] Port ${HTTP_PORT} busy (${err.code}), running HTTPS (${HTTPS_PORT}) only.`);
  });
  redirectServer.listen(HTTP_PORT, BIND_HOST, () => {
    console.log(`[HTTP->HTTPS] http://${BIND_HOST}:${HTTP_PORT} -> https://${BIND_HOST}${HTTPS_PORT === 443 ? "" : `:${HTTPS_PORT}`}`);
  });
}
