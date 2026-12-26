import { createServer } from "node:http";
import { chmodSync, readFileSync, rmSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { Gateway, bounded } from "./gateway.mjs";
import { invite } from "./invite.mjs";

function listener(handle, connections = 32) {
  const server = createServer(
    { requestTimeout: 15000, headersTimeout: 10000, connectionsCheckingInterval: 5000 },
    async (req, res) => {
      res.setHeader("cache-control", "no-store");
      res.setHeader("x-content-type-options", "nosniff");
      try {
        const { status, body, type, headers } = await handle(req, res);
        if (res.destroyed) return;
        if (res.headersSent) {
          if (status === 200) res.end(body);
          else {
            // OpenCode uses the numeric event code once HTTP headers are final.
            const event = JSON.parse(body);
            event.error.code = 424;
            res.end("data: " + JSON.stringify(event) + "\n\n");
          }
          return;
        }
        if (!req.complete) {
          res.setHeader("connection", "close");
          req.resume();
        }
        res.writeHead(status, { "content-type": type ?? "text/plain", ...headers });
        res.end(body);
      } catch {
        if (res.headersSent || res.destroyed) {
          res.destroy();
          return;
        }
        req.resume();
        res.writeHead(400, { connection: "close" });
        res.end();
      }
    },
  );
  server.maxConnections = connections;
  server.setTimeout(290000);
  return server;
}

function writeEvent(res, event) {
  if (res.destroyed) return;
  if (!res.headersSent) res.writeHead(200, { "content-type": "text/event-stream" });
  if (!res.write(event))
    return new Promise((resolve) => {
      function resume() {
        res.off("drain", resume);
        res.off("close", resume);
        resolve();
      }
      res.once("drain", resume);
      res.once("close", resume);
    });
}

export function model(gateway) {
  return listener(async (req, res) => {
    if (req.method !== "POST") return { status: 405 };
    return gateway.chat(
      req.url,
      req.headers.authorization,
      (max) => bounded(req.iterator({ destroyOnReturn: false }), max),
      (event) => writeEvent(res, event),
    );
  }, 128);
}

export function admin(gateway, send) {
  return listener(async (req) => {
    if (req.method === "GET" && req.url === "/state")
      return { status: 200, type: "application/json", body: JSON.stringify(gateway.state()) };
    if (req.method === "POST" && req.url === "/invite")
      return { status: await send(await bounded(req, 1024)) };
    if (req.method !== "POST" || !["/check", "/key"].includes(req.url)) return { status: 404 };
    const { key } = await bounded(req, 2048);
    if (req.url === "/check") return { status: await gateway.probe(key) };
    gateway.save(key);
    return { status: 204 };
  });
}

if (import.meta.main) {
  process.on("uncaughtException", () => {
    console.error("Model service failure");
    process.exit(1);
  });
  process.umask(0o077);
  const config = JSON.parse(readFileSync("/etc/1ma-proxy.json", "utf8"));
  const state = "/var/lib/1ma-proxy/";
  const gateway = new Gateway(
    new DatabaseSync(state + "usage.db"),
    config.policy,
    config.worker.key,
    fetch,
    state + "vendor",
  );
  const path = "/run/1ma-proxy/admin.sock";
  rmSync(path, { force: true });
  // Only root can connect through a socket with no write bits.
  admin(gateway, (body) => invite(config, body)).listen(path, () => chmodSync(path, 0o000));
  model(gateway).listen(config.worker.port, "127.0.0.1");
}
